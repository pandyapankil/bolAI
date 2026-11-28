"""
Rule-based NLU: intent detection, entity extraction, and confidence scoring.
No ML models. No external calls. All rules are deterministic.
"""
from __future__ import annotations
import re

# ---------------------------------------------------------------------------
# Intent tokens
# ---------------------------------------------------------------------------

AFFIRMATIVE = {
    "haan", "ha", "han", "yes", "haa", "haanji", "haanjee", "ji",
    "theek", "theek hai", "bilkul", "zaroor", "acha", "accha",
    "okay", "ok", "ஆம்", "சரி", "ஆமா", "ஆமாம்", "confirm", "done",
}

AFFIRMATIVE_PHRASES = (
    "haan ji", "ha ji", "ji haan", "theek hai", "haanji", "bilkul sahi",
)

NEGATIVE = {
    "nahi", "nahin", "naa", "no", "nope", "mat", "mat karo",
    "cancel", "band", "illai", "வேண்டாம்", "இல்லை", "nahi chahiye",
}

CORRECTION_MARKERS = {
    "nahi", "nahin", "naa", "change", "correct", "instead",
    "மாற்று", "மாற்றவும்", "not", "wrong", "galat", "bajaay", "bajay",
}

RIDE_INTENT = {
    "ride", "auto", "car", "cab", "taxi", "sawari", "gaadi", "book",
    "jana hai", "jaana hai", "book karna", "book karni",
    "சவாரி", "வாகனம்",
}

FOOD_INTENT = {
    "food", "khana", "khaana", "order", "khane", "dal", "thali",
    "dosa", "idli", "samosa", "puri", "roti", "rice",
    "restaurant", "delivery", "உணவு", "சாப்பிட",
}

PAPERWORK_INTENT = {
    "ration", "card", "renew", "renewal", "kagaz", "document",
    "form", "ration card", "ரேஷன்", "புதுப்பிக்க",
}

RIDE_TYPE_AUTO = {"auto", "auto rickshaw", "rickshaw", "ऑटो"}
RIDE_TYPE_CAR = {"car", "cab", "taxi", "कार"}

# Items that might appear in a food order flow
ITEM_QUANTITY_RE = re.compile(
    r"(\d+)\s*(two roti|thali|dal|roti|dosa|idli|curd rice|samosa|pani puri|aloo tikki)",
    re.IGNORECASE,
)

# Numbered choices: "1", "1.", "option 1", "number 2", "1st", "first", "pehla", etc.
NUMBER_CHOICE_RE = re.compile(
    r"^\s*(?:(?:option|number|no\.?|choice)\s*)?([1-9])\.?\s*$",
    re.IGNORECASE,
)

ORDINAL_WORDS = {
    "first": 0, "1st": 0, "one": 0, "pehla": 0, "pehle": 0, "ek": 0, "முதல்": 0,
    "second": 1, "2nd": 1, "two": 1, "doosra": 1, "dusra": 1, "do": 1, "இரண்டாவது": 1,
    "third": 2, "3rd": 2, "three": 2, "teesra": 2, "tisra": 2, "teen": 2, "மூன்றாவது": 2,
}


def _tokenise(text: str) -> set[str]:
    return set(re.sub(r"[^\w\s]", " ", text.lower()).split())


def extract_correction_parts(text: str) -> tuple[str | None, str | None]:
    """
    For utterances like 'Metro nahi, Railway Station' or 'Auto nahi, Car',
    return (negated_part, replacement_part).
    """
    m = re.split(
        r"\b(?:nahi|nahin|naa|not|instead of)\b[,:\s]*",
        text.strip(),
        maxsplit=1,
        flags=re.IGNORECASE,
    )
    if len(m) == 2 and m[1].strip():
        return m[0].strip(), m[1].strip()
    return None, None


def is_affirmative(text: str) -> bool:
    t = text.lower().strip()
    if t in AFFIRMATIVE or any(p in t for p in AFFIRMATIVE_PHRASES):
        return True
    tokens = _tokenise(text)
    if tokens & NEGATIVE:
        return False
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
    t_lower = text.lower()
    tokens = _tokenise(text)
    if (tokens & RIDE_INTENT) or any(p in t_lower for p in ("auto book", "ride chahiye", "book karna", "cab book")):
        return "ride"
    if (tokens & FOOD_INTENT) or any(p in t_lower for p in ("khana order", "food order")):
        return "food"
    if (tokens & PAPERWORK_INTENT) or "ration card" in t_lower:
        return "paperwork"
    return "unknown"


def parse_ride_type(text: str) -> str | None:
    _, replacement = extract_correction_parts(text)
    target = replacement or text
    tokens = _tokenise(target)
    if tokens & RIDE_TYPE_AUTO:
        return "auto"
    if tokens & RIDE_TYPE_CAR:
        return "car"
    idx = parse_numbered_choice(target, ["auto", "car"])
    if idx == 0:
        return "auto"
    if idx == 1:
        return "car"
    return None


def parse_numbered_choice(text: str, options: list) -> int | None:
    """Return 0-based index from numbered choice like '1', '1.', 'option 2', 'first', or None."""
    t = text.strip().lower()
    m = NUMBER_CHOICE_RE.match(t)
    if m:
        idx = int(m.group(1)) - 1
        if 0 <= idx < len(options):
            return idx
    if t in ORDINAL_WORDS:
        idx = ORDINAL_WORDS[t]
        if 0 <= idx < len(options):
            return idx
    return None


def parse_food_items(text: str) -> list[tuple[str, int]]:
    """
    Returns list of (item_name, quantity). E.g. '2 thali' -> [('thali', 2)].
    Default quantity 1.
    """
    matches = ITEM_QUANTITY_RE.findall(text)
    if matches:
        normalized: list[tuple[str, int]] = []
        for qty, name in matches:
            n = name.lower()
            if n == "roti":
                n = "two roti"
            normalized.append((n, int(qty)))
        return normalized

    items_known = [
        "thali", "dal", "two roti", "roti", "dosa", "idli",
        "curd rice", "samosa", "pani puri", "aloo tikki",
    ]
    t = text.lower()
    found = []
    seen = set()
    for item in items_known:
        if item in t:
            canonical = "two roti" if item == "roti" else item
            if canonical not in seen:
                seen.add(canonical)
                found.append((canonical, 1))
    return found


def compute_confidence(text: str, is_obscured: bool = False) -> float:
    """
    Heuristic confidence score 0..1.
    Valid short replies like '1', '2', 'ok', 'ha', 'ஆம்' are high-confidence.
    """
    if is_obscured:
        return 0.4
    t = text.strip()
    if len(t) == 0:
        return 0.0
    if NUMBER_CHOICE_RE.match(t) or t.lower() in AFFIRMATIVE or t.lower() in NEGATIVE:
        return 0.9
    if len(t) <= 2:
        return 0.5
    return 0.9
