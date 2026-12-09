"""
Milestone 3 & HTTP/WS Voice Integration Test Suite (100% offline-deterministic):
- Pure ASGI FastAPI endpoint tests (/api/health, /api/status, /api/sim/*, /twilio/voice, /api/voice/*)
- Pure-Python G.711 mu-law -> PCM16 & RMS (zero audioop dependency)
- InterruptionController (<300ms cutoff)
- SilenceTimer (auto-firing timer)
- Offline-mocked Gemini REST ASR/TTS + GeminiLiveBridge WebSocket handshake & buffering contract
- Twilio Media Stream multi-chunk barge-in, late marks, post-playback silence, & goodbye lifecycle
- Deployment isolation: ENABLE_REAL_SMS=false, Twilio HMAC-SHA1 verification, size/admin guards
"""
from __future__ import annotations
import sys
import os
import time
import json
import base64
import asyncio
import struct

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from backend.main import app
from backend.runtime.audio_hygiene import InterruptionController, SilenceTimer
from backend.voice import gemini_live as gl
from backend.voice import twilio_handler as th
from backend.dialogue.engine import DialogueEngine
from backend import config, db, session_manager as sm


async def _asgi_request(method: str, path: str, body: bytes = b"", headers: list[tuple[bytes, bytes]] | None = None):
    clean_path, _, qs = path.partition("?")
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": method.upper(),
        "scheme": "http",
        "path": clean_path,
        "raw_path": clean_path.encode("ascii"),
        "query_string": qs.encode("ascii"),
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
    silent_pcm = th.mulaw_to_pcm16(bytes([0xFF] * 80))
    loud_pcm = th.mulaw_to_pcm16(bytes([0x80, 0x00] * 40))
    assert th.pcm16_rms(silent_pcm) == 0.0
    assert th.pcm16_rms(loud_pcm) > 10000.0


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
    bridge = gl.GeminiLiveBridge(session, engine)
    r1 = asyncio.run(bridge.handle_transcription("Auto book karna hai"))
    assert session.active_flow == "ride_flow"
    assert any(term in r1.reply.lower() for term in ["sawaar", "kahan", "pickup"])


