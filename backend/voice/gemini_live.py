"""
Gemini & Vertex AI Voice integration:
- REST ASR (`transcribe_audio_detailed` / `transcribe_audio_with_gemini`)
- REST TTS (`synthesize_speech_with_gemini` / Vertex AI TTS -> WAV audio bytes)
- WebSocket Live Bidi bridge (`GeminiLiveBridge`) over Vertex AI IAM ADC or Gemini API key.

Key Architecture Rule:
Gemini/Vertex performs ASR / TTS / audio handling, while ALL dialogue transitions,
confirmations, slot validation, and receipts are strictly routed through the
pure-Python DialogueEngine.
"""
from __future__ import annotations
import asyncio
import base64
from collections import deque
import inspect
import json
import logging
import re
import struct
import urllib.error
import urllib.request
from typing import Optional, Callable, Awaitable

from .. import config
from ..config import (
    GEMINI_API_KEY,
    GEMINI_CONFIGURED,
    GEMINI_MODEL,
    GEMINI_TTS_MODEL,
    GEMINI_LIVE_MODEL,
)
from ..dialogue.engine import DialogueEngine, TurnResult
from ..dialogue.models import DialogueSession
from ..dialogue.formatter import format_tts_text

try:
    import websockets  # type: ignore
except ImportError:  # pragma: no cover
    websockets = None

logger = logging.getLogger(__name__)

GEMINI_LIVE_WS_URL = (
    "wss://generativelanguage.googleapis.com/ws/"
    "google.ai.generativelanguage.v1beta.GenerativeService.BidiGenerateContent"
)

_LIVE_NOISE_MARKERS = {
    "...", "…", "[noise]", "<noise>", "(noise)",
    "[inaudible]", "<inaudible>", "(inaudible)",
    "[silence]", "<silence>", "(silence)",
    "[unintelligible]", "<unintelligible>", "(unintelligible)",
    "[music]", "<music>", "(music)",
}


def assess_live_transcript(text: str) -> tuple[Optional[float], bool]:
    """
    Guard Vertex/Gemini Live `inputTranscription` (which omits acoustic confidence):
    explicit noise/inaudible tags or punctuation-only fragments are downgraded to
    confidence=0.0, is_obscured=True so DialogueEngine triggers safe retry instead of guessing.
    """
    cleaned = (text or "").strip()
    low = cleaned.lower()
    if not cleaned or low in _LIVE_NOISE_MARKERS:
        return 0.0, True
    if not any(ch.isalnum() for ch in cleaned):
        return 0.0, True
    return None, False


def _vertex_live_target() -> Optional[tuple[str, str, str]]:
    project = (
        getattr(config, "VERTEX_LIVE_PROJECT", "")
        or getattr(config, "VERTEX_TTS_PROJECT", "")
        or getattr(config, "VERTEX_ASR_PROJECT", "")
    ).strip()
    if not project:
        return None
    location = (getattr(config, "VERTEX_LIVE_LOCATION", "") or "asia-south1").strip() or "asia-south1"
    model = (getattr(config, "VERTEX_LIVE_MODEL", "") or "gemini-3.8-live").strip() or "gemini-3.8-live"
    return project, location, model


def _vertex_live_ws_url(location: str) -> str:
    host = "aiplatform.googleapis.com" if location == "global" else f"{location}-aiplatform.googleapis.com"
    return (
        f"wss://{host}/ws/"
        "google.cloud.aiplatform.v1.LlmBidiService/BidiGenerateContent"
    )


def pcm16_to_wav(pcm16_bytes: bytes, sample_rate: int = 24000, channels: int = 1) -> bytes:
    """Wrap signed 16-bit little-endian PCM bytes into a standard RIFF WAV container."""
    byte_rate = sample_rate * channels * 2
    block_align = channels * 2
    data_size = len(pcm16_bytes)
    header = struct.pack(
        "<4sI4s4sIHHIIHH4sI",
        b"RIFF",
        36 + data_size,
        b"WAVE",
        b"fmt ",
        16,
        1,  # PCM
        channels,
        sample_rate,
        byte_rate,
        block_align,
        16,
        b"data",
        data_size,
    )
    return header + pcm16_bytes


