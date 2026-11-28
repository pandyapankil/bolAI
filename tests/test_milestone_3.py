"""
Milestone 3 & HTTP API integration test suite:
- Pure ASGI FastAPI endpoint tests (/api/health, /api/status, /api/sim/*, /twilio/voice, /api/voice/transcribe)
- Pure-Python G.711 mu-law -> PCM16 & RMS (zero audioop dependency)
- InterruptionController (<300ms cutoff)
- SilenceTimer (auto-firing timer)
- Graceful key gating + GeminiLiveBridge pass-through
"""
from __future__ import annotations
import sys
import os
import time
import json
import asyncio

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from backend.main import app
from backend.runtime.audio_hygiene import InterruptionController, SilenceTimer
from backend.voice.gemini_live import GeminiLiveBridge
from backend.voice.twilio_handler import mulaw_to_pcm16, pcm16_to_mulaw, downsample_24k_to_8k_pcm16, pcm16_rms
from backend.dialogue.engine import DialogueEngine
from backend import config


async def _asgi_request(method: str, path: str, body: bytes = b"", headers: list[tuple[bytes, bytes]] | None = None):
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": method.upper(),
        "scheme": "http",
        "path": path,
        "raw_path": path.encode("ascii"),
        "query_string": b"",
        "headers": headers or [],
        "server": ("example.com", 80),
        "client": ("127.0.0.1", 12345),
    }
    sent_messages = []
    body_sent = False

    async def receive():
        nonlocal body_sent
        if not body_sent:
            body_sent = True
            return {"type": "http.request", "body": body, "more_body": False}
        return {"type": "http.disconnect"}

    async def send(message):
        sent_messages.append(message)

    await app(scope, receive, send)
    status = next(m["status"] for m in sent_messages if m["type"] == "http.response.start")
    resp_headers = {
        k.decode("latin1").lower(): v.decode("latin1")
        for m in sent_messages if m["type"] == "http.response.start"
        for k, v in m.get("headers", [])
    }
    resp_body = b"".join(m.get("body", b"") for m in sent_messages if m["type"] == "http.response.body")
    return status, resp_headers, resp_body


def _json_req(method: str, path: str, payload: dict | None = None):
    raw = json.dumps(payload).encode("utf-8") if payload is not None else b""
    hdrs = [(b"content-type", b"application/json")] if payload is not None else []
    status, resp_hdrs, resp_body = asyncio.run(_asgi_request(method, path, raw, hdrs))
    return status, resp_hdrs, json.loads(resp_body.decode("utf-8"))


def test_interruption_controller_under_300ms():
    async def run():
        ctrl = InterruptionController()
        stopped = False

        async def dummy_clear():
            nonlocal stopped
            stopped = True

        ctrl.on_stop_callback = dummy_clear
        ctrl.start_playback()
        assert ctrl.is_playing is True

        t0 = time.time()
        latency_ms = await ctrl.interrupt(onset_timestamp=t0)
        assert ctrl.is_playing is False
        assert stopped is True
        assert latency_ms < 300.0

    asyncio.run(run())


def test_silence_timer_fires_after_duration():
    async def run():
        fired = False

        async def on_timeout():
            nonlocal fired
            fired = True

        timer = SilenceTimer(timeout_seconds=0.05, on_timeout=on_timeout)
        timer.start()
        await asyncio.sleep(0.08)
        assert fired is True

        timer2 = SilenceTimer(timeout_seconds=0.2, on_timeout=lambda: None)
        timer2.start()
        timer2.cancel()
        assert timer2._timer_task is None

    asyncio.run(run())


def test_mulaw_decode_and_rms_pure_python():
    silent_pcm = mulaw_to_pcm16(bytes([0xFF] * 80))
    loud_pcm = mulaw_to_pcm16(bytes([0x80, 0x00] * 40))
    assert pcm16_rms(silent_pcm) == 0.0
    assert pcm16_rms(loud_pcm) > 10000.0


