"""
router.py — Stage Classification & Context Extraction
======================================================
Analyses incoming patient messages and classifies them into
hospitalisation stages, extracting relevant context for the agent.
"""

from dataclasses import dataclass
from typing import Optional
import re


# ── Stage definitions ─────────────────────────────────────────────────────────

STAGES = {
    "admission":    ["admit", "admission", "documents", "id proof", "what to bring", "check in", "check-in", "papers", "report", "tpa card", "insurance card"],
    "surgery_prep": ["surgery", "operation", "procedure", "pre-op", "pre op", "fasting", "npo", "nothing by mouth", "anaesthesia", "anesthesia", "before surgery", "night before"],
    "discharge":    ["discharge", "leave hospital", "going home", "checkout", "check out", "bill", "billing", "settlement", "final bill"],
    "followup":     ["follow up", "follow-up", "after discharge", "recovery", "physiotherapy", "physio", "wound", "dressing", "stitches", "sutures", "medication after"],
    "insurance":    ["insurance", "claim", "tpa", "cashless", "reimbursement", "pre-auth", "pre auth", "authorisation", "rejected", "denial", "appeal", "irdai"],
    "rights":       ["rights", "right to", "refuse", "consent", "privacy", "confidential", "detain", "complaint", "ombudsman"],
    "general":      [],
}

URGENCY_KEYWORDS = [
    "emergency", "urgent", "immediately", "right now", "today", "tomorrow",
    "tonight", "few hours", "surgery tomorrow", "admitted tomorrow", "being admitted"
]

LANGUAGE_PATTERNS = {
    "hi": ["क्या", "मुझे", "कैसे", "कब", "क्यों", "मेरे", "है", "हैं", "करना", "होगा"],
    "mr": ["माझ्या", "काय", "कसे", "केव्हा", "मला", "आहे", "करायचे", "हॉस्पिटल"],
    "ta": ["என்ன", "எப்படி", "எனக்கு", "மருத்துவமனை"],
    "te": ["ఏమి", "ఎలా", "నాకు", "ఆసుపత్రి"],
}


@dataclass
class RouterOutput:
    stage: str                        # primary hospitalisation stage
    secondary_stages: list[str]       # other stages detected
    urgency: str                      # "high" | "medium" | "low"
    language: str                     # detected language code
    entities: dict                    # extracted entities (insurance_type, condition, etc.)
    is_complex: bool                  # needs multi-step planning?
    suggested_tools: list[str]        # tools likely needed


def classify_stage(text: str) -> tuple[str, list[str]]:
    """Classify the primary and secondary stages from user text."""
    text_lower = text.lower()
    matches = {}

    for stage, keywords in STAGES.items():
        if stage == "general":
            continue
        score = sum(1 for kw in keywords if kw in text_lower)
        if score > 0:
            matches[stage] = score

    if not matches:
        return "general", []

    sorted_stages = sorted(matches.items(), key=lambda x: x[1], reverse=True)
    primary = sorted_stages[0][0]
    secondary = [s for s, _ in sorted_stages[1:]]
    return primary, secondary


def detect_urgency(text: str) -> str:
    """Detect urgency level from text."""
    text_lower = text.lower()
    if any(kw in text_lower for kw in URGENCY_KEYWORDS):
        return "high"
    question_words = ["when", "how long", "what time"]
    if any(kw in text_lower for kw in question_words):
        return "medium"
    return "low"


def detect_language(text: str) -> str:
    """Detect language from Unicode script ranges and keywords."""
    # Check for Devanagari (Hindi/Marathi)
    devanagari = len(re.findall(r'[\u0900-\u097F]', text))
    tamil = len(re.findall(r'[\u0B80-\u0BFF]', text))
    telugu = len(re.findall(r'[\u0C00-\u0C7F]', text))

    if devanagari > 3:
        # Distinguish Hindi vs Marathi by keywords
        if any(kw in text for kw in LANGUAGE_PATTERNS["mr"]):
            return "mr"
        return "hi"
    if tamil > 3:
        return "ta"
    if telugu > 3:
        return "te"
    return "en"


