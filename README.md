<<<<<<< HEAD
# 🏥 VoiceNav — Hospitalisation AI Assistant

> **Agentic AI Internship Submission — Volo Health Insurance TPA**

A production-grade **voice + chat AI agent** that guides patients through every stage of hospitalisation in India — admission, surgery, discharge, insurance, and follow-up — with real-time agent reasoning visible to operators.

## ✨ What This Builds

> *"Everyone is building AI chatbots. Very few are building AI agents that actually execute workflows."*

VoiceNav is not a chatbot. It is an **agentic system** that:

1. **Routes** — classifies the patient's query by stage, urgency, and language before the LLM is called
2. **Plans** — breaks complex queries into sub-tasks and shows the plan to the user
3. **Executes** — calls specialised healthcare tools in sequence
4. **Synthesises** — returns a warm, actionable response with proactive follow-up nudges
5. **Explains** — every reasoning step is logged and shown in a live operator dashboard

---

## 🏗️ Architecture

![VoiceNav Architecture](architecture.svg)

```
Browser (Chrome/Edge)
  ├── Voice input (Web Speech API — EN/HI/MR/TA/TE)
  ├── Chat UI (WhatsApp-style, plan + tool pills)
  ├── TTS Playback (browser Speech Synthesis)
  └── Agent Trace Dashboard (side panel)
          │
          │  WebSocket /ws/chat — real-time bidirectional
          ▼
FastAPI Backend (main.py)
  ├── Router Node (router.py)
  │     — Stage classification, urgency detection,
  │       language detection, entity extraction
  ├── Planning Agent
  │     1. Enriches message with routing context
  │     2. Calls Gemini 1.5 Flash with 6 tools
  │     3. Streams <plan> tag to UI
  │     4. Executes tool calls sequentially
  │     5. Streams tool_start / tool_done events
  │     6. Synthesises final response
  │     7. Extracts <followup> nudge
  └── Trace Logger
        — Logs plan, tool args, results, latency per turn
```

---

## 🧠 Router Node (router.py)

Before the LLM is ever called, every message passes through the router which extracts:

| Signal | Example |
|---|---|
| **Stage** | `admission` / `surgery_prep` / `discharge` / `followup` / `insurance` / `rights` |
| **Urgency** | `high` (surgery tomorrow) / `medium` / `low` |
| **Language** | Detected from Unicode script ranges — Hindi, Marathi, Tamil, Telugu, English |
| **Entities** | `insurance_type`, `admission_type`, `condition`, `timing`, `days_since_discharge` |
| **Suggested tools** | Pre-selected tools passed to agent as context |
| **Is complex** | Whether multi-step planning is needed |

This makes the agent smarter and faster — fewer wasted LLM calls, better tool selection.

---

## 🛠️ Tools Node — 6 Specialised Tools

| Tool | Covers |
|---|---|
| `get_admission_documents` | ID, TPA card, pre-op reports, maternity, daycare admission types |
| `get_surgery_preparation_checklist` | 48h → 24h → morning-of timeline, fasting rules, what to pack |
| `get_discharge_process` | Cashless TPA vs reimbursement, documents to collect, billing rights |
| `get_followup_schedule` | Week-by-week recovery, ER warning signs, medication reminders |
| `get_insurance_claim_guidance` | Pre-auth, cashless, reimbursement, rejection appeal, IRDAI helpline |
| `get_patient_rights` | Consent, billing transparency, complaint channels, NHRC |

---

## 🧠 Multi-Step Planning in Action

**Patient asks:**
> *"I'm being admitted tomorrow for knee surgery with TPA insurance — walk me through everything"*

**Router detects:** stage=`surgery_prep`, secondary=`admission`, `discharge`, urgency=`high`, insurance=`cashless_tpa`

**Agent plans:**
```
🗺 Agent Plan
Step 1: Look up surgery admission documents
Step 2: Fetch surgery preparation checklist
Step 3: Retrieve cashless TPA discharge process
Step 4: Build post-surgery follow-up schedule
```

**Each tool executes with a live progress pill in the UI.**
**Operator dashboard shows every step, argument, result, and latency.**

---

## 🚀 Setup & Run

