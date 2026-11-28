"""
FastAPI application — HTTP JSON API + WebSocket text/voice sim + Twilio voice + static SPA mount.
"""
from __future__ import annotations
import os
import json
import time
from typing import Optional

from fastapi import FastAPI, WebSocket, WebSocketDisconnect, HTTPException, UploadFile, File, Form
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel

from .config import GEMINI_CONFIGURED, TWILIO_CONFIGURED, MODE, BANNER_TEXT
from . import db
from . import session_manager as sm
from .dialogue.fixtures_loader import all_callers
from .voice.twilio_handler import router as twilio_router, send_twilio_sms
from .voice.gemini_live import transcribe_audio_detailed, synthesize_speech_with_gemini

# ---------------------------------------------------------------------------
# App setup
# ---------------------------------------------------------------------------

app = FastAPI(title="BolAI Voice Agent", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(twilio_router)

FRONTEND_DIR = os.path.join(os.path.dirname(__file__), "../frontend/dist")


@app.on_event("startup")
async def startup():
    db.init_db()


# ---------------------------------------------------------------------------
# API routes
# ---------------------------------------------------------------------------

@app.get("/api/status")
def api_status():
    return {
        "gemini_configured": GEMINI_CONFIGURED,
        "twilio_configured": TWILIO_CONFIGURED,
        "mode": MODE,
        "banner_text": BANNER_TEXT,
        "callers": [
            {"name": c.name, "phone": c.phone, "language": c.lang_code}
            for c in all_callers()
        ],
    }


@app.get("/api/dashboard")
def api_dashboard():
    data = db.get_dashboard_data()
    data["active_sessions"] = sm.get_all_sessions()
    return data


class StartCallRequest(BaseModel):
    phone: str
    caller_name: Optional[str] = None


@app.post("/api/sim/start")
def api_sim_start(req: StartCallRequest):
    session, reply, dropped = sm.get_or_start_session(
        req.phone,
        caller_name=req.caller_name,
    )
    return {
        "session_id": session.session_id,
        "reply": reply,
        "session": session.to_dict(),
        "is_redial": dropped is not None,
    }


class TurnRequest(BaseModel):
    session_id: str
    text: str
    confidence: Optional[float] = None
    is_obscured: bool = False


@app.post("/api/sim/turn")
def api_sim_turn(req: TurnRequest):
    result = sm.process_turn(
        req.session_id,
        req.text,
        confidence=req.confidence,
        is_obscured=req.is_obscured,
    )
    if result is None:
        raise HTTPException(status_code=404, detail="Session not found")
    if result.sms and TWILIO_CONFIGURED:
        send_twilio_sms(result.session.caller_phone, result.sms)
    return {
        "reply": result.reply,
        "session": result.session.to_dict(),
        "receipt": result.receipt,
        "sms": result.sms,
        "ration_draft": result.ration_draft,
        "call_ended": result.call_ended,
    }


@app.post("/api/voice/transcribe")
async def api_voice_transcribe(
    audio: UploadFile = File(...),
    language: str = Form("hi"),
):
    """
    Key-gated Gemini audio transcription fallback for browser MediaRecorder.
    Browser Web Speech API handles zero-key voice directly on the client.
    """
    if not GEMINI_CONFIGURED:
        raise HTTPException(
            status_code=503,
            detail="GEMINI_API_KEY not configured — use browser speech recognition or set GEMINI_API_KEY",
        )
    audio_bytes = await audio.read()
    res = await transcribe_audio_detailed(
        audio_bytes,
        mime_type=audio.content_type or "audio/webm",
        language_hint=language,
    )
    if not res or not res.get("text"):
        raise HTTPException(status_code=422, detail="Could not transcribe audio")
    return res


class SpeakRequest(BaseModel):
    text: str
    language: str = "hi"


@app.post("/api/voice/speak")
async def api_voice_speak(req: SpeakRequest):
    """Key-gated Gemini native audio TTS endpoint returning WAV audio bytes."""
    if not GEMINI_CONFIGURED:
        raise HTTPException(
            status_code=503,
            detail="GEMINI_API_KEY not configured — use browser speech synthesis or set GEMINI_API_KEY",
        )
    wav_bytes = await synthesize_speech_with_gemini(req.text, language_hint=req.language)
    if not wav_bytes:
        raise HTTPException(status_code=502, detail="Gemini TTS failed")
    return Response(content=wav_bytes, media_type="audio/wav")


class SessionRequest(BaseModel):
    session_id: str


@app.post("/api/sim/silence")
def api_sim_silence(req: SessionRequest):
    result = sm.process_silence(req.session_id)
    if result is None:
        raise HTTPException(status_code=404, detail="Session not found")
    return {
        "reply": result.reply,
        "session": result.session.to_dict(),
        "call_ended": result.call_ended,
        "callback_record": result.callback_record,
    }


@app.post("/api/sim/drop")
def api_sim_drop(req: SessionRequest):
    result = sm.process_drop(req.session_id)
    if result is None:
        raise HTTPException(status_code=404, detail="Session not found")
    return {
        "reply": result.reply,
        "session": result.session.to_dict(),
        "call_ended": result.call_ended,
    }


@app.post("/api/sim/interrupt")
def api_sim_interrupt(req: SessionRequest):
    result = sm.process_interrupt(req.session_id)
    if result is None:
        raise HTTPException(status_code=404, detail="Session not found")
    return {"reply": result.reply, "session": result.session.to_dict()}


@app.post("/api/reset")
def api_reset():
    db.reset_demo_data()
    for sid in list(sm._active_sessions.keys()):
        sm._end_session(sid)
    return {"status": "reset"}


# ---------------------------------------------------------------------------
# WebSocket text/voice sim (with server-side 5s silence timer)
# ---------------------------------------------------------------------------

@app.websocket("/ws/sim/{session_id}")
async def ws_sim(websocket: WebSocket, session_id: str):
    await websocket.accept()

    async def on_ws_silence(result):
        try:
            await websocket.send_json({
                "event": "silence_result",
                "reply": result.reply,
                "session": result.session.to_dict(),
                "call_ended": result.call_ended,
                "callback_record": result.callback_record,
            })
        except Exception:
            pass

    try:
        while True:
            data = await websocket.receive_text()
            msg = json.loads(data)
            event = msg.get("event")

            if event == "turn":
                result = sm.process_turn(
                    session_id,
                    msg.get("text", ""),
                    confidence=msg.get("confidence"),
                    is_obscured=msg.get("is_obscured", False),
                )
                if result:
                    await websocket.send_json({
                        "event": "reply",
                        "reply": result.reply,
                        "session": result.session.to_dict(),
                        "receipt": result.receipt,
                        "call_ended": result.call_ended,
                    })
                    if not result.call_ended:
                        sm.start_silence_timer(session_id, on_ws_silence, timeout_seconds=5.0)

            elif event == "interrupt":
                sm.cancel_silence_timer(session_id)
                result = sm.process_interrupt(session_id)
                if result:
                    await websocket.send_json({
                        "event": "interrupted",
                        "reply": result.reply,
                        "session": result.session.to_dict(),
                    })

            elif event == "silence":
                result = sm.process_silence(session_id)
                if result:
                    await websocket.send_json({
                        "event": "silence_result",
                        "reply": result.reply,
                        "session": result.session.to_dict(),
                        "call_ended": result.call_ended,
                        "callback_record": result.callback_record,
                    })

            elif event == "drop":
                result = sm.process_drop(session_id)
                if result:
                    await websocket.send_json({"event": "dropped"})
                break

    except WebSocketDisconnect:
        sm.cancel_silence_timer(session_id)
    finally:
        sm.cancel_silence_timer(session_id)


# ---------------------------------------------------------------------------
# Serve React SPA (must be last)
# ---------------------------------------------------------------------------

@app.get("/api/health")
def health():
    return {"status": "ok", "timestamp": time.time()}


if os.path.isdir(FRONTEND_DIR):
    app.mount("/assets", StaticFiles(directory=os.path.join(FRONTEND_DIR, "assets")), name="assets")

    @app.get("/{full_path:path}", include_in_schema=False)
    async def serve_spa(full_path: str):
        index = os.path.join(FRONTEND_DIR, "index.html")
        if os.path.exists(index):
            return FileResponse(index)
        return {"error": "Frontend not built"}
else:
    @app.get("/", include_in_schema=False)
    async def root():
        return {
            "message": "BolAI API running. Frontend not built yet.",
            "docs": "/docs",
        }