def _post_gemini_json(model: str, payload: dict, timeout: int = 15) -> Optional[dict]:
    if not GEMINI_CONFIGURED or not GEMINI_API_KEY.strip():
        return None
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={GEMINI_API_KEY}"
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        logger.warning("Gemini request failed (%s): HTTP %s", model, exc.code)
        return None
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
        logger.warning("Gemini request failed (%s): %s", model, type(exc).__name__)
        return None


def _strip_json_fences(raw: str) -> str:
    s = raw.strip()
    if s.startswith("```"):
        s = re.sub(r"^```(?:json)?\s*", "", s, flags=re.IGNORECASE)
        s = re.sub(r"\s*```$", "", s)
    return s.strip()


def _parse_asr_body(body: dict, model: str) -> Optional[dict]:
    candidates = body.get("candidates", [])
    if not candidates:
        return None
    parts = candidates[0].get("content", {}).get("parts", [])
    raw = " ".join(p.get("text", "") for p in parts).strip()
    if not raw:
        return None
    try:
        parsed = json.loads(_strip_json_fences(raw))
        if isinstance(parsed, list):
            if parsed and isinstance(parsed[0], dict):
                parsed = parsed[0]
            else:
                raise ValueError("JSON array does not contain an object")
        if not isinstance(parsed, dict):
            raise ValueError("JSON root is not an object")
        text = str(parsed.get("text", "")).strip()
        raw_conf = parsed.get("confidence", 0.5)
        conf = float(raw_conf) if raw_conf is not None else 0.5
        obscured = bool(parsed.get("is_obscured", False)) or text in ("...", "")
        if text:
            return {
                "text": text,
                "confidence": max(0.0, min(1.0, conf)),
                "is_obscured": obscured,
                "model": model,
            }
    except (ValueError, TypeError):
        # Never promote malformed/unstructured ASR responses to high confidence.
        return {
            "text": raw,
            "confidence": 0.45,
            "is_obscured": True,
            "model": model,
        }
    return None


async def transcribe_audio_detailed(
    audio_bytes: bytes,
    mime_type: str = "audio/webm",
    language_hint: str = "hi",
) -> Optional[dict]:
    """
    Vertex AI (IAM ADC) or key-gated Gemini REST audio transcription returning:
    {"text": str, "confidence": float, "is_obscured": bool, "model": str}.
    Returns None when neither Vertex AI nor GEMINI_API_KEY is configured, or transcription fails.
    """
    vertex_project = config.VERTEX_ASR_PROJECT or config.VERTEX_TTS_PROJECT
    if not audio_bytes:
        return None
    if not vertex_project and (not GEMINI_CONFIGURED or not GEMINI_API_KEY.strip()):
        return None

    clean_mime = mime_type.split(";")[0].strip() or "audio/webm"
    lang_label = {
        "ta": "Tamil",
        "mr": "Marathi",
        "hinglish": "Hinglish/Hindi",
        "hi": "Hindi",
    }.get(language_hint, "Hindi, Hinglish, Tamil, or Marathi")
    prompt = (
        f"Listen to this caller audio carefully (likely {lang_label} or English, possibly with traffic/TV noise). "
        f"Transcribe Hindi/Hinglish/Marathi in clean Roman or Devanagari script (e.g. 'Auto book karna hai', 'Mandir', 'haan', 'nahi', 'रिक्षा पाहिजे') "
        f"and Tamil speech in Tamil script (e.g. 'தமிழில் பேசுங்கள்', 'ஆம்'). "
        f"Return a single strict JSON object (not an array) with keys: "
        f'"text" (verbatim transcription; use "..." if unintelligible), '
        f'"confidence" (float 0.0 to 1.0 reflecting speech clarity), '
        f'"is_obscured" (boolean true if heavy noise, silence, or cut-off speech obscures words).'
    )
    payload = {
        "contents": [
            {
                "role": "user",
                "parts": [
                    {"text": prompt},
                    {
                        "inlineData": {
                            "mimeType": clean_mime,
                            "data": base64.b64encode(audio_bytes).decode("ascii"),
                        }
                    },
                ],
            }
        ],
        "generationConfig": {
            "temperature": 0.0,
            "responseMimeType": "application/json",
        },
    }

    if vertex_project:
        def _call_vertex() -> Optional[dict]:
            model = config.VERTEX_ASR_MODEL or config.GEMINI_MODEL
            try:
                body = _vertex_generate(
                    payload,
                    project=vertex_project,
                    location=config.VERTEX_ASR_LOCATION,
                    model=model,
                )
            except Exception as exc:
                logger.warning(
                    "Vertex ASR failed (%s, HTTP %s)",
                    type(exc).__name__,
                    getattr(getattr(exc, "response", None), "status_code", None),
                )
                return None
            return _parse_asr_body(body, model) if body else None

        res = await asyncio.to_thread(_call_vertex)
        if res is not None:
            res.setdefault("provider", "vertex_asr")
            res["audio_bytes"] = len(audio_bytes)
        return res

    def _call() -> Optional[dict]:
        models = tuple(dict.fromkeys((GEMINI_MODEL, "gemini-flash-lite-latest", "gemini-3.1-flash-lite")))
        for idx, model in enumerate(models):
            body = _post_gemini_json(model, payload, timeout=15)
            if not body:
                continue
            if idx > 0:
                logger.info("Gemini ASR fell back from %s to %s", models[0], model)
            res = _parse_asr_body(body, model)
            if res:
                res.setdefault("provider", "gemini_asr")
                res["audio_bytes"] = len(audio_bytes)
                return res
        return None

    return await asyncio.to_thread(_call)


