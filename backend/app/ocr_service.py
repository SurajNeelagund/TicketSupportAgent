import base64
import json
import re
import httpx

from .config import settings

OCR_PROMPT = """You are a clinical OCR & medical document extraction assistant for doctors.
Extract all readable text from this uploaded image (handwritten prescription, printed clinical note, lab summary, or intake sheet) and structure it into JSON.

Respond ONLY with valid JSON matching this exact schema:
{
  "raw_text": "Full verbatim text extracted from the image",
  "patient_name": "Patient name if visible, else empty string",
  "symptoms": "Comma-separated or concise summary of symptoms/chief complaints found, else empty string",
  "prescription": "Medications, dosages, frequency, and duration found, else empty string",
  "notes": "Any vitals, diagnosis notes, or follow-up instructions found, else empty string"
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


async def extract_clinical_ocr(image_bytes: bytes, mime_type: str = "image/png") -> dict:
    """Run Gemini Vision OCR on an uploaded clinical/prescription image."""
    if not image_bytes:
        raise RuntimeError("Uploaded image is empty.")

    clean_mime = mime_type.split(";")[0].strip() or "image/png"
    if not settings.gemini_api_key:
        raise RuntimeError("GEMINI_API_KEY is required for Vision OCR image-to-text extraction.")

    b64 = base64.b64encode(image_bytes).decode("ascii")
    url = (
        "https://generativelanguage.googleapis.com/v1beta/models/"
        f"gemini-3.1-flash-lite-preview:generateContent?key={settings.gemini_api_key}"
    )
    payload = {
        "contents": [
            {
                "parts": [
                    {"text": OCR_PROMPT},
                    {"inline_data": {"mime_type": clean_mime, "data": b64}},
                ]
            }
        ]
    }
    async with httpx.AsyncClient(timeout=30.0) as client:
        resp = await client.post(url, json=payload)
        if resp.status_code != 200:
            raise RuntimeError(f"OCR service returned status {resp.status_code}")
        data = resp.json()
        parts = data.get("candidates", [{}])[0].get("content", {}).get("parts", [])
        raw = "".join(p.get("text", "") for p in parts).strip()

    parsed = _extract_json(raw)
    if not parsed:
        return {
            "raw_text": raw,
            "patient_name": "",
            "symptoms": "",
            "prescription": "",
            "notes": "",
        }
    return {
        "raw_text": str(parsed.get("raw_text", "")).strip(),
        "patient_name": str(parsed.get("patient_name", "")).strip(),
        "symptoms": str(parsed.get("symptoms", "")).strip(),
        "prescription": str(parsed.get("prescription", "")).strip(),
        "notes": str(parsed.get("notes", "")).strip(),
    }
