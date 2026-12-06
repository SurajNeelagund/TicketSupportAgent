from pathlib import Path
from fastapi import FastAPI, File, HTTPException, Response, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .ai_agent import generate_support_reply
from .config import settings
from .ocr_service import extract_clinical_ocr
from .store import ConversationRecord, TicketRecord, store, utc_now_iso
from .voice_pipecat import run_pipecat_voice_turn, synthesize_speech_b64, transcribe_audio
from .voice_record_service import extract_clinical_from_voice
from .ws_manager import ws_manager

app = FastAPI(title="MedPulse MD — Doctor Support, Ticket Escalation & Clinical OCR")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ---------- Pydantic Schemas ----------

class StartConversationRequest(BaseModel):
    customer_name: str = "Patient"
    customer_email: str = ""


class SendMessageRequest(BaseModel):
    content: str
    channel: str = "text"


class EscalateRequest(BaseModel):
    reason: str = "Patient requested to speak with a Care Coordinator."


class VoiceTurnRequest(BaseModel):
    transcript: str


class TTSRequest(BaseModel):
    text: str


class ClaimTicketRequest(BaseModel):
    agent_name: str = "Dr. Maya's Care Coordinator"


class AgentReplyRequest(BaseModel):
    agent_name: str = "Care Coordinator"
    content: str


class ResolveTicketRequest(BaseModel):
    agent_name: str = "Care Coordinator"
    resolution_note: str = "Resolved by Care Coordinator."


class SaveClinicalRecordRequest(BaseModel):
    doctor_name: str = "Attending Physician"
    patient_name: str
    symptoms: str = ""
    prescription: str = ""
    notes: str = ""
    raw_ocr_text: str = ""
    source_filename: str = ""


# ---------- Helpers ----------

def _get_conv_or_404(conversation_id: str) -> ConversationRecord:
    conv = store.get_conversation(conversation_id)
    if not conv:
        raise HTTPException(status_code=404, detail="Conversation not found")
    return conv


async def _escalate_and_notify(
    conv: ConversationRecord,
    subject: str,
    summary: str,
    category: str = "Appointments",
    priority: str = "medium",
) -> TicketRecord:
    existing = bool(conv.ticket_id and conv.ticket_id in store.tickets)
    ticket = await store.create_ticket(conv, subject, summary, category, priority)
    if existing:
        return ticket

    sys_msg = await store.add_message(
        conv,
        sender_type="system",
        sender_name="MedPulse MD",
        content=(
            f"Ticket {ticket.ticket_number} created ({ticket.priority.upper()} • {ticket.category}). "
            "A dedicated Care Coordinator has been notified and will continue this conversation here."
        ),
        channel="text",
    )
    ticket_dict = ticket.to_dict()
    await ws_manager.broadcast_to_conversation(
        conv.id,
        {
            "type": "ticket_created",
            "ticket": ticket_dict,
            "mode": conv.mode,
            "message": sys_msg.to_dict(),
        },
    )
    await ws_manager.broadcast_to_agents(
        {
            "type": "new_ticket",
            "ticket": {
                **ticket_dict,
                "customer_name": conv.customer_name,
                "customer_email": conv.customer_email,
            },
        }
    )
    return ticket


# ---------- Health & Config ----------

@app.get("/favicon.ico", include_in_schema=False)
async def favicon():
    return Response(status_code=204)


@app.get("/api/health")
async def health():
    return {
        "status": "ok",
        "domain": "healthcare_patient_support",
        "active_provider": settings.active_provider(),
        "whisper_stt_enabled": bool(settings.groq_api_key),
        "pipecat_voice_enabled": True,
        "tts_voice": settings.pipecat_tts_voice,
        "escalation_max_turns": settings.escalation_max_turns,
        "min_turns_before_escalate": settings.min_turns_before_escalate,
    }


# ---------- Patient Conversation Endpoints ----------

