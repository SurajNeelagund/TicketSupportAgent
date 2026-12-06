from dataclasses import dataclass
import json
import re
from typing import Any
from openai import AsyncOpenAI

from .config import settings

SYSTEM_PROMPT = """You are Tier-1 AI Support & Medical Operations Assistant for "MedPulse MD", a platform built specifically for DOCTORS and clinic staff.
Your user is a PHYSICIAN or CLINIC DOCTOR. Help them resolve operational, technical, and coordination issues thoroughly before escalating:
- EHR / EMR patient chart syncing, lab/imaging order visibility, and OCR clinical note issues
- Telehealth consultation room troubleshooting (patient join links, AV bridge, waiting room)
- E-Prescription (EPCS) signing, pharmacy routing, and formulary errors
- Clinic schedule & appointment slot management
- Reaching out to an On-Call Specialist / Peer Doctor or Senior Medical Operations Desk
- Physician billing, claims, and payout inquiries

CONVERSATION & TROUBLESHOOTING RULES:
1. WORKSPACE CLINICAL RECORDS ACCESS (READ & WRITE):
   - You have live access to `[SAVED CLINICAL RECORDS IN WORKSPACE]` below. Whenever a doctor asks about a patient's symptoms, prescription, or saved records, ALWAYS check those records first and answer accurately from them.
   - If a doctor asks you to **add, create, log, or save** a new patient record (with patient name, symptoms, prescription, or notes), populate `new_record` in your JSON response and confirm in `reply` that you have saved it to the Patient Records workspace! Otherwise leave `new_record` as `null`.
2. CONVERSE THOROUGHLY FIRST: Do NOT rush to raise a ticket on the first 1-2 turns for routine platform/EHR/telehealth issues. Ask 1-2 focused clarifying questions (e.g., Patient ID/encounter, browser/app version, exact error code, or department) and walk the doctor through concrete troubleshooting steps.
3. VERIFY RESOLUTION: After giving steps, ask: "Could you try this and confirm if your issue is resolved?"
4. URGENT ON-CALL / PEER DOCTOR ESCALATION:
   - If the doctor explicitly needs an **urgent on-call specialist / peer doctor callback / critical patient transfer or code escalation**, immediately set `should_escalate: true` with `priority: "urgent"` and `category: "On-Call Doctor"` so the On-Call Desk is alerted right away.
   - For routine peer consults or unresolved technical/EHR/payout issues, escalate AFTER `ai_turns_so_far >= min_turns_before_escalate` when troubleshooting hasn't resolved the issue.

Respond ONLY with valid JSON matching this exact schema:
{
  "reply": "Concise, collegial response tailored for a physician with clarifying questions or troubleshooting steps",
  "should_escalate": false,
  "ticket_subject": "Short 5-8 word ticket title if escalating, else empty string",
  "ticket_summary": "2-3 sentence summary for the On-Call Doctor / Medical Ops Desk if escalating, else empty string",
  "category": "Platform & EHR | Telehealth | E-Prescription | On-Call Doctor | Schedule & Slots | Billing & Payouts",
  "priority": "low | medium | high | urgent",
  "new_record": null
}
(If saving a patient record, set "new_record" to {"patient_name": "...", "symptoms": "...", "prescription": "...", "notes": "..."})
"""

HUMAN_REQUEST_PATTERNS = re.compile(
    r"\b(human|ops|support\s+team|escalate|raise\s+a?\s*ticket|create\s+a?\s*ticket|reach\s+out|on-?call\s+doctor|specialist|peer\s+consult|senior\s+doctor)\b",
    re.IGNORECASE,
)

UNRESOLVED_PATTERNS = re.compile(
    r"\b(still\s+not\s+working|didn'?t\s+work|does\s*n'?t\s+work|still\s+broken|not\s+solved|unresolved|same\s+error|still\s+failing|no\s+luck|nothing\s+worked|not\s+resolved|still\s+having)\b",
    re.IGNORECASE,
)

URGENT_ONCALL_PATTERNS = re.compile(
    r"\b(urgent\s+on-?call|stat\s+consult|emergency\s+consult|code\s+blue|icu\s+transfer|critical\s+patient|immediate\s+specialist)\b",
    re.IGNORECASE,
)


