import json
import re
import httpx
from openai import AsyncOpenAI

from .config import settings
from .voice_pipecat import transcribe_audio

VOICE_EXTRACT_PROMPT = """You are a clinical documentation assistant for doctors.
Extract structured patient record fields from the doctor's spoken dictation.

Respond ONLY with valid JSON matching this exact schema:
{
  "patient_name": "Patient full name if mentioned, else empty string",
  "symptoms": "Symptoms / chief complaints mentioned, else empty string",
  "prescription": "Medications, dosages, and duration mentioned, else empty string",
  "notes": "Additional clinical notes or follow-up instructions mentioned, else empty string"
}
"""


def _extract_json(raw_text: str) -> dict | None:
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


def _format_voice_result(transcript: str, raw_json_text: str) -> dict:
    parsed = _extract_json(raw_json_text)
    if parsed:
        return {
            "raw_text": transcript,
            "patient_name": str(parsed.get("patient_name", "")).strip(),
            "symptoms": str(parsed.get("symptoms", "")).strip(),
            "prescription": str(parsed.get("prescription", "")).strip(),
            "notes": str(parsed.get("notes", "")).strip(),
        }
    return {
        "raw_text": transcript,
        "patient_name": "",
        "symptoms": transcript,
        "prescription": "",
        "notes": "",
    }


async def extract_clinical_from_voice(
    audio_bytes: bytes, mime_type: str = "audio/webm", filename: str = "dictation.webm"
) -> dict:
    """Transcribe doctor's voice dictation and extract structured clinical record fields (Gemini first, Groq fallback)."""
    transcript = await transcribe_audio(audio_bytes, mime_type=mime_type, filename=filename)
    if not transcript:
        raise RuntimeError("No speech detected in recording. Please speak clearly and try again.")

    if settings.gemini_api_key:
        try:
            url = (
                "https://generativelanguage.googleapis.com/v1beta/models/"
                f"gemini-3.1-flash-lite-preview:generateContent?key={settings.gemini_api_key}"
            )
            payload = {
                "contents": [
                    {"parts": [{"text": f"{VOICE_EXTRACT_PROMPT}\n\nDoctor Dictation:\n{transcript}"}]}
                ]
            }
            async with httpx.AsyncClient(timeout=20.0) as client:
                resp = await client.post(url, json=payload)
                if resp.status_code == 200:
                    data = resp.json()
                    parts = data.get("candidates", [{}])[0].get("content", {}).get("parts", [])
                    raw = "".join(p.get("text", "") for p in parts).strip()
                    return _format_voice_result(transcript, raw)
        except Exception as exc:
            print(f"[VOICE_REC] Gemini extraction failed: {exc}")

    if settings.groq_api_key:
        try:
            client = AsyncOpenAI(api_key=settings.groq_api_key, base_url="https://api.groq.com/openai/v1")
            resp = await client.chat.completions.create(
                model="llama-3.3-70b-versatile",
                messages=[{"role": "user", "content": f"{VOICE_EXTRACT_PROMPT}\n\nDoctor Dictation:\n{transcript}"}],
                temperature=0.1,
                max_tokens=400,
            )
            raw = (resp.choices[0].message.content or "").strip()
            return _format_voice_result(transcript, raw)
        except Exception as exc:
            print(f"[VOICE_REC] Groq extraction failed: {exc}")

    return _format_voice_result(transcript, "")
