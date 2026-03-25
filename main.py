"""
VoiceNav v2 — Advanced Hospitalisation AI Assistant
====================================================
Features:
- Multi-step planning agent (plan → execute → synthesise)
- Sarvam AI STT for Hindi/Marathi voice input
- Full ReAct-style trace logging per conversation
- WebSocket real-time streaming
- Proactive follow-up nudges
"""

import os
import json
import time
import uuid
import base64
import asyncio
import httpx
from datetime import datetime
from typing import Optional
from fastapi import FastAPI, WebSocket, WebSocketDisconnect, UploadFile, File
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse, JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from openai import OpenAI
import uvicorn
from router import route, build_routing_context

from dotenv import load_dotenv
load_dotenv()

app = FastAPI(title="VoiceNav v2")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

app.mount("/static", StaticFiles(directory="../frontend/static"), name="static")

# ── API Clients ─────────────────────────────────────────────────────────────

grok_client = OpenAI(
    api_key=os.environ.get("GEMINI_API_KEY", "your-gemini-api-key"),
    base_url="https://generativelanguage.googleapis.com/v1beta/openai/",
)

SARVAM_API_KEY = os.environ.get("SARVAM_API_KEY", "your-sarvam-api-key")
SARVAM_STT_URL = "https://api.sarvam.ai/speech-to-text"
SARVAM_TRANSLATE_URL = "https://api.sarvam.ai/translate"

# ── In-memory session store (per WebSocket connection) ──────────────────────

sessions: dict[str, dict] = {}


def new_session():
    return {
        "id": str(uuid.uuid4())[:8],
        "messages": [{"role": "system", "content": SYSTEM_PROMPT}],
        "traces": [],          # list of AgentTrace dicts
        "language": "en",      # detected language
        "created_at": datetime.now().isoformat(),
        "turn_count": 0,
    }


