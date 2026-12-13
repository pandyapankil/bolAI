"""
Twilio Programmable Voice integration:
1. Inbound webhook (POST /twilio/voice):
   Returns TwiML <Connect><Stream url="wss://.../ws/twilio-stream"/></Connect>
   Supports canonical PUBLIC_BASE_URL or forwarded HTTPS headers, plus optional
   Twilio HMAC-SHA1 X-Twilio-Signature validation.
2. Media stream WebSocket (/ws/twilio-stream):
   Receives caller mu-law 8kHz audio packets, converts pure-Python mu-law <-> PCM16
   (Python 3.11-3.14 compatible, zero audioop dependency), applies adaptive
   noise-floor barge-in gating, tracks unique outbound playback marks for
   multi-chunk barge-in (<300ms), starts 5s silence timers only after actual
   prompt completion, waits for goodbye playback (or bounded fallback) before
   closing, and streams outbound mu-law audio via GeminiLiveBridge.
3. Outbound SMS helper:
   Gated behind BOTH TWILIO_CONFIGURED and ENABLE_REAL_SMS (default False so
   receipts remain in the on-screen simulator).
"""
from __future__ import annotations
import asyncio
import base64
from collections import deque
import hashlib
import hmac
import html
import json
import logging
import math
import struct
import time
import urllib.parse
import urllib.request
from typing import Optional
from fastapi import APIRouter, HTTPException, Request, Response, WebSocket, WebSocketDisconnect

from .. import config
from .. import session_manager as sm
from ..runtime.audio_hygiene import InterruptionController, SilenceTimer
from .gemini_live import GeminiLiveBridge

logger = logging.getLogger(__name__)

router = APIRouter()

GOODBYE_PLAYBACK_TIMEOUT_SECONDS: float = 4.0