@app.post("/api/conversations")
async def start_conversation(req: StartConversationRequest):
    conv = await store.create_conversation(req.customer_name, req.customer_email)
    await store.add_message(
        conv,
        sender_type="ai",
        sender_name="MedPulse Doctor Support",
        content=(
            f"Welcome, {conv.customer_name}! I'm your MedPulse MD Assistant. "
            "I can help troubleshoot EHR syncing, telehealth rooms, e-prescriptions, clinic schedules, "
            "or raise a ticket to reach an On-Call Specialist or Medical Ops team."
        ),
        channel="text",
    )
    return store.serialize_conversation(conv)


@app.get("/api/conversations/{conversation_id}")
async def get_conversation(conversation_id: str):
    conv = _get_conv_or_404(conversation_id)
    return store.serialize_conversation(conv)


@app.post("/api/conversations/{conversation_id}/messages")
async def send_message(conversation_id: str, req: SendMessageRequest):
    content = req.content.strip()
    if not content:
        raise HTTPException(status_code=400, detail="Message content cannot be empty")

    conv = _get_conv_or_404(conversation_id)
    if conv.mode == "resolved":
        raise HTTPException(status_code=400, detail="This ticket is resolved. Start a new conversation if needed.")

    cust_msg = await store.add_message(conv, "customer", conv.customer_name, content, req.channel)
    cust_payload = cust_msg.to_dict()
    await ws_manager.broadcast_to_conversation(conv.id, {"type": "new_message", "message": cust_payload})

    if conv.mode == "human":
        await ws_manager.broadcast_to_agents(
            {
                "type": "customer_message",
                "conversation_id": conv.id,
                "ticket_id": conv.ticket_id,
                "message": cust_payload,
            }
        )
        ticket = store.tickets.get(conv.ticket_id) if conv.ticket_id else None
        return {
            "customer_message": cust_payload,
            "ai_message": None,
            "mode": conv.mode,
            "ticket": ticket.to_dict() if ticket else None,
        }

    history = [{"sender_type": m.sender_type, "content": m.content} for m in conv.messages]
    decision = await generate_support_reply(
        user_message=content,
        history=history,
        ai_turns_so_far=conv.ai_turns,
        clinical_records=store.list_clinical_records(),
    )
    conv.ai_turns += 1

    ai_msg = await store.add_message(
        conv,
        sender_type="ai",
        sender_name="MedPulse Support",
        content=decision.reply,
        channel="text",
    )
    ai_payload = ai_msg.to_dict()
    await ws_manager.broadcast_to_conversation(conv.id, {"type": "new_message", "message": ai_payload})

    created_record = None
    if decision.new_record and decision.new_record.get("patient_name"):
        rec = await store.add_clinical_record(
            doctor_name=conv.customer_name,
            patient_name=decision.new_record["patient_name"],
            symptoms=decision.new_record.get("symptoms", ""),
            prescription=decision.new_record.get("prescription", ""),
            notes=decision.new_record.get("notes", ""),
            raw_ocr_text="",
            source_filename="ai_assistant_chat",
        )
        created_record = rec.to_dict()

    ticket = None
    if decision.should_escalate:
        ticket = await _escalate_and_notify(
            conv,
            subject=decision.ticket_subject,
            summary=decision.ticket_summary,
            category=decision.category,
            priority=decision.priority,
        )
    elif conv.ticket_id:
        ticket = store.tickets.get(conv.ticket_id)

    return {
        "customer_message": cust_payload,
        "ai_message": ai_payload,
        "mode": conv.mode,
        "ai_turns": conv.ai_turns,
        "created_record": created_record,
        "ticket": ticket.to_dict() if ticket else None,
    }


