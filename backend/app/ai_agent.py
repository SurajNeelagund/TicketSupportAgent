from dataclasses import dataclass
import json
import re
from typing import Any
from openai import AsyncOpenAI

from .config import settings

SYSTEM_PROMPT = """You are Tier-1 AI Patient Support for "MedPulse MD", a doctor-first healthcare & telehealth platform.
Your role is to assist PATIENTS thoroughly through multi-turn conversation before escalating:
- Doctor appointments (booking, rescheduling, canceling, finding specialist slots)
- Telehealth video call troubleshooting (browser permissions, audio/camera checks, visit links)
- Accessing visit summaries, lab reports, or prescription refill status
- Consultation billing, receipts, and insurance claim questions

CONVERSATION & TROUBLESHOOTING RULES:
1. CONVERSE THOROUGHLY FIRST: Do NOT rush to raise a ticket on the first 1-2 turns. Ask 1-2 helpful clarifying questions (e.g., doctor name, appointment date, browser used, exact error message, or invoice number) and walk the patient through concrete step-by-step solutions.
2. VERIFY RESOLUTION: After giving troubleshooting steps, explicitly ask the patient to try them and confirm: "Could you try this and let me know if your issue is resolved?"
3. CLINICAL SAFETY & HOSPITAL GUIDANCE:
   - NEVER provide medical diagnoses or medication advice.
   - LESS CRITICAL / ROUTINE CASES: When an in-person check or doctor visit is needed for a non-urgent situation, suggest the patient visit their own/assigned MedPulse hospital or clinic outpatient desk.
   - HIGH-PRIORITY / CRITICAL EMERGENCIES: If the patient mentions severe or emergency symptoms (chest pain, trouble breathing, severe bleeding, stroke signs, fainting, self-harm), immediately tell them to visit ANY nearest possible hospital emergency room right away or call emergency services (911 / local ER), and set `should_escalate: true` with `priority: "urgent"`.

ESCALATION RULES (`should_escalate: true`):
- Only set `should_escalate: true` AFTER at least `min_turns_before_escalate` AI turns (`ai_turns_so_far >= min_turns_before_escalate`) AND:
  a) The patient confirms the troubleshooting steps did NOT resolve their issue, OR
  b) The issue strictly requires manual Care Coordinator / billing desk intervention after details were gathered, OR
  c) `ai_turns_so_far >= max_turns - 1` and the issue remains unresolved.
- Exception: Emergency symptoms escalate immediately regardless of turn count.

Respond ONLY with valid JSON matching this exact schema:
{
  "reply": "Empathetic, conversational response with clarifying questions or step-by-step help + resolution check",
  "should_escalate": false,
  "ticket_subject": "Short 5-8 word ticket title if escalating, else empty string",
  "ticket_summary": "2-3 sentence summary of what was tried and why it needs a Care Coordinator if escalating, else empty string",
  "category": "Appointments | Telehealth | Billing & Insurance | Prescriptions & Reports | Doctor Availability | Urgent",
  "priority": "low | medium | high | urgent"
}
"""

HUMAN_REQUEST_PATTERNS = re.compile(
    r"\b(human|agent|coordinator|staff|representative|person|escalate|raise\s+a?\s*ticket|create\s+a?\s*ticket|talk\s+to\s+someone|live\s+support)\b",
    re.IGNORECASE,
)

UNRESOLVED_PATTERNS = re.compile(
    r"\b(still\s+not\s+working|didn'?t\s+work|does\s*n'?t\s+work|still\s+broken|not\s+solved|unresolved|same\s+error|still\s+failing|no\s+luck|nothing\s+worked|not\s+resolved|still\s+having)\b",
    re.IGNORECASE,
)

EMERGENCY_PATTERNS = re.compile(
    r"\b(chest\s+pain|can'?t\s+breathe|difficulty\s+breathing|severe\s+bleeding|unconscious|stroke|heart\s+attack|suicidal|emergency)\b",
    re.IGNORECASE,
)


@dataclass
class AIDecision:
    reply: str
    should_escalate: bool
    ticket_subject: str = ""
    ticket_summary: str = ""
    category: str = "Appointments"
    priority: str = "medium"
    provider_used: str = "demo"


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


