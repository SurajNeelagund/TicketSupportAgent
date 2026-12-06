# System Architecture — MedPulse MD Patient Support (Phase 1 & Scaling Roadmap)

## 1. Executive Summary

**MedPulse MD Patient Support** is a lightweight, AI-first customer support and ticket escalation system built for a doctor-centric healthcare platform. While the company's core product empowers doctors and clinics, this system handles **patient-facing operational support** (appointments, telehealth video troubleshooting, lab/prescription access, and billing) so doctors and care staff are only interrupted when human intervention is genuinely required.

**Phase 1** intentionally uses a **minimal, AI-heavy architecture with zero database overhead** so latency, complexity, and infrastructure cost stay low while delivering real-time text chat, voice interaction, clinical safety guardrails, and live WebSocket handoff to Care Coordinators.

---

## 2. Phase 1 Architecture

```mermaid
flowchart TB
    subgraph Client["React Single-Page App (Port 8000)"]
        PP["Patient Support Portal (/)<br/>Text Chat • MediaRecorder Voice • Audio Playback"]
        CD["Care Coordinator Desk (/agent)<br/>Ticket Queue • Quick Replies • Quick Resolve"]
    end

    subgraph Backend["FastAPI Async Server (Python 3.12)"]
        API["REST & Static SPA Router<br/>(main.py)"]
        WS["WebSocket Hub<br/>/ws/chat/{id} & /ws/agent<br/>(ws_manager.py)"]
        PIPE["Pipecat Voice Pipeline<br/>SupportLLMProcessor -> EdgeTTSProcessor<br/>+ Multimodal Audio STT (voice_pipecat.py)"]
        AI["AI Triage & Guardrail Engine<br/>Structured JSON Output • Turn Gating<br/>Hospital Guidance (ai_agent.py)"]
        STORE["Async In-Memory Store<br/>Conversations • Messages • Tickets<br/>asyncio.Lock (store.py)"]
    end

    subgraph External["External AI & Speech Services"]
        LLM["LLM Provider<br/>(Gemini / Groq / OpenRouter / Built-in Fallback)"]
        TTS["Neural TTS<br/>(Microsoft Edge-TTS)"]
    end

    PP -- "REST + WebSocket" --> API
    PP -- "REST + WebSocket" --> WS
    CD -- "REST + WebSocket" --> API
    CD -- "REST + WebSocket" --> WS

    API --> AI
    API --> PIPE
    API --> STORE
    API --> WS
    PIPE --> AI
    AI --> LLM
    PIPE --> TTS
```

---

## 3. Core Phase 1 Components & Design Decisions

| Component | Responsibility | Why This Design (Phase 1) |
|---|---|---|
| **FastAPI (`app/main.py`)** | Serves REST APIs, WebSockets, and the built React `dist/` bundle from a single process/port. | Async-native execution handles concurrent LLM calls, voice synthesis, and WebSockets without blocking. Single-port serving simplifies deployment and live demos. |
| **AI Triage Engine (`app/ai_agent.py`)** | Runs multi-turn patient troubleshooting, enforces clinical guardrails, and returns structured JSON (`reply`, `should_escalate`, `ticket_subject`, `ticket_summary`, `category`, `priority`). | Concentrates intelligence in the AI layer rather than brittle rule trees. Enforces a **minimum troubleshooting turn gate** (`MIN_TURNS_BEFORE_ESCALATE=2`) so the AI attempts to resolve issues before raising a ticket—while immediately escalating critical emergencies (`911` / nearest hospital ER + `URGENT` ticket). |
| **Pipecat Voice Pipeline (`app/voice_pipecat.py`)** | Composes `SupportLLMProcessor → EdgeTTSProcessor` using `pipecat-ai`, plus universal browser `MediaRecorder` audio transcription. | Frame-based pipeline decouples STT, LLM, and TTS so individual speech providers can be swapped without changing application logic. |
| **WebSocket Hub (`app/ws_manager.py`)** | Broadcasts new tickets to `/ws/agent` and streams Care Coordinator replies back to `/ws/chat/{id}` in real time. | Eliminates polling and lets a human Care Coordinator continue the exact same conversation seamlessly. |
| **In-Memory Store (`app/store.py`)** | Stores conversations, messages, and tickets in typed Python dataclasses protected by `asyncio.Lock`. | Minimizes DB interaction and removes ORM/migration boilerplate in Phase 1, keeping state updates sub-millisecond while isolating persistence behind a clean interface. |
| **Patient & Coordinator UI (`frontend/`)** | Warm, accessible patient portal (`/`) and preset-enabled Care Coordinator desk (`/agent`). | Designed for non-tech-savvy patients (clear actions, quick-topic chips, voice recording) and high-throughput coordinators (one-click Quick Replies & Quick Resolve presets). |