def extract_entities(text: str) -> dict:
    """Extract key entities from the message."""
    text_lower = text.lower()
    entities = {}

    # Insurance type
    if any(w in text_lower for w in ["cashless", "tpa"]):
        entities["insurance_type"] = "cashless_tpa"
    elif "reimbursement" in text_lower:
        entities["insurance_type"] = "reimbursement"

    # Admission type
    if any(w in text_lower for w in ["surgery", "operation", "procedure"]):
        entities["admission_type"] = "surgery"
    elif any(w in text_lower for w in ["maternity", "delivery", "pregnancy", "baby"]):
        entities["admission_type"] = "maternity"
    elif "emergency" in text_lower:
        entities["admission_type"] = "emergency"
    else:
        entities["admission_type"] = "planned"

    # Condition / body part
    body_parts = ["knee", "hip", "heart", "cardiac", "appendix", "gallbladder",
                  "spine", "back", "eye", "cataract", "hernia", "kidney", "liver"]
    for part in body_parts:
        if part in text_lower:
            entities["condition"] = part
            break

    # Timing
    if "tomorrow" in text_lower:
        entities["timing"] = "tomorrow"
        entities["hours_before"] = 24
    elif "today" in text_lower or "tonight" in text_lower:
        entities["timing"] = "today"
        entities["hours_before"] = 12

    # Days since discharge
    days_match = re.search(r'(\d+)\s*day[s]?\s*(after|since|post)\s*(discharge|surgery|operation)', text_lower)
    if days_match:
        entities["days_since_discharge"] = int(days_match.group(1))

    return entities


def suggest_tools(stage: str, secondary: list[str], entities: dict) -> list[str]:
    """Suggest which tools will likely be needed."""
    tool_map = {
        "admission":    ["get_admission_documents"],
        "surgery_prep": ["get_surgery_preparation_checklist"],
        "discharge":    ["get_discharge_process"],
        "followup":     ["get_followup_schedule"],
        "insurance":    ["get_insurance_claim_guidance"],
        "rights":       ["get_patient_rights"],
        "general":      ["get_admission_documents"],
    }
    tools = tool_map.get(stage, []).copy()
    for s in secondary:
        for t in tool_map.get(s, []):
            if t not in tools:
                tools.append(t)
    return tools


def route(text: str) -> RouterOutput:
    """
    Main routing function. Call this before the agent to get
    stage classification, urgency, language, entities, and tool suggestions.
    """
    stage, secondary = classify_stage(text)
    urgency = detect_urgency(text)
    language = detect_language(text)
    entities = extract_entities(text)
    tools = suggest_tools(stage, secondary, entities)

    # Complex if multiple stages or urgent + multi-entity
    is_complex = (
        len(secondary) >= 1 or
        (urgency == "high" and len(entities) >= 2) or
        len(tools) >= 3
    )

    return RouterOutput(
        stage=stage,
        secondary_stages=secondary,
        urgency=urgency,
        language=language,
        entities=entities,
        is_complex=is_complex,
        suggested_tools=tools,
    )


# ── Integration helper ────────────────────────────────────────────────────────

def build_routing_context(text: str) -> str:
    """
    Returns a context string to prepend to the agent system prompt,
    giving the LLM routing intelligence without extra API calls.
    """
    r = route(text)
    ctx_parts = [f"[ROUTER] Stage: {r.stage}"]
    if r.secondary_stages:
        ctx_parts.append(f"Secondary: {', '.join(r.secondary_stages)}")
    ctx_parts.append(f"Urgency: {r.urgency}")
    ctx_parts.append(f"Language: {r.language}")
    if r.entities:
        ctx_parts.append(f"Entities: {r.entities}")
    ctx_parts.append(f"Suggested tools: {r.suggested_tools}")
    ctx_parts.append(f"Complex query: {r.is_complex}")
    return " | ".join(ctx_parts)
