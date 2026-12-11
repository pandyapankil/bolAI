"""
LanguageDetector: implements SPEC §2 language rules + Marathi regional pack.
  - Mixed Hindi-Tamil opening -> Hindi
  - English inside Hindi -> stays Hindi
  - Explicit Tamil switch -> next reply in Tamil; mirror after
  - Explicit Hindi switch -> next reply in Hindi; mirror after
  - Explicit Marathi switch / Marathi cues -> next reply in Marathi; mirror after
"""
from __future__ import annotations
import re

# Tamil Unicode block: U+0B80–U+0BFF
_TAMIL_RE = re.compile(r"[\u0B80-\u0BFF]")
# Devanagari: U+0900–U+097F
_DEVANAGARI_RE = re.compile(r"[\u0900-\u097F]")

_TAMIL_SWITCH_PHRASES = [
    "தமிழில் பேசுங்கள்",
    "தமிழில்",
    "tamizh pesungal",
    "tamil pesungal",
    "switch to tamil",
    "in tamil",
    "tamizh",
    "tamizil",
    "tamil",
]

_HINDI_SWITCH_PHRASES = [
    "hindi mein boliye",
    "hindi mein",
    "in hindi",
    "speak hindi",
    "hindi boliye",
    "switch to hindi",
    "हिन्दी",
    "हिंदी",
]

_MARATHI_SWITCH_PHRASES = [
    "मराठीत बोला",
    "मराठी मध्ये बोला",
    "मराठीत",
    "मराठी",
    "marathi madhe bola",
    "marathi mein",
    "in marathi",
    "speak marathi",
    "marathi bola",
    "switch to marathi",
    "marathi",
]

_HINDI_INTENT_KEYWORDS = [
    "karna hai", "chahiye", "book", "order", "haan", "nahin", "nahi",
    "aap", "mujhe", "meri", "mera", "yahan", "ghar", "baat",
]

_HINDI_ONLY_DEVANAGARI = {"चाहिए", "नहीं", "है", "हैं", "कहाँ", "कहां", "कैसे", "कृपया"}
_MARATHI_CUE_TOKENS = {
    "पाहिजे", "आहे", "आहेत", "नाही", "नको", "कुठे", "कुठून",
    "करायचे", "करायचं", "होय", "बोला", "रिक्षा", "जेवण", "विमा", "नूतनीकरण",
    "pahije", "aahe", "kuthun", "kuthe", "karayche", "hoy", "nako", "riksha", "jevan",
}


def has_tamil_script(text: str) -> bool:
    return bool(_TAMIL_RE.search(text))


def has_devanagari(text: str) -> bool:
    return bool(_DEVANAGARI_RE.search(text))


def is_explicit_tamil_switch(text: str) -> bool:
    t = text.lower().strip()
    return any(phrase in t for phrase in _TAMIL_SWITCH_PHRASES)


def is_explicit_hindi_switch(text: str) -> bool:
    t = text.lower().strip()
    return any(phrase in t for phrase in _HINDI_SWITCH_PHRASES)


def is_explicit_marathi_switch(text: str) -> bool:
    t = text.lower().strip()
    return any(phrase in t for phrase in _MARATHI_SWITCH_PHRASES)


def is_language_switch_only(text: str) -> bool:
    """
    True only when the utterance is purely a language-switch request and
    carries no extra slot/entity text once the switch phrase is removed.
    """
    if not (is_explicit_tamil_switch(text) or is_explicit_hindi_switch(text) or is_explicit_marathi_switch(text)):
        return False
    remaining = text.lower().strip()
    for phrase in _TAMIL_SWITCH_PHRASES + _HINDI_SWITCH_PHRASES + _MARATHI_SWITCH_PHRASES:
        remaining = remaining.replace(phrase, " ")
    # Strip filler words and punctuation
    remaining = re.sub(r"[^\w\s\u0900-\u097F\u0B80-\u0BFF]", " ", remaining)
    filler = {"please", "plz", "speak", "in", "mein", "madhe", "boliye", "bola", "baat", "karo", "kariye", "kara"}
    leftover = [w for w in remaining.split() if w not in filler]
    return len(leftover) == 0


def detect_language(text: str, current_language: str = "hi") -> str:
    """
    Returns the resolved language for the CURRENT turn's input.
    """
    if is_explicit_tamil_switch(text):
        return "ta"
    if is_explicit_hindi_switch(text):
        return "hi"
    if is_explicit_marathi_switch(text):
        return "mr"

    has_ta = has_tamil_script(text)
    has_hi = has_devanagari(text)
    t_lower = text.lower()
    has_hindi_kw = any(kw in t_lower for kw in _HINDI_INTENT_KEYWORDS)

    words = {w.strip(".,?!।…") for w in t_lower.split() if w.strip(".,?!।…")}
    if not has_ta and (words & _MARATHI_CUE_TOKENS) and not (words & _HINDI_ONLY_DEVANAGARI) and not has_hindi_kw:
        return "mr"

    if has_ta and not has_hi and not has_hindi_kw:
        return "ta"

    if has_ta and (has_hi or has_hindi_kw):
        return "hi"

    return current_language


def update_session_language(text: str, current_language: str) -> tuple[str, bool]:
    """Returns (new_language, did_switch)."""
    detected = detect_language(text, current_language)
    if detected != current_language:
        return detected, True
    return current_language, False


def use_aap(lang: str) -> bool:
    """True for Hindi and Hinglish — always use 'aap' register."""
    return lang in ("hi", "hinglish")
