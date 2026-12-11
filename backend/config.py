"""
Key-safe config loader. Auto-loads .env from repo root if present.
Never raises on missing .env or missing keys.
"""
from __future__ import annotations
import os
import secrets
from pathlib import Path
from typing import Optional


def _load_dotenv() -> None:
    env_path = Path(__file__).resolve().parent.parent / ".env"
    if not env_path.is_file():
        return
    try:
        for raw_line in env_path.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, val = line.split("=", 1)
            key = key.strip()
            val = val.strip().strip('"').strip("'")
            if key and val and not os.environ.get(key):
                os.environ[key] = val
    except OSError:
        pass


_load_dotenv()


def _env(key: str, default: str = "") -> str:
    return (os.environ.get(key, default) or default).strip()


GEMINI_API_KEY: str = _env("GEMINI_API_KEY")
GEMINI_MODEL: str = _env("GEMINI_MODEL", "gemini-3.5-flash-lite")
GEMINI_TTS_MODEL: str = _env("GEMINI_TTS_MODEL", "gemini-2.5-flash-preview-tts")
GEMINI_LIVE_MODEL: str = _env("GEMINI_LIVE_MODEL", "models/gemini-2.5-flash-native-audio-preview-12-2025")

# Setting a project opts browser TTS / ASR and Twilio Live voice into Vertex AI using Application Default Credentials.
VERTEX_TTS_PROJECT: str = _env("VERTEX_TTS_PROJECT")
VERTEX_TTS_LOCATION: str = _env("VERTEX_TTS_LOCATION", "global")
VERTEX_TTS_MODEL: str = _env("VERTEX_TTS_MODEL", "gemini-3.8-flash-tts")
VERTEX_ASR_PROJECT: str = _env("VERTEX_ASR_PROJECT")
VERTEX_ASR_LOCATION: str = _env("VERTEX_ASR_LOCATION", VERTEX_TTS_LOCATION)
VERTEX_ASR_MODEL: str = _env("VERTEX_ASR_MODEL", GEMINI_MODEL)
VERTEX_LIVE_PROJECT: str = _env("VERTEX_LIVE_PROJECT")
VERTEX_LIVE_LOCATION: str = _env("VERTEX_LIVE_LOCATION", "asia-south1")
VERTEX_LIVE_MODEL: str = _env("VERTEX_LIVE_MODEL", "gemini-3.8-live")

TWILIO_ACCOUNT_SID: str = _env("TWILIO_ACCOUNT_SID")
TWILIO_AUTH_TOKEN: str = _env("TWILIO_AUTH_TOKEN")
TWILIO_PHONE_NUMBER: str = _env("TWILIO_PHONE_NUMBER")

# Optional Round 3 pluggable provider & webhook keys (never required for zero-key boot)
SARVAM_API_KEY: str = _env("SARVAM_API_KEY")
BHASHINI_API_KEY: str = _env("BHASHINI_API_KEY")
FULFILLMENT_WEBHOOK_URL: str = _env("FULFILLMENT_WEBHOOK_URL")

# Safety & deployment isolation flags
ENABLE_REAL_SMS: bool = _env("ENABLE_REAL_SMS", "false").lower() == "true"
TWILIO_VALIDATE_SIGNATURE: bool = _env("TWILIO_VALIDATE_SIGNATURE", "false").lower() == "true"
PUBLIC_BASE_URL: str = _env("PUBLIC_BASE_URL", "")
ADMIN_API_TOKEN: str = _env("ADMIN_API_TOKEN", "")
SESSION_TOKEN_SECRET: str = _env("SESSION_TOKEN_SECRET", "") or ADMIN_API_TOKEN or secrets.token_hex(32)
SPEC_STRICT_GREETING: bool = _env("SPEC_STRICT_GREETING", "true").lower() == "true"


def compute_runtime_status(
    *,
    gemini_configured: bool,
    vertex_tts_selected: bool,
    vertex_asr_selected: bool,
    twilio_configured: bool,
    vertex_live_selected: Optional[bool] = None,
) -> dict:
    """
    Compute browser-voice and PSTN-handset readiness.
    GeminiLiveBridge connects to Vertex AI Live via IAM ADC whenever Vertex is
    configured (no GEMINI_API_KEY required), or Google AI Studio when GEMINI_API_KEY is set.
    """
    if vertex_live_selected is None:
        vertex_live_selected = vertex_tts_selected or vertex_asr_selected
    vertex_configured = vertex_tts_selected or vertex_asr_selected or bool(vertex_live_selected)
    browser_voice_ready = vertex_configured or gemini_configured
    handset_ready = (bool(vertex_live_selected) or gemini_configured) and twilio_configured
    mode = (
        "voice_ready" if handset_ready
        else "vertex_voice" if vertex_configured
        else "gemini_voice" if gemini_configured
        else "text_simulation"
    )
    if handset_ready and vertex_live_selected:
        banner = "Vertex AI Voice & Twilio PSTN configured (IAM ADC · Zero API Keys · transport unverified)"
    elif handset_ready and vertex_configured:
        banner = "Vertex AI Browser Voice & Twilio/Gemini Handset PSTN configured (transport unverified)"
    elif handset_ready:
        banner = "Gemini Voice & Twilio PSTN configured (transport unverified)"
    elif vertex_configured and twilio_configured:
        banner = "Vertex AI Browser Voice active (Twilio handset bridge requires Vertex Live or GEMINI_API_KEY)"
    elif vertex_configured:
        banner = "Vertex AI Voice active (IAM ADC · Zero API Keys)"
    elif gemini_configured:
        banner = "Gemini Voice configured (Twilio optional)"
    else:
        banner = "Key not set — keyless voice mode active (add GEMINI_API_KEY in .env for Gemini Cloud)"
    return {
        "gemini_configured": gemini_configured,
        "vertex_configured": vertex_configured,
        "vertex_tts_selected": vertex_tts_selected,
        "vertex_asr_selected": vertex_asr_selected,
        "vertex_live_selected": bool(vertex_live_selected),
        "twilio_configured": twilio_configured,
        "browser_voice_ready": browser_voice_ready,
        "handset_ready": handset_ready,
        "mode": mode,
        "banner_text": banner,
    }


GEMINI_CONFIGURED: bool = bool(GEMINI_API_KEY)
VERTEX_CONFIGURED: bool = bool(VERTEX_TTS_PROJECT or VERTEX_ASR_PROJECT or VERTEX_LIVE_PROJECT)
TWILIO_CONFIGURED: bool = bool(TWILIO_ACCOUNT_SID and TWILIO_AUTH_TOKEN and TWILIO_PHONE_NUMBER)

_INITIAL_STATUS = compute_runtime_status(
    gemini_configured=GEMINI_CONFIGURED,
    vertex_tts_selected=bool(VERTEX_TTS_PROJECT),
    vertex_asr_selected=bool(VERTEX_ASR_PROJECT or VERTEX_TTS_PROJECT),
    vertex_live_selected=bool(VERTEX_LIVE_PROJECT or VERTEX_TTS_PROJECT or VERTEX_ASR_PROJECT),
    twilio_configured=TWILIO_CONFIGURED,
)
BROWSER_VOICE_READY: bool = _INITIAL_STATUS["browser_voice_ready"]
HANDSET_READY: bool = _INITIAL_STATUS["handset_ready"]
MODE: str = _INITIAL_STATUS["mode"]
BANNER_TEXT: str = _INITIAL_STATUS["banner_text"]