async def transcribe_audio_with_gemini(
    audio_bytes: bytes,
    mime_type: str = "audio/webm",
    language_hint: str = "hi",
) -> Optional[str]:
    """Backward-compatible wrapper returning plain transcribed text or None."""
    res = await transcribe_audio_detailed(
        audio_bytes,
        mime_type=mime_type,
        language_hint=language_hint,
    )
    return res["text"] if res else None


def _tts_payload(text: str, language_hint: str) -> dict:
    voice_name = {"ta": "Kore", "hinglish": "Puck", "hi": "Aoede", "mr": "Aoede"}.get(language_hint, "Aoede")
    return {
        "contents": [{"role": "user", "parts": [{"text": text.strip()}]}],
        "generationConfig": {
            "responseModalities": ["AUDIO"],
            "speechConfig": {
                "voiceConfig": {
                    "prebuiltVoiceConfig": {"voiceName": voice_name}
                }
            },
        },
    }


def _tts_audio(body: dict) -> Optional[bytes]:
    for cand in body.get("candidates", []):
        for part in cand.get("content", {}).get("parts", []):
            inline = part.get("inlineData") or part.get("inline_data") or {}
            b64 = inline.get("data")
            if not b64:
                continue
            raw_audio = base64.b64decode(b64)
            mime = str(inline.get("mimeType") or inline.get("mime_type") or "").lower()
            if "wav" in mime or raw_audio[:4] == b"RIFF":
                return raw_audio
            return pcm16_to_wav(raw_audio, sample_rate=24000, channels=1)
    return None


_VERTEX_CREDS = None


def _get_vertex_credentials():
    global _VERTEX_CREDS
    if _VERTEX_CREDS is None:
        import google.auth
        _VERTEX_CREDS, _ = google.auth.default(scopes=["https://www.googleapis.com/auth/cloud-platform"])
    return _VERTEX_CREDS


def _get_vertex_access_token() -> str:
    from google.auth.transport.requests import Request

    credentials = _get_vertex_credentials()
    if not getattr(credentials, "token", None) or not getattr(credentials, "valid", False):
        credentials.refresh(Request())
    if not getattr(credentials, "token", None):
        raise RuntimeError("Vertex ADC credentials returned empty access token")
    return str(credentials.token)