### Prerequisites
- Python 3.10+
- Chrome or Edge (for voice input)
- Gemini API key → [aistudio.google.com/apikey](https://aistudio.google.com/apikey) *(free)*

### Install

```bash
git clone https://github.com/YOUR_USERNAME/voicenav
cd voicenav
pip install -r requirements.txt
```

### Configure

Create a `.env` file in the root folder:

```
GEMINI_API_KEY=your_gemini_api_key_here
SARVAM_API_KEY=your_sarvam_api_key_here
```

### Run

```bash
cd backend
python main.py
```

Open **http://localhost:8000** in Chrome or Edge.

---

## 💬 Sample Interactions

| Patient Query | Router Stage | Tools Called | Result |
|---|---|---|---|
| "Walk me through knee surgery with TPA" | surgery_prep + admission | 4 tools | Full guide: docs + prep + discharge + follow-up |
| "What documents do I need for admission?" | admission | `get_admission_documents` | Categorised checklist |
| "My insurance claim was rejected" | insurance | `get_insurance_claim_guidance` | IRDAI appeal process |
| "What are my rights as a patient?" | rights | `get_patient_rights` | Rights + complaint channels |
| "डिस्चार्ज के बाद क्या करूं?" | followup (Hindi) | `get_followup_schedule` | Hindi response with recovery plan |

---

## 📊 Agent Trace Dashboard

Click **"Agent Traces"** in the header to open the live operator panel showing:

- The plan the agent generated per turn
- Each tool called with exact arguments passed
- Result summaries per tool
- End-to-end response latency in ms
- Session stats: turns, total tool calls, plans made

Makes the system **fully explainable and auditable** — critical for healthcare deployment.

---

## 🌐 Multilingual Voice Input

Select language in the header dropdown before clicking 🎙:

| Language | Code |
|---|---|
| English (Indian) | en-IN |
| Hindi | hi-IN |
| Marathi | mr-IN |
| Tamil | ta-IN |
| Telugu | te-IN |

Powered by the **Web Speech API** — no external service required, works in Chrome/Edge out of the box.

---

## 🔧 Tech Stack

| Layer | Technology | Why |
|---|---|---|
| LLM | Gemini 2.5 Flash | Fast, reliable tool calling, free tier |
| Backend | Python, FastAPI | Async, production-ready |
| Transport | WebSockets | Real-time streaming, bidirectional |
| Agent | Custom multi-step planner | No framework lock-in, full control |
| Router | Custom (router.py) | Stage/language/entity extraction before LLM |
| Voice Input | Web Speech API | Browser-native, multilingual, zero latency |
| Voice Output | Speech Synthesis API | Browser-native TTS |
| Frontend | Vanilla HTML/CSS/JS | Zero dependencies, fast load |

---

## 📁 Project Structure

```
voicenav/
├── backend/
│   ├── main.py          # FastAPI app, WebSocket, agent loop, 6 tools
│   └── router.py        # Stage classification & context extraction
├── frontend/
│   ├── index.html       # Voice+chat UI + agent trace dashboard
│   └── static/          # Static assets
├── architecture.svg     # System architecture diagram
├── requirements.txt
├── .env.example
├── .gitignore
└── README.md
```

---

## 🌐 API Reference

| Method | Endpoint | Description |
|---|---|---|
| `GET` | `/` | Frontend UI |
| `WS` | `/ws/chat` | Real-time agent chat with streaming |
| `POST` | `/api/stt` | Sarvam AI STT proxy (Hindi/Marathi) |
| `GET` | `/api/sessions/{id}/traces` | Fetch reasoning traces (REST) |

---

## 🔮 What I'd Build Next

| Feature | Impact |
|---|---|
| **RAG over policy PDFs** | Agent answers from actual insurance policy documents |
| **WhatsApp Business API** | Patients interact without installing anything new |
| **Sarvam AI STT** | Superior Hindi/Marathi transcription vs browser STT |
| **Live claim status tracker** | Real-time claim tracking via insurer API |
| **Appointment booking tool** | Schedule follow-ups directly from conversation |
| **Proactive reminders** | Push notifications for medications and follow-up dates |
| **LangGraph migration** | Formal graph-based agent for complex multi-agent workflows |

---

## 📦 Requirements

```
fastapi>=0.115.2
uvicorn[standard]==0.30.6
openai==1.50.0
httpx==0.27.2
python-dotenv==1.0.1
python-multipart>=0.0.18
```

---

*Built as an evaluation submission for the **Agentic AI Internship at Volo Health Insurance TPA**.*

*This project demonstrates agentic tool-calling, multi-step planning, real-time WebSocket streaming, stage-aware routing, multilingual voice input, and operator-facing explainability — all applied to real Indian healthcare workflows.*


> *Looking forward to building real healthcare automation with the Volo team.*
=======
# voiceanv
Smart chatbot for healthcare management
>>>>>>> decc2538769965316a982c173e7c6df3422b709e