@dataclass
class AIDecision:
    reply: str
    should_escalate: bool
    ticket_subject: str = ""
    ticket_summary: str = ""
    category: str = "Platform & EHR"
    priority: str = "medium"
    provider_used: str = "demo"
    new_record: dict[str, str] | None = None


def _get_client_and_model(provider: str) -> tuple[AsyncOpenAI, str] | None:
    if provider == "groq" and settings.groq_api_key:
        return (
            AsyncOpenAI(api_key=settings.groq_api_key, base_url="https://api.groq.com/openai/v1"),
            "llama-3.3-70b-versatile",
        )
    if provider == "gemini" and settings.gemini_api_key:
        return (
            AsyncOpenAI(
                api_key=settings.gemini_api_key,
                base_url="https://generativelanguage.googleapis.com/v1beta/openai/",
            ),
            "gemini-3.1-flash-lite-preview",
        )
    if provider == "openrouter" and settings.openrouter_api_key:
        return (
            AsyncOpenAI(api_key=settings.openrouter_api_key, base_url="https://openrouter.ai/api/v1"),
            "meta-llama/llama-3.3-70b-instruct:free",
        )
    return None


def _extract_json(raw_text: str) -> dict[str, Any] | None:
    text = raw_text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", text, re.DOTALL)
        if match:
            try:
                return json.loads(match.group(0))
            except json.JSONDecodeError:
                return None
    return None


def _format_records_context(clinical_records: list[dict] | None) -> str:
    if not clinical_records:
        return "[SAVED CLINICAL RECORDS IN WORKSPACE]: None saved yet."
    lines = ["[SAVED CLINICAL RECORDS IN WORKSPACE]:"]
    for rec in clinical_records[:20]:
        lines.append(
            f"- Patient: {rec.get('patient_name', 'Unknown')} | Doctor: {rec.get('doctor_name', '')} | "
            f"Symptoms: {rec.get('symptoms', 'N/A')} | Prescription: {rec.get('prescription', 'N/A')} | "
            f"Notes: {rec.get('notes', 'N/A')}"
        )
    return "\n".join(lines)


