"""Offline coverage for opt-in Vertex audio (TTS, ASR & Live bridge), bilingual greeting TTS, and readiness status."""
import asyncio
import base64
import json

from backend import config
from backend.dialogue.engine import DialogueEngine
from backend.main import app
from backend.voice import gemini_live as voice


def test_vertex_returns_wav_without_developer_api_key(monkeypatch):
    monkeypatch.setattr(config, 'VERTEX_TTS_PROJECT', 'demo')
    monkeypatch.setattr(voice, 'GEMINI_API_KEY', '')
    pcm = b'\x01\x00' * 10

    def generate(payload, **kwargs):
        assert payload['generationConfig']['responseModalities'] == ['AUDIO']
        assert payload['contents'][0]['role'] == 'user'
        assert payload['contents'][0]['parts'][0]['text']
        return {'candidates': [{'content': {'parts': [{'inlineData': {
            'mimeType': 'audio/L16;rate=24000', 'data': base64.b64encode(pcm).decode()
        }}]}}]}

    monkeypatch.setattr(voice, '_vertex_generate', generate)
    audio, mime = asyncio.run(voice.synthesize_speech_with_fallback('வணக்கம்', 'ta'))
    assert mime == 'audio/wav' and audio.startswith(b'RIFF') and audio.endswith(pcm)


def test_vertex_tts_preserves_full_bilingual_greeting_for_hindi_and_tamil(monkeypatch):
    monkeypatch.setattr(config, 'VERTEX_TTS_PROJECT', 'demo')
    monkeypatch.setattr(config, 'SPEC_STRICT_GREETING', True)
    spoken_prompts: list[str] = []
    pcm = b'\x01\x00' * 10

    def generate(payload, **kwargs):
        spoken_prompts.append(payload['contents'][0]['parts'][0]['text'])
        return {'candidates': [{'content': {'parts': [{'inlineData': {
            'mimeType': 'audio/L16;rate=24000', 'data': base64.b64encode(pcm).decode()
        }}]}}]}

    monkeypatch.setattr(voice, '_vertex_generate', generate)
    engine = DialogueEngine()
    for phone, lang in [('+919810000001', 'hi'), ('+919810000002', 'ta')]:
        greeting = engine.start_call(phone).reply
        assert greeting.startswith('Namaste! வணக்கம்!')
        res = asyncio.run(voice.synthesize_speech_with_fallback(greeting, lang))
        assert res is not None

    assert len(spoken_prompts) == 2
    for prompt_text in spoken_prompts:
        assert 'Namaste!' in prompt_text
        assert 'வணக்கம்!' in prompt_text


def test_vertex_error_leaves_fallback_to_browser(monkeypatch):
    monkeypatch.setattr(config, 'VERTEX_TTS_PROJECT', 'demo')

    def unavailable(payload, **kwargs):
        raise TimeoutError()

    async def unexpected(*args, **kwargs):
        raise AssertionError('Must not forward to Edge in Vertex mode')

    monkeypatch.setattr(voice, '_vertex_generate', unavailable)
    monkeypatch.setattr(voice, 'synthesize_speech_edge_tts', unexpected)
    assert asyncio.run(voice.synthesize_speech_with_fallback('Namaste')) is None


def test_vertex_asr_transcribes_without_developer_api_key(monkeypatch):
    monkeypatch.setattr(config, 'VERTEX_TTS_PROJECT', 'demo')
    monkeypatch.setattr(voice, 'GEMINI_API_KEY', '')

    def generate(payload, **kwargs):
        assert kwargs.get('project') == 'demo'
        assert payload['contents'][0]['role'] == 'user'
        inline = payload['contents'][0]['parts'][1]['inlineData']
        assert inline['mimeType'] == 'audio/wav'
        assert base64.b64decode(inline['data']) == b'RIFF-fake-wav'
        return {'candidates': [{'content': {'parts': [{
            'text': json.dumps({'text': 'Auto book karna hai', 'confidence': 0.94, 'is_obscured': False})
        }]}}]}

    monkeypatch.setattr(voice, '_vertex_generate', generate)
    res = asyncio.run(voice.transcribe_audio_detailed(b'RIFF-fake-wav', 'audio/wav', 'hi'))
    assert res is not None
    assert res['text'] == 'Auto book karna hai'
    assert res['confidence'] == 0.94
    assert res['is_obscured'] is False


