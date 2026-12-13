"""
FastAPI application — HTTP JSON API + WebSocket text/voice sim + Twilio voice + static SPA mount.
"""
from __future__ import annotations
import base64
from collections import defaultdict, deque
import hashlib
import hmac
import json
import os
import time
from typing import Optional

from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect, HTTPException, UploadFile, File, Form
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel

from . import config
from . import db
from . import session_manager as sm
from .dialogue.fixtures_loader import all_callers, normalize_phone
from .dialogue.pack_runner import list_packs_summary
from .runtime.fulfillment import get_fulfillment_adapter
from .voice.providers import list_speech_providers
from .voice.twilio_handler import router as twilio_router, send_twilio_sms
from .voice.gemini_live import transcribe_audio_detailed, synthesize_speech_with_gemini, synthesize_speech_with_fallback

# ---------------------------------------------------------------------------
# App setup & Cloud Endpoint Limits
# ---------------------------------------------------------------------------

MAX_VOICE_UPLOAD_BYTES = 5 * 1024 * 1024  # 5 MB
MAX_SPEAK_TEXT_CHARS = 1000
VOICE_RATE_LIMIT_MAX = 30
VOICE_RATE_LIMIT_WINDOW_SEC = 60.0
_voice_rate_buckets: dict[str, deque[float]] = defaultdict(deque)

app = FastAPI(title="BolAI Voice Agent", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(twilio_router)

FRONTEND_DIR = os.path.join(os.path.dirname(__file__), "../frontend/dist")


def _check_admin_token(request: Request) -> bool:
    expected = config.ADMIN_API_TOKEN
    if not expected:
        return True
    token = request.headers.get("x-admin-token") or ""
    if not token:
        auth = request.headers.get("authorization") or ""
        if auth.lower().startswith("bearer "):
            token = auth[7:].strip()
    return bool(token) and hmac.compare_digest(token, expected)


def _make_session_token(session_id: str, caller_phone: str, ttl_seconds: int = 86400) -> str:
    exp = int(time.time()) + ttl_seconds
    norm_phone = normalize_phone(caller_phone)
    payload_raw = f"{session_id}|{norm_phone}|{exp}".encode("utf-8")
    payload_b64 = base64.urlsafe_b64encode(payload_raw).decode("ascii")
    sig = hmac.new(
        config.SESSION_TOKEN_SECRET.encode("utf-8"),
        payload_b64.encode("ascii"),
        hashlib.sha256,
    ).hexdigest()
    return f"{payload_b64}.{sig}"


def _verify_session_token(token: str) -> Optional[tuple[str, str]]:
    if not token or "." not in token:
        return None
    try:
        payload_b64, sig = token.strip().split(".", 1)
        expected = hmac.new(
            config.SESSION_TOKEN_SECRET.encode("utf-8"),
            payload_b64.encode("ascii"),
            hashlib.sha256,
        ).hexdigest()
        if not hmac.compare_digest(expected, sig):
            return None
        decoded = base64.urlsafe_b64decode(payload_b64.encode("ascii")).decode("utf-8")
        session_id, caller_phone, exp_str = decoded.rsplit("|", 2)
        if time.time() > int(exp_str):
            return None
        return session_id, caller_phone
    except Exception:
        return None


def _enforce_voice_rate_limit(request: Request) -> None:
    client_ip = request.client.host if request.client else "unknown"
    now = time.monotonic()
    bucket = _voice_rate_buckets[client_ip]
    cutoff = now - VOICE_RATE_LIMIT_WINDOW_SEC
    while bucket and bucket[0] < cutoff:
        bucket.popleft()
    if len(bucket) >= VOICE_RATE_LIMIT_MAX:
        raise HTTPException(status_code=429, detail="Voice API rate limit exceeded")
    bucket.append(now)


@app.on_event("startup")
async def startup():
    db.init_db()


# ---------------------------------------------------------------------------
# API routes
# ---------------------------------------------------------------------------

@app.get("/api/status")
def api_status():
    st = config.compute_runtime_status(
        gemini_configured=bool(config.GEMINI_CONFIGURED),
        vertex_tts_selected=bool(config.VERTEX_TTS_PROJECT),
        vertex_asr_selected=bool(config.VERTEX_ASR_PROJECT or config.VERTEX_TTS_PROJECT),
        vertex_live_selected=bool(
            config.VERTEX_LIVE_PROJECT or config.VERTEX_TTS_PROJECT or config.VERTEX_ASR_PROJECT
        ),
        twilio_configured=bool(config.TWILIO_CONFIGURED),
    )
    return {
        "vertex_tts_selected": st["vertex_tts_selected"],
        "vertex_asr_selected": st["vertex_asr_selected"],
        "vertex_live_selected": st["vertex_live_selected"],
        "gemini_configured": st["gemini_configured"],
        "twilio_configured": st["twilio_configured"],
        "browser_voice_ready": st["browser_voice_ready"],
        "handset_ready": st["handset_ready"],
        "enable_real_sms": config.ENABLE_REAL_SMS,
        "mode": st["mode"],
        "banner_text": st["banner_text"],
        "languages_supported": ["hi", "hinglish", "ta", "mr"],
        "speech_providers": list_speech_providers(),
        "packs": list_packs_summary(),
        "fulfillment_mode": get_fulfillment_adapter().mode,
        "callers": [
            {"name": c.name, "phone": c.phone, "language": c.lang_code}
            for c in all_callers()
        ],
    }


@app.get("/api/packs")
def api_packs():
    return {"packs": list_packs_summary()}


@app.get("/api/dashboard")
def api_dashboard(request: Request, phone: Optional[str] = None):
    has_admin = _check_admin_token(request)
    scoped_phone: Optional[str] = None
    if config.ADMIN_API_TOKEN and not has_admin:
        sess_tok = request.headers.get("x-session-token") or ""
        parsed = _verify_session_token(sess_tok)
        if not parsed:
            raise HTTPException(status_code=403, detail="Admin token or valid X-Session-Token required")
        _, token_phone = parsed
        if phone and normalize_phone(phone) != token_phone:
            raise HTTPException(status_code=403, detail="Session token does not match requested caller phone")
        scoped_phone = token_phone
    elif phone:
        scoped_phone = normalize_phone(phone)

    data = db.get_dashboard_data()
    sessions = sm.get_all_sessions()
    if scoped_phone:
        data["receipts"] = [r for r in data["receipts"] if r.get("caller_phone") == scoped_phone]
        data["sms_by_caller"] = {
            k: v for k, v in data["sms_by_caller"].items() if k == scoped_phone
        }
        data["ration_drafts"] = [d for d in data["ration_drafts"] if d.get("caller_phone") == scoped_phone]
        data["callbacks"] = [c for c in data["callbacks"] if c.get("caller_phone") == scoped_phone]
        sessions = [s for s in sessions if s.get("caller_phone") == scoped_phone]
    data["active_sessions"] = sessions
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
        "session_token": _make_session_token(session.session_id, session.caller_phone),
        "reply": reply,
        "session": session.to_dict(),
        "is_redial": dropped is not None,
    }