def test_fastapi_endpoints_and_twilio_twiml():
    s, _, health = _json_req("GET", "/api/health")
    assert s == 200 and health["status"] == "ok"

    s, _, st = _json_req("GET", "/api/status")
    assert s == 200 and len(st["callers"]) == 3
    assert st["enable_real_sms"] is False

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
    samples_24k = [int(12000 * ((i % 20) / 10.0 - 1.0)) for i in range(60)]
    pcm24k = struct.pack(f"<{len(samples_24k)}h", *samples_24k)
    pcm8k = th.downsample_24k_to_8k_pcm16(pcm24k)
    assert len(pcm8k) == (len(samples_24k) // 3) * 2
    mulaw = th.pcm16_to_mulaw(pcm8k)
    assert len(mulaw) == len(pcm8k) // 2
    decoded = th.mulaw_to_pcm16(mulaw)
    assert len(decoded) == len(pcm8k)
    assert th.pcm16_rms(decoded) > 2000.0


def test_voice_speak_key_gating_and_wav_header_offline(monkeypatch):
    wav = gl.pcm16_to_wav(b"\x00\x00" * 10, sample_rate=24000)
    assert wav[:4] == b"RIFF" and wav[8:12] == b"WAVE"

    body = json.dumps({"text": "Namaste", "language": "hi"}).encode("utf-8")

    # 1a. Keyless mode with zero-key edge-tts available -> 200 audio/mpeg
    async def _fake_edge_tts(text: str, language_hint: str = "hi"):
        return b"ID3-fake-mp3-bytes"

    monkeypatch.setattr(config, "GEMINI_CONFIGURED", False)
    monkeypatch.setattr(gl, "GEMINI_CONFIGURED", False)
    monkeypatch.setattr(gl, "synthesize_speech_edge_tts", _fake_edge_tts)
    status_edge, hdrs_edge, body_edge = asyncio.run(
        _asgi_request("POST", "/api/voice/speak", body, [(b"content-type", b"application/json")])
    )
    assert status_edge == 200
    assert "audio/mpeg" in hdrs_edge.get("content-type", "")
    assert body_edge == b"ID3-fake-mp3-bytes"

    # 1b. Keyless mode when edge-tts is offline/unavailable -> 503
    async def _no_edge_tts(text: str, language_hint: str = "hi"):
        return None

    monkeypatch.setattr(gl, "synthesize_speech_edge_tts", _no_edge_tts)
    status_no_key, _, body_no_key = asyncio.run(
        _asgi_request("POST", "/api/voice/speak", body, [(b"content-type", b"application/json")])
    )
    assert status_no_key == 503
    assert "GEMINI_API_KEY" in json.loads(body_no_key.decode("utf-8"))["detail"]

    # 2. Mocked configured mode -> offline 200 WAV (no network call)
    fake_pcm = b"\x01\x02" * 24
    fake_resp = {
        "candidates": [
            {
                "content": {
                    "parts": [
                        {
                            "inlineData": {
                                "mimeType": "audio/pcm",
                                "data": base64.b64encode(fake_pcm).decode("ascii"),
                            }
                        }
                    ]
                }
            }
        ]
    }
    monkeypatch.setattr(config, "GEMINI_CONFIGURED", True)
    monkeypatch.setattr(gl, "GEMINI_CONFIGURED", True)
    monkeypatch.setattr(gl, "GEMINI_API_KEY", "test-key")
    monkeypatch.setattr(gl, "_post_gemini_json", lambda model, payload, timeout=20: fake_resp)

    status_ok, hdrs_ok, resp_ok = asyncio.run(
        _asgi_request("POST", "/api/voice/speak", body, [(b"content-type", b"application/json")])
    )
    assert status_ok == 200
    assert "audio/wav" in hdrs_ok.get("content-type", "")
    assert resp_ok[:4] == b"RIFF" and resp_ok[8:12] == b"WAVE"

    # 3. Validation guards
    st_empty, _, _ = asyncio.run(
        _asgi_request("POST", "/api/voice/speak", b'{"text":"  "}', [(b"content-type", b"application/json")])
    )
    assert st_empty == 400
    st_big, _, _ = asyncio.run(
        _asgi_request(
            "POST",
            "/api/voice/speak",
            json.dumps({"text": "a" * 1005}).encode("utf-8"),
            [(b"content-type", b"application/json")],
        )
    )
    assert st_big == 413


def test_rest_asr_malformed_json_does_not_commit(monkeypatch):
    monkeypatch.setattr(gl, "GEMINI_CONFIGURED", True)
    monkeypatch.setattr(gl, "GEMINI_API_KEY", "test-key")
    monkeypatch.setattr(
        gl,
        "_post_gemini_json",
        lambda model, payload, timeout=15: {
            "candidates": [{"content": {"parts": [{"text": "Haan"}]}}]
        },
    )

    asr = asyncio.run(gl.transcribe_audio_detailed(b"fake-audio", "audio/webm", "hi"))
    assert asr is not None
    assert asr["text"] == "Haan"
    assert asr["confidence"] < 0.7
    assert asr["is_obscured"] is True

    engine = DialogueEngine()
    session = engine.start_call("+919810000001").session
    engine.process_turn(session, "Auto book karna hai")
    engine.process_turn(session, "Mandir")
    engine.process_turn(session, "Railway Station")
    engine.process_turn(session, "Auto")
    res = engine.process_turn(
        session,
        asr["text"],
        confidence=asr["confidence"],
        is_obscured=asr["is_obscured"],
    )
    assert not session.booking_committed
    assert res.receipt is None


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


def test_gemini_live_bridge_handshake_buffering_and_audio_scoping(monkeypatch):
    class FakeWs:
        def __init__(self, incoming_queue: asyncio.Queue):
            self.sent: list[dict] = []
            self.incoming = incoming_queue
            self.closed = False

        async def send(self, raw: str):
            self.sent.append(json.loads(raw))

        async def close(self):
            self.closed = True
            await self.incoming.put(None)

        def __aiter__(self):
            return self

        async def __anext__(self):
            item = await self.incoming.get()
            if item is None:
                raise StopAsyncIteration
            return json.dumps(item)

    async def run():
        q: asyncio.Queue = asyncio.Queue()
        fake_ws = FakeWs(q)

        class FakeWsModule:
            @staticmethod
            async def connect(url, max_size=None):
                return fake_ws

        monkeypatch.setattr(gl, "websockets", FakeWsModule)
        monkeypatch.setattr(gl, "GEMINI_CONFIGURED", True)
        monkeypatch.setattr(gl, "GEMINI_API_KEY", "test-key")

        engine = DialogueEngine()
        session = engine.start_call("+919810000001").session
        forwarded_audio: list[bytes] = []
        turn_results = []

        async def on_audio(data: bytes):
            forwarded_audio.append(data)

        async def on_turn(res):
            turn_results.append(res)

        bridge = gl.GeminiLiveBridge(
            session,
            engine,
            on_audio_out=on_audio,
            on_turn_result=on_turn,
            setup_timeout=0.5,
        )

        # 1. Connect waits for setupComplete BEFORE marking connected
        connect_task = asyncio.create_task(bridge.connect())
        await asyncio.sleep(0.02)
        assert not connect_task.done()
        assert bridge.is_connected is False
        assert len(fake_ws.sent) == 1 and "setup" in fake_ws.sent[0]

        await q.put({"setupComplete": {}})
        ok = await connect_task
        assert ok is True
        assert bridge.is_connected is True

        # 2. Unsolicited model audio WITHOUT active reply is dropped
        unsolicited = base64.b64encode(b"unsolicited-pcm").decode("ascii")
        await q.put({"serverContent": {"modelTurn": {"parts": [{"inlineData": {"data": unsolicited}}]}}})
        await asyncio.sleep(0.02)
        assert forwarded_audio == []

        # 3. Greeting reply associates audio and straddling fragments around model turnComplete
        await bridge.speak_text("Namaste Ramesh ji")
        greeting_audio = base64.b64encode(b"greeting-pcm").decode("ascii")
        await q.put({
            "serverContent": {
                "modelTurn": {"parts": [{"inlineData": {"data": greeting_audio}}]},
                "inputTranscription": {"text": "Auto book", "finished": False},
                "turnComplete": True,
            }
        })
        await asyncio.sleep(0.02)
        # Greeting audio forwarded; caller utterance NOT prematurely flushed on greeting's turnComplete!
        assert forwarded_audio == [b"greeting-pcm"]
        assert len(turn_results) == 0

        await q.put({
            "serverContent": {
                "inputTranscription": {"text": "karna hai", "finished": True},
            }
        })
        await asyncio.sleep(0.03)
        # Single combined caller turn processed cleanly
        assert len(turn_results) == 1
        assert session.active_flow == "ride_flow"
        await bridge.close()

        # 4. Failed setup timeout returns False cleanly
        q2: asyncio.Queue = asyncio.Queue()
        fake_ws2 = FakeWs(q2)

        class FakeWsTimeoutModule:
            @staticmethod
            async def connect(url, max_size=None):
                return fake_ws2

        monkeypatch.setattr(gl, "websockets", FakeWsTimeoutModule)
        bridge2 = gl.GeminiLiveBridge(session, engine, setup_timeout=0.05)
        ok2 = await bridge2.connect()
        assert ok2 is False
        assert bridge2.is_connected is False
        assert bridge2.last_error and "timed out" in bridge2.last_error.lower()

    asyncio.run(run())


def test_twilio_stream_multi_chunk_barge_in_silence_and_goodbye(monkeypatch):
    db.init_db()
    db.reset_demo_data()

    class FakeTwilioWs:
        def __init__(self, events: list[dict]):
            self._queue: asyncio.Queue = asyncio.Queue()
            for ev in events:
                self._queue.put_nowait(json.dumps(ev))
            self.sent: list[dict] = []
            self.closed = False
            self.close_code: int | None = None
            self.headers = {}
            self.query_params = {}

        async def accept(self):
            return None

        async def send_json(self, obj: dict):
            self.sent.append(obj)

        async def receive_text(self) -> str:
            item = await self._queue.get()
            if item is None:
                from fastapi import WebSocketDisconnect
                raise WebSocketDisconnect()
            return item

        async def close(self, code: int = 1000):
            self.closed = True
            self.close_code = code
            await self._queue.put(None)

    class FakeBridge:
        def __init__(self, session, engine, on_audio_out=None, on_turn_result=None):
            self.session = session
            self.engine = engine
            self.on_audio_out = on_audio_out
            self.on_turn_result = on_turn_result
            self.is_connected = False
            self.last_error = None
            self.spoken: list[str] = []
            self.canceled = False
            self._active_reply_id = None

        async def connect(self) -> bool:
            self.is_connected = True
            return True

        async def speak_text(self, text: str):
            self.canceled = False
            self.spoken.append(text)
            if self.on_audio_out:
                pcm_chunk = b"\x00\x10" * 60
                await self.on_audio_out(pcm_chunk)
                if len(self.spoken) == 1:
                    # First turn emits 2 chunks to test multi-chunk barge-in!
                    await self.on_audio_out(pcm_chunk)
            return len(self.spoken)

        async def send_audio_chunk(self, pcm16: bytes, sample_rate: int = 8000):
            return None

        def cancel_active_reply(self):
            self.canceled = True

        async def close(self):
            self.is_connected = False

    timers_created: list[SilenceTimer] = []

    class FastSilenceTimer(SilenceTimer):
        def __init__(self, timeout_seconds: float, on_timeout):
            super().__init__(timeout_seconds=0.05, on_timeout=on_timeout)
            timers_created.append(self)

    monkeypatch.setattr(th, "GeminiLiveBridge", FakeBridge)
    monkeypatch.setattr(th, "SilenceTimer", FastSilenceTimer)
    monkeypatch.setattr(th, "GOODBYE_PLAYBACK_TIMEOUT_SECONDS", 0.08)

    async def run():
        loud_b64 = base64.b64encode(bytes([0x80, 0x00] * 40)).decode("ascii")
        ws = FakeTwilioWs([])
        task = asyncio.create_task(th.twilio_stream_ws(ws))

        # Start event WITHOUT 'from' -> must NOT default to Ramesh!
        await ws._queue.put(json.dumps({
            "event": "start",
            "start": {"streamSid": "ST123", "customParameters": {}},
        }))
        await asyncio.sleep(0.03)

        # Verify caller is NOT Ramesh (+919810000001) and 2 unique marks were sent
        marks = [m["mark"]["name"] for m in ws.sent if m.get("event") == "mark"]
        assert len(marks) == 2
        assert len(set(marks)) == 2
        assert timers_created[0]._timer_task is None  # silence timer NOT started before playback ends!

        # Ack mark 1 -> still playing chunk 2 -> inject loud audio -> must send 'clear'
        await ws._queue.put(json.dumps({"event": "mark", "mark": {"name": marks[0]}}))
        await ws._queue.put(json.dumps({"event": "media", "media": {"payload": loud_b64}}))
        await asyncio.sleep(0.03)
        clears = [m for m in ws.sent if m.get("event") == "clear"]
        assert len(clears) >= 1

        # Late mark 2 arrives after clear -> ignored safely, no crash or spurious silence timer
        await ws._queue.put(json.dumps({"event": "mark", "mark": {"name": marks[1]}}))
        await asyncio.sleep(0.03)

        # Trigger prompt + mark completion -> silence timer fires twice -> goodbye plays -> closes
        # Simulate new mark round-trip via first silence -> reprompt -> mark -> second silence -> goodbye -> close
        # Kick off silence timer explicitly as if post-turn playback finished:
        timers_created[0].start()
        await asyncio.sleep(0.08)  # 1st timeout fires -> reprompt sends 3rd mark
        marks_after_1st = [m["mark"]["name"] for m in ws.sent if m.get("event") == "mark"]
        assert len(marks_after_1st) == 3
        await ws._queue.put(json.dumps({"event": "mark", "mark": {"name": marks_after_1st[2]}}))
        await asyncio.sleep(0.18)  # 2nd timeout fires -> goodbye speaks + bounded close

        assert ws.closed is True
        cbs = db.get_callback_records()
        assert len(cbs) == 1
        assert cbs[0]["caller_phone"] != "+919810000001"
        await task

    asyncio.run(run())


def test_real_sms_disabled_and_twilio_signature_and_admin_guard(monkeypatch):
    # 1. Even if TWILIO_CONFIGURED=True, ENABLE_REAL_SMS=False blocks send_twilio_sms
    monkeypatch.setattr(config, "TWILIO_CONFIGURED", True)
    monkeypatch.setattr(config, "ENABLE_REAL_SMS", False)
    assert th.send_twilio_sms("+919810000001", "hello") is False

    # 2. Signature verification when enabled
    monkeypatch.setattr(config, "TWILIO_VALIDATE_SIGNATURE", True)
    monkeypatch.setattr(config, "TWILIO_AUTH_TOKEN", "secret-token")

    st_bad, _, _ = asyncio.run(
        _asgi_request(
            "POST",
            "/twilio/voice",
            body=b"From=%2B919810000001",
            headers=[
                (b"host", b"example.com"),
                (b"x-forwarded-proto", b"https"),
                (b"content-type", b"application/x-www-form-urlencoded"),
                (b"x-twilio-signature", b"wrong-sig"),
            ],
        )
    )
    assert st_bad == 403

    valid_sig = th.compute_twilio_signature(
        "https://example.com/twilio/voice",
        {"From": "+919810000001"},
        "secret-token",
    )
    st_ok, _, _ = asyncio.run(
        _asgi_request(
            "POST",
            "/twilio/voice",
            body=b"From=%2B919810000001",
            headers=[
                (b"host", b"example.com"),
                (b"x-forwarded-proto", b"https"),
                (b"content-type", b"application/x-www-form-urlencoded"),
                (b"x-twilio-signature", valid_sig.encode("ascii")),
            ],
        )
    )
    assert st_ok == 200

    # 3. Admin token guards /api/reset and global /api/dashboard
    monkeypatch.setattr(config, "ADMIN_API_TOKEN", "adm-123")
    st_rst_deny, _, _ = asyncio.run(_asgi_request("POST", "/api/reset"))
    assert st_rst_deny == 403
    st_dash_deny, _, _ = asyncio.run(_asgi_request("GET", "/api/dashboard"))
    assert st_dash_deny == 403
    st_rst_ok, _, _ = asyncio.run(
        _asgi_request("POST", "/api/reset", headers=[(b"x-admin-token", b"adm-123")])
    )
    assert st_rst_ok == 200


def test_upsample_8k_to_16k_and_post_turncomplete_transcript_flush(monkeypatch):
    pcm8k = struct.pack("<4h", 0, 1000, 2000, 3000)
    pcm16k = th.upsample_8k_to_16k_pcm16(pcm8k)
    assert len(pcm16k) == len(pcm8k) * 2
    samples16 = struct.unpack("<8h", pcm16k)
    assert samples16[0] == 0 and samples16[1] == 500 and samples16[2] == 1000

    class FakeWs:
        def __init__(self, incoming_queue: asyncio.Queue):
            self.sent: list[dict] = []
            self.incoming = incoming_queue

        async def send(self, raw: str):
            self.sent.append(json.loads(raw))

        async def close(self):
            await self.incoming.put(None)

        def __aiter__(self):
            return self

        async def __anext__(self):
            item = await self.incoming.get()
            if item is None:
                raise StopAsyncIteration
            return json.dumps(item)

    async def run():
        q: asyncio.Queue = asyncio.Queue()
        fake_ws = FakeWs(q)

        class FakeWsModule:
            @staticmethod
            async def connect(url, max_size=None):
                return fake_ws

        monkeypatch.setattr(gl, "websockets", FakeWsModule)
        monkeypatch.setattr(gl, "GEMINI_CONFIGURED", True)
        monkeypatch.setattr(gl, "GEMINI_API_KEY", "test-key")

        engine = DialogueEngine()
        session = engine.start_call("+919810000001").session
        turns = []
        reply_completed = False

        async def on_turn(res):
            turns.append(res)

        def on_done():
            nonlocal reply_completed
            reply_completed = True

        bridge = gl.GeminiLiveBridge(
            session,
            engine,
            on_turn_result=on_turn,
            on_reply_complete=on_done,
            setup_timeout=0.5,
            tx_idle_flush_seconds=0.05,
        )
        q.put_nowait({"setupComplete": {}})
        assert await bridge.connect() is True

        await bridge.speak_text("Namaste Ramesh ji")
        await q.put({"serverContent": {"turnComplete": True}})
        await asyncio.sleep(0.02)
        assert reply_completed is True

        # Transcript arrives AFTER turnComplete without finished=True -> idle flush processes it cleanly!
        await q.put({"serverContent": {"inputTranscription": {"text": "Auto book karna hai"}}})
        await asyncio.sleep(0.1)
        assert len(turns) == 1
        assert session.active_flow == "ride_flow"
        await bridge.close()

    asyncio.run(run())


def test_admin_token_requires_session_token_for_scoped_dashboard(monkeypatch):
    from backend import main as m
    monkeypatch.setattr(m.config, "ADMIN_API_TOKEN", "adm-123")

    # Unauthenticated phone enumeration must be rejected with 403
    st_idor, _, _ = asyncio.run(
        _asgi_request("GET", "/api/dashboard?phone=%2B919810000001")
    )
    assert st_idor == 403

    # Start a session -> receive session_token scoped strictly to Ramesh (+919810000001)
    st_start, _, start_data = _json_req("POST", "/api/sim/start", {"phone": "+919810000001"})
    assert st_start == 200
    sess_tok = start_data["session_token"]
    assert sess_tok

    st_ok, _, body_ok = asyncio.run(
        _asgi_request(
            "GET",
            "/api/dashboard",
            headers=[(b"x-session-token", sess_tok.encode("ascii"))],
        )
    )
    assert st_ok == 200
    parsed = json.loads(body_ok.decode("utf-8"))
    assert "receipts" in parsed and "sms_by_caller" in parsed

    # Session token cannot query a different caller's phone (403)
    st_cross, _, _ = asyncio.run(
        _asgi_request(
            "GET",
            "/api/dashboard?phone=%2B919810000002",
            headers=[(b"x-session-token", sess_tok.encode("ascii"))],
        )
    )
    assert st_cross == 403


def test_twilio_stream_token_fails_closed_against_forged_64_hex(monkeypatch):
    monkeypatch.setattr(config, "TWILIO_AUTH_TOKEN", "secret-token")
    monkeypatch.setattr(th.config, "TWILIO_AUTH_TOKEN", "secret-token")
    stream_url = "wss://example.com/ws/twilio-stream"

    forged = f"{int(time.time()) + 300}.{'0' * 64}"
    assert th._verify_stream_token(forged) is False
    assert th._verify_stream_token(forged, stream_url) is False

    valid = th._make_stream_token(stream_url)
    assert th._verify_stream_token(valid) is False  # fail closed without stream_url
    assert th._verify_stream_token(valid, "wss://evil.com/ws/twilio-stream") is False
    assert th._verify_stream_token(valid, stream_url) is True

def test_twilio_ws_dtmf_interrupts_and_selects_option(monkeypatch):
    class FakeTwilioWs:
        def __init__(self):
            self._queue: asyncio.Queue = asyncio.Queue()
            self.sent: list[dict] = []
            self.closed = False
            self.headers = {}
            self.query_params = {}

        async def accept(self):
            return None

        async def send_json(self, obj: dict):
            self.sent.append(obj)

        async def receive_text(self) -> str:
            item = await self._queue.get()
            if item is None:
                from fastapi import WebSocketDisconnect
                raise WebSocketDisconnect()
            return item

        async def close(self, code: int = 1000):
            self.closed = True
            await self._queue.put(None)

    class FakeBridge:
        def __init__(self, session, engine, on_audio_out=None, on_turn_result=None):
            self.session = session
            self.engine = engine
            self.on_audio_out = on_audio_out
            self.on_turn_result = on_turn_result
            self.is_connected = False
            self.last_error = None
            self.spoken: list[str] = []
            self.canceled = False
            self._active_reply_id = None

        async def connect(self) -> bool:
            self.is_connected = True
            return True

        async def speak_text(self, text: str):
            self.canceled = False
            self.spoken.append(text)
            if self.on_audio_out:
                await self.on_audio_out(b"\x00\x10" * 60)
            return len(self.spoken)

        async def handle_transcription(self, recognized_text: str, confidence=None, is_obscured: bool = False):
            res = self.engine.process_turn(self.session, recognized_text, confidence=confidence, is_obscured=is_obscured)
            if self.on_turn_result:
                await self.on_turn_result(res)
            return res

        def cancel_active_reply(self):
            self.canceled = True

        async def close(self):
            self.is_connected = False

    monkeypatch.setattr(th, "GeminiLiveBridge", FakeBridge)
    created_bridges: list[FakeBridge] = []
    orig_init = FakeBridge.__init__

    def tracking_init(self, *args, **kwargs):
        orig_init(self, *args, **kwargs)
        created_bridges.append(self)

    monkeypatch.setattr(FakeBridge, "__init__", tracking_init)

    async def run():
        ws = FakeTwilioWs()
        task = asyncio.create_task(th.twilio_stream_ws(ws))

        await ws._queue.put(json.dumps({
            "event": "start",
            "start": {"streamSid": "ST-DTMF", "customParameters": {"from": "+919810000001"}},
        }))
        await asyncio.sleep(0.03)
        bridge = created_bridges[0]

        # Move call into 2-landmark disambiguation step via voice
        await bridge.handle_transcription("Auto book karna hai")
        await bridge.handle_transcription("...", confidence=0.4, is_obscured=True)
        await bridge.handle_transcription("...", confidence=0.4, is_obscured=True)
        assert bridge.session.sub_step == "ask_pickup"

        # Simulate handset DTMF key 1 pressed mid-playback -> must clear Twilio buffer and pick option 1
        await ws._queue.put(json.dumps({
            "event": "dtmf",
            "streamSid": "ST-DTMF",
            "dtmf": {"track": "inbound_track", "digit": "1"},
        }))
        await asyncio.sleep(0.03)

        assert bridge.session.pickup == "Sai Baba Mandir"
        assert bridge.session.sub_step == "ask_destination"
        assert any(m.get("event") == "clear" for m in ws.sent)
        assert any("jaana" in s.lower() or "destination" in s.lower() or "kahan" in s.lower() for s in bridge.spoken)

        await ws._queue.put(json.dumps({"event": "stop"}))
        await asyncio.sleep(0.02)
        await task

    asyncio.run(run())