def test_vertex_asr_error_returns_502_via_http(monkeypatch):
    monkeypatch.setattr(config, 'VERTEX_TTS_PROJECT', 'demo')
    monkeypatch.setattr(config, 'GEMINI_CONFIGURED', False)
    monkeypatch.setattr(voice, 'GEMINI_CONFIGURED', False)
    monkeypatch.setattr(voice, '_vertex_generate', lambda *a, **kw: (_ for _ in ()).throw(TimeoutError()))

    boundary = '----BolAITestBoundary'
    body = (
        f'--{boundary}\r\n'
        f'Content-Disposition: form-data; name="language"\r\n\r\nhi\r\n'
        f'--{boundary}\r\n'
        f'Content-Disposition: form-data; name="audio"; filename="clip.wav"\r\n'
        f'Content-Type: audio/wav\r\n\r\nFAKEWAV\r\n'
        f'--{boundary}--\r\n'
    ).encode('utf-8')

    async def call_asr():
        scope = {
            'type': 'http',
            'asgi': {'version': '3.0'},
            'http_version': '1.1',
            'method': 'POST',
            'scheme': 'http',
            'path': '/api/voice/transcribe',
            'raw_path': b'/api/voice/transcribe',
            'query_string': b'',
            'headers': [(b'content-type', f'multipart/form-data; boundary={boundary}'.encode('ascii'))],
            'server': ('example.com', 80),
            'client': ('127.0.0.1', 12345),
        }
        sent = []
        done = False

        async def receive():
            nonlocal done
            if not done:
                done = True
                return {'type': 'http.request', 'body': body, 'more_body': False}
            return {'type': 'http.disconnect'}

        async def send(msg):
            sent.append(msg)

        await app(scope, receive, send)
        st = next(m['status'] for m in sent if m['type'] == 'http.response.start')
        resp = b''.join(m.get('body', b'') for m in sent if m['type'] == 'http.response.body')
        return st, json.loads(resp.decode('utf-8'))

    st, data = asyncio.run(call_asr())
    assert st == 502
    assert 'Vertex ASR failed' in data['detail']


def test_vertex_live_bridge_connects_via_iam_adc_without_gemini_key(monkeypatch):
    class FakeWs:
        def __init__(self, q: asyncio.Queue):
            self.sent: list[dict] = []
            self.incoming = q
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
        captured: dict = {}

        class FakeWsV12Module:
            @staticmethod
            async def connect(url, max_size=None, extra_headers=None):
                captured['url'] = url
                captured['max_size'] = max_size
                captured['extra_headers'] = extra_headers
                return fake_ws

        monkeypatch.setattr(config, 'VERTEX_TTS_PROJECT', 'demo-proj')
        monkeypatch.setattr(config, 'VERTEX_LIVE_PROJECT', '')
        monkeypatch.setattr(config, 'VERTEX_LIVE_LOCATION', 'asia-south1')
        monkeypatch.setattr(config, 'VERTEX_LIVE_MODEL', 'gemini-3.8-live')
        monkeypatch.setattr(voice, 'GEMINI_CONFIGURED', False)
        monkeypatch.setattr(voice, 'GEMINI_API_KEY', '')
        monkeypatch.setattr(voice, 'websockets', FakeWsV12Module)
        monkeypatch.setattr(voice, '_get_vertex_access_token', lambda: 'adc-bearer-123')

        engine = DialogueEngine()
        session = engine.start_call('+919810000001').session
        forwarded: list[bytes] = []
        turns = []

        async def on_audio(data: bytes):
            forwarded.append(data)

        async def on_turn(res):
            turns.append(res)

        bridge = voice.GeminiLiveBridge(
            session,
            engine,
            on_audio_out=on_audio,
            on_turn_result=on_turn,
            setup_timeout=0.5,
            tx_idle_flush_seconds=0.05,
        )
        assert bridge.is_available() is True

        q.put_nowait({'setupComplete': {'sessionId': 'vx-1'}})
        assert await bridge.connect() is True
        assert bridge.transport == 'vertex_live'
        assert captured['url'] == (
            'wss://asia-south1-aiplatform.googleapis.com/ws/'
            'google.cloud.aiplatform.v1.LlmBidiService/BidiGenerateContent'
        )
        assert captured['extra_headers'] == {'Authorization': 'Bearer adc-bearer-123'}
        assert fake_ws.sent[0]['setup']['model'] == (
            'projects/demo-proj/locations/asia-south1/publishers/google/models/gemini-3.8-live'
        )

        # Greeting TTS reply followed by Vertex generationComplete + turnComplete, then caller speech
        await bridge.speak_text('Namaste! வணக்கம்! Ramesh ji, kaise madad kar sakta hoon?')
        pcm_out = base64.b64encode(b'\x11\x22' * 20).decode('ascii')
        await q.put({'serverContent': {'modelTurn': {'parts': [{'inlineData': {'data': pcm_out}}]}}})
        await q.put({'serverContent': {'generationComplete': True}})
        await q.put({'serverContent': {'turnComplete': True}})
        await asyncio.sleep(0.02)
        assert forwarded == [b'\x11\x22' * 20]

        await q.put({'serverContent': {'inputTranscription': {'text': 'Auto book karna hai'}}})
        await asyncio.sleep(0.1)
        assert len(turns) == 1
        assert session.active_flow == 'ride_flow'
        await bridge.close()

    asyncio.run(run())


