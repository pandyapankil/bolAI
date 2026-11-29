"""
Key-safe config loader. Auto-loads .env from repo root if present.
Never raises on missing .env or missing keys.
"""
from __future__ import annotations
import os
import secrets
from pathlib import Path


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

TWILIO_ACCOUNT_SID: str = _env("TWILIO_ACCOUNT_SID")
TWILIO_AUTH_TOKEN: str = _env("TWILIO_AUTH_TOKEN")
TWILIO_PHONE_NUMBER: str = _env("TWILIO_PHONE_NUMBER")

# Safety & deployment isolation flags
ENABLE_REAL_SMS: bool = _env("ENABLE_REAL_SMS", "false").lower() == "true"
TWILIO_VALIDATE_SIGNATURE: bool = _env("TWILIO_VALIDATE_SIGNATURE", "false").lower() == "true"
PUBLIC_BASE_URL: str = _env("PUBLIC_BASE_URL", "")
ADMIN_API_TOKEN: str = _env("ADMIN_API_TOKEN", "")
SESSION_TOKEN_SECRET: str = _env("SESSION_TOKEN_SECRET", "") or ADMIN_API_TOKEN or secrets.token_hex(32)
SPEC_STRICT_GREETING: bool = _env("SPEC_STRICT_GREETING", "false").lower() == "true"

GEMINI_CONFIGURED: bool = bool(GEMINI_API_KEY)
TWILIO_CONFIGURED: bool = bool(TWILIO_ACCOUNT_SID and TWILIO_AUTH_TOKEN and TWILIO_PHONE_NUMBER)
MODE: str = (
    "voice_ready" if (GEMINI_CONFIGURED and TWILIO_CONFIGURED)
    else "gemini_voice" if GEMINI_CONFIGURED
    else "text_simulation"
)

BANNER_TEXT: str = (
    "Gemini Voice & Twilio PSTN configured (transport unverified)"
    if (GEMINI_CONFIGURED and TWILIO_CONFIGURED)
    else "Gemini Voice configured (Twilio optional)"
    if GEMINI_CONFIGURED
    else "Key not set — keyless voice mode active (add GEMINI_API_KEY in .env for Gemini Cloud)"
)
