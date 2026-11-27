"""
FastAPI application — HTTP JSON API + WebSocket text-sim + Twilio voice + static SPA mount.
"""
from __future__ import annotations
import os
import uuid
import json
import time
import asyncio
from typing import Optional

from fastapi import FastAPI, WebSocket, WebSocketDisconnect, HTTPException
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from pydantic import BaseModel

from .config import GEMINI_CONFIGURED, TWILIO_CONFIGURED, MODE, BANNER_TEXT
from . import db
from . import session_manager as sm
from .dialogue.fixtures_loader import all_callers
from .voice.twilio_handler import router as twilio_router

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

# Include Twilio voice router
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
    session, reply, dropped = sm.get_or_start_session(req.phone)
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
        req.session_id, req.text,
        confidence=req.confidence,
        is_obscured=req.is_obscured,
    )
    if result is None:
        raise HTTPException(status_code=404, detail="Session not found")
    return {
        "reply": result.reply,
        "session": result.session.to_dict(),
        "receipt": result.receipt,
        "sms": result.sms,
        "ration_draft": result.ration_draft,
        "call_ended": result.call_ended,
    }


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
    # Also clear in-memory sessions
    sm._active_sessions.clear()
    return {"status": "reset"}


# ---------------------------------------------------------------------------
# WebSocket text sim
# ---------------------------------------------------------------------------

@app.websocket("/ws/sim/{session_id}")
async def ws_sim(websocket: WebSocket, session_id: str):
    await websocket.accept()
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

            elif event == "silence":
                result = sm.process_silence(session_id)
                if result:
                    await websocket.send_json({
                        "event": "silence_result",
                        "reply": result.reply,
                        "call_ended": result.call_ended,
                        "callback_record": result.callback_record,
                    })

            elif event == "drop":
                result = sm.process_drop(session_id)
                if result:
                    await websocket.send_json({"event": "dropped"})
                break

    except WebSocketDisconnect:
        pass


# ---------------------------------------------------------------------------
# Serve React SPA (must be last)
# ---------------------------------------------------------------------------

@app.get("/api/health")
def health():
    return {"status": "ok", "timestamp": time.time()}


# Mount built frontend if it exists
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
