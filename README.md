# MedPulse MD — Doctor-Centric Support, On-Call Escalation & Clinical OCR

An industrial-grade, minimal-architecture **Physician Operations, Ticket Escalation & Clinical OCR Workspace** built for a doctor-first healthcare platform.

Doctors interact with a **Tier-1 AI Assistant** (via **Text** or **Voice**) to resolve EHR/chart sync issues, telehealth room problems, e-prescription (EPCS) errors, and schedule workflows. When an issue remains unresolved—or when a doctor needs to **reach out to an On-Call Specialist or Medical Operations**—the system **raises a structured ticket (`DOC-1001`)** and connects them live via WebSockets. In addition, the **Doctor Workspace (`/workspace`)** provides an **AI Vision OCR tool** where doctors upload prescription/clinical note images to extract and store **Symptoms, Prescriptions, and Notes**.

> **Architecture & Scaling Doc:** See [ARCHITECTURE.md](./ARCHITECTURE.md) for the Phase 1 system architecture diagram, design decisions, and Phase 2+ scaling roadmap.

---

## Key Capabilities

- **Doctor-Centric Tier-1 AI Assistant (`/`)**:
  - Assists physicians with EHR/charting, Telehealth rooms, E-Prescriptions, clinic schedules, and peer specialist routing.
  - Multi-turn troubleshooting gate (`MIN_TURNS_BEFORE_ESCALATE=2`) ensures the AI attempts resolution before raising a ticket, while **Urgent On-Call Specialist** requests escalate immediately with `URGENT` priority.
- **Doctor Workspace & Clinical OCR (`/workspace`)**:
  - Physician KPI dashboard (Digitized Clinical Records, Logged Prescriptions, Active Support Tickets).
  - **Image-to-Text OCR Tool:** Upload handwritten or printed prescription/clinical images (`PNG`, `JPG`, `WEBP`) to automatically extract **Patient Name, Symptoms, Prescription, Clinical Notes, and Raw Text**, then save to searchable patient records.
- **On-Call & Medical Ops Desk (`/agent`)**:
  - Real-time WebSocket ticket queue where On-Call Doctors / Medical Ops claim tickets (`DOC-1001`), use one-click **Quick Reply** & **Quick Resolve** presets, and continue the conversation live.
- **Minimal, AI-Heavy Architecture**:
  - Zero ORM or heavy DB overhead—uses an async-safe in-memory state store (`app/store.py`) so all intelligence and latency go into real-time AI triage, multimodal OCR, voice processing, and WebSocket delivery.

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

cp .env.example .env   # Add GEMINI_API_KEY (or GROQ_API_KEY)
uvicorn app.main:app --host 0.0.0.0 --port 8000
```

### 3. Open the Application
- **Doctor Assistant:** `http://localhost:8000/`
- **Doctor Workspace & OCR:** `http://localhost:8000/workspace`
- **On-Call & Support Desk:** `http://localhost:8000/agent`

> **Optional Docker Run:** `docker build -t medpulse-md . && docker run -p 8000:8000 -e GEMINI_API_KEY=your_key medpulse-md`