@app.post("/api/conversations/{conversation_id}/escalate")
async def escalate_conversation(conversation_id: str, req: EscalateRequest):
    conv = _get_conv_or_404(conversation_id)
    if conv.ai_turns < settings.min_turns_before_escalate and not conv.ticket_id:
        remaining = settings.min_turns_before_escalate - conv.ai_turns
        raise HTTPException(
            status_code=400,
            detail=f"Please converse with the AI assistant first ({remaining} more reply needed) so we can try to resolve your issue before raising a ticket.",
        )
    last_cust = next((m.content for m in reversed(conv.messages) if m.sender_type == "customer"), "")
    summary = f"{req.reason} Last patient message: {last_cust[:220]}" if last_cust else req.reason
    ticket = await _escalate_and_notify(
        conv,
        subject="Patient requested Care Coordinator",
        summary=summary,
        category="Appointments",
        priority="high",
    )
    return {"ticket": ticket.to_dict(), "mode": conv.mode}


@app.post("/api/conversations/{conversation_id}/resolve-by-ai")
async def resolve_by_ai(conversation_id: str):
    conv = _get_conv_or_404(conversation_id)
    conv.mode = "resolved"
    sys_msg = await store.add_message(
        conv,
        sender_type="system",
        sender_name="MedPulse MD",
        content="Patient confirmed the issue was resolved by MedPulse AI. No human ticket needed.",
    )
    await ws_manager.broadcast_to_conversation(
        conv.id,
        {"type": "ticket_resolved", "mode": "resolved", "message": sys_msg.to_dict()},
    )
    return {"mode": conv.mode, "message": sys_msg.to_dict()}


# ---------- Pipecat Voice Endpoints ----------

@app.post("/api/conversations/{conversation_id}/voice")
async def voice_turn(conversation_id: str, req: VoiceTurnRequest):
    transcript = req.transcript.strip()
    if not transcript:
        raise HTTPException(status_code=400, detail="Voice transcript cannot be empty")

    conv = _get_conv_or_404(conversation_id)
    if conv.mode == "resolved":
        raise HTTPException(status_code=400, detail="Conversation is already resolved")

    cust_msg = await store.add_message(conv, "customer", conv.customer_name, transcript, "voice")
    cust_payload = cust_msg.to_dict()
    await ws_manager.broadcast_to_conversation(conv.id, {"type": "new_message", "message": cust_payload})

    if conv.mode == "human":
        await ws_manager.broadcast_to_agents(
            {
                "type": "customer_message",
                "conversation_id": conv.id,
                "ticket_id": conv.ticket_id,
                "message": cust_payload,
            }
        )
        ticket = store.tickets.get(conv.ticket_id) if conv.ticket_id else None
        return {
            "customer_message": cust_payload,
            "ai_message": None,
            "audio_b64": "",
            "mode": conv.mode,
            "ticket": ticket.to_dict() if ticket else None,
        }

    history = [{"sender_type": m.sender_type, "content": m.content} for m in conv.messages]
    decision, audio_b64 = await run_pipecat_voice_turn(
        transcript=transcript,
        history=history,
        ai_turns_so_far=conv.ai_turns,
        clinical_records=store.list_clinical_records(),
    )
    conv.ai_turns += 1

    ai_msg = await store.add_message(
        conv,
        sender_type="ai",
        sender_name="MedPulse Support",
        content=decision.reply,
        channel="voice",
    )
    ai_payload = ai_msg.to_dict()
    await ws_manager.broadcast_to_conversation(conv.id, {"type": "new_message", "message": ai_payload})

    created_record = None
    if decision.new_record and decision.new_record.get("patient_name"):
        rec = await store.add_clinical_record(
            doctor_name=conv.customer_name,
            patient_name=decision.new_record["patient_name"],
            symptoms=decision.new_record.get("symptoms", ""),
            prescription=decision.new_record.get("prescription", ""),
            notes=decision.new_record.get("notes", ""),
            raw_ocr_text="",
            source_filename="ai_assistant_voice",
        )
        created_record = rec.to_dict()

    ticket = None
    if decision.should_escalate:
        ticket = await _escalate_and_notify(
            conv,
            subject=decision.ticket_subject,
            summary=decision.ticket_summary,
            category=decision.category,
            priority=decision.priority,
        )
    elif conv.ticket_id:
        ticket = store.tickets.get(conv.ticket_id)

    return {
        "customer_message": cust_payload,
        "ai_message": ai_payload,
        "audio_b64": audio_b64,
        "mode": conv.mode,
        "ai_turns": conv.ai_turns,
        "created_record": created_record,
        "ticket": ticket.to_dict() if ticket else None,
    }


