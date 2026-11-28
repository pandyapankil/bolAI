"""
Twilio Programmable Voice integration:
1. Inbound webhook (POST /twilio/voice):
   Returns TwiML <Connect><Stream url="wss://.../ws/twilio-stream"/></Connect>
2. Media stream WebSocket (/ws/twilio-stream):
   Receives caller mu-law 8kHz audio packets, converts pure-Python mu-law <-> PCM16
   (Python 3.11–3.14 compatible, zero audioop dependency), detects barge-in (<300ms),
   tracks 5s silence timers, forwards audio to GeminiLiveBridge, and streams
   outbound mu-law audio back to Twilio.
3. Outbound SMS helper:
   Sends receipt SMS via Twilio REST Messages API when keys are configured.
"""
from __future__ import annotations
import json
import base64
import math
import struct
import urllib.parse
import html
import urllib.request
from typing import Optional
from fastapi import APIRouter, Request, Response, WebSocket, WebSocketDisconnect

from ..config import TWILIO_CONFIGURED, TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN, TWILIO_PHONE_NUMBER
from .. import session_manager as sm
from ..runtime.audio_hygiene import InterruptionController, SilenceTimer
from .gemini_live import GeminiLiveBridge

router = APIRouter()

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


def pcm16_rms(pcm16_bytes: bytes) -> float:
    """Compute RMS energy of signed 16-bit little-endian PCM frames."""
    count = len(pcm16_bytes) // 2
    if count == 0:
        return 0.0
    samples = struct.unpack(f"<{count}h", pcm16_bytes[: count * 2])
    mean_sq = sum(s * s for s in samples) / count
    return math.sqrt(mean_sq)


def send_twilio_sms(to_phone: str, body: str) -> bool:
    """Send SMS via Twilio REST API when configured; returns False if skipped/failed."""
    if not TWILIO_CONFIGURED:
        return False
    url = f"https://api.twilio.com/2010-04-01/Accounts/{TWILIO_ACCOUNT_SID}/Messages.json"
    data = urllib.parse.urlencode({
        "To": to_phone,
        "From": TWILIO_PHONE_NUMBER,
        "Body": body,
    }).encode("utf-8")
    auth = base64.b64encode(f"{TWILIO_ACCOUNT_SID}:{TWILIO_AUTH_TOKEN}".encode("utf-8")).decode("ascii")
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


@router.post("/twilio/voice")
async def twilio_inbound_voice(request: Request):
    """
    Twilio calls this webhook on incoming calls.
    Returns TwiML directing caller audio into the WebSocket media stream.
    """
    host = request.headers.get("x-forwarded-host") or request.headers.get("host", "localhost:3000")
    proto = (request.headers.get("x-forwarded-proto") or request.url.scheme).split(",")[0].strip().lower()
    protocol = "wss" if proto == "https" else "ws"
    stream_url = html.escape(f"{protocol}://{host}/ws/twilio-stream")

    caller_from = ""
    try:
        form = await request.form()
        caller_from = str(form.get("From") or "").strip()
    except Exception:
        pass
    from_param = f'\n            <Parameter name="from" value="{html.escape(caller_from)}" />' if caller_from else ""

    twiml = f"""<?xml version="1.0" encoding="UTF-8"?>
<Response>
    <Connect>
        <Stream url="{stream_url}">
            <Parameter name="source" value="bolai-voice" />{from_param}
        </Stream>
    </Connect>
</Response>"""
    return Response(content=twiml, media_type="application/xml")


@router.websocket("/ws/twilio-stream")
async def twilio_stream_ws(websocket: WebSocket):
    """
    WebSocket endpoint for Twilio Media Streams.
    Handles 'start', 'media', 'stop' events, <=300ms barge-in, 5s silence timer,
    and outbound audio frames via GeminiLiveBridge.
    """
    await websocket.accept()
    stream_sid: Optional[str] = None
    caller_phone: str = "+919810000001"
    session_id: Optional[str] = None
    interruption = InterruptionController()
    silence_timer: Optional[SilenceTimer] = None
    bridge: Optional[GeminiLiveBridge] = None

    async def clear_twilio_buffer():
        if stream_sid:
            await websocket.send_json({
                "event": "clear",
                "streamSid": stream_sid,
            })

    async def send_twilio_audio(pcm_24k: bytes):
        if not stream_sid or not pcm_24k:
            return
        interruption.start_playback()
        pcm_8k = downsample_24k_to_8k_pcm16(pcm_24k)
        mulaw = pcm16_to_mulaw(pcm_8k)
        await websocket.send_json({
            "event": "media",
            "streamSid": stream_sid,
            "media": {"payload": base64.b64encode(mulaw).decode("ascii")},
        })
        await websocket.send_json({
            "event": "mark",
            "streamSid": stream_sid,
            "mark": {"name": "playback_done"},
        })

    async def on_turn_result(result):
        sm._persist_result(result)
        if result.sms and TWILIO_CONFIGURED:
            send_twilio_sms(result.session.caller_phone, result.sms)
        if result.call_ended and session_id:
            sm._end_session(session_id)

    async def on_silence_timeout():
        if not session_id:
            return
        res = sm.process_silence(session_id)
        if not res:
            return
        if bridge and bridge.is_connected:
            await bridge.speak_text(res.reply)
        if res.call_ended:
            await clear_twilio_buffer()
            await websocket.close()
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
                caller_phone = custom_params.get("from") or start_meta.get("from") or caller_phone

                session, reply, _ = sm.get_or_start_session(caller_phone)
                session_id = session.session_id

                bridge = GeminiLiveBridge(
                    session,
                    sm._engine,
                    on_audio_out=send_twilio_audio,
                    on_turn_result=on_turn_result,
                )
                if await bridge.connect():
                    interruption.start_playback()
                    await bridge.speak_text(reply)
                    interruption.finish_playback()
                silence_timer.start()

            elif event == "media":
                payload_b64 = data.get("media", {}).get("payload")
                if payload_b64:
                    raw_mulaw = base64.b64decode(payload_b64)
                    pcm16 = mulaw_to_pcm16(raw_mulaw)
                    rms = pcm16_rms(pcm16)
                    if rms > 1200:
                        if silence_timer:
                            silence_timer.cancel()
                        if interruption.is_playing:
                            await interruption.interrupt()
                    if bridge and bridge.is_connected:
                        await bridge.send_audio_chunk(pcm16, sample_rate=8000)

            elif event == "mark":
                interruption.finish_playback()
                if silence_timer:
                    silence_timer.start()

            elif event == "stop":
                if silence_timer:
                    silence_timer.cancel()
                if bridge:
                    await bridge.close()
                if session_id:
                    sm.process_drop(session_id)
                break

    except WebSocketDisconnect:
        if silence_timer:
            silence_timer.cancel()
        if bridge:
            await bridge.close()
        if session_id:
            sm.process_drop(session_id)
    except Exception:
        if silence_timer:
            silence_timer.cancel()
        if bridge:
            await bridge.close()
        if session_id:
            sm.process_drop(session_id)