def test_status_reflects_browser_and_vertex_handset_readiness(monkeypatch):
    async def get_status():
        scope = {
            'type': 'http',
            'asgi': {'version': '3.0'},
            'http_version': '1.1',
            'method': 'GET',
            'scheme': 'http',
            'path': '/api/status',
            'raw_path': b'/api/status',
            'query_string': b'',
            'headers': [],
            'server': ('example.com', 80),
            'client': ('127.0.0.1', 12345),
        }
        sent = []

        async def receive():
            return {'type': 'http.disconnect'}

        async def send(msg):
            sent.append(msg)

        await app(scope, receive, send)
        st = next(m['status'] for m in sent if m['type'] == 'http.response.start')
        resp = b''.join(m.get('body', b'') for m in sent if m['type'] == 'http.response.body')
        return st, json.loads(resp.decode('utf-8'))

    # 1. Vertex WITHOUT Twilio -> browser voice ready, handset NOT ready
    monkeypatch.setattr(config, 'VERTEX_TTS_PROJECT', 'demo')
    monkeypatch.setattr(config, 'VERTEX_LIVE_PROJECT', '')
    monkeypatch.setattr(config, 'TWILIO_CONFIGURED', False)
    monkeypatch.setattr(config, 'GEMINI_CONFIGURED', False)
    st, data = asyncio.run(get_status())
    assert st == 200
    assert data['browser_voice_ready'] is True
    assert data['handset_ready'] is False
    assert data['vertex_live_selected'] is True
    assert data['mode'] == 'vertex_voice'

    # 2. Vertex + Twilio WITHOUT GEMINI_API_KEY -> BOTH browser and handset ready via IAM ADC!
    monkeypatch.setattr(config, 'TWILIO_CONFIGURED', True)
    st2, data2 = asyncio.run(get_status())
    assert st2 == 200
    assert data2['browser_voice_ready'] is True
    assert data2['handset_ready'] is True
    assert data2['mode'] == 'voice_ready'
    assert 'Zero API Keys' in data2['banner_text']

    # 3. Gemini API key + Twilio (no Vertex) -> handset ready
    monkeypatch.setattr(config, 'VERTEX_TTS_PROJECT', '')
    monkeypatch.setattr(config, 'VERTEX_ASR_PROJECT', '')
    monkeypatch.setattr(config, 'GEMINI_CONFIGURED', True)
    st3, data3 = asyncio.run(get_status())
    assert st3 == 200
    assert data3['browser_voice_ready'] is True
    assert data3['handset_ready'] is True
    assert data3['mode'] == 'voice_ready'

    # 4. Explicit vertex_live_selected=False with Twilio and no Gemini key keeps handset_ready=False
    st4 = config.compute_runtime_status(
        gemini_configured=False,
        vertex_tts_selected=True,
        vertex_asr_selected=True,
        vertex_live_selected=False,
        twilio_configured=True,
    )
    assert st4['browser_voice_ready'] is True
    assert st4['handset_ready'] is False
    assert st4['mode'] == 'vertex_voice'