@app.post("/api/conversations/{conversation_id}/voice-audio")
async def voice_audio_upload(conversation_id: str, audio: UploadFile = File(...)):
    raw_bytes = await audio.read()
    try:
        transcript = await transcribe_audio(
            raw_bytes,
            mime_type=audio.content_type or "audio/webm",
            filename=audio.filename or "audio.webm",
        )
    except RuntimeError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not transcript:
        raise HTTPException(status_code=400, detail="No speech detected in recording. Please speak clearly and try again.")
    return await voice_turn(conversation_id, VoiceTurnRequest(transcript=transcript))


@app.post("/api/tts")
async def text_to_speech(req: TTSRequest):
    return {"audio_b64": await synthesize_speech_b64(req.text)}


# ---------- Care Coordinator (Human Agent) Endpoints ----------

@app.get("/api/tickets")
async def list_tickets():
    return store.list_tickets()


@app.post("/api/tickets/{ticket_id}/claim")
async def claim_ticket(ticket_id: str, req: ClaimTicketRequest):
    ticket = store.tickets.get(ticket_id)
    if not ticket:
        raise HTTPException(status_code=404, detail="Ticket not found")
    conv = _get_conv_or_404(ticket.conversation_id)

    agent_name = req.agent_name.strip() or "Care Coordinator"
    ticket.assigned_agent = agent_name
    if ticket.status == "open":
        ticket.status = "in_progress"
    ticket.updated_at = utc_now_iso()

    sys_msg = await store.add_message(
        conv,
        sender_type="system",
        sender_name="MedPulse MD",
        content=f"{agent_name} joined the conversation and is reviewing ticket {ticket.ticket_number}.",
    )
    ticket_data = ticket.to_dict()
    await ws_manager.broadcast_to_conversation(
        conv.id,
        {"type": "agent_joined", "ticket": ticket_data, "message": sys_msg.to_dict()},
    )
    await ws_manager.broadcast_to_agents({"type": "ticket_updated", "ticket": ticket_data})
    return ticket_data


@app.post("/api/tickets/{ticket_id}/reply")
async def agent_reply(ticket_id: str, req: AgentReplyRequest):
    content = req.content.strip()
    if not content:
        raise HTTPException(status_code=400, detail="Reply cannot be empty")
    ticket = store.tickets.get(ticket_id)
    if not ticket:
        raise HTTPException(status_code=404, detail="Ticket not found")
    conv = _get_conv_or_404(ticket.conversation_id)

    agent_name = req.agent_name.strip() or ticket.assigned_agent or "Care Coordinator"
    if not ticket.assigned_agent:
        ticket.assigned_agent = agent_name
    if ticket.status == "open":
        ticket.status = "in_progress"
    ticket.updated_at = utc_now_iso()

    msg = await store.add_message(conv, "human_agent", agent_name, content, "text")
    msg_data = msg.to_dict()
    await ws_manager.broadcast_to_conversation(
        conv.id,
        {"type": "new_message", "message": msg_data, "ticket": ticket.to_dict()},
    )
    await ws_manager.broadcast_to_agents(
        {"type": "ticket_updated", "ticket": ticket.to_dict(), "message": msg_data}
    )
    return msg_data


