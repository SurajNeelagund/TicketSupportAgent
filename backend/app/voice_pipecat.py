import base64
import io
import edge_tts
import httpx
from openai import AsyncOpenAI
from pipecat.frames.frames import EndFrame, Frame, TextFrame
from pipecat.pipeline.pipeline import Pipeline
from pipecat.pipeline.runner import PipelineRunner
from pipecat.pipeline.task import PipelineTask
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor

from .ai_agent import AIDecision, generate_support_reply
from .config import settings


class SupportLLMProcessor(FrameProcessor):
    """Pipecat FrameProcessor that runs Tier-1 Doctor Support on incoming TextFrames."""

    def __init__(
        self,
        history: list[dict[str, str]],
        ai_turns_so_far: int,
        clinical_records: list[dict] | None = None,
    ) -> None:
        super().__init__()
        self.history = history
        self.ai_turns_so_far = ai_turns_so_far
        self.clinical_records = clinical_records
        self.decision: AIDecision | None = None

    async def process_frame(self, frame: Frame, direction: FrameDirection) -> None:
        await super().process_frame(frame, direction)
        if isinstance(frame, TextFrame):
            self.decision = await generate_support_reply(
                user_message=frame.text,
                history=self.history,
                ai_turns_so_far=self.ai_turns_so_far,
                clinical_records=self.clinical_records,
            )
            await self.push_frame(TextFrame(text=self.decision.reply), direction)
        else:
            await self.push_frame(frame, direction)


class EdgeTTSProcessor(FrameProcessor):
    """Pipecat FrameProcessor that converts TextFrames to spoken audio via Edge TTS."""

    def __init__(self, voice: str | None = None) -> None:
        super().__init__()
        self.voice = voice or settings.pipecat_tts_voice
        self.audio_bytes: bytes = b""

    async def process_frame(self, frame: Frame, direction: FrameDirection) -> None:
        await super().process_frame(frame, direction)
        if isinstance(frame, TextFrame) and frame.text.strip():
            communicate = edge_tts.Communicate(frame.text, self.voice)
            buf = io.BytesIO()
            async for chunk in communicate.stream():
                if chunk["type"] == "audio":
                    buf.write(chunk["data"])
            self.audio_bytes = buf.getvalue()
        await self.push_frame(frame, direction)


async def run_pipecat_voice_turn(
    transcript: str,
    history: list[dict[str, str]],
    ai_turns_so_far: int,
    clinical_records: list[dict] | None = None,
) -> tuple[AIDecision, str]:
    """Execute Pipecat Pipeline (SupportLLMProcessor -> EdgeTTSProcessor) and return (AIDecision, base64_mp3)."""
    llm_proc = SupportLLMProcessor(
        history=history,
        ai_turns_so_far=ai_turns_so_far,
        clinical_records=clinical_records,
    )
    tts_proc = EdgeTTSProcessor()

    pipeline = Pipeline([llm_proc, tts_proc])
    task = PipelineTask(pipeline)

    await task.queue_frames([TextFrame(text=transcript), EndFrame()])
    runner = PipelineRunner(handle_sigint=False)
    await runner.run(task)

    decision = llm_proc.decision or AIDecision(
        reply="I'm sorry, I couldn't process that voice message. Could you repeat it?",
        should_escalate=False,
    )
    audio_b64 = base64.b64encode(tts_proc.audio_bytes).decode("ascii") if tts_proc.audio_bytes else ""
    return decision, audio_b64


async def synthesize_speech_b64(text: str) -> str:
    """Synthesize speech for Care Coordinator replies when patient is in Voice mode."""
    if not text.strip():
        return ""
    communicate = edge_tts.Communicate(text, settings.pipecat_tts_voice)
    buf = io.BytesIO()
    async for chunk in communicate.stream():
        if chunk["type"] == "audio":
            buf.write(chunk["data"])
    raw = buf.getvalue()
    return base64.b64encode(raw).decode("ascii") if raw else ""


async def transcribe_audio(
    audio_bytes: bytes, mime_type: str = "audio/webm", filename: str = "audio.webm"
) -> str:
    """Transcribe browser-recorded audio prioritizing Gemini first, with Groq Whisper fallback."""
    if not audio_bytes:
        raise RuntimeError("Empty audio recording received.")

    last_error = ""
    if settings.gemini_api_key:
        try:
            clean_mime = mime_type.split(";")[0].strip() or "audio/webm"
            b64 = base64.b64encode(audio_bytes).decode("ascii")
            url = (
                "https://generativelanguage.googleapis.com/v1beta/models/"
                f"gemini-3.1-flash-lite-preview:generateContent?key={settings.gemini_api_key}"
            )
            payload = {
                "contents": [
                    {
                        "parts": [
                            {
                                "text": (
                                    "Transcribe the user's spoken words accurately into plain text. "
                                    "Output ONLY the transcription, with no quotes or extra commentary. "
                                    "If there is only silence or noise, output exactly: [no speech]"
                                )
                            },
                            {"inline_data": {"mime_type": clean_mime, "data": b64}},
                        ]
                    }
                ]
            }
            async with httpx.AsyncClient(timeout=25.0) as client:
                resp = await client.post(url, json=payload)
                if resp.status_code == 200:
                    data = resp.json()
                    parts = data.get("candidates", [{}])[0].get("content", {}).get("parts", [])
                    text = "".join(p.get("text", "") for p in parts).strip()
                    return "" if text == "[no speech]" else text
                last_error = f"Audio transcription failed ({resp.status_code}): {resp.text[:200]}"
                print(f"[VOICE_STT] {last_error}")
        except Exception as exc:
            last_error = f"Gemini audio failed: {exc}"
            print(f"[VOICE_STT] {last_error}")

    if settings.groq_api_key:
        try:
            client = AsyncOpenAI(api_key=settings.groq_api_key, base_url="https://api.groq.com/openai/v1")
            bio = io.BytesIO(audio_bytes)
            bio.name = filename
            transcription = await client.audio.transcriptions.create(
                model="whisper-large-v3-turbo",
                file=bio,
            )
            return (transcription.text or "").strip()
        except Exception as exc:
            last_error = f"Groq Whisper failed: {exc}"
            print(f"[VOICE_STT] {last_error}")

    raise RuntimeError(last_error or "No voice transcription key configured. Please type your message or configure a key.")
