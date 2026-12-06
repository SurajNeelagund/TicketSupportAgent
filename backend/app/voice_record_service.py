import json
import re
import httpx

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


async def extract_clinical_from_voice(
    audio_bytes: bytes, mime_type: str = "audio/webm", filename: str = "dictation.webm"
) -> dict:
    """Transcribe doctor's voice dictation and extract structured clinical record fields."""
    transcript = await transcribe_audio(audio_bytes, mime_type=mime_type, filename=filename)
    if not transcript:
        raise RuntimeError("No speech detected in recording. Please speak clearly and try again.")

    if settings.gemini_api_key:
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
                parsed = _extract_json(raw)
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