def test_graceful_key_gating():
    if not config.GEMINI_CONFIGURED:
        assert "key" in config.BANNER_TEXT.lower()
    elif not config.TWILIO_CONFIGURED:
        assert "gemini" in config.BANNER_TEXT.lower()
    engine = DialogueEngine()
    res = engine.start_call("+919810000001")
    assert "Namaste" in res.reply


def test_gemini_live_bridge_grounding():
    engine = DialogueEngine()
    session = engine.start_call("+919810000001").session
    bridge = GeminiLiveBridge(session, engine)
    r1 = asyncio.run(bridge.handle_transcription("Auto book karna hai"))
    assert session.active_flow == "ride_flow"
    assert any(term in r1.reply.lower() for term in ["sawaar", "kahan", "pickup"])


def test_fastapi_endpoints_and_twilio_twiml():
    s, _, health = _json_req("GET", "/api/health")
    assert s == 200 and health["status"] == "ok"

    s, _, st = _json_req("GET", "/api/status")
    assert s == 200 and len(st["callers"]) == 3

    _json_req("POST", "/api/reset")

    s, _, start_res = _json_req("POST", "/api/sim/start", {"phone": "+919810099999", "caller_name": "Sunita"})
    assert s == 200 and "Sunita" in start_res["reply"]
    sid = start_res["session_id"]

    s, _, t1 = _json_req("POST", "/api/sim/turn", {"session_id": sid, "text": "Auto book karna hai"})
    assert s == 200 and t1["session"]["active_flow"] == "ride_flow"

    tw_status, tw_hdrs, tw_body = asyncio.run(
        _asgi_request("POST", "/twilio/voice", headers=[(b"host", b"example.com")])
    )
    tw_text = tw_body.decode("utf-8")
    assert tw_status == 200
    assert "application/xml" in tw_hdrs.get("content-type", "")
    assert "<Stream url=" in tw_text
    assert "/ws/twilio-stream" in tw_text

def test_pcm16_mulaw_roundtrip_and_downsample():
    import struct
    samples_24k = [int(12000 * ((i % 20) / 10.0 - 1.0)) for i in range(60)]
    pcm24k = struct.pack(f"<{len(samples_24k)}h", *samples_24k)
    pcm8k = downsample_24k_to_8k_pcm16(pcm24k)
    assert len(pcm8k) == (len(samples_24k) // 3) * 2
    mulaw = pcm16_to_mulaw(pcm8k)
    assert len(mulaw) == len(pcm8k) // 2
    decoded = mulaw_to_pcm16(mulaw)
    assert len(decoded) == len(pcm8k)
    assert pcm16_rms(decoded) > 2000.0

def test_voice_speak_key_gating_and_wav_header():
    from backend.voice.gemini_live import pcm16_to_wav
    wav = pcm16_to_wav(b"\x00\x00" * 10, sample_rate=24000)
    assert wav[:4] == b"RIFF" and wav[8:12] == b"WAVE"

    body = json.dumps({"text": "Namaste", "language": "hi"}).encode("utf-8")
    status, hdrs, resp_body = asyncio.run(
        _asgi_request("POST", "/api/voice/speak", body, [(b"content-type", b"application/json")])
    )
    if not config.GEMINI_CONFIGURED:
        assert status == 503
        assert "GEMINI_API_KEY" in json.loads(resp_body.decode("utf-8"))["detail"]
    else:
        assert status == 200
        assert "audio/wav" in hdrs.get("content-type", "")
        assert resp_body[:4] == b"RIFF" and resp_body[8:12] == b"WAVE" 


def test_twilio_twiml_respects_forwarded_https_and_from_param():
    tw_status, _, tw_body = asyncio.run(
        _asgi_request(
            "POST",
            "/twilio/voice",
            body=b"From=%2B919810000002",
            headers=[
                (b"host", b"demo.example.com"),
                (b"x-forwarded-proto", b"https"),
                (b"content-type", b"application/x-www-form-urlencoded"),
            ],
        )
    )
    tw_text = tw_body.decode("utf-8")
    assert tw_status == 200
    assert "wss://demo.example.com/ws/twilio-stream" in tw_text
    assert 'name="from" value="+919810000002"' in tw_text
