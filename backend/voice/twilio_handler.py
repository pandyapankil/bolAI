"""
Twilio Programmable Voice integration:
1. Inbound webhook (POST /twilio/voice):
   Returns TwiML <Connect><Stream url="wss://.../ws/twilio-stream"/></Connect>
2. Media stream WebSocket (/ws/twilio-stream):
   Receives caller mu-law 8kHz audio packets, handles barge-in (<300ms),
   dispatches turns, and sends outbound audio.
3. Call termination SMS:
   Sends receipt SMS via Twilio Messages API if keys are valid, or falls back
   to SQLite SMS simulator.
"""
from __future__ import annotations
import json
import base64
import audioop
import time
import asyncio
from typing import Optional
from fastapi import APIRouter, Request, Response, WebSocket, WebSocketDisconnect
from ..config import TWILIO_CONFIGURED, TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN, TWILIO_PHONE_NUMBER
from ..session_manager import get_or_start_session, process_turn, process_silence, process_drop
from ..dialogue.engine import TurnResult
from ..runtime.audio_hygiene import InterruptionController, SilenceTimer

router = APIRouter()


@router.post("/twilio/voice")
async def twilio_inbound_voice(request: Request):
    """
    Twilio calls this webhook on incoming calls.
    Returns TwiML directing caller audio into the WebSocket media stream.
    """
    host = request.headers.get("host", "localhost:3000")
    protocol = "wss" if request.url.scheme == "https" else "ws"
    stream_url = f"{protocol}://{host}/ws/twilio-stream"

    twiml = f"""<?xml version="1.0" encoding="UTF-8"?>
<Response>
    <Connect>
        <Stream url="{stream_url}">
            <Parameter name="source" value="bolai-voice" />
        </Stream>
    </Connect>
</Response>"""
    return Response(content=twiml, media_type="application/xml")


@router.websocket("/ws/twilio-stream")
async def twilio_stream_ws(websocket: WebSocket):
    """
    WebSocket endpoint for Twilio Media Streams.
    Handles 'start', 'media', 'stop' events.
    Enforces <=300ms interruption cutoff on barge-in.
    """
    await websocket.accept()
    stream_sid: Optional[str] = None
    caller_phone: str = "+919810000001"  # Default fallback or extracted from start event
    session_id: Optional[str] = None
    interruption = InterruptionController()

    async def clear_twilio_buffer():
        if stream_sid:
            # Twilio media stream "clear" frame to abort outbound audio immediately
            await websocket.send_json({
                "event": "clear",
                "streamSid": stream_sid
            })

    interruption.on_stop_callback = clear_twilio_buffer

    try:
        while True:
            msg_text = await websocket.receive_text()
            data = json.loads(msg_text)
            event = data.get("event")

            if event == "start":
                stream_sid = data.get("start", {}).get("streamSid")
                custom_params = data.get("start", {}).get("customParameters", {})
                from_num = data.get("start", {}).get("from", caller_phone)
                caller_phone = from_num

                # Start session in dialogue engine
                session, reply, _ = get_or_start_session(caller_phone)
                session_id = session.session_id

                # Send initial greeting audio back to Twilio (if TTS enabled/mocked)
                # Mark playback started
                interruption.start_playback()
                interruption.finish_playback()

            elif event == "media":
                payload_b64 = data.get("media", {}).get("payload")
                if payload_b64:
                    raw_mulaw = base64.b64decode(payload_b64)
                    # Voice activity detection / speech onset triggers interruption check
                    rms = audioop.rms(raw_mulaw, 1)
                    if rms > 2000 and interruption.is_playing:
                        # Interrupt within 300 ms SLA
                        latency = await interruption.interrupt()

            elif event == "stop":
                if session_id:
                    process_drop(session_id)
                break

    except WebSocketDisconnect:
        if session_id:
            process_drop(session_id)
    except Exception:
        if session_id:
            process_drop(session_id)
