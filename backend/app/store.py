from dataclasses import dataclass, field
from datetime import datetime, timezone
import asyncio
import uuid


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass
class MessageRecord:
    id: str
    conversation_id: str
    sender_type: str  # customer (doctor) | ai | human_agent (on-call/ops) | system
    sender_name: str
    content: str
    channel: str = "text"  # text | voice
    created_at: str = field(default_factory=utc_now_iso)

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "conversation_id": self.conversation_id,
            "sender_type": self.sender_type,
            "sender_name": self.sender_name,
            "content": self.content,
            "channel": self.channel,
            "created_at": self.created_at,
        }


@dataclass
class TicketRecord:
    id: str
    ticket_number: str
    conversation_id: str
    subject: str
    summary: str
    category: str = "Platform & EHR"
    priority: str = "medium"
    status: str = "open"  # open | in_progress | resolved
    assigned_agent: str = ""
    resolution_note: str = ""
    created_at: str = field(default_factory=utc_now_iso)
    updated_at: str = field(default_factory=utc_now_iso)

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "ticket_number": self.ticket_number,
            "conversation_id": self.conversation_id,
            "subject": self.subject,
            "summary": self.summary,
            "category": self.category,
            "priority": self.priority,
            "status": self.status,
            "assigned_agent": self.assigned_agent,
            "resolution_note": self.resolution_note,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }


@dataclass
class ConversationRecord:
    id: str
    customer_name: str  # Doctor's name
    customer_email: str = ""  # Doctor's email / department
    mode: str = "ai"  # ai | human | resolved
    ai_turns: int = 0
    messages: list[MessageRecord] = field(default_factory=list)
    ticket_id: str | None = None
    created_at: str = field(default_factory=utc_now_iso)
    updated_at: str = field(default_factory=utc_now_iso)


@dataclass
class ClinicalRecord:
    id: str
    doctor_name: str
    patient_name: str
    symptoms: str
    prescription: str
    notes: str
    raw_ocr_text: str
    source_filename: str = ""
    created_at: str = field(default_factory=utc_now_iso)

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "doctor_name": self.doctor_name,
            "patient_name": self.patient_name,
            "symptoms": self.symptoms,
            "prescription": self.prescription,
            "notes": self.notes,
            "raw_ocr_text": self.raw_ocr_text,
            "source_filename": self.source_filename,
            "created_at": self.created_at,
        }


class InMemoryStore:
    """Minimal, zero-DB-overhead state store for Doctor Support, Tickets & OCR Clinical Records."""

    def __init__(self) -> None:
        self.conversations: dict[str, ConversationRecord] = {}
        self.tickets: dict[str, TicketRecord] = {}
        self.clinical_records: list[ClinicalRecord] = []
        self._ticket_seq: int = 1001
        self.lock = asyncio.Lock()

    async def create_conversation(self, doctor_name: str, doctor_email: str) -> ConversationRecord:
        async with self.lock:
            conv_id = str(uuid.uuid4())
            conv = ConversationRecord(
                id=conv_id,
                customer_name=doctor_name.strip() or "Dr. Guest",
                customer_email=doctor_email.strip(),
            )
            self.conversations[conv_id] = conv
            return conv

    def get_conversation(self, conv_id: str) -> ConversationRecord | None:
        return self.conversations.get(conv_id)

    async def add_message(
        self, conv: ConversationRecord, sender_type: str, sender_name: str, content: str, channel: str = "text"
    ) -> MessageRecord:
        async with self.lock:
            msg = MessageRecord(
                id=str(uuid.uuid4()),
                conversation_id=conv.id,
                sender_type=sender_type,
                sender_name=sender_name,
                content=content,
                channel=channel,
            )
            conv.messages.append(msg)
            conv.updated_at = utc_now_iso()
            return msg

    async def create_ticket(
        self,
        conv: ConversationRecord,
        subject: str,
        summary: str,
        category: str,
        priority: str,
    ) -> TicketRecord:
        async with self.lock:
            if conv.ticket_id and conv.ticket_id in self.tickets:
                return self.tickets[conv.ticket_id]
            ticket_id = str(uuid.uuid4())
            ticket_num = f"DOC-{self._ticket_seq}"
            self._ticket_seq += 1
            ticket = TicketRecord(
                id=ticket_id,
                ticket_number=ticket_num,
                conversation_id=conv.id,
                subject=subject or "Doctor Support / Peer Escalation",
                summary=summary or "Escalated from Doctor Support Assistant.",
                category=category or "Platform & EHR",
                priority=priority or "medium",
            )
            self.tickets[ticket_id] = ticket
            conv.ticket_id = ticket_id
            conv.mode = "human"
            conv.updated_at = utc_now_iso()
            return ticket

    async def add_clinical_record(
        self,
        doctor_name: str,
        patient_name: str,
        symptoms: str,
        prescription: str,
        notes: str,
        raw_ocr_text: str,
        source_filename: str = "",
    ) -> ClinicalRecord:
        async with self.lock:
            rec = ClinicalRecord(
                id=str(uuid.uuid4()),
                doctor_name=doctor_name.strip() or "Attending Physician",
                patient_name=patient_name.strip() or "Unnamed Patient",
                symptoms=symptoms.strip(),
                prescription=prescription.strip(),
                notes=notes.strip(),
                raw_ocr_text=raw_ocr_text.strip(),
                source_filename=source_filename,
            )
            self.clinical_records.insert(0, rec)
            return rec

    def list_clinical_records(self) -> list[dict]:
        return [r.to_dict() for r in self.clinical_records]

    async def update_clinical_record(
        self,
        record_id: str,
        doctor_name: str,
        patient_name: str,
        symptoms: str,
        prescription: str,
        notes: str,
    ) -> ClinicalRecord | None:
        async with self.lock:
            for rec in self.clinical_records:
                if rec.id == record_id:
                    rec.doctor_name = doctor_name.strip() or rec.doctor_name
                    rec.patient_name = patient_name.strip() or rec.patient_name
                    rec.symptoms = symptoms.strip()
                    rec.prescription = prescription.strip()
                    rec.notes = notes.strip()
                    return rec
            return None

    async def delete_clinical_record(self, record_id: str) -> bool:
        async with self.lock:
            for i, rec in enumerate(self.clinical_records):
                if rec.id == record_id:
                    self.clinical_records.pop(i)
                    return True
            return False

    def serialize_conversation(self, conv: ConversationRecord) -> dict:
        ticket = self.tickets.get(conv.ticket_id) if conv.ticket_id else None
        return {
            "id": conv.id,
            "customer_name": conv.customer_name,
            "customer_email": conv.customer_email,
            "mode": conv.mode,
            "ai_turns": conv.ai_turns,
            "created_at": conv.created_at,
            "updated_at": conv.updated_at,
            "messages": [m.to_dict() for m in conv.messages],
            "ticket": ticket.to_dict() if ticket else None,
        }

    def list_tickets(self) -> list[dict]:
        items = sorted(self.tickets.values(), key=lambda t: t.created_at, reverse=True)
        out = []
        for t in items:
            conv = self.conversations.get(t.conversation_id)
            out.append(
                {
                    **t.to_dict(),
                    "customer_name": conv.customer_name if conv else "Doctor",
                    "customer_email": conv.customer_email if conv else "",
                }
            )
        return out


store = InMemoryStore()
