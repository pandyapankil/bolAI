"""
Key-safe config loader. Never raises on missing .env or missing keys.
"""
from __future__ import annotations
import os


def _env(key: str, default: str = "") -> str:
    return os.environ.get(key, default) or default


GEMINI_API_KEY: str = _env("GEMINI_API_KEY")
TWILIO_ACCOUNT_SID: str = _env("TWILIO_ACCOUNT_SID")
TWILIO_AUTH_TOKEN: str = _env("TWILIO_AUTH_TOKEN")
TWILIO_PHONE_NUMBER: str = _env("TWILIO_PHONE_NUMBER")

GEMINI_CONFIGURED: bool = bool(GEMINI_API_KEY)
TWILIO_CONFIGURED: bool = bool(TWILIO_ACCOUNT_SID and TWILIO_AUTH_TOKEN and TWILIO_PHONE_NUMBER)
MODE: str = "voice_ready" if (GEMINI_CONFIGURED and TWILIO_CONFIGURED) else "text_simulation"

BANNER_TEXT: str = (
    "" if (GEMINI_CONFIGURED and TWILIO_CONFIGURED)
    else "Key not set — add keys in .env to enable live voice"
)
