import base64
import json
import re
import httpx
from openai import AsyncOpenAI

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


def _format_ocr_result(raw: str) -> dict:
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


async def extract_clinical_ocr(image_bytes: bytes, mime_type: str = "image/png") -> dict:
    """Run Vision OCR on an uploaded clinical/prescription image using Groq Vision or Gemini."""
    if not image_bytes:
        raise RuntimeError("Uploaded image is empty.")

    clean_mime = mime_type.split(";")[0].strip() or "image/png"
    b64 = base64.b64encode(image_bytes).decode("ascii")

    if settings.groq_api_key:
        try:
            client = AsyncOpenAI(api_key=settings.groq_api_key, base_url="https://api.groq.com/openai/v1")
            resp = await client.chat.completions.create(
                model="meta-llama/llama-4-scout-17b-16e-instruct",
                messages=[
                    {
                        "role": "user",
                        "content": [
                            {"type": "text", "text": OCR_PROMPT},
                            {"type": "image_url", "image_url": {"url": f"data:{clean_mime};base64,{b64}"}},
                        ],
                    }
                ],
                temperature=0.1,
                max_tokens=700,
            )
            raw = (resp.choices[0].message.content or "").strip()
            return _format_ocr_result(raw)
        except Exception as exc:
            print(f"[OCR] Groq Vision failed ({type(exc).__name__}: {exc})")
            if not settings.gemini_api_key:
                raise RuntimeError(f"Groq Vision OCR failed: {exc}") from exc

    if settings.gemini_api_key:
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
                raise RuntimeError(f"OCR service returned status {resp.status_code}: {resp.text[:200]}")
            data = resp.json()
            parts = data.get("candidates", [{}])[0].get("content", {}).get("parts", [])
            raw = "".join(p.get("text", "") for p in parts).strip()
            return _format_ocr_result(raw)

    raise RuntimeError("No Vision OCR key configured (set GROQ_API_KEY or GEMINI_API_KEY).")