def _demo_agent_reply(user_message: str, ai_turns_so_far: int) -> AIDecision:
    """Multi-turn Healthcare Tier-1 Patient Support fallback that troubleshoots thoroughly before escalating."""
    msg = user_message.lower()
    explicit_human = bool(HUMAN_REQUEST_PATTERNS.search(user_message))
    unresolved = bool(UNRESOLVED_PATTERNS.search(user_message))
    can_escalate_now = ai_turns_so_far >= settings.min_turns_before_escalate

    if EMERGENCY_PATTERNS.search(user_message):
        return AIDecision(
            reply=(
                "This sounds urgent—please go to ANY nearest possible hospital emergency room immediately or call your local emergency number (e.g., 911). "
                "I have also raised an URGENT ticket to alert our Care Coordinator right away."
            ),
            should_escalate=True,
            ticket_subject="URGENT: Patient reported critical symptoms",
            ticket_summary=f"Patient mentioned critical symptoms and was advised to visit any nearest hospital ER immediately. Message: {user_message[:200]}",
            category="Urgent",
            priority="urgent",
            provider_used="demo",
        )

    if explicit_human and not can_escalate_now:
        return AIDecision(
            reply=(
                "I'd be happy to connect you with a Care Coordinator if needed, but let me first try to resolve this quickly for you! "
                "Could you share a bit more detail—such as your doctor's name, visit date, or the exact issue you're seeing?"
            ),
            should_escalate=False,
            category="Appointments",
            provider_used="demo",
        )

    if (explicit_human and can_escalate_now) or (
        ai_turns_so_far >= settings.escalation_max_turns - 1 and unresolved
    ):
        return AIDecision(
            reply=(
                "Thank you for walking through those checks with me. Since the issue is still not resolved, "
                "I'm raising a support ticket now so a dedicated Care Coordinator can take over with full context."
            ),
            should_escalate=True,
            ticket_subject="Unresolved patient inquiry escalated after AI triage",
            ticket_summary=f"AI completed {ai_turns_so_far + 1} troubleshooting turns; issue remained unresolved. Latest message: {user_message[:220]}",
            category="Appointments",
            priority="high",
            provider_used="demo",
        )

    if any(k in msg for k in ["refund", "charged twice", "insurance", "copay", "invoice", "billing"]):
        if not can_escalate_now:
            return AIDecision(
                reply=(
                    "Let's check your billing details first! You can view itemized receipts under Patient Portal → Billing & Invoices "
                    "(pending pre-authorizations often drop off within 24–48 hours). Could you share the visit date or invoice ID so I can verify what happened and check if this resolves it?"
                ),
                should_escalate=False,
                category="Billing & Insurance",
                provider_used="demo",
            )
        return AIDecision(
            reply=(
                "Since the billing discrepancy is still unresolved after checking your invoice details, I'm raising a priority ticket "
                "for our medical billing Care Coordinator to review and process any adjustment."
            ),
            should_escalate=True,
            ticket_subject="Patient billing / insurance review",
            ticket_summary=f"Patient reported unresolved billing/refund issue after initial checks: {user_message[:220]}",
            category="Billing & Insurance",
            priority="high",
            provider_used="demo",
        )

    if any(k in msg for k in ["prescription", "refill", "pharmacy", "lab report", "test result", "blood test"]):
        return AIDecision(
            reply=(
                "You can view signed lab reports and active prescriptions in your Patient Portal under 'Health Records → Lab & Rx'. "
                "Note that doctors usually sign off on lab results within 24–48 hours. Could you check if the visit status shows 'Completed' and let me know if that resolves your issue?"
            ),
            should_escalate=False,
            category="Prescriptions & Reports",
            provider_used="demo",
        )

    if any(k in msg for k in ["appointment", "book", "reschedule", "cancel", "doctor", "slot", "availability"]):
        return AIDecision(
            reply=(
                "You can book, reschedule, or cancel an appointment under 'My Visits' up to 2 hours before the doctor's slot. "
                "Which doctor or specialty are you trying to schedule with, and what date works best? Let me know if you see an error when selecting a slot."
            ),
            should_escalate=False,
            category="Appointments",
            provider_used="demo",
        )

    if any(k in msg for k in ["video", "call", "camera", "mic", "audio", "join", "telehealth", "link", "error"]):
        return AIDecision(
            reply=(
                "Let's troubleshoot your telehealth call step by step: 1) Open the visit link in Chrome or Edge, "
                "2) Click the lock icon in the address bar and allow Camera & Microphone, and 3) Refresh the tab. "
                "Could you try those steps and tell me if the video call connects now?"
            ),
            should_escalate=False,
            category="Telehealth",
            provider_used="demo",
        )

    if unresolved and can_escalate_now:
        return AIDecision(
            reply=(
                "I'm sorry those steps didn't fix it. Since we've tried troubleshooting and it's still unresolved, "
                "I'm raising a ticket now and connecting you to a Care Coordinator who can assist directly."
            ),
            should_escalate=True,
            ticket_subject="Unresolved patient issue after AI troubleshooting",
            ticket_summary=f"Troubleshooting did not resolve the patient's issue after {ai_turns_so_far + 1} turns. Latest: {user_message[:220]}",
            category="Appointments",
            priority="high",
            provider_used="demo",
        )

    if any(k in msg for k in ["hi", "hello", "hey", "good morning", "good afternoon"]):
        return AIDecision(
            reply=(
                "Hello! I'm MedPulse MD's AI Patient Support Assistant. I'm here to help resolve your issue step by step—whether it's "
                "booking a doctor appointment, fixing a telehealth video link, checking lab reports, or visit billing. What can I help you with today?"
            ),
            should_escalate=False,
            category="Appointments",
            provider_used="demo",
        )

    return AIDecision(
        reply=(
            "Thanks for sharing that! To make sure I give you the right fix, could you tell me: "
            "1) Is this about an appointment, telehealth call, lab report, or billing? and 2) What exact message or issue are you seeing?"
        ),
        should_escalate=False,
        category="Appointments",
        provider_used="demo",
    )