def test_twilio_stream_end_to_end_with_real_bridge_vertex_adc_no_gemini_key(monkeypatch):
    from backend import db
    from backend.voice import twilio_handler as th

    db.init_db()
    db.reset_demo_data()

    class FakeTwilioWs:
        def __init__(self):
            self._queue: asyncio.Queue = asyncio.Queue()
            self.sent: list[dict] = []
            self.closed = False
            self.close_code = None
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

    class FakeVertexWs:
        def __init__(self, incoming: asyncio.Queue):
            self.sent: list[dict] = []
            self.incoming = incoming
            self.closed = False

        async def send(self, raw: str):
            msg = json.loads(raw)
            self.sent.append(msg)
            # Simulate immediate Vertex Live audio + generationComplete on speak_text prompts
            if "clientContent" in msg:
                pcm_24k = b"\x00\x10" * 60
                await self.incoming.put({
                    "serverContent": {
                        "modelTurn": {"parts": [{"inlineData": {"data": base64.b64encode(pcm_24k).decode("ascii")}}]}
                    }
                })
                await self.incoming.put({"serverContent": {"generationComplete": True}})
                await self.incoming.put({"serverContent": {"turnComplete": True}})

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
        vx_q: asyncio.Queue = asyncio.Queue()
        vx_ws = FakeVertexWs(vx_q)
        vx_q.put_nowait({"setupComplete": {"sessionId": "vx-twilio-1"}})
        connect_calls: list[dict] = []

        class FakeWsModule:
            @staticmethod
            async def connect(url, max_size=None, extra_headers=None):
                connect_calls.append({"url": url, "extra_headers": extra_headers})
                return vx_ws

        monkeypatch.setattr(config, "VERTEX_TTS_PROJECT", "demo-proj")
        monkeypatch.setattr(config, "VERTEX_LIVE_PROJECT", "")
        monkeypatch.setattr(config, "VERTEX_LIVE_LOCATION", "asia-south1")
        monkeypatch.setattr(config, "VERTEX_LIVE_MODEL", "gemini-3.8-live")
        monkeypatch.setattr(voice, "GEMINI_CONFIGURED", False)
        monkeypatch.setattr(voice, "GEMINI_API_KEY", "")
        monkeypatch.setattr(voice, "websockets", FakeWsModule)
        monkeypatch.setattr(voice, "_get_vertex_access_token", lambda: "adc-twilio-tok")

        ws = FakeTwilioWs()
        task = asyncio.create_task(th.twilio_stream_ws(ws))

        await ws._queue.put(json.dumps({
            "event": "start",
            "start": {"streamSid": "ST-VX-1", "customParameters": {"from": "+919810000001"}},
        }))
        await asyncio.sleep(0.06)

        assert len(connect_calls) == 1
        assert "asia-south1-aiplatform.googleapis.com" in connect_calls[0]["url"]
        assert connect_calls[0]["extra_headers"] == {"Authorization": "Bearer adc-twilio-tok"}
        assert any(m.get("event") == "media" for m in ws.sent)
        assert any(m.get("event") == "mark" for m in ws.sent)
        assert any("clientContent" in m and "Namaste!" in str(m) for m in vx_ws.sent)

        # Stream a caller mu-law media packet -> forwarded upstream as 16kHz PCM16 realtimeInput
        caller_mulaw = base64.b64encode(b"\xff" * 80).decode("ascii")
        await ws._queue.put(json.dumps({
            "event": "media",
            "streamSid": "ST-VX-1",
            "media": {"payload": caller_mulaw},
        }))
        await asyncio.sleep(0.03)
        assert any("realtimeInput" in m for m in vx_ws.sent)

        # Simulate Vertex Live recognizing Hindi ride request -> DialogueEngine moves to ask_pickup
        await vx_q.put({
            "serverContent": {"inputTranscription": {"text": "Auto book karna hai", "finished": True}}
        })
        await asyncio.sleep(0.06)
        assert any(
            "clientContent" in m and ("pickup" in str(m).lower() or "kahan" in str(m).lower())
            for m in vx_ws.sent[2:]
        )

        await ws._queue.put(json.dumps({"event": "stop"}))
        await asyncio.sleep(0.03)
        await task

    asyncio.run(run())


def test_vertex_live_bridge_supports_websockets_14_additional_headers(monkeypatch):
    class FakeWs:
        def __init__(self, incoming: asyncio.Queue):
            self.sent = []
            self.incoming = incoming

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
        captured: dict = {}

        class FakeWsV14Module:
            @staticmethod
            async def connect(url, max_size=None, additional_headers=None):
                captured["url"] = url
                captured["additional_headers"] = additional_headers
                return fake_ws

        monkeypatch.setattr(config, "VERTEX_LIVE_PROJECT", "demo-live")
        monkeypatch.setattr(config, "VERTEX_LIVE_LOCATION", "asia-south1")
        monkeypatch.setattr(config, "VERTEX_LIVE_MODEL", "gemini-3.8-live")
        monkeypatch.setattr(voice, "GEMINI_CONFIGURED", False)
        monkeypatch.setattr(voice, "GEMINI_API_KEY", "")
        monkeypatch.setattr(voice, "websockets", FakeWsV14Module)
        monkeypatch.setattr(voice, "_get_vertex_access_token", lambda: "tok-v14")

        engine = DialogueEngine()
        session = engine.start_call("+919810000001").session
        bridge = voice.GeminiLiveBridge(session, engine, setup_timeout=0.5)
        q.put_nowait({"setupComplete": {"sessionId": "vx-14"}})
        assert await bridge.connect() is True
        assert captured["additional_headers"] == {"Authorization": "Bearer tok-v14"}
        await bridge.close()

    asyncio.run(run())