class AdaptiveNoiseGate:
    """
    Sliding-window minimum-statistics VAD for 8 kHz telephony PCM16 frames.
    Adapts noise_floor from the 25th percentile of recent frames so continuous
    street/traffic rumble (~3000-4000 RMS) does not keep false-triggering
    barge-in or resetting the 5-second silence timer, while speech bursts
    (> 2.1x ambient floor for >= 3 frames, or immediate spike >= 12000 RMS)
    interrupt cleanly.
    """

    def __init__(
        self,
        initial_floor: float = 500.0,
        min_rms: float = 1200.0,
        snr_ratio: float = 2.1,
        required_frames: int = 3,
        spike_rms: float = 12000.0,
        window_size: int = 25,
    ):
        self.noise_floor: float = initial_floor
        self.min_rms: float = min_rms
        self.snr_ratio: float = snr_ratio
        self.required_frames: int = required_frames
        self.spike_rms: float = spike_rms
        self._history: deque[float] = deque(maxlen=window_size)
        self._consecutive_above: int = 0

    def evaluate(self, pcm16_bytes: bytes) -> tuple[bool, float]:
        rms = pcm16_rms(pcm16_bytes)
        self._history.append(rms)
        if len(self._history) >= 5:
            ordered = sorted(self._history)
            self.noise_floor = max(250.0, ordered[len(ordered) // 4])

        if rms >= self.spike_rms:
            self._consecutive_above += 1
            return True, rms

        threshold = max(self.min_rms, self.noise_floor * self.snr_ratio)
        if rms > threshold:
            self._consecutive_above += 1
            if self._consecutive_above >= self.required_frames:
                return True, rms
            return False, rms

        self._consecutive_above = 0
        return False, rms

# ---------------------------------------------------------------------------
# Pure-Python ITU-T G.711 mu-law <-> PCM16 (replaces removed stdlib audioop)
# ---------------------------------------------------------------------------

def _build_mulaw_decode_table() -> tuple[int, ...]:
    table = []
    for byte_val in range(256):
        u = ~byte_val & 0xFF
        sign = u & 0x80
        exponent = (u >> 4) & 0x07
        mantissa = u & 0x0F
        sample = ((mantissa << 3) + 0x84) << exponent
        sample -= 0x84
        table.append(-sample if sign else sample)
    return tuple(table)


_MULAW_TO_PCM16 = _build_mulaw_decode_table()


def _linear_to_mulaw_sample(sample: int) -> int:
    BIAS = 0x84
    CLIP = 32635
    sign = 0x80 if sample < 0 else 0
    if sample < 0:
        sample = -sample
    if sample > CLIP:
        sample = CLIP
    sample += BIAS
    exponent = 7
    mask = 0x4000
    while exponent > 0 and (sample & mask) == 0:
        exponent -= 1
        mask >>= 1
    mantissa = (sample >> (exponent + 3)) & 0x0F
    return (~(sign | (exponent << 4) | mantissa)) & 0xFF


def mulaw_to_pcm16(mulaw_bytes: bytes) -> bytes:
    """Decode 8-bit G.711 mu-law bytes into signed 16-bit little-endian PCM."""
    if not mulaw_bytes:
        return b""
    samples = [_MULAW_TO_PCM16[b] for b in mulaw_bytes]
    return struct.pack(f"<{len(samples)}h", *samples)


def pcm16_to_mulaw(pcm16_bytes: bytes) -> bytes:
    """Encode signed 16-bit little-endian PCM bytes into 8-bit G.711 mu-law."""
    count = len(pcm16_bytes) // 2
    if count == 0:
        return b""
    samples = struct.unpack(f"<{count}h", pcm16_bytes[: count * 2])
    return bytes(_linear_to_mulaw_sample(s) for s in samples)


def downsample_24k_to_8k_pcm16(pcm16_24k: bytes) -> bytes:
    """Simple 3:1 decimation from 24kHz Gemini PCM16 to 8kHz telephony PCM16."""
    count = len(pcm16_24k) // 2
    if count < 3:
        return pcm16_24k
    samples = struct.unpack(f"<{count}h", pcm16_24k[: count * 2])
    decimated = samples[::3]
    return struct.pack(f"<{len(decimated)}h", *decimated)


def upsample_8k_to_16k_pcm16(pcm16_8k: bytes) -> bytes:
    """2:1 linear interpolation from 8kHz telephony PCM16 to 16kHz Gemini Live PCM16."""
    count = len(pcm16_8k) // 2
    if count == 0:
        return b""
    samples = struct.unpack(f"<{count}h", pcm16_8k[: count * 2])
    out: list[int] = []
    for i, s in enumerate(samples):
        nxt = samples[i + 1] if i + 1 < count else s
        out.append(s)
        out.append((s + nxt) // 2)
    return struct.pack(f"<{len(out)}h", *out)


def pcm16_rms(pcm16_bytes: bytes) -> float:
    """Compute RMS energy of signed 16-bit little-endian PCM frames."""
    count = len(pcm16_bytes) // 2
    if count == 0:
        return 0.0
    samples = struct.unpack(f"<{count}h", pcm16_bytes[: count * 2])
    mean_sq = sum(s * s for s in samples) / count
    return math.sqrt(mean_sq)


# ---------------------------------------------------------------------------
# Twilio SMS & Request Signature Verification
# ---------------------------------------------------------------------------

def send_twilio_sms(to_phone: str, body: str) -> bool:
    """
    Send SMS via Twilio REST API ONLY when TWILIO_CONFIGURED and ENABLE_REAL_SMS
    are both True and target phone is valid. Returns False otherwise.
    """
    if not (config.TWILIO_CONFIGURED and config.ENABLE_REAL_SMS):
        return False
    if not to_phone or to_phone in ("unknown", "anonymous"):
        return False
    url = f"https://api.twilio.com/2010-04-01/Accounts/{config.TWILIO_ACCOUNT_SID}/Messages.json"
    data = urllib.parse.urlencode({
        "To": to_phone,
        "From": config.TWILIO_PHONE_NUMBER,
        "Body": body,
    }).encode("utf-8")
    auth = base64.b64encode(
        f"{config.TWILIO_ACCOUNT_SID}:{config.TWILIO_AUTH_TOKEN}".encode("utf-8")
    ).decode("ascii")
    req = urllib.request.Request(
        url,
        data=data,
        headers={
            "Authorization": f"Basic {auth}",
            "Content-Type": "application/x-www-form-urlencoded",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=8) as resp:
            return 200 <= resp.status < 300
    except Exception:
        return False


def compute_twilio_signature(url: str, params: dict[str, str], auth_token: str) -> str:
    """Compute Twilio X-Twilio-Signature (HMAC-SHA1 base64)."""
    s = url + "".join(f"{k}{params[k]}" for k in sorted(params.keys()))
    mac = hmac.new(auth_token.encode("utf-8"), s.encode("utf-8"), hashlib.sha1)
    return base64.b64encode(mac.digest()).decode("ascii")


def verify_twilio_signature(url: str, params: dict[str, str], signature: str, auth_token: str) -> bool:
    if not signature or not auth_token:
        return False
    expected = compute_twilio_signature(url, params, auth_token)
    return hmac.compare_digest(expected, signature.strip())


def _make_stream_token(stream_url: str, ttl_seconds: int = 300) -> str:
    exp = int(time.time()) + ttl_seconds
    payload = f"{stream_url}|{exp}"
    sig = hmac.new(
        config.TWILIO_AUTH_TOKEN.encode("utf-8"),
        payload.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    return f"{exp}.{sig}"


def _resolve_ws_stream_url(websocket: WebSocket) -> str:
    if config.PUBLIC_BASE_URL:
        base = config.PUBLIC_BASE_URL.rstrip("/")
        parsed = urllib.parse.urlparse(base)
        ws_scheme = "wss" if parsed.scheme == "https" else "ws"
        return f"{ws_scheme}://{parsed.netloc}/ws/twilio-stream"
    ws_url = getattr(websocket, "url", None)
    raw_scheme = websocket.headers.get("x-forwarded-proto") or (ws_url.scheme if ws_url else "ws")
    proto = "wss" if str(raw_scheme).split(",")[0].strip().lower() in ("https", "wss") else "ws"
    host = websocket.headers.get("x-forwarded-host") or websocket.headers.get("host", "")
    path = ws_url.path if ws_url else "/ws/twilio-stream"
    return f"{proto}://{host}{path}" if host else ""


def _verify_stream_token(token: str, stream_url: str = "") -> bool:
    if not token or "." not in token or not config.TWILIO_AUTH_TOKEN or not stream_url:
        return False
    try:
        exp_str, sig = token.split(".", 1)
        exp = int(exp_str)
    except ValueError:
        return False
    if time.time() > exp:
        return False
    payload = f"{stream_url}|{exp}"
    expected = hmac.new(
        config.TWILIO_AUTH_TOKEN.encode("utf-8"),
        payload.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    return hmac.compare_digest(expected, sig)


def _resolve_public_urls(request: Request) -> tuple[str, str]:
    """Return (http_webhook_url, ws_stream_url)."""
    if config.PUBLIC_BASE_URL:
        base = config.PUBLIC_BASE_URL.rstrip("/")
        parsed = urllib.parse.urlparse(base)
        ws_scheme = "wss" if parsed.scheme == "https" else "ws"
        http_url = f"{base}{request.url.path}"
        ws_url = f"{ws_scheme}://{parsed.netloc}/ws/twilio-stream"
        return http_url, ws_url

    host = request.headers.get("x-forwarded-host") or request.headers.get("host", "localhost:3000")
    proto = (request.headers.get("x-forwarded-proto") or request.url.scheme).split(",")[0].strip().lower()
    ws_proto = "wss" if proto == "https" else "ws"
    return f"{proto}://{host}{request.url.path}", f"{ws_proto}://{host}/ws/twilio-stream"


@router.post("/twilio/voice")
async def twilio_inbound_voice(request: Request):
    """
    Twilio calls this webhook on incoming calls.
    Returns TwiML directing caller audio into the WebSocket media stream.
    """
    http_url, raw_stream_url = _resolve_public_urls(request)

    form_params: dict[str, str] = {}
    try:
        form = await request.form()
        form_params = {str(k): str(v) for k, v in form.items()}
    except Exception:
        pass

    if config.TWILIO_VALIDATE_SIGNATURE:
        if not config.TWILIO_AUTH_TOKEN:
            raise HTTPException(status_code=503, detail="TWILIO_AUTH_TOKEN missing for signature validation")
        sig = request.headers.get("x-twilio-signature", "")
        if not verify_twilio_signature(http_url, form_params, sig, config.TWILIO_AUTH_TOKEN):
            raise HTTPException(status_code=403, detail="Invalid Twilio signature")

    caller_from = form_params.get("From", "").strip()
    stream_url = html.escape(raw_stream_url)
    from_param = f'\n            <Parameter name="from" value="{html.escape(caller_from)}" />' if caller_from else ""
    token_param = ""
    if config.TWILIO_VALIDATE_SIGNATURE and config.TWILIO_AUTH_TOKEN:
        tok = _make_stream_token(raw_stream_url)
        token_param = f'\n            <Parameter name="stream_token" value="{html.escape(tok)}" />'

    twiml = f"""<?xml version="1.0" encoding="UTF-8"?>
<Response>
    <Connect>
        <Stream url="{stream_url}">
            <Parameter name="source" value="bolai-voice" />{from_param}{token_param}
        </Stream>
    </Connect>
</Response>"""
    return Response(content=twiml, media_type="application/xml")


@router.websocket("/ws/twilio-stream")
async def twilio_stream_ws(websocket: WebSocket):
    """
    WebSocket endpoint for Twilio Media Streams.
    Handles 'start', 'media', 'mark', 'stop' events with unique per-chunk marks,
    adaptive noise-floor barge-in (<300ms), post-playback 5s silence timer,
    and bounded goodbye playback completion before closing.
    """
    if config.TWILIO_VALIDATE_SIGNATURE:
        sig = websocket.headers.get("x-twilio-signature", "")
        token_qs = websocket.query_params.get("token", "")
        if sig and config.TWILIO_AUTH_TOKEN:
            ws_scheme = websocket.headers.get("x-forwarded-proto", websocket.url.scheme)
            proto = "https" if ws_scheme in ("https", "wss") else "http"
            host = websocket.headers.get("x-forwarded-host") or websocket.headers.get("host", "")
            check_url = f"{proto}://{host}{websocket.url.path}"
            if not verify_twilio_signature(check_url, {}, sig, config.TWILIO_AUTH_TOKEN):
                await websocket.close(code=1008)
                return
        elif token_qs and not _verify_stream_token(token_qs, _resolve_ws_stream_url(websocket)):
            await websocket.close(code=1008)
            return

    await websocket.accept()
    stream_sid: Optional[str] = None
    caller_phone: str = "unknown"
    session_id: Optional[str] = None
    interruption = InterruptionController()
    noise_gate = AdaptiveNoiseGate()
    silence_timer: Optional[SilenceTimer] = None
    bridge: Optional[GeminiLiveBridge] = None

    # Playback buffer & mark tracking
    pending_marks: dict[str, int] = {}
    cleared_marks: set[str] = set()
    playback_gen: int = 1
    mark_seq: int = 0
    awaiting_goodbye: bool = False
    goodbye_done_event = asyncio.Event()
    goodbye_task: Optional[asyncio.Task] = None

    def _finish_playback_if_idle():
        nonlocal awaiting_goodbye
        if pending_marks:
            return
        if bridge and getattr(bridge, "_active_reply_id", None) is not None:
            return
        interruption.finish_playback()
        if awaiting_goodbye:
            goodbye_done_event.set()
        elif silence_timer and session_id:
            silence_timer.start()

    async def clear_twilio_buffer():
        nonlocal playback_gen
        playback_gen += 1
        for m_name in list(pending_marks.keys()):
            cleared_marks.add(m_name)
        pending_marks.clear()
        if bridge:
            bridge.cancel_active_reply()
        if stream_sid:
            await websocket.send_json({
                "event": "clear",
                "streamSid": stream_sid,
            })

    async def send_twilio_audio(pcm_24k: bytes):
        nonlocal mark_seq
        if not stream_sid or not pcm_24k:
            return
        interruption.start_playback()
        pcm_8k = downsample_24k_to_8k_pcm16(pcm_24k)
        mulaw = pcm16_to_mulaw(pcm_8k)
        mark_seq += 1
        mark_name = f"pb_{playback_gen}_{mark_seq}"
        pending_marks[mark_name] = playback_gen
        await websocket.send_json({
            "event": "media",
            "streamSid": stream_sid,
            "media": {"payload": base64.b64encode(mulaw).decode("ascii")},
        })
        await websocket.send_json({
            "event": "mark",
            "streamSid": stream_sid,
            "mark": {"name": mark_name},
        })

    async def on_turn_result(result):
        sm._persist_result(result)
        if result.sms and config.TWILIO_CONFIGURED and config.ENABLE_REAL_SMS:
            send_twilio_sms(result.session.caller_phone, result.sms)
        if result.call_ended and session_id:
            sm._end_session(session_id)

    async def _finalize_goodbye_and_close():
        try:
            await asyncio.wait_for(
                goodbye_done_event.wait(),
                timeout=GOODBYE_PLAYBACK_TIMEOUT_SECONDS,
            )
        except asyncio.TimeoutError:
            pass
        if bridge:
            await bridge.close()
        try:
            await websocket.close()
        except Exception:
            pass

    async def on_silence_timeout():
        nonlocal awaiting_goodbye, goodbye_task
        if not session_id:
            return
        res = sm.process_silence(session_id)
        if not res:
            return
        if res.call_ended:
            awaiting_goodbye = True
            goodbye_done_event.clear()
            await clear_twilio_buffer()
            if bridge and bridge.is_connected:
                interruption.start_playback()
                await bridge.speak_text(res.reply)
            goodbye_task = asyncio.create_task(_finalize_goodbye_and_close())
            return

        if bridge and bridge.is_connected:
            interruption.start_playback()
            await bridge.speak_text(res.reply)
        elif silence_timer:
            silence_timer.start()

    interruption.on_stop_callback = clear_twilio_buffer
    silence_timer = SilenceTimer(timeout_seconds=5.0, on_timeout=on_silence_timeout)

    try:
        while True:
            msg_text = await websocket.receive_text()
            data = json.loads(msg_text)
            event = data.get("event")

            if event == "start":
                start_meta = data.get("start", {})
                stream_sid = start_meta.get("streamSid")
                custom_params = start_meta.get("customParameters", {})

                if config.TWILIO_VALIDATE_SIGNATURE and not websocket.headers.get("x-twilio-signature"):
                    tok = custom_params.get("stream_token") or websocket.query_params.get("token", "")
                    if not _verify_stream_token(str(tok), _resolve_ws_stream_url(websocket)):
                        await websocket.close(code=1008)
                        break

                caller_from = (custom_params.get("from") or start_meta.get("from") or "").strip()
                caller_phone = caller_from or "unknown"

                session, reply, _ = sm.get_or_start_session(caller_phone)
                session_id = session.session_id

                bridge = GeminiLiveBridge(
                    session,
                    sm._engine,
                    on_audio_out=send_twilio_audio,
                    on_turn_result=on_turn_result,
                )
                bridge.on_reply_complete = _finish_playback_if_idle
                connected = await bridge.connect()
                if not connected:
                    logger.warning("Closing Twilio stream %s: %s", stream_sid, bridge.last_error)
                    await websocket.close(code=1011)
                    break

                interruption.start_playback()
                await bridge.speak_text(reply)

            elif event == "media":
                payload_b64 = data.get("media", {}).get("payload")
                if payload_b64:
                    raw_mulaw = base64.b64decode(payload_b64)
                    pcm16 = mulaw_to_pcm16(raw_mulaw)
                    is_speech, _rms = noise_gate.evaluate(pcm16)
                    if is_speech:
                        if silence_timer:
                            silence_timer.cancel()
                        if interruption.is_playing:
                            await interruption.interrupt()
                    if bridge and bridge.is_connected and not awaiting_goodbye:
                        await bridge.send_audio_chunk(upsample_8k_to_16k_pcm16(pcm16), sample_rate=16000)

            elif event == "mark":
                mark_name = str(data.get("mark", {}).get("name") or "")
                if mark_name in cleared_marks:
                    cleared_marks.discard(mark_name)
                    continue
                if mark_name in pending_marks:
                    pending_marks.pop(mark_name, None)
                    _finish_playback_if_idle()
                elif not pending_marks and not interruption.is_playing:
                    # Stale or unknown mark after buffer clear; ignore safely.
                    continue

            elif event == "dtmf":
                digit = str(data.get("dtmf", {}).get("digit") or "").strip()
                if digit and session_id and not awaiting_goodbye:
                    if silence_timer:
                        silence_timer.cancel()
                    if interruption.is_playing:
                        await interruption.interrupt()
                    if bridge:
                        res = await bridge.handle_transcription(digit, confidence=1.0)
                    else:
                        res = sm.process_turn(session_id, digit, confidence=1.0, input_source="dtmf")
                    if res:
                        if res.call_ended:
                            awaiting_goodbye = True
                            goodbye_done_event.clear()
                            await clear_twilio_buffer()
                            if bridge and bridge.is_connected:
                                interruption.start_playback()
                                await bridge.speak_text(res.reply)
                            goodbye_task = asyncio.create_task(_finalize_goodbye_and_close())
                        elif bridge and bridge.is_connected:
                            interruption.start_playback()
                            await bridge.speak_text(res.reply)
                        elif silence_timer:
                            silence_timer.start()

            elif event == "stop":
                if silence_timer:
                    silence_timer.cancel()
                if goodbye_task and not goodbye_task.done():
                    goodbye_task.cancel()
                if bridge:
                    await bridge.close()
                if session_id:
                    sm.process_drop(session_id)
                break

    except WebSocketDisconnect:
        if silence_timer:
            silence_timer.cancel()
        if goodbye_task and not goodbye_task.done():
            goodbye_task.cancel()
        if bridge:
            await bridge.close()
        if session_id:
            sm.process_drop(session_id)
    except Exception:
        if silence_timer:
            silence_timer.cancel()
        if goodbye_task and not goodbye_task.done():
            goodbye_task.cancel()
        if bridge:
            await bridge.close()
        if session_id:
            sm.process_drop(session_id)
