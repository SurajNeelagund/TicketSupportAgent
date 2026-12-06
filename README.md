# MedPulse MD — AI & Pipecat Voice Patient Support System

An industrial-grade, minimal-architecture **Patient Customer Support & Ticket Escalation System** built for a doctor-first healthcare platform.

Patients interact with a **Tier-1 AI Assistant** (via **Text** or **Pipecat Voice**) for non-clinical support—doctor appointment scheduling, telehealth video troubleshooting, lab report/prescription status, and billing/insurance queries. When an issue cannot be resolved by AI (or involves urgent/clinical/billing intervention), the system **automatically raises a structured ticket** and hands the live conversation over to a **Care Coordinator (Human Agent)** via WebSockets.

> **Architecture & Scaling Doc:** See [ARCHITECTURE.md](./ARCHITECTURE.md) for the Phase 1 system architecture diagram, design decisions, and Phase 2+ scaling roadmap.

---

## Key Capabilities

- **Healthcare-Safe Tier-1 AI Agent**:
  - Enforces strict clinical guardrails (never diagnoses or prescribes; immediately directs emergency symptoms to `911`/ER and raises an `URGENT` ticket).
  - Performs structured JSON triage: generates `reply`, `should_escalate`, `ticket_subject`, `ticket_summary`, `category`, and `priority`.
  - Supports free-tier LLM providers (**Groq** `llama-3.3-70b-versatile`, **Google Gemini** `gemini-2.5-flash`, **OpenRouter** free models) with a **zero-key built-in fallback** so it runs out of the box.
- **Pipecat Voice Pipeline (`pipecat-ai`)**:
  - Real-time voice processing through a Pipecat `Pipeline` (`SupportLLMProcessor` → `EdgeTTSProcessor`) using free Microsoft neural TTS (`edge-tts`) and browser Web Speech API / optional Groq Whisper STT.
  - Voice transcripts and replies are logged directly into the shared conversation so human agents see the full voice history upon escalation.
- **Seamless Human Handoff (`/agent`)**:
  - Real-time WebSocket updates (`/ws/chat/{id}` and `/ws/agent`) let a Care Coordinator claim a ticket (`MED-1001`, etc.), view the AI/voice transcript, and continue the exact same conversation live.
- **Minimal, AI-Heavy Architecture**:
  - Zero ORM or heavy database overhead—uses an async-safe in-memory state store (`app/store.py`) so all intelligence and latency budget go into real-time AI triage, Pipecat voice synthesis, and WebSocket delivery.

---

## Project Structure

```text
TicketSupportAgent/
├── backend/
│   ├── app/
│   │   ├── main.py           # FastAPI REST + WebSockets + SPA static serving
│   │   ├── ai_agent.py       # Healthcare Tier-1 AI triage & clinical guardrails
│   │   ├── voice_pipecat.py  # Pipecat Pipeline (LLM + Edge-TTS + optional Whisper)
│   │   ├── store.py          # Minimal async in-memory conversation & ticket store
│   │   ├── ws_manager.py     # Real-time WebSocket hub (Patient <-> Care Coordinator)
│   │   └── config.py         # Environment & free-tier LLM provider resolution
│   ├── .env.example
│   └── requirements.txt
├── frontend/
│   ├── src/
│   │   ├── App.jsx
│   │   └── components/
│   │       ├── CustomerPortal.jsx  # Patient chat + Pipecat voice UI
│   │       └── AgentDashboard.jsx  # Care Coordinator ticket queue & live chat
│   └── package.json
└── Dockerfile
```

---

## How to Run

### Prerequisites
- **Python 3.11 or 3.12**
- **Node.js 18+**

### 1. Build the React Frontend
```bash
cd frontend
npm install
npm run build
```

### 2. Configure & Start the Python Backend
```bash
cd ../backend
python -m venv .venv
# Windows: .venv\Scripts\activate  |  macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt

# Optional: add a free Groq or Gemini API key for full LLM responses
cp .env.example .env

uvicorn app.main:app --host 0.0.0.0 --port 8000
```

### 3. Open the Application
- **Patient Support Portal:** `http://localhost:8000/`
- **Care Coordinator Desk (Human Agent):** `http://localhost:8000/agent`

> **Optional Docker Run:** `docker build -t medpulse-support . && docker run -p 8000:8000 medpulse-support`