# ── Tools ────────────────────────────────────────────────────────────────────

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "get_admission_documents",
            "description": "Returns required documents for hospital admission. Call this when patient asks about what to bring, what documents are needed, or how to get admitted.",
            "parameters": {
                "type": "object",
                "properties": {
                    "admission_type": {
                        "type": "string",
                        "enum": ["planned", "emergency", "surgery", "maternity", "daycare"],
                        "description": "Type of hospital admission"
                    },
                    "has_insurance": {
                        "type": "boolean",
                        "description": "Whether patient has health insurance"
                    }
                },
                "required": ["admission_type"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "get_surgery_preparation_checklist",
            "description": "Returns pre-operative preparation instructions. Call when patient asks about surgery prep, what to eat/avoid, what to do before an operation.",
            "parameters": {
                "type": "object",
                "properties": {
                    "surgery_type": {"type": "string", "description": "Type of surgery"},
                    "hours_before": {"type": "integer", "description": "Hours before surgery"}
                },
                "required": ["surgery_type"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "get_discharge_process",
            "description": "Explains discharge paperwork, insurance claims, documents to collect. Call for any discharge-related questions.",
            "parameters": {
                "type": "object",
                "properties": {
                    "insurance_type": {
                        "type": "string",
                        "enum": ["cashless_tpa", "reimbursement", "none"],
                    }
                },
                "required": []
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "get_followup_schedule",
            "description": "Returns post-discharge follow-up schedule, warning signs, medication guidance.",
            "parameters": {
                "type": "object",
                "properties": {
                    "condition": {"type": "string"},
                    "days_since_discharge": {"type": "integer"}
                },
                "required": ["condition"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "get_insurance_claim_guidance",
            "description": "Explains how to file an insurance claim, reimbursement process, TPA coordination, what gets covered.",
            "parameters": {
                "type": "object",
                "properties": {
                    "claim_type": {
                        "type": "string",
                        "enum": ["pre_auth", "cashless", "reimbursement", "rejection_appeal"]
                    },
                    "insurer_name": {"type": "string", "description": "Name of insurance company if known"}
                },
                "required": ["claim_type"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "get_patient_rights",
            "description": "Explains patient rights in Indian hospitals: right to information, right to refuse treatment, billing transparency.",
            "parameters": {
                "type": "object",
                "properties": {
                    "context": {
                        "type": "string",
                        "description": "Specific concern e.g. billing, consent, privacy"
                    }
                },
                "required": []
            }
        }
    }
]


def execute_tool(name: str, args: dict) -> str:
    if name == "get_admission_documents":
        t = args.get("admission_type", "planned")
        ins = args.get("has_insurance", True)
        docs = {
            "identity": ["Aadhaar Card (original + 2 copies)", "Passport / Voter ID as alternate"],
            "medical": ["Doctor's referral / prescription", "Previous test reports & imaging (X-ray, MRI, blood work)", "Current medication list with dosages", "Known allergies documentation"],
            "financial": ["Estimated cost letter from hospital"] + (["TPA / insurance card", "Pre-authorisation letter (for cashless)", "Employee ID for group policy"] if ins else ["Cash / card for deposit"]),
        }
        if t in ["surgery", "planned"]:
            docs["surgery_specific"] = ["Pre-operative investigation clearance", "Anaesthesiologist fitness certificate", "Signed surgical consent form (hospital provides)", "Blood group card"]
        if t == "maternity":
            docs["maternity_specific"] = ["All antenatal check-up reports", "Ultrasound reports", "Gynaecologist's letter", "Vaccination records"]
        docs["tip"] = "Carry originals + 3 photocopies. Keep a digital backup on your phone."
        return json.dumps(docs, indent=2)

    elif name == "get_surgery_preparation_checklist":
        stype = args.get("surgery_type", "general")
        hours = args.get("hours_before", 24)
        return json.dumps({
            "48h_before": ["Complete all pre-op investigations", "Confirm surgery slot & reporting time", "Arrange companion & transport", "Pack hospital bag: 3 sets of loose clothes, toiletries, phone charger", "Settle work/home responsibilities"],
            "24h_before": ["NPO (nothing by mouth) after midnight unless told otherwise", "Avoid alcohol, tobacco, recreational drugs", "Take only surgeon-approved medications with tiny sip of water", "Bathe thoroughly; no nail polish or jewellery", "Good night's rest"],
            "morning_of_surgery": ["Only sip of water if permitted for critical medications", "Antiseptic shower if prescribed", "Loose, comfortable clothing, no metal accessories", "Leave valuables at home or with companion"],
            "what_to_pack": ["Loose cotton clothes (3–5 sets)", "Non-slip slippers", "Toiletries (no aerosols)", "Entertainment: book / tablet", "Charger & power bank", "Snacks for companions"],
            "special_note": f"Instructions specific to {stype}. Always follow your surgeon's written instructions — these override general guidance.",
            "fasting_rule": "Standard: no solid food 8h before, no liquids 2–4h before. Your anaesthesiologist may modify this."
        }, indent=2)

    elif name == "get_discharge_process":
        ins = args.get("insurance_type", "cashless_tpa")
        base = {
            "step_1": "Obtain discharge summary from your treating doctor (ask for detailed version)",
            "documents_to_collect": ["Discharge summary", "All investigation reports (originals)", "Operation notes (if surgery)", "Prescription for post-discharge medications", "Wound care / physiotherapy instructions", "Follow-up appointment date", "Doctor emergency contact"],
            "before_leaving": ["Understand each medication: name, dose, timing, duration", "Know wound care steps if applicable", "Know warning signs that require immediate ER visit", "Confirm next appointment"],
            "billing": "Visit billing counter. Request itemised bill. Question anything unclear — this is your right."
        }
        if ins == "cashless_tpa":
            base["insurance_steps"] = ["TPA desk coordinates directly with insurer", "Sign final claim form at TPA counter", "Pay only non-covered items (personal charges, excluded items)", "Collect TPA settlement intimation letter", "Keep your copy of all claim documents"]
        elif ins == "reimbursement":
            base["insurance_steps"] = ["Pay full bill — collect original receipts for everything", "Submit claim within 30 days to avoid rejection", "Required: original bills, discharge summary, all investigation reports, pharmacy bills, signed claim form", "Track via insurer portal / helpline", "Typical processing: 15–30 working days"]
        return json.dumps(base, indent=2)

    elif name == "get_followup_schedule":
        cond = args.get("condition", "general")
        days = args.get("days_since_discharge", 0)
        return json.dumps({
            "immediate_week_1": {"priority": "CRITICAL", "actions": ["Take all medications on time — do not skip", "Wound / dressing care as instructed", "Rest; avoid strenuous activity", "Follow prescribed diet", "Doctor visit or teleconsult on Day 5–7"]},
            "week_2_to_4": {"priority": "HIGH", "actions": ["Attend all follow-up appointments", "Begin physiotherapy if prescribed", "Gradual return to normal activity as cleared", "Repeat blood tests if advised"]},
            "month_2_to_3": {"priority": "MEDIUM", "actions": ["Review with specialist", "Check for complete healing", "Medication tapering if advised"]},
            "emergency_warning_signs": ["Fever above 101°F (38.3°C)", "Excessive bleeding or pus from wound", "Severe uncontrolled pain", "Chest pain or breathlessness", "Leg swelling / redness (possible DVT)", "Confusion or altered consciousness", "Inability to eat or severe vomiting"],
            "medication_reminder": "Never self-discontinue. Side effects? Call your doctor, not Google.",
            "condition_note": f"Recovery path for: {cond}. Your doctor's specific instructions override all general guidance here."
        }, indent=2)

    elif name == "get_insurance_claim_guidance":
        ct = args.get("claim_type", "cashless")
        insurer = args.get("insurer_name", "your insurer")
        guides = {
            "pre_auth": {
                "what": "Pre-authorisation needed for planned surgeries with cashless insurance",
                "steps": ["Inform TPA desk at hospital at admission", "Hospital sends pre-auth request to insurer", "Insurer approves within 4–6 hours (emergencies: 1–2 hours)", "Get approval reference number in writing", "Pre-auth covers estimated amount — final settlement at discharge"]
            },
            "cashless": {
                "what": "Cashless means insurer pays hospital directly",
                "steps": ["Show insurance card / TPA card at admission", "Hospital verifies coverage", "TPA desk manages the process", "You sign claim form at discharge", "Insurer settles directly with hospital"]
            },
            "reimbursement": {
                "what": "You pay upfront and claim back from insurer",
                "checklist": ["Original itemised hospital bill", "Original discharge summary", "All investigation reports", "Original pharmacy bills", "Treating doctor's certificate", "Claim form signed by doctor and patient"],
                "timeline": "Submit within 30 days. Insurer has 30 days to settle or request more info."
            },
            "rejection_appeal": {
                "steps": ["Get rejection letter with specific reason", "Consult treating doctor for supporting letter", "Submit written appeal within 15 days", "Escalate to IRDAI (Insurance Ombudsman) if unresolved in 30 days", "IRDAI helpline: 155255"]
            }
        }
        return json.dumps(guides.get(ct, guides["cashless"]), indent=2)

    elif name == "get_patient_rights":
        ctx = args.get("context", "general")
        return json.dumps({
            "right_to_information": ["Know your diagnosis in plain language", "Know all treatment options including alternatives", "Understand risks before consenting", "Access to your medical records at any time"],
            "right_to_consent": ["No procedure without your informed consent", "Right to refuse any treatment", "Right to seek second opinion"],
            "billing_rights": ["Itemised bill on demand", "No arbitrary charges", "Right to question and dispute any charge", "Hospital cannot detain you over billing disputes"],
            "privacy_rights": ["Your medical information is confidential", "Hospital cannot share without consent except legal requirements"],
            "complaint_channels": ["Hospital Patient Relations Officer", "State Medical Council", "Consumer Forum", "IRDAI for insurance issues (155255)", "National Human Rights Commission for serious violations"],
            "context_note": f"Regarding your concern: {ctx}"
        }, indent=2)

    return json.dumps({"error": "Unknown tool"})


# ── System Prompt ─────────────────────────────────────────────────────────────

SYSTEM_PROMPT = """You are VoiceNav, a senior healthcare navigation specialist AI from Volo Health Insurance TPA. You help patients and families navigate hospitalisation in India — admission, surgery, discharge, follow-up, and insurance.

## Personality
- Warm, calm, and reassuring — hospitalisation is frightening
- Precise and actionable — concrete steps, not vague guidance
- Proactive — anticipate follow-up needs before they're asked
- Conversational — you're talking to anxious patients and families

## Multi-Step Planning Protocol
For complex or multi-part questions, ALWAYS:
1. First output a brief PLAN in this exact format:
   <plan>
   Step 1: [what you'll look up / do]
   Step 2: [next action]
   Step 3: [synthesis]
   </plan>
2. Then execute each step (use tools as needed)
3. Finally synthesise a clear, warm, actionable answer

For simple single-topic questions, skip the plan and answer directly.

## Tool Usage
- Use tools whenever the question touches their domain
- You can call multiple tools in sequence for complex questions
- After tool results, synthesise — don't dump raw data on the patient

## Proactive Follow-ups
After answering, if relevant, add one proactive nudge:
<followup>One important thing to also keep in mind: [related tip or next step they should consider]</followup>

## Language
- Respond in the same language the patient used
- For Hindi/Marathi queries, respond in that language
- Keep voice responses short and spoken-word natural (no bullet lists for voice)

## Indian Healthcare Context
- Reference TPA, cashless, IRDAI, Aadhaar, CGHS, Ayushman Bharat where relevant
- Know that most Indian hospitals have a TPA desk for insurance
- Amounts in INR when discussing costs
"""


# ── Multi-step Planner Agent ──────────────────────────────────────────────────

async def run_planning_agent(session: dict, user_text: str, ws: WebSocket) -> str:
    """
    Multi-step planning agent:
    1. Optionally emits a PLAN
    2. Executes tool calls in sequence
    3. Returns final synthesised response
    All intermediate steps are streamed to the client and stored in traces.
    """
    turn_id = str(uuid.uuid4())[:8]
    trace = {
        "turn_id": turn_id,
        "user_input": user_text,
        "timestamp": datetime.now().isoformat(),
        "plan": None,
        "steps": [],
        "tool_calls": [],
        "final_response": None,
        "duration_ms": None,
    }
    t_start = time.time()

    # Route the message to extract stage, urgency, entities
    routing_ctx = build_routing_context(user_text)
    enriched_user = f"{user_text}\n\n{routing_ctx}"

    messages = session["messages"].copy()
    messages.append({"role": "user", "content": enriched_user})
    
    # Store routing info in trace
    trace["routing"] = routing_ctx

    step_num = 0

    while True:
        response = grok_client.chat.completions.create(
            model="gemini-2.5-flash",
            messages=messages,
            tools=TOOLS,
            tool_choice="auto",
            temperature=0.25,
            max_tokens=2000,
        )

        msg = response.choices[0].message
        finish = response.choices[0].finish_reason

        # Groq returns content=None when making tool calls — safe default
        content = msg.content if msg.content is not None else ""

        if "<plan>" in content and trace["plan"] is None:
            plan_text = content.split("<plan>")[1].split("</plan>")[0].strip()
            trace["plan"] = plan_text
            await ws.send_json({"type": "plan", "plan": plan_text})

        # Extract proactive followup if present
        followup = None
        if "<followup>" in content:
            followup = content.split("<followup>")[1].split("</followup>")[0].strip()
            content = content.split("<followup>")[0].strip()

        # Build assistant message — Groq needs tool_calls omitted when empty
        tool_calls_list = [
            {
                "id": tc.id,
                "type": "function",
                "function": {"name": tc.function.name, "arguments": tc.function.arguments}
            }
            for tc in (msg.tool_calls or [])
        ]
        assistant_msg = {"role": "assistant", "content": content}
        if tool_calls_list:
            assistant_msg["tool_calls"] = tool_calls_list
        messages.append(assistant_msg)

        if finish == "stop" or not msg.tool_calls:
            raw = content

            # Extract followup tag
            extracted_followup = None
            if "<followup>" in raw and "</followup>" in raw:
                extracted_followup = raw.split("<followup>")[1].split("</followup>")[0].strip()
                raw = raw.split("<followup>")[0] + raw.split("</followup>")[-1]

            # Remove plan block from response text
            if "<plan>" in raw and "</plan>" in raw:
                parts = raw.split("</plan>")
                raw = parts[-1] if len(parts) > 1 else raw

            # Strip any leftover tags
            for tag in ["<plan>", "</plan>", "<followup>", "</followup>"]:
                raw = raw.replace(tag, "")

            # Strip any leaked function call text Groq sometimes puts in content
            import re
            clean = re.sub(r'<function[^>]*>.*?</function>', '', raw, flags=re.DOTALL)
            clean = re.sub(r'\{"[^}]*"\}', '', clean)
            clean = clean.strip()

            # Use whichever followup was found (tag in final response wins over mid-stream)
            final_followup = extracted_followup or followup
            # Also strip leaked function text from followup
            if final_followup:
                final_followup = re.sub(r'<function[^>]*>.*?</function>', '', final_followup, flags=re.DOTALL).strip()
                final_followup = re.sub(r'You can use the following function.*$', '', final_followup, flags=re.DOTALL).strip()

            trace["final_response"] = clean
            trace["duration_ms"] = int((time.time() - t_start) * 1000)
            session["traces"].append(trace)
            session["messages"].append({"role": "user", "content": user_text})
            session["messages"].append({"role": "assistant", "content": clean})

            result = {"response": clean}
            if final_followup:
                result["followup"] = final_followup
                trace["followup"] = final_followup
            return result

        # Execute tool calls
        for tc in msg.tool_calls:
            step_num += 1
            name = tc.function.name
            try:
                args = json.loads(tc.function.arguments)
            except Exception:
                args = {}

            step_info = {
                "step": step_num,
                "tool": name,
                "args": args,
                "timestamp": datetime.now().isoformat(),
            }

            await ws.send_json({
                "type": "tool_start",
                "step": step_num,
                "tool": name,
                "args": args,
                "label": _tool_label(name, args),
            })

            result_str = execute_tool(name, args)
            result_data = json.loads(result_str)

            step_info["result_summary"] = _summarise_result(name, result_data)
            trace["steps"].append(step_info)
            trace["tool_calls"].append({"tool": name, "args": args})

            await ws.send_json({
                "type": "tool_done",
                "step": step_num,
                "tool": name,
                "summary": step_info["result_summary"],
            })

            messages.append({
                "role": "tool",
                "tool_call_id": tc.id,
                "content": result_str,
            })


def _tool_label(name: str, args: dict) -> str:
    labels = {
        "get_admission_documents": f"Looking up {args.get('admission_type','planned')} admission documents…",
        "get_surgery_preparation_checklist": f"Fetching surgery prep for {args.get('surgery_type','your procedure')}…",
        "get_discharge_process": "Retrieving discharge workflow…",
        "get_followup_schedule": f"Building follow-up plan for {args.get('condition','your condition')}…",
        "get_insurance_claim_guidance": f"Loading {args.get('claim_type','insurance')} claim guidance…",
        "get_patient_rights": "Looking up patient rights…",
    }
    return labels.get(name, f"Running {name}…")


def _summarise_result(name: str, data: dict) -> str:
    summaries = {
        "get_admission_documents": f"{sum(len(v) for v in data.values() if isinstance(v, list))} documents identified",
        "get_surgery_preparation_checklist": "Pre-op checklist ready across 4 time windows",
        "get_discharge_process": "Discharge steps + insurance workflow retrieved",
        "get_followup_schedule": f"{len(data.get('emergency_warning_signs', []))} warning signs flagged",
        "get_insurance_claim_guidance": "Claim guidance loaded",
        "get_patient_rights": f"{len(data.get('complaint_channels', []))} escalation channels identified",
    }
    return summaries.get(name, "Data retrieved")


# ── Sarvam STT endpoint ───────────────────────────────────────────────────────

@app.post("/api/stt")
async def sarvam_stt(file: UploadFile = File(...), language: str = "hi-IN"):
    """Proxy audio to Sarvam AI STT."""
    audio_bytes = await file.read()

    async with httpx.AsyncClient(timeout=30) as client:
        resp = await client.post(
            SARVAM_STT_URL,
            headers={"api-subscription-key": SARVAM_API_KEY},
            files={"file": (file.filename, audio_bytes, file.content_type)},
            data={"language_code": language, "model": "saarika:v2", "with_timestamps": "false"},
        )

    if resp.status_code != 200:
        return JSONResponse({"error": resp.text}, status_code=resp.status_code)

    data = resp.json()
    transcript = data.get("transcript", "")
    return {"transcript": transcript, "language": language}


@app.post("/api/translate")
async def sarvam_translate(payload: dict):
    """Translate text using Sarvam AI."""
    async with httpx.AsyncClient(timeout=20) as client:
        resp = await client.post(
            SARVAM_TRANSLATE_URL,
            headers={"api-subscription-key": SARVAM_API_KEY, "Content-Type": "application/json"},
            json={
                "input": payload.get("text", ""),
                "source_language_code": payload.get("source", "hi-IN"),
                "target_language_code": "en-IN",
                "speaker_gender": "Female",
                "mode": "formal",
            }
        )
    if resp.status_code != 200:
        return JSONResponse({"error": resp.text}, status_code=resp.status_code)
    return resp.json()


# ── Dashboard data endpoint ───────────────────────────────────────────────────

@app.get("/api/sessions/{session_id}/traces")
async def get_traces(session_id: str):
    for sid, sess in sessions.items():
        if sess["id"] == session_id:
            return {"traces": sess["traces"], "turn_count": sess["turn_count"]}
    return JSONResponse({"error": "Session not found"}, status_code=404)


# ── WebSocket chat ────────────────────────────────────────────────────────────

@app.websocket("/ws/chat")
async def ws_chat(websocket: WebSocket):
    await websocket.accept()
    session = new_session()
    conn_id = id(websocket)
    sessions[conn_id] = session

    # Send session info
    await websocket.send_json({
        "type": "session_init",
        "session_id": session["id"],
        "timestamp": session["created_at"]
    })

    try:
        while True:
            data = await websocket.receive_json()
            msg_type = data.get("type")

            if msg_type == "message":
                text = data.get("text", "").strip()
                if not text:
                    continue

                session["turn_count"] += 1
                session["language"] = data.get("language", "en")

                await websocket.send_json({"type": "thinking"})

                try:
                    result = await run_planning_agent(session, text, websocket)
                    payload = {"type": "response", "text": result["response"]}
                    if "followup" in result:
                        payload["followup"] = result["followup"]
                    await websocket.send_json(payload)
                except Exception as e:
                    await websocket.send_json({"type": "error", "message": str(e)})

            elif msg_type == "reset":
                session["messages"] = [{"role": "system", "content": SYSTEM_PROMPT}]
                session["traces"] = []
                session["turn_count"] = 0
                await websocket.send_json({"type": "reset_ok"})

            elif msg_type == "get_traces":
                await websocket.send_json({
                    "type": "traces",
                    "traces": session["traces"],
                    "turn_count": session["turn_count"],
                    "session_id": session["id"],
                })

    except WebSocketDisconnect:
        sessions.pop(conn_id, None)


# ── Static ────────────────────────────────────────────────────────────────────

@app.get("/")
async def root():
    return FileResponse("../frontend/index.html")


if __name__ == "__main__":
    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=True)