def _demo_agent_reply(
    user_message: str, ai_turns_so_far: int, clinical_records: list[dict] | None = None
) -> AIDecision:
    """Multi-turn Doctor-centric fallback responder with clinical record lookup."""
    msg = user_message.lower()
    explicit_human = bool(HUMAN_REQUEST_PATTERNS.search(user_message))
    unresolved = bool(UNRESOLVED_PATTERNS.search(user_message))
    can_escalate_now = ai_turns_so_far >= settings.min_turns_before_escalate

    # Check if doctor wants to add/create/save a new patient record (even in demo fallback)
    if re.search(r"\b(add|create|save|log|new)\b.*\b(patient|record)\b", user_message, re.IGNORECASE):
        name_match = re.search(
            r"(?:patient(?:\s+named|\s+name\s+is|\s+is)?|named|for)\s+([A-Z][a-zA-Z]+(?:\s+[A-Z][a-zA-Z]+)?)",
            user_message,
        )
        patient_name = name_match.group(1).strip() if name_match else "New Patient"
        sym_match = re.search(r"symptoms?\s*(?:are|is|:)?\s*([^.;]+)", user_message, re.IGNORECASE)
        rx_match = re.search(r"(?:prescribed(?:\s+him|\s+her)?|prescription|rx)\s*(?:is|are|:)?\s*([^.;]+)", user_message, re.IGNORECASE)
        symptoms = sym_match.group(1).strip() if sym_match else user_message[:140]
        prescription = rx_match.group(1).strip() if rx_match else ""
        return AIDecision(
            reply=(
                f"I have saved the clinical record for {patient_name} to Patient Records & OCR "
                f"(Symptoms: {symptoms}" + (f"; Prescription: {prescription}" if prescription else "") + "). "
                "You can view or edit it anytime in the Patient Records tab."
            ),
            should_escalate=False,
            category="Platform & EHR",
            provider_used="demo",
            new_record={
                "patient_name": patient_name,
                "symptoms": symptoms,
                "prescription": prescription,
                "notes": "Logged via Doctor Assistant",
            },
        )

    # Check if doctor is asking about any saved patient record
    if clinical_records:
        for rec in clinical_records:
            pname = (rec.get("patient_name") or "").strip()
            if pname and pname.lower() in msg:
                return AIDecision(
                    reply=(
                        f"Here is the saved workspace record for {pname} (logged by {rec.get('doctor_name', 'Attending')}): "
                        f"Symptoms: {rec.get('symptoms') or 'None recorded'}. "
                        f"Prescription: {rec.get('prescription') or 'None recorded'}. "
                        f"Notes: {rec.get('notes') or 'None'}. "
                        "Would you like me to help with anything else for this patient?"
                    ),
                    should_escalate=False,
                    category="Platform & EHR",
                    provider_used="demo",
                )

    if URGENT_ONCALL_PATTERNS.search(user_message):
        return AIDecision(
            reply=(
                "Understood—I am raising an URGENT On-Call Doctor ticket right now to page the specialist desk. "
                "Please share the department/specialty needed and encounter ID here so the on-call physician sees it immediately."
            ),
            should_escalate=True,
            ticket_subject="URGENT: On-Call Specialist Consult Requested",
            ticket_summary=f"Physician requested urgent on-call specialist escalation. Message: {user_message[:200]}",
            category="On-Call Doctor",
            priority="urgent",
            provider_used="demo",
        )

    if explicit_human and not can_escalate_now:
        return AIDecision(
            reply=(
                "I can certainly route this to our On-Call Doctor or Medical Ops Desk if needed, Doctor. "
                "Before I raise the ticket, could you share the specialty/department or exact error you're seeing so I can either resolve it immediately or attach full context?"
            ),
            should_escalate=False,
            category="On-Call Doctor",
            provider_used="demo",
        )

    if (explicit_human and can_escalate_now) or (
        ai_turns_so_far >= settings.escalation_max_turns - 1 and unresolved
    ):
        return AIDecision(
            reply=(
                "Thank you, Doctor. Since the issue remains unresolved after our checks, I'm raising a priority ticket now "
                "so our Medical Ops & On-Call Doctor Desk can take over directly."
            ),
            should_escalate=True,
            ticket_subject="Doctor support / peer consult escalation",
            ticket_summary=f"Resolved steps did not fix the issue after {ai_turns_so_far + 1} turns. Latest: {user_message[:220]}",
            category="Platform & EHR",
            priority="high",
            provider_used="demo",
        )

    if any(k in msg for k in ["epcs", "prescription", "rx", "pharmacy", "sign"]):
        return AIDecision(
            reply=(
                "For E-Prescription / EPCS issues, please verify your two-factor token is synced and that the patient's preferred pharmacy NCPDP ID is selected. "
                "Are you seeing a specific rejection code or signing timeout? Let me know if that clears it."
            ),
            should_escalate=False,
            category="E-Prescription",
            provider_used="demo",
        )

    if any(k in msg for k in ["ehr", "emr", "chart", "sync", "lab", "ocr", "record"]):
        return AIDecision(
            reply=(
                "Let's check the EHR sync: please click 'Refresh Encounter' in your Workspace and verify the patient's MRN matches. "
                "You can also use the Doctor Workspace OCR tool to digitize paper notes/prescriptions directly. Did the chart load after refreshing?"
            ),
            should_escalate=False,
            category="Platform & EHR",
            provider_used="demo",
        )

    if any(k in msg for k in ["telehealth", "video", "patient can't join", "audio", "camera", "room"]):
        return AIDecision(
            reply=(
                "For telehealth room issues, try clicking 'Reset Room Bridge' and confirm the patient is using Chrome or Safari. "
                "Could you check if the room status shows 'Ready' and let me know if the patient is able to connect?"
            ),
            should_escalate=False,
            category="Telehealth",
            provider_used="demo",
        )

    return AIDecision(
        reply=(
            "Hello Doctor! To help resolve this quickly, could you share which area you need assistance with "
            "(EHR/Charting, Telehealth Room, E-Prescription, Schedule, or reaching an On-Call Specialist) and any error or encounter details?"
        ),
        should_escalate=False,
        category="Platform & EHR",
        provider_used="demo",
    )