def _vertex_generate(
    payload: dict,
    *,
    project: Optional[str] = None,
    location: Optional[str] = None,
    model: Optional[str] = None,
    timeout: int = 45,
) -> dict:
    from google.auth.transport.requests import AuthorizedSession

    credentials = _get_vertex_credentials()
    proj = project or config.VERTEX_TTS_PROJECT
    loc = location or config.VERTEX_TTS_LOCATION
    mod = model or config.VERTEX_TTS_MODEL
    host = "aiplatform.googleapis.com" if loc == "global" else f"{loc}-aiplatform.googleapis.com"
    url = (
        f"https://{host}/v1/projects/{proj}/locations/{loc}"
        f"/publishers/google/models/{mod}:generateContent"
    )
    with AuthorizedSession(credentials) as client:
        response = client.post(url, json=payload, timeout=timeout)
        response.raise_for_status()
        return response.json()


async def synthesize_speech_with_gemini(
    text: str,
    language_hint: str = "hi",
) -> Optional[bytes]:
    """
    Key-gated Gemini native TTS synthesis returning WAV audio bytes (24kHz PCM16).
    Returns None when GEMINI_API_KEY is unset or TTS fails.
    """
    if not GEMINI_CONFIGURED or not GEMINI_API_KEY.strip() or not text.strip():
        return None

    payload = _tts_payload(text, language_hint)

    def _call() -> Optional[bytes]:
        models = tuple(dict.fromkeys((GEMINI_TTS_MODEL, "gemini-3.8-flash-tts")))
        for idx, tts_model in enumerate(models):
            body = _post_gemini_json(tts_model, payload, timeout=20)
            if not body:
                continue
            if idx > 0:
                logger.info("Gemini TTS fell back from %s to %s", models[0], tts_model)
            audio = _tts_audio(body)
            if audio:
                return audio
        return None

    return await asyncio.to_thread(_call)


async def synthesize_speech_edge_tts(text: str, language_hint: str = "hi") -> Optional[bytes]:
    """
    Fallback neural Indic TTS using edge-tts (zero-key, unlimited quota).
    Produces natural Hindi (hi-IN-MadhurNeural), Tamil (ta-IN-ValluvarNeural), or Marathi (mr-IN-AarohiNeural).
    """
    if not text or not text.strip():
        return None
    try:
        import edge_tts
        voice = (
            "ta-IN-ValluvarNeural" if language_hint == "ta"
            else "mr-IN-AarohiNeural" if language_hint == "mr"
            else "hi-IN-MadhurNeural"
        )
        spoken_text = format_tts_text(text.strip(), language_hint)
        comm = edge_tts.Communicate(spoken_text or text.strip(), voice)
        chunks = []
        async for chunk in comm.stream():
            if chunk.get("type") == "audio":
                chunks.append(chunk["data"])
        if chunks:
            return b"".join(chunks)
    except Exception as e:
        logger.warning("edge-tts fallback synthesis failed: %s", e)
    return None


async def synthesize_speech_with_fallback(
    text: str,
    language_hint: str = "hi",
) -> Optional[tuple[bytes, str]]:
    """
    Synthesize speech:
    1. Try Vertex AI TTS if configured (IAM ADC).
    2. Else try Gemini Cloud TTS if configured, then neural edge-tts.
    Returns (audio_bytes, media_type).
    """
    if config.VERTEX_TTS_PROJECT:
        try:
            spoken = format_tts_text(text, language_hint)
            body = await asyncio.to_thread(_vertex_generate, _tts_payload(spoken, language_hint))
            audio = _tts_audio(body)
            return (audio, "audio/wav") if audio else None
        except Exception as exc:
            logger.warning("Vertex TTS failed (%s, HTTP %s)", type(exc).__name__,
                           getattr(getattr(exc, "response", None), "status_code", None))
            return None  # Browser fallback; do not send caller text to another provider.

    try:
        wav = await synthesize_speech_with_gemini(text, language_hint=language_hint)
        if wav:
            return wav, "audio/wav"
    except Exception as e:
        logger.warning("Gemini TTS error: %s", e)

    mp3 = await synthesize_speech_edge_tts(text, language_hint=language_hint)
    if mp3:
        return mp3, "audio/mpeg"

    return None


