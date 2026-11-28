"""
Gemini Voice integration:
- REST ASR (`transcribe_audio_detailed` / `transcribe_audio_with_gemini`)
- REST TTS (`synthesize_speech_with_gemini` -> WAV audio bytes)
- WebSocket Live Bidi bridge (`GeminiLiveBridge`)
ONLY active when GEMINI_API_KEY is non-empty.

Key Architecture Rule:
Gemini performs ASR / TTS / audio handling, while ALL dialogue transitions,
confirmations, slot validation, and receipts are strictly routed through the
pure-Python DialogueEngine.
"""
from __future__ import annotations
import asyncio
import base64
import json
import struct
import urllib.error
import urllib.request
from typing import Optional, Callable, Awaitable

from ..config import (
    GEMINI_API_KEY,
    GEMINI_CONFIGURED,
    GEMINI_MODEL,
    GEMINI_TTS_MODEL,
    GEMINI_LIVE_MODEL,
)
from ..dialogue.engine import DialogueEngine, TurnResult
from ..dialogue.models import DialogueSession

try:
    import websockets  # type: ignore
except ImportError:  # pragma: no cover
    websockets = None

GEMINI_LIVE_WS_URL = (
    "wss://generativelanguage.googleapis.com/ws/"
    "google.ai.generativelanguage.v1beta.GenerativeService.BidiGenerateContent"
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
    except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError, json.JSONDecodeError):
        return None


async def transcribe_audio_detailed(
    audio_bytes: bytes,
    mime_type: str = "audio/webm",
    language_hint: str = "hi",
) -> Optional[dict]:
    """
    Key-gated Gemini REST audio transcription returning:
    {"text": str, "confidence": float, "is_obscured": bool}.
    Returns None when GEMINI_API_KEY is unset or transcription fails.
    """
    if not GEMINI_CONFIGURED or not GEMINI_API_KEY.strip() or not audio_bytes:
        return None

    clean_mime = mime_type.split(";")[0].strip() or "audio/webm"
    lang_label = {"ta": "Tamil", "hinglish": "Hinglish/Hindi", "hi": "Hindi"}.get(
        language_hint, "Hindi, Hinglish, or Tamil"
    )
    prompt = (
        f"Listen to this caller audio carefully (likely {lang_label} or English, possibly with traffic/TV noise). "
        f"Transcribe Hindi/Hinglish in clean Roman script (e.g. 'Auto book karna hai', 'Mandir', 'haan', 'nahi') "
        f"and Tamil speech in Tamil script (e.g. 'தமிழில் பேசுங்கள்', 'ஆம்'). "
        f"Return strict JSON with keys: "
        f'"text" (verbatim transcription; use "..." if unintelligible), '
        f'"confidence" (float 0.0 to 1.0 reflecting speech clarity), '
        f'"is_obscured" (boolean true if heavy noise, silence, or cut-off speech obscures words).'
    )
    payload = {
        "contents": [
            {
                "parts": [
                    {"text": prompt},
                    {
                        "inline_data": {
                            "mime_type": clean_mime,
                            "data": base64.b64encode(audio_bytes).decode("ascii"),
                        }
                    },
                ]
            }
        ],
        "generationConfig": {
            "temperature": 0.0,
            "responseMimeType": "application/json",
        },
    }

    def _call() -> Optional[dict]:
        for model in dict.fromkeys((GEMINI_MODEL, "gemini-flash-lite-latest", "gemini-3.1-flash-lite")):
            body = _post_gemini_json(model, payload, timeout=15)
            if not body:
                continue
            candidates = body.get("candidates", [])
            if not candidates:
                continue
            parts = candidates[0].get("content", {}).get("parts", [])
            raw = " ".join(p.get("text", "") for p in parts).strip()
            if not raw:
                continue
            try:
                parsed = json.loads(raw)
                text = str(parsed.get("text", "")).strip()
                conf = float(parsed.get("confidence", 0.9))
                obscured = bool(parsed.get("is_obscured", False))
                if text:
                    return {
                        "text": text,
                        "confidence": max(0.0, min(1.0, conf)),
                        "is_obscured": obscured,
                    }
            except (ValueError, TypeError):
                return {"text": raw, "confidence": 0.85, "is_obscured": False}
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

    lang_note = {
        "ta": "Speak clearly and respectfully in natural Tamil.",
        "hinglish": "Speak crisply and clearly in Hinglish.",
        "hi": "Speak warmly and respectfully in natural Hindi.",
    }.get(language_hint, "Speak naturally and clearly.")

    voice_name = {"ta": "Kore", "hinglish": "Puck", "hi": "Aoede"}.get(language_hint, "Aoede")
    payload = {
        "contents": [{"parts": [{"text": text.strip()}]}],
        "generationConfig": {
            "responseModalities": ["AUDIO"],
            "speechConfig": {
                "voiceConfig": {
                    "prebuiltVoiceConfig": {"voiceName": voice_name}
                }
            },
        },
    }

    def _call() -> Optional[bytes]:
        for tts_model in dict.fromkeys((GEMINI_TTS_MODEL, "gemini-3.8-flash-tts")):
            body = _post_gemini_json(tts_model, payload, timeout=20)
            if not body:
                continue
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

    return await asyncio.to_thread(_call)