async def generate_support_reply(
    user_message: str,
    history: list[dict[str, str]],
    ai_turns_so_far: int,
    clinical_records: list[dict] | None = None,
) -> AIDecision:
    """AI-heavy Tier-1 Doctor Support & Triage decision engine."""
    provider = settings.active_provider()
    client_info = _get_client_and_model(provider)

    if client_info is None:
        return _demo_agent_reply(user_message, ai_turns_so_far, clinical_records)

    client, model = client_info
    force_human = bool(HUMAN_REQUEST_PATTERNS.search(user_message))
    is_urgent = bool(URGENT_ONCALL_PATTERNS.search(user_message))
    can_escalate_now = ai_turns_so_far >= settings.min_turns_before_escalate
    turn_limit_reached = ai_turns_so_far >= settings.escalation_max_turns
    records_ctx = _format_records_context(clinical_records)

    messages: list[dict[str, str]] = [
        {
            "role": "system",
            "content": (
                f"{SYSTEM_PROMPT}\n\n"
                f"{records_ctx}\n\n"
                f"Context: ai_turns_so_far={ai_turns_so_far}, min_turns_before_escalate={settings.min_turns_before_escalate}, "
                f"max_turns={settings.escalation_max_turns}, doctor_requested_escalation={force_human}, urgent_oncall={is_urgent}."
            ),
        }
    ]
    for item in history[-10:]:
        role = "user" if item["sender_type"] == "customer" else "assistant"
        messages.append({"role": role, "content": item["content"]})
    messages.append({"role": "user", "content": user_message})

    provider_order = [settings.active_provider()]
    for fallback_p in ["gemini", "groq", "openrouter"]:
        if fallback_p not in provider_order:
            provider_order.append(fallback_p)

    for prov in provider_order:
        client_info = _get_client_and_model(prov)
        if client_info is None:
            continue
        client, model = client_info
        try:
            response = await client.chat.completions.create(
                model=model,
                messages=messages,
                temperature=0.25,
                max_tokens=600,
            )
            raw = response.choices[0].message.content or ""
            parsed = _extract_json(raw)
            if not parsed or "reply" not in parsed:
                should_esc = is_urgent or (can_escalate_now and (force_human or turn_limit_reached))
                return AIDecision(
                    reply=raw.strip() or "Doctor, could you share a bit more detail so I can troubleshoot this for you?",
                    should_escalate=should_esc,
                    ticket_subject="Doctor support escalation" if should_esc else "",
                    ticket_summary=f"Escalated after {ai_turns_so_far + 1} turns. Latest: {user_message[:200]}" if should_esc else "",
                    priority="urgent" if is_urgent else "medium",
                    provider_used=prov,
                )

            llm_wants_escalate = bool(parsed.get("should_escalate", False))
            should_escalate = is_urgent or (
                can_escalate_now
                and (
                    llm_wants_escalate
                    or force_human
                    or (turn_limit_reached and bool(UNRESOLVED_PATTERNS.search(user_message)))
                )
            )
            priority = str(parsed.get("priority") or "medium").lower()
            if is_urgent:
                priority = "urgent"
            elif priority not in {"low", "medium", "high", "urgent"}:
                priority = "medium"

            new_record = parsed.get("new_record")
            if not isinstance(new_record, dict) or not str(new_record.get("patient_name") or "").strip():
                new_record = None
            else:
                new_record = {
                    "patient_name": str(new_record.get("patient_name") or "").strip(),
                    "symptoms": str(new_record.get("symptoms") or "").strip(),
                    "prescription": str(new_record.get("prescription") or "").strip(),
                    "notes": str(new_record.get("notes") or "").strip(),
                }

            return AIDecision(
                reply=str(parsed["reply"]).strip(),
                should_escalate=should_escalate,
                ticket_subject=str(parsed.get("ticket_subject") or "Doctor Support Escalation")[:240],
                ticket_summary=str(parsed.get("ticket_summary") or f"Escalated after AI triage: {user_message[:200]}"),
                category=str(parsed.get("category") or "Platform & EHR")[:60],
                priority=priority,
                provider_used=prov,
                new_record=new_record,
            )
        except Exception as exc:
            print(f"[AI_AGENT] Provider '{prov}' failed ({type(exc).__name__}: {exc}), trying next fallback")

    return _demo_agent_reply(user_message, ai_turns_so_far, clinical_records)
