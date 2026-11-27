"""
LanguageDetector: implements SPEC §2 language rules.
  - Mixed Hindi-Tamil opening → Hindi
  - English inside Hindi → stays Hindi
  - Explicit Tamil switch → next reply in Tamil; mirror after
"""
from __future__ import annotations
import re
import unicodedata

# Tamil Unicode block: U+0B80–U+0BFF
_TAMIL_RE = re.compile(r"[\u0B80-\u0BFF]")
# Devanagari: U+0900–U+097F
_DEVANAGARI_RE = re.compile(r"[\u0900-\u097F]")

# Tamil switch phrases (spoken or typed)
_TAMIL_SWITCH_PHRASES = [
    "தமிழில் பேசுங்கள்",
    "tamil",
    "tamizh",
    "tamizil",
    "tamizh pesungal",
    "in tamil",
    "tamil pesungal",
    "switch to tamil",
]

# Hindi intent keywords (even in English script)
_HINDI_INTENT_KEYWORDS = [
    "karna hai", "chahiye", "book", "order", "haan", "nahin", "nahi",
    "aap", "mujhe", "meri", "mera", "yahan", "ghar", "baat",
]


def has_tamil_script(text: str) -> bool:
    return bool(_TAMIL_RE.search(text))


def has_devanagari(text: str) -> bool:
    return bool(_DEVANAGARI_RE.search(text))


def is_explicit_tamil_switch(text: str) -> bool:
    t = text.lower().strip()
    for phrase in _TAMIL_SWITCH_PHRASES:
        if phrase in t:
            return True
    return False


def detect_language(text: str, current_language: str = "hi") -> str:
    """
    Returns the resolved language for the CURRENT turn's input (not the reply).
    Actual reply language is tracked in session.language separately.

    Rules:
    1. If explicit Tamil switch phrase → "ta"
    2. If has Tamil script AND no Devanagari AND no Hindi keywords → "ta"
    3. Mixed HI+TA → "hi"
    4. English inside Hindi → current_language (usually "hi")
    5. Otherwise → current_language
    """
    if is_explicit_tamil_switch(text):
        return "ta"

    has_ta = has_tamil_script(text)
    has_hi = has_devanagari(text)
    t_lower = text.lower()

    has_hindi_kw = any(kw in t_lower for kw in _HINDI_INTENT_KEYWORDS)

    if has_ta and not has_hi and not has_hindi_kw:
        return "ta"

    if has_ta and (has_hi or has_hindi_kw):
        # mixed → Hindi
        return "hi"

    # English-only or romanised → keep current
    return current_language


def update_session_language(text: str, current_language: str) -> tuple[str, bool]:
    """
    Returns (new_language, did_switch).
    new_language is what the NEXT reply should be in.
    """
    detected = detect_language(text, current_language)
    if detected != current_language:
        return detected, True
    return current_language, False


# ---------------------------------------------------------------------------
# Respectful register helpers
# ---------------------------------------------------------------------------

def use_aap(lang: str) -> bool:
    """True for Hindi and Hinglish — always use 'aap' register."""
    return lang in ("hi", "hinglish")