@app.post("/api/tickets/{ticket_id}/resolve")
async def resolve_ticket(ticket_id: str, req: ResolveTicketRequest):
    ticket = store.tickets.get(ticket_id)
    if not ticket:
        raise HTTPException(status_code=404, detail="Ticket not found")
    conv = _get_conv_or_404(ticket.conversation_id)

    ticket.status = "resolved"
    ticket.resolution_note = req.resolution_note.strip()
    ticket.updated_at = utc_now_iso()
    conv.mode = "resolved"

    sys_msg = await store.add_message(
        conv,
        sender_type="system",
        sender_name="MedPulse MD",
        content=f"Ticket {ticket.ticket_number} marked RESOLVED by {req.agent_name}. Note: {ticket.resolution_note}",
    )
    ticket_data = ticket.to_dict()
    await ws_manager.broadcast_to_conversation(
        conv.id,
        {"type": "ticket_resolved", "ticket": ticket_data, "mode": "resolved", "message": sys_msg.to_dict()},
    )
    await ws_manager.broadcast_to_agents({"type": "ticket_updated", "ticket": ticket_data})
    return ticket_data


# ---------- Doctor Workspace & OCR Endpoints ----------

@app.post("/api/doctor/ocr")
async def doctor_ocr_extract(image: UploadFile = File(...)):
    raw_bytes = await image.read()
    try:
        extracted = await extract_clinical_ocr(
            raw_bytes,
            mime_type=image.content_type or "image/png",
        )
    except RuntimeError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {
        **extracted,
        "source_filename": image.filename or "uploaded_image",
    }


@app.post("/api/doctor/voice-record")
async def doctor_voice_extract(audio: UploadFile = File(...)):
    raw_bytes = await audio.read()
    try:
        extracted = await extract_clinical_from_voice(
            raw_bytes,
            mime_type=audio.content_type or "audio/webm",
            filename=audio.filename or "dictation.webm",
        )
    except RuntimeError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {
        **extracted,
        "source_filename": audio.filename or "voice_dictation",
    }


@app.get("/api/doctor/records")
async def list_clinical_records():
    return store.list_clinical_records()


@app.post("/api/doctor/records")
async def create_clinical_record(req: SaveClinicalRecordRequest):
    rec = await store.add_clinical_record(
        doctor_name=req.doctor_name,
        patient_name=req.patient_name,
        symptoms=req.symptoms,
        prescription=req.prescription,
        notes=req.notes,
        raw_ocr_text=req.raw_ocr_text,
        source_filename=req.source_filename,
    )
    return rec.to_dict()


@app.put("/api/doctor/records/{record_id}")
async def update_clinical_record(record_id: str, req: SaveClinicalRecordRequest):
    rec = await store.update_clinical_record(
        record_id=record_id,
        doctor_name=req.doctor_name,
        patient_name=req.patient_name,
        symptoms=req.symptoms,
        prescription=req.prescription,
        notes=req.notes,
    )
    if not rec:
        raise HTTPException(status_code=404, detail="Clinical record not found")
    return rec.to_dict()


@app.delete("/api/doctor/records/{record_id}")
async def delete_clinical_record(record_id: str):
    deleted = await store.delete_clinical_record(record_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Clinical record not found")
    return {"deleted": True, "id": record_id}


# ---------- WebSockets ----------

@app.websocket("/ws/chat/{conversation_id}")
async def customer_ws(websocket: WebSocket, conversation_id: str):
    await ws_manager.connect_customer(conversation_id, websocket)
    try:
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        ws_manager.disconnect_customer(conversation_id, websocket)


@app.websocket("/ws/agent")
async def agent_ws(websocket: WebSocket):
    await ws_manager.connect_agent(websocket)
    try:
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        ws_manager.disconnect_agent(websocket)


# ---------- Serve Built React Frontend ----------

FRONTEND_DIST = Path(__file__).resolve().parent.parent.parent / "frontend" / "dist"
if FRONTEND_DIST.exists():
    assets_dir = FRONTEND_DIST / "assets"
    if assets_dir.exists():
        app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

    @app.get("/{full_path:path}")
    async def serve_spa(full_path: str):
        candidate = FRONTEND_DIST / full_path
        if full_path and candidate.is_file():
            return FileResponse(candidate)
        return FileResponse(FRONTEND_DIST / "index.html")