---

## 4. Phase 1 End-to-End Request Flow

1. **Patient Intake & Triage:** Patient starts a session and describes an issue via text or microphone recording.
2. **Multi-Turn AI Resolution:**
   - The AI troubleshoots step-by-step and checks if the issue is solved.
   - If resolved, the patient clicks **My Issue Is Solved**—the session closes cleanly with **zero human ticket created**.
   - For non-urgent in-person needs, the AI directs the patient to their assigned MedPulse hospital outpatient desk.
   - For critical/emergency symptoms, the AI immediately directs them to **any nearest hospital ER / 911** and creates an `URGENT` ticket.
3. **Escalation & Live Handoff:** Once troubleshooting turns are exhausted (or the issue requires manual action), a structured ticket (`MED-1001`, etc.) is created and pushed via WebSocket to the Care Coordinator Desk.
4. **Human Resolution:** A Care Coordinator claims the ticket, reviews the AI/voice transcript, replies live (or uses Quick Reply / Quick Resolve presets), and marks the ticket resolved.

---

## 5. Scaling Roadmap — Integrating with the Company's Systems (Phase 2+)

Phase 1 was intentionally decoupled behind clean service boundaries (`store.py`, `ai_agent.py`, `voice_pipecat.py`, `ws_manager.py`) so it can scale into the company's production ecosystem without rewriting the core flow:

```mermaid
flowchart LR
    LB["Load Balancer / API Gateway<br/>(TLS + Rate Limiting + Auth)"] --> W1["FastAPI Worker 1..N"]
    W1 <--> REDIS["Redis<br/>Session Cache + WebSocket Pub/Sub"]
    W1 --> PG["PostgreSQL<br/>Tickets • Audit Logs • Analytics"]
    W1 --> TOOLS["Company Internal APIs (Tool Calling)<br/>• Doctor Schedule & Slot API<br/>• Appointment Booking/Reschedule API<br/>• Billing & Invoice Service<br/>• EHR / Lab Report Status API"]
```

### Key Scaling Steps

1. **Connect AI to Company APIs (Function / Tool Calling)**
   - Give `ai_agent.py` read/write tools backed by the company's existing microservices (e.g., `get_doctor_availability()`, `reschedule_appointment()`, `resend_telehealth_link()`, `check_lab_report_status()`).
   - This lets the AI **actually execute** routine patient requests rather than only guiding them, further reducing ticket volume for doctors and staff.

2. **Swap `store.py` to PostgreSQL + Redis**
   - Replace the in-memory `InMemoryStore` with **PostgreSQL** (durable ticket history, SLA tracking, audit logs) and **Redis** (active session context + WebSocket Pub/Sub across horizontally scaled FastAPI workers).

3. **Authentication & Doctor/Clinic Routing**
   - Integrate with the company's existing SSO/JWT patient & staff authentication so patient context (`patient_id`, `assigned_doctor_id`, `home_hospital_id`) is pre-loaded automatically.
   - Route escalated tickets to the **specific clinic or doctor's Care Coordinator queue** rather than a single global queue.

4. **Dedicated Real-Time Voice & HIPAA Compliance**
   - Upgrade the Pipecat pipeline to full-duplex **WebRTC (`SmallWebRTCTransport` / Daily)** with streaming STT (Deepgram/Whisper) and streaming TTS for sub-second voice latency.
   - Enable HIPAA-compliant BAA endpoints for LLM/STT providers, PII/PHI redaction before logging, encrypted storage at rest, and role-based access control (RBAC).
