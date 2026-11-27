"""
Rule-based NLU: intent detection, entity extraction, and confidence scoring.
No ML models. No external calls. All rules are deterministic.
"""
from __future__ import annotations
import re

# ---------------------------------------------------------------------------
# Intent tokens
# ---------------------------------------------------------------------------

AFFIRMATIVE = {"haan", "ha", "han", "yes", "haa", "theek", "theek hai",
               "bilkul", "zaroor", "acha", "accha", "okay", "ok",
               "ஆம்", "சரி", "ஆமா", "ஆமாம்", "confirm", "done"}

NEGATIVE = {"nahi", "nahin", "naa", "no", "nope", "mat", "mat karo",
            "cancel", "band", "illai", "வேண்டாம்", "இல்லை", "nahi chahiye"}

CORRECTION_MARKERS = {"nahi", "nahin", "naa", "change", "correct", "instead",
                      "மாற்று", "மாற்றவும்", "not", "wrong", "galat"}

RIDE_INTENT = {"ride", "auto", "car", "cab", "taxi", "sawari", "gaadi", "book",
               "jana hai", "jaana hai", "book karna", "book karni",
               "சவாரி", "வாகனம்"}

FOOD_INTENT = {"food", "khana", "khaana", "order", "khane", "dal", "thali",
               "dosa", "idli", "samosa", "puri", "roti", "rice",
               "restaurant", "delivery", "உணவு", "சாப்பிட"}

PAPERWORK_INTENT = {"ration", "card", "renew", "renewal", "kagaz", "document",
                    "form", "ration card", "ரேஷன்", "புதுப்பிக்க"}

RIDE_TYPE_AUTO = {"auto", "auto rickshaw", "rickshaw", "ऑटो"}
RIDE_TYPE_CAR = {"car", "cab", "taxi", "कार"}

# Items that might appear in a food order correction flow
ITEM_QUANTITY_RE = re.compile(
    r"(\d+)\s*(thali|dal|roti|dosa|idli|curd rice|samosa|pani puri|aloo tikki)",
    re.IGNORECASE
)

# Landmark numbers (for numbered-choice responses)
NUMBER_CHOICE_RE = re.compile(r"^\s*([1-9])\s*$")


def _tokenise(text: str) -> set[str]:
    return set(re.sub(r"[^\w\s]", " ", text.lower()).split())


def is_affirmative(text: str) -> bool:
    t = text.lower().strip()
    if t in AFFIRMATIVE:
        return True
    tokens = _tokenise(text)
    return bool(tokens & AFFIRMATIVE)


def is_negative(text: str) -> bool:
    t = text.lower().strip()
    if t in NEGATIVE:
        return True
    tokens = _tokenise(text)
    return bool(tokens & NEGATIVE)


def is_correction(text: str) -> bool:
    tokens = _tokenise(text)
    return bool(tokens & CORRECTION_MARKERS)


def detect_intent(text: str) -> str:
    """Returns 'ride' | 'food' | 'paperwork' | 'unknown'."""
    tokens = _tokenise(text)
    if tokens & RIDE_INTENT:
        return "ride"
    if tokens & FOOD_INTENT:
        return "food"
    if tokens & PAPERWORK_INTENT:
        return "paperwork"
    return "unknown"


def parse_ride_type(text: str) -> str | None:
    tokens = _tokenise(text)
    if tokens & RIDE_TYPE_AUTO:
        return "auto"
    if tokens & RIDE_TYPE_CAR:
        return "car"
    # numbered choice
    m = NUMBER_CHOICE_RE.match(text.strip())
    if m:
        idx = int(m.group(1)) - 1
        if idx == 0:
            return "auto"
        if idx == 1:
            return "car"
    return None


def parse_numbered_choice(text: str, options: list) -> int | None:
    """Return 0-based index from numbered choice like '1', '2', or None."""
    m = NUMBER_CHOICE_RE.match(text.strip())
    if m:
        idx = int(m.group(1)) - 1
        if 0 <= idx < len(options):
            return idx
    return None


def parse_food_items(text: str) -> list[tuple[str, int]]:
    """
    Returns list of (item_name, quantity). E.g. '2 thali' → [('thali', 2)].
    Default quantity 1.
    """
    matches = ITEM_QUANTITY_RE.findall(text)
    if matches:
        return [(name.lower(), int(qty)) for qty, name in matches]
    # Single item without quantity
    items_known = ["thali", "dal", "two roti", "dosa", "idli", "curd rice",
                   "samosa", "pani puri", "aloo tikki"]
    t = text.lower()
    found = []
    for item in items_known:
        if item in t:
            found.append((item, 1))
    return found


def compute_confidence(text: str, is_obscured: bool = False) -> float:
    """
    Heuristic confidence score 0..1.
    In text mode, we default to 0.9 unless:
    - text is very short / empty
    - is_obscured flag is set (from simulator)
    - text is unintelligible
    """
    if is_obscured:
        return 0.4
    t = text.strip()
    if len(t) == 0:
        return 0.0
    if len(t) <= 2:
        return 0.5
    return 0.9