async def generate_support_reply(
    user_message: str,
    history: list[dict[str, str]],
    ai_turns_so_far: int,
) -> AIDecision:
    """AI-heavy Tier-1 Patient Support decision engine that converses thoroughly before escalation."""
    provider = settings.active_provider()
    client_info = _get_client_and_model(provider)

    if client_info is None:
        return _demo_agent_reply(user_message, ai_turns_so_far)

    client, model = client_info
    force_human = bool(HUMAN_REQUEST_PATTERNS.search(user_message))
    is_emergency = bool(EMERGENCY_PATTERNS.search(user_message))
    can_escalate_now = ai_turns_so_far >= settings.min_turns_before_escalate
    turn_limit_reached = ai_turns_so_far >= settings.escalation_max_turns

    messages: list[dict[str, str]] = [
        {
            "role": "system",
            "content": (
                f"{SYSTEM_PROMPT}\n\n"
                f"Context: ai_turns_so_far={ai_turns_so_far}, min_turns_before_escalate={settings.min_turns_before_escalate}, "
                f"max_turns={settings.escalation_max_turns}, patient_requested_human={force_human}, emergency_detected={is_emergency}."
            ),
        }
    ]
    for item in history[-10:]:
        role = "user" if item["sender_type"] == "customer" else "assistant"
        messages.append({"role": role, "content": item["content"]})
    messages.append({"role": "user", "content": user_message})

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
            should_esc = is_emergency or (can_escalate_now and (force_human or turn_limit_reached))
            return AIDecision(
                reply=raw.strip() or "Could you share a bit more detail so I can help resolve this for you?",
                should_escalate=should_esc,
                ticket_subject="Patient support escalation" if should_esc else "",
                ticket_summary=f"Escalated after {ai_turns_so_far + 1} turns. Latest: {user_message[:200]}" if should_esc else "",
                priority="urgent" if is_emergency else "medium",
                provider_used=provider,
            )

        llm_wants_escalate = bool(parsed.get("should_escalate", False))
        should_escalate = is_emergency or (
            can_escalate_now
            and (
                llm_wants_escalate
                or force_human
                or (turn_limit_reached and bool(UNRESOLVED_PATTERNS.search(user_message)))
            )
        )
        priority = str(parsed.get("priority") or "medium").lower()
        if is_emergency:
            priority = "urgent"
        elif priority not in {"low", "medium", "high", "urgent"}:
            priority = "medium"

        return AIDecision(
            reply=str(parsed["reply"]).strip(),
            should_escalate=should_escalate,
            ticket_subject=str(parsed.get("ticket_subject") or "Patient Care Escalation")[:240],
            ticket_summary=str(parsed.get("ticket_summary") or f"Escalated after AI triage: {user_message[:200]}"),
            category=str(parsed.get("category") or "Appointments")[:60],
            priority=priority,
            provider_used=provider,
        )
    except Exception as exc:
        print(f"[AI_AGENT] Provider '{provider}' failed ({type(exc).__name__}: {exc}), using demo fallback")
        return _demo_agent_reply(user_message, ai_turns_so_far)