class GeminiLiveBridge:
    def __init__(
        self,
        session: DialogueSession,
        engine: DialogueEngine,
        on_audio_out: Optional[Callable[[bytes], Awaitable[None]]] = None,
        on_turn_result: Optional[Callable[[TurnResult], Awaitable[None]]] = None,
    ):
        self.session = session
        self.engine = engine
        self.on_audio_out = on_audio_out
        self.on_turn_result = on_turn_result
        self.is_connected = False
        self._ws = None
        self._recv_task: Optional[asyncio.Task] = None
        self._tx_buffer: list[str] = []

    @classmethod
    def is_available(cls) -> bool:
        return GEMINI_CONFIGURED and bool(GEMINI_API_KEY.strip())

    async def connect(self) -> bool:
        """
        Connects to Gemini Multimodal Live API via WebSocket if key & websockets exist.
        Remains gracefully inactive when keys are absent.
        """
        if not self.is_available() or websockets is None:
            return False

        ws_url = f"{GEMINI_LIVE_WS_URL}?key={GEMINI_API_KEY}"
        try:
            self._ws = await websockets.connect(ws_url, max_size=None)
            setup_msg = {
                "setup": {
                    "model": GEMINI_LIVE_MODEL,
                    "generationConfig": {
                        "responseModalities": ["AUDIO"],
                    },
                    "inputAudioTranscription": {},
                    "systemInstruction": {
                        "parts": [
                            {
                                "text": (
                                    "You are the speech I/O layer for BolAI. "
                                    "Repeat exact provided prompts verbatim in Hindi, Hinglish, or Tamil. "
                                    "Do not invent fares, landmarks, or bookings."
                                )
                            }
                        ]
                    },
                }
            }
            await self._ws.send(json.dumps(setup_msg))
            self.is_connected = True
            self._recv_task = asyncio.create_task(self._receive_loop())
            return True
        except Exception:
            self.is_connected = False
            self._ws = None
            return False

    async def send_audio_chunk(self, pcm16_bytes: bytes, sample_rate: int = 16000) -> None:
        """Streams caller PCM16 audio chunk into Gemini Live session."""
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
        except Exception:
            self.is_connected = False

    async def speak_text(self, text: str) -> None:
        """Ask Gemini Live to speak an exact DialogueEngine prompt aloud."""
        if not self.is_connected or self._ws is None or not text.strip():
            return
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
        except Exception:
            self.is_connected = False

    async def handle_transcription(self, recognized_text: str, confidence: float = 0.9) -> TurnResult:
        """
        Routes recognized speech into DialogueEngine to keep the state machine
        as the single source of truth.
        """
        result = self.engine.process_turn(self.session, recognized_text, confidence=confidence)
        if self.on_turn_result:
            await self.on_turn_result(result)
        return result

    async def _receive_loop(self) -> None:
        if self._ws is None:
            return
        try:
            async for raw in self._ws:
                data = json.loads(raw)
                server_content = data.get("serverContent", {})
                input_tx = server_content.get("inputTranscription", {}).get("text")
                if input_tx:
                    self._tx_buffer.append(input_tx)
                if server_content.get("turnComplete") and self._tx_buffer:
                    combined = " ".join(self._tx_buffer).strip()
                    self._tx_buffer.clear()
                    if combined:
                        turn_res = await self.handle_transcription(combined)
                        await self.speak_text(turn_res.reply)
                model_turn = server_content.get("modelTurn", {})
                for part in model_turn.get("parts", []):
                    inline = part.get("inlineData", {})
                    if inline.get("data") and self.on_audio_out:
                        await self.on_audio_out(base64.b64decode(inline["data"]))
        except asyncio.CancelledError:
            pass
        except Exception:
            self.is_connected = False

    async def close(self) -> None:
        self.is_connected = False
        if self._recv_task and not self._recv_task.done():
            self._recv_task.cancel()
        if self._ws is not None:
            try:
                await self._ws.close()
            except Exception:
                pass
            self._ws = None
