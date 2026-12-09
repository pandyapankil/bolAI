"""Offline coverage for opt-in Vertex audio (TTS & ASR), bilingual greeting TTS, and readiness status."""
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


def test_status_separates_browser_and_handset_readiness_with_vertex_plus_twilio_without_gemini_key(monkeypatch):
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

    # 1. Vertex + Twilio WITHOUT GEMINI_API_KEY -> browser voice ready, handset NOT ready!
    monkeypatch.setattr(config, 'VERTEX_TTS_PROJECT', 'demo')
    monkeypatch.setattr(config, 'TWILIO_CONFIGURED', True)
    monkeypatch.setattr(config, 'GEMINI_CONFIGURED', False)
    st, data = asyncio.run(get_status())
    assert st == 200
    assert data['browser_voice_ready'] is True
    assert data['handset_ready'] is False
    assert data['mode'] == 'vertex_voice'
    assert data['mode'] != 'voice_ready'
    assert 'GEMINI_API_KEY' in data['banner_text']

    # 2. Gemini API key + Twilio -> handset ready
    monkeypatch.setattr(config, 'GEMINI_CONFIGURED', True)
    st2, data2 = asyncio.run(get_status())
    assert st2 == 200
    assert data2['browser_voice_ready'] is True
    assert data2['handset_ready'] is True
    assert data2['mode'] == 'voice_ready'