class TurnRequest(BaseModel):
    session_id: str
    text: str
    confidence: Optional[float] = None
    is_obscured: bool = False
    input_source: str = "voice"


@app.post("/api/sim/turn")
def api_sim_turn(req: TurnRequest):
    result = sm.process_turn(
        req.session_id,
        req.text,
        confidence=req.confidence,
        is_obscured=req.is_obscured,
        input_source=req.input_source,
    )
    if result is None:
        raise HTTPException(status_code=404, detail="Session not found")
    if result.sms and config.TWILIO_CONFIGURED and config.ENABLE_REAL_SMS:
        send_twilio_sms(result.session.caller_phone, result.sms)
    return {
        "reply": result.reply,
        "session": result.session.to_dict(),
        "receipt": result.receipt,
        "sms": result.sms,
        "ration_draft": result.ration_draft,
        "call_ended": result.call_ended,
        "guardrail": result.guardrail,
    }


@app.post("/api/voice/transcribe")
async def api_voice_transcribe(
    request: Request,
    audio: UploadFile = File(...),
    language: str = Form("hi"),
):
    """
    Key-gated Gemini audio transcription fallback for browser MediaRecorder.
    Browser Web Speech API handles zero-key voice directly on the client.
    """
    vertex_asr = bool(config.VERTEX_ASR_PROJECT or config.VERTEX_TTS_PROJECT)
    if not vertex_asr and not config.GEMINI_CONFIGURED:
        raise HTTPException(
            status_code=503,
            detail="Neither Vertex AI nor GEMINI_API_KEY configured — use browser speech recognition",
        )
    _enforce_voice_rate_limit(request)
    audio_bytes = await audio.read(MAX_VOICE_UPLOAD_BYTES + 1)
    if len(audio_bytes) > MAX_VOICE_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="Audio upload exceeds 5 MB limit")
    if not audio_bytes:
        raise HTTPException(status_code=400, detail="Empty audio upload")
    res = await transcribe_audio_detailed(
        audio_bytes,
        mime_type=audio.content_type or "audio/webm",
        language_hint=language,
    )
    if not res or not res.get("text"):
        if vertex_asr:
            raise HTTPException(status_code=502, detail="Vertex ASR failed — use browser speech recognition")
        raise HTTPException(status_code=422, detail="Could not transcribe audio")
    return res


class SpeakRequest(BaseModel):
    text: str
    language: str = "hi"


@app.post("/api/voice/speak")
async def api_voice_speak(request: Request, req: SpeakRequest):
    """Neural TTS endpoint: uses Gemini TTS when keyed, or zero-key edge-tts fallback."""
    _enforce_voice_rate_limit(request)
    if not req.text.strip():
        raise HTTPException(status_code=400, detail="Text must not be empty")
    if len(req.text) > MAX_SPEAK_TEXT_CHARS:
        raise HTTPException(status_code=413, detail="Text exceeds 1000 character limit")
    res = await synthesize_speech_with_fallback(req.text, language_hint=req.language)
    if not res:
        if config.VERTEX_TTS_PROJECT:
            raise HTTPException(status_code=502, detail="Vertex TTS failed — use browser speech synthesis")
        if not config.GEMINI_CONFIGURED:
            raise HTTPException(
                status_code=503,
                detail="GEMINI_API_KEY not configured and edge-tts unavailable — use browser speech synthesis",
            )
        raise HTTPException(status_code=502, detail="Gemini TTS failed")
    audio_bytes, media_type = res
    return Response(content=audio_bytes, media_type=media_type)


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
def api_reset(request: Request):
    if not _check_admin_token(request):
        raise HTTPException(status_code=403, detail="Admin token required")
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