class GeminiLiveBridge:
    def __init__(
        self,
        session: DialogueSession,
        engine: DialogueEngine,
        on_audio_out: Optional[Callable[[bytes], Awaitable[None]]] = None,
        on_turn_result: Optional[Callable[[TurnResult], Awaitable[None]]] = None,
        on_reply_complete: Optional[Callable[[], None]] = None,
        setup_timeout: float = 10.0,
        tx_idle_flush_seconds: float = 0.25,
    ):
        self.session = session
        self.engine = engine
        self.on_audio_out = on_audio_out
        self.on_turn_result = on_turn_result
        self.on_reply_complete = on_reply_complete
        self.setup_timeout = setup_timeout
        self.tx_idle_flush_seconds = tx_idle_flush_seconds
        self._ws = None
        self._recv_task: Optional[asyncio.Task] = None
        self._tx_flush_task: Optional[asyncio.Task] = None
        self._tx_buffer: list[str] = []
        self._tx_lock = asyncio.Lock()
        self._setup_event = asyncio.Event()
        self._setup_failed = False
        self._next_reply_id = 1
        self._active_reply_id: Optional[int] = None
        self._pending_replies: deque[int] = deque()
        self.last_spoken_reply_id: Optional[int] = None
        self.is_connected = False
        self.transport: Optional[str] = None
        self.last_error: Optional[str] = None

    @classmethod
    def is_available(cls) -> bool:
        if _vertex_live_target() is not None:
            return True
        return GEMINI_CONFIGURED and bool(GEMINI_API_KEY.strip())

    async def connect(self) -> bool:
        """
        Connects to Vertex AI Live (IAM ADC) or Gemini Multimodal Live API via WebSocket,
        sends setup, and waits for `setupComplete` before marking the bridge connected.
        Returns False gracefully when creds/deps are absent or setup fails/times out.
        """
        if not self.is_available() or websockets is None:
            self.last_error = "Live bridge unavailable (missing Vertex project / GEMINI_API_KEY or websockets library)"
            return False

        self.last_error = None
        self._setup_event.clear()
        self._setup_failed = False
        self.is_connected = False
        self.transport = None

        vertex_target = _vertex_live_target()
        try:
            if vertex_target:
                project, location, model = vertex_target
                ws_url = _vertex_live_ws_url(location)
                setup_model = f"projects/{project}/locations/{location}/publishers/google/models/{model}"
                token = await asyncio.to_thread(_get_vertex_access_token)
                extra_headers: Optional[dict[str, str]] = {"Authorization": f"Bearer {token}"}
                transport = "vertex_live"
            else:
                ws_url = f"{GEMINI_LIVE_WS_URL}?key={GEMINI_API_KEY}"
                setup_model = GEMINI_LIVE_MODEL
                extra_headers = None
                transport = "gemini_live"

            connect_kwargs: dict = {"max_size": None}
            params = inspect.signature(websockets.connect).parameters
            accepts_var_kw = any(
                param.kind == inspect.Parameter.VAR_KEYWORD for param in params.values()
            )
            if extra_headers:
                if "additional_headers" in params:
                    connect_kwargs["additional_headers"] = extra_headers
                else:
                    connect_kwargs["extra_headers"] = extra_headers
                if "compression" in params or accepts_var_kw:
                    connect_kwargs["compression"] = None

            self.transport = transport
            self._ws = await websockets.connect(ws_url, **connect_kwargs)
            setup_msg = {
                "setup": {
                    "model": setup_model,
                    "generationConfig": {
                        "responseModalities": ["AUDIO"],
                    },
                    "inputAudioTranscription": {},
                    "systemInstruction": {
                        "parts": [
                            {
                                "text": (
                                    "You are the speech I/O layer for BolAI. "
                                    "Repeat exact provided prompts verbatim in Hindi, Hinglish, Tamil, or Marathi. "
                                    "Only speak when given a text message starting with 'Speak this verbatim'; "
                                    "stay completely silent in response to caller audio-only turns. "
                                    "Do not invent fares, landmarks, or bookings."
                                )
                            }
                        ]
                    },
                }
            }
            await self._ws.send(json.dumps(setup_msg))
            self._recv_task = asyncio.create_task(self._receive_loop())
            await asyncio.wait_for(self._setup_event.wait(), timeout=self.setup_timeout)
            if self._setup_failed:
                await self.close()
                return False
            self.is_connected = True
            return True
        except asyncio.TimeoutError:
            label = "Vertex Live" if self.transport == "vertex_live" else "Gemini Live"
            self.last_error = f"{label} setup timed out after {self.setup_timeout}s"
            await self.close()
            return False
        except Exception as exc:
            label = "Vertex Live" if self.transport == "vertex_live" else "Gemini Live"
            resp = getattr(exc, "response", None)
            status_code = getattr(resp, "status_code", None) or getattr(exc, "status_code", None)
            body_preview = ""
            if resp is not None and getattr(resp, "body", None):
                raw_body = resp.body if isinstance(resp.body, (bytes, bytearray)) else str(resp.body).encode("utf-8", "replace")
                body_preview = raw_body[:240].decode("utf-8", errors="replace").replace("\n", " ")
            detail = f" status={status_code}" if status_code is not None else ""
            if body_preview:
                detail += f" body={body_preview}"
            self.last_error = f"{label} connection failed: {type(exc).__name__}{detail}"
            await self.close()
            return False

    async def send_audio_chunk(self, pcm16_bytes: bytes, sample_rate: int = 16000) -> None:
        """Streams caller PCM16 audio chunk into Live session."""
        if not self.is_connected or self._ws is None or not pcm16_bytes:
            return
        msg = {
            "realtimeInput": {
                "mediaChunks": [
                    {
                        "mimeType": f"audio/pcm;rate={sample_rate}",
                        "data": base64.b64encode(pcm16_bytes).decode("ascii"),
                    }
                ]
            }
        }
        try:
            await self._ws.send(json.dumps(msg))
        except Exception as exc:
            self.last_error = f"Audio stream failed: {type(exc).__name__}"
            self.is_connected = False

    async def speak_text(self, text: str) -> Optional[int]:
        """
        Ask Live API to speak an exact DialogueEngine prompt aloud.
        Associates subsequent output audio with a monotonic reply ID.
        """
        if not self.is_connected or self._ws is None or not text.strip():
            return None

        reply_id = self._next_reply_id
        self._next_reply_id += 1
        if self._active_reply_id is None:
            self._active_reply_id = reply_id
        else:
            self._pending_replies.append(reply_id)
        self.last_spoken_reply_id = reply_id

        msg = {
            "clientContent": {
                "turns": [
                    {
                        "role": "user",
                        "parts": [{"text": f"Speak this verbatim, nothing else: {text}"}],
                    }
                ],
                "turnComplete": True,
            }
        }
        try:
            await self._ws.send(json.dumps(msg))
            return reply_id
        except Exception as exc:
            if self._active_reply_id == reply_id:
                self._active_reply_id = self._pending_replies.popleft() if self._pending_replies else None
            elif reply_id in self._pending_replies:
                self._pending_replies.remove(reply_id)
            self.last_error = f"TTS prompt send failed: {type(exc).__name__}"
            self.is_connected = False
            return None

    def cancel_active_reply(self) -> None:
        """Discard any pending/active unplayed model reply audio (e.g., on barge-in)."""
        self._active_reply_id = None
        self._pending_replies.clear()

    async def handle_transcription(
        self,
        recognized_text: str,
        confidence: Optional[float] = None,
        is_obscured: bool = False,
    ) -> TurnResult:
        """
        Routes recognized speech into DialogueEngine to keep the state machine
        as the single source of truth.
        """
        result = self.engine.process_turn(
            self.session,
            recognized_text,
            confidence=confidence,
            is_obscured=is_obscured,
        )
        if self.on_turn_result:
            await self.on_turn_result(result)
        return result

    def _cancel_tx_flush_timer(self) -> None:
        if self._tx_flush_task and not self._tx_flush_task.done():
            self._tx_flush_task.cancel()
        self._tx_flush_task = None

    def _schedule_tx_flush(self) -> None:
        self._cancel_tx_flush_timer()
        delay = self.tx_idle_flush_seconds
        if delay <= 0:
            return

        async def _delayed():
            try:
                await asyncio.sleep(delay)
                await self._flush_caller_utterance()
            except asyncio.CancelledError:
                return

        self._tx_flush_task = asyncio.create_task(_delayed())

    async def _flush_caller_utterance(self) -> None:
        self._cancel_tx_flush_timer()
        async with self._tx_lock:
            if not self._tx_buffer:
                return
            combined = " ".join(part.strip() for part in self._tx_buffer if part.strip()).strip()
            self._tx_buffer.clear()
        if not combined:
            return
        conf, obscured = assess_live_transcript(combined)
        turn_res = await self.handle_transcription(combined, confidence=conf, is_obscured=obscured)
        await self.speak_text(turn_res.reply)

    def _complete_active_model_reply(self) -> None:
        if self._pending_replies:
            self._active_reply_id = self._pending_replies.popleft()
        else:
            self._active_reply_id = None
            if self.on_reply_complete:
                try:
                    self.on_reply_complete()
                except Exception:
                    pass

    async def _receive_loop(self) -> None:
        if self._ws is None:
            return
        try:
            async for raw in self._ws:
                data = json.loads(raw)

                if "setupComplete" in data:
                    self._setup_event.set()
                    continue

                if "error" in data and not self._setup_event.is_set():
                    self.last_error = str(data["error"])
                    self._setup_failed = True
                    self._setup_event.set()
                    break

                server_content = data.get("serverContent", {})
                if not server_content:
                    continue

                # 1. Forward model output audio ONLY if tied to an accepted engine reply
                model_turn = server_content.get("modelTurn", {})
                parts = model_turn.get("parts", []) if isinstance(model_turn, dict) else []
                if parts and self._active_reply_id is not None:
                    for part in parts:
                        inline = part.get("inlineData", {})
                        if inline.get("data") and self.on_audio_out:
                            await self.on_audio_out(base64.b64decode(inline["data"]))

                # 2. Buffer caller input transcription fragments cleanly (one utterance at a time)
                input_tx_obj = server_content.get("inputTranscription")
                tx_finished: Optional[bool] = None
                if isinstance(input_tx_obj, dict):
                    input_tx = input_tx_obj.get("text")
                    if "finished" in input_tx_obj:
                        tx_finished = bool(input_tx_obj.get("finished"))
                    if input_tx:
                        self._tx_buffer.append(str(input_tx))

                model_turn_ended = bool(
                    server_content.get("turnComplete")
                    or server_content.get("generationComplete")
                    or server_content.get("interrupted")
                )

                had_active_model_reply = self._active_reply_id is not None
                if model_turn_ended and had_active_model_reply:
                    # This turnComplete concludes the current model response, not necessarily caller speech.
                    self._complete_active_model_reply()

                # Flush caller utterance on explicit inputTranscription.finished=True,
                # OR on standalone turnComplete when no model reply turn is closing and finished is not False.
                should_flush = False
                if self._tx_buffer:
                    if tx_finished is True:
                        should_flush = True
                    elif (
                        model_turn_ended
                        and not had_active_model_reply
                        and not parts
                        and tx_finished is not False
                    ):
                        should_flush = True

                if should_flush:
                    await self._flush_caller_utterance()
                elif self._tx_buffer and isinstance(input_tx_obj, dict) and input_tx_obj.get("text"):
                    self._schedule_tx_flush()

        except asyncio.CancelledError:
            if not self._setup_event.is_set():
                self._setup_failed = True
                self._setup_event.set()
        except Exception as exc:
            self.last_error = f"Receive loop failed: {type(exc).__name__}"
            self.is_connected = False
            if not self._setup_event.is_set():
                self._setup_failed = True
                self._setup_event.set()

    async def close(self) -> None:
        self.is_connected = False
        self._setup_failed = True
        self._setup_event.set()
        self._cancel_tx_flush_timer()
        self.cancel_active_reply()
        if self._recv_task and not self._recv_task.done():
            self._recv_task.cancel()
        if self._ws is not None:
            try:
                await self._ws.close()
            except Exception:
                pass
            self._ws = None
