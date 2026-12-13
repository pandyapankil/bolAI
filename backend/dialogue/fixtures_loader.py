"""
Loads fixtures.json and provides indexed access to landmarks, restaurants,
rides, driver, paperwork, and callers. This is the single source of truth —
no data is invented anywhere in the codebase.
"""
from __future__ import annotations
from dataclasses import dataclass
import json
import os
import re
from typing import Optional
from . import nlu

_FIXTURES_PATH = os.path.join(os.path.dirname(__file__), "../../fixtures.json")


def _load() -> dict:
    with open(os.path.abspath(_FIXTURES_PATH), "r", encoding="utf-8") as f:
        return json.load(f)


_DATA: dict = _load()


def normalize_phone(phone: str) -> str:
    cleaned = re.sub(r"[\s\-()]+", "", (phone or "").strip())
    if re.fullmatch(r"\d{10}", cleaned):
        return f"+91{cleaned}"
    if re.fullmatch(r"0\d{10}", cleaned):
        return f"+91{cleaned[1:]}"
    if re.fullmatch(r"91\d{10}", cleaned):
        return f"+{cleaned}"
    return cleaned


# ---------------------------------------------------------------------------
# Landmarks (with Devanagari / Tamil / Marathi spoken recognizer aliases)
# ---------------------------------------------------------------------------

_LANDMARK_INDIC_ALIASES: dict[str, list[str]] = {
    "Sai Baba Mandir": [
        "साईं बाबा मंदिर", "साई बाबा मंदिर", "साईबाबा मंदिर", "मंदिर",
        "சாய் பாபா மந்திர்", "சாய்பாபா கோவில்", "கோவில்", "மந்திர்",
    ],
    "Sharma ji ki Dukaan": [
        "शर्मा जी की दुकान", "शर्माजीचे दुकान", "किराना", "दुकान",
        "சர்மா கடை", "மளிகை கடை", "கடை",
    ],
    "Rajiv Chowk Metro": [
        "राजीव चौक मेट्रो", "राजीव चौक", "मेट्रो", "मेट्रो स्टेशन",
        "ராஜீவ் சௌக் மெட்ரோ", "மெட்ரோ",
    ],
    "Indira Nagar Gate": [
        "इंदिरा नगर गेट", "इंदिरा नगर", "गेट",
        "இந்திரா நகர் கேட்", "இந்திரா நகர்",
    ],
    "Railway Station": [
        "रेलवे स्टेशन", "रेल्वे स्टेशन", "स्टेशन",
        "ரயில் நிலையம்", "ரயில்வே ஸ்டேஷன்", "ஸ்டேஷன்",
    ],
}


class Landmark:
    def __init__(self, d: dict):
        self.name: str = d["name"]
        base_aliases = [nlu.normalize_indic(a).lower() for a in d.get("aliases", [])]
        indic = [nlu.normalize_indic(a).lower() for a in _LANDMARK_INDIC_ALIASES.get(self.name, [])]
        self.aliases: list[str] = base_aliases + indic

    def matches(self, text: str) -> bool:
        t = nlu.normalize_indic(text).lower().strip()
        if t == self.name.lower():
            return True
        return any(a in t for a in self.aliases)

    def match_score(self, text: str) -> float:
        """0..1 fuzzy score. 1 = exact alias, 0.75 = substring alias, 0.5 = word overlap."""
        t = nlu.normalize_indic(text).lower().strip()
        if not t:
            return 0.0
        if t == self.name.lower() or any(a == t for a in self.aliases):
            return 1.0
        if any(a in t or t in a for a in self.aliases):
            return 0.75
        name_words = nlu._tokenise(self.name)
        text_words = nlu._tokenise(t)
        if name_words & text_words:
            return 0.5
        return 0.0


LANDMARKS: list[Landmark] = [Landmark(d) for d in _DATA["landmarks"]]


EXTERNAL_PLACES = {
    "jaipur", "jodhpur", "udaipur", "agra", "delhi", "mumbai", "pune",
    "bangalore", "bengaluru", "chennai", "hyderabad", "kolkata", "lucknow",
    "chandigarh", "noida", "gurgaon", "gurugram", "faridabad", "varanasi",
    "patna", "bhopal", "indore", "ahmedabad", "surat",
    "जयपुर", "दिल्ली", "मुंबई", "पुणे", "नोएडा", "गुड़गांव",
    "ஜெய்ப்பூர்", "டெல்லி", "மும்பை", "சென்னை", "மதுரை",
}

EXTERNAL_PLACE_PHRASES = ("new delhi", "hawa mahal", "taj mahal", "india gate", "हवा महल", "ஹவா மஹால்")

_LOCAL_AREA_TOKENS = {
    "indirapuram", "waala", "wala", "wali", "local", "yahan", "yahin", "demo", "ghaziabad",
    "इंदिरापुरम", "वाला", "वाली", "यहीं", "यहाँ", "येथील", "இந்திராபுரம்",
}

_BENIGN_TURN_TOKENS = {
    # Connectors / prepositions / pronouns / politeness
    "se", "to", "from", "tak", "at", "on", "in", "by", "near", "paas", "pas",
    "ke", "ka", "ki", "ko", "pe", "par", "me", "mein", "aur", "ya", "or", "and",
    "the", "a", "an", "this", "that", "here", "there", "i", "me", "my", "mera", "meri", "mere",
    "apna", "apne", "hum", "mujhe", "humein", "humko", "aap", "ji", "bhai", "amma",
    "can", "you", "could", "would", "get", "find", "book", "take", "drop",
    # Ride / route / food intent & conversational tokens
    "pickup", "pick", "up", "destination", "address", "delivery", "area",
    "landmark", "sawaar", "uthao", "uthana", "jaana", "jana", "jaunga", "jaungi",
    "jau", "janaa", "aana", "ana", "chahiye", "chahte", "chahti", "karo",
    "karna", "karein", "karen", "karne", "kar", "kiya", "ride", "auto", "car",
    "cab", "taxi", "rickshaw", "sawari", "gaadi",
    "order", "khana", "food", "hai", "hain", "ho", "tha", "thi",
    "please", "pls", "go", "going", "want", "need", "reach", "send", "bhej", "bhejo",
    "lena", "le", "lo", "do", "de", "dena", "haan", "ha", "yes", "ok", "okay",
    "theek", "thik", "nahi", "no", "not", "1", "2", "3", "one", "two", "three",
    # Hindi Devanagari conversational tokens
    "नमस्ते", "से", "तक", "को", "में", "पर", "पे", "के", "का", "की", "पास", "जवळ", "नजदीक",
    "जाना", "जाऊंगा", "जाऊंगी", "आना", "चाहिए", "चाहते", "बुक", "करना", "करो", "करें",
    "है", "हैं", "हो", "ऑटो", "कार", "राइड", "पिकअप", "सवार", "पहुंचना", "खाना",
    "ऑर्डर", "डिलीवरी", "पता", "जी", "भाई", "हाँ", "हां", "नहीं", "ठीक",
    # Marathi conversational tokens
    "नमस्कार", "पासून", "पर्यंत", "जायचे", "जायचं", "पाहिजे", "आहे", "आहेत",
    "रिक्षा", "गाडी", "जेवण", "करायचे", "करा", "होय", "नाही", "नको", "कुठे", "कुठून",
    # Tamil conversational tokens
    "வணக்கம்", "தமிழில்", "பேசுங்கள்", "இருந்து", "இல்", "போக", "செல்ல", "வேண்டும்",
    "அருகில்", "பக்கம்", "ஆட்டோ", "கார்", "பயணம்", "டெலிவரி", "ஆர்டர்", "உதவி",
    "பண்ண", "பண்ணுங்க", "ஆம்", "இல்லை", "சரி", "அம்மா", "ஐயா", "ஏற", "புறப்படும்",
}

_HOME_TOKENS = {"ghar", "home", "घर", "வீடு"}


def has_external_place(text: str) -> bool:
    low = nlu.normalize_indic(text).lower()
    tokens = nlu._tokenise(low)
    return bool(tokens & EXTERNAL_PLACES) or any(p in low for p in EXTERNAL_PLACE_PHRASES)


def has_unknown_place_tokens(text: str) -> bool:
    """
    True when an utterance includes non-conversational words (e.g. 'HSR Layout' or 'Airport')
    after ruling out known landmarks, vague pickup phrases, and external cities.
    """
    tokens = nlu._tokenise(text or "")
    if not tokens:
        return False
    explained = (
        set(_LOCAL_AREA_TOKENS)
        | set(_BENIGN_TURN_TOKENS)
        | nlu.RIDE_INTENT
        | nlu.RIDE_TYPE_AUTO
        | nlu.RIDE_TYPE_CAR
        | nlu.CORRECTION_MARKERS
        | {"hi", "bhi", "sirf", "only", "chalenge", "chalna", "chalein", "please"}
    )
    return bool(tokens - explained)


def has_unrecognized_qualifier(text: str, lm: Landmark) -> bool:
    """
    True when an utterance containing a landmark also includes unrecognized qualifier
    tokens (e.g. 'Patiala railway station' -> 'patiala') rather than pure local/turn words.
    """
    tokens = nlu._tokenise(text)
    if not tokens:
        return False
    explained = set(_LOCAL_AREA_TOKENS) | set(_BENIGN_TURN_TOKENS)
    explained |= nlu._tokenise(lm.name)
    for alias in lm.aliases:
        explained |= nlu._tokenise(alias)
    return bool(tokens - explained)


def inspect_landmark_candidate(text: str) -> tuple[Optional[Landmark], Optional[str]]:
    """
    Inspect a location phrase:
    - Returns (Landmark, None) on a clean match to an Indirapuram fixture landmark.
    - Returns (None, candidate_name) when it matches a fixture landmark with an unrecognized
      qualifier (e.g. 'Patiala railway station' -> (None, 'Railway Station')).
    - Returns (None, None) when no fixture landmark applies (empty, vague, external, or unknown).
    """
    if not text or not text.strip():
        return None, None
    _, replacement = nlu.extract_correction_parts(text)
    target = replacement or text
    if is_vague_pickup(target) or has_external_place(target):
        return None, None
    scored = [(lm, lm.match_score(target)) for lm in LANDMARKS]
    best = max(scored, key=lambda x: x[1])
    if best[1] < 0.5:
        return None, None
    if has_unrecognized_qualifier(target, best[0]):
        return None, best[0].name
    return best[0], None


def resolve_landmark(text: str) -> Optional[Landmark]:
    """
    Return the best-match landmark or None if score < 0.5 or qualified/external.
    If text is a correction ('Metro nahi, Railway Station'), resolve the replacement part first.
    Never silently alias external-city or qualified places (e.g. 'Patiala railway station')
    to Indirapuram fixtures.
    """
    lm, _ = inspect_landmark_candidate(text)
    return lm


def ambiguous_landmarks(text: str) -> list[Landmark]:
    """Return all clean landmarks that have score >= 0.5 (for ambiguity detection)."""
    if is_vague_pickup(text) or has_external_place(text):
        return []
    return [
        lm for lm in LANDMARKS
        if lm.match_score(text) >= 0.5 and not has_unrecognized_qualifier(text, lm)
    ]


VAGUE_PICKUP_PHRASES = {
    "ghar", "ghar se", "yahin", "yahin se", "yahan", "yahan se",
    "idhar", "here", "home", "apne ghar", "apna ghar",
    "ghar pe", "ghar par",
    "घर", "घर से", "यहीं से", "यहाँ से", "यहां से", "घरातून", "इथून",
    "வீடு", "வீட்டில் இருந்து", "இங்கிருந்து",
}


def is_vague_pickup(text: str) -> bool:
    t = nlu.normalize_indic(text).lower().strip()
    if t in VAGUE_PICKUP_PHRASES or t.startswith("ghar") or t.startswith("घर"):
        return True
    tokens = nlu._tokenise(t)
    if tokens & _HOME_TOKENS:
        return True
    return any(p in t for p in VAGUE_PICKUP_PHRASES if len(p) >= 4)


def is_home_pickup(text: str) -> bool:
    tokens = nlu._tokenise(text or "")
    low = nlu.normalize_indic(text or "").lower()
    return bool(tokens & _HOME_TOKENS) or any(h in low for h in _HOME_TOKENS)


def is_external_confirmation(text: str) -> bool:
    """True when caller answers that a qualified place is outside Indirapuram / another city."""
    low = nlu.normalize_indic(text or "").lower()
    if has_external_place(text) or nlu.is_negative(text):
        return True
    return any(p in low for p in (
        "kisi aur", "aur shehar", "aur shahar", "doosra", "doosre", "dusra", "dusre",
        "bahar", "other city", "outside", "different",
        "किसी और", "दूसरे शहर", "बाहर", "दुसऱ्या", "வேறு ஊர்", "வெளியூர்",
    ))


def is_local_confirmation(text: str) -> bool:
    """True when caller confirms the local Indirapuram landmark (e.g. 'Indirapuram waala')."""
    if is_external_confirmation(text):
        return False
    tokens = nlu._tokenise(text or "")
    if tokens & {"indirapuram", "waala", "wala", "wali", "local", "yahan", "yahin", "इंदिरापुरम", "यहीं", "यहाँ", "இந்திராபுரம்"}:
        return True
    return nlu.is_affirmative(text)


# ---------------------------------------------------------------------------
# Restaurants and menus
# ---------------------------------------------------------------------------

_RESTAURANT_INDIC_ALIASES: dict[str, list[str]] = {
    "Sharmaji Ka Dhaba": ["शर्माजी का ढाबा", "शर्माजी ढाबा", "ढाबा", "சர்மாஜி", "தாபா"],
    "Annapurna Mess": ["अन्नपूर्णा मेस", "अन्नपूर्णा", "அன்னபூர்ணா", "மெஸ்"],
    "Bhairo Chaat House": ["भैरो चाट हाउस", "भैरो चाट", "चाट हाउस", "பைரோ", "சாட்"],
}


class MenuItem:
    def __init__(self, d: dict):
        self.item: str = d["item"]
        self.price: int = d["price"]


class Restaurant:
    def __init__(self, d: dict):
        self.name: str = d["name"]
        self.menu: list[MenuItem] = [MenuItem(m) for m in d["menu"]]
        self.prep_minutes: int = d["prep_minutes"]

    def find_item(self, text: str) -> Optional[MenuItem]:
        t = nlu.normalize_indic(text).lower().strip()
        for mi in self.menu:
            if mi.item.lower() == t:
                return mi
        for mi in self.menu:
            if mi.item.lower() in t or (len(t) >= 3 and t in mi.item.lower()):
                return mi
        return None


RESTAURANTS: list[Restaurant] = [Restaurant(d) for d in _DATA["restaurants"]]

_RESTAURANT_INDEX: dict[str, Restaurant] = {}
for r in RESTAURANTS:
    _RESTAURANT_INDEX[r.name.lower()] = r
    for word in r.name.lower().split():
        if len(word) >= 3:
            _RESTAURANT_INDEX[word] = r
    for alias in _RESTAURANT_INDIC_ALIASES.get(r.name, []):
        _RESTAURANT_INDEX[alias.lower()] = r


def resolve_restaurant(text: str) -> Optional[Restaurant]:
    _, replacement = nlu.extract_correction_parts(text)
    t = nlu.normalize_indic(replacement or text).lower()
    for r in RESTAURANTS:
        if r.name.lower() in t:
            return r
    for key, r in _RESTAURANT_INDEX.items():
        if key in t:
            return r
    return None


# ---------------------------------------------------------------------------
# Rides
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class RideOption:
    type: str
    fare: int
    eta_minutes: int
    provider: str = ""

    def matches(self, text: str) -> bool:
        t = nlu.normalize_indic(text).lower()
        return (
            self.type in t
            or (self.type == "auto" and any(w in t for w in ("auto", "rickshaw", "ऑटो", "रिक्शा", "रिक्षा", "ஆட்டோ")))
            or (self.type == "car" and any(w in t for w in ("car", "cab", "taxi", "कार", "टैक्सी", "कैब", "गाडी", "கார்", "டாக்ஸி")))
        )


RIDES: list[RideOption] = [RideOption(**d) for d in _DATA["rides"]]
DRIVER: dict = _DATA["driver"]


def demo_ride_quotes() -> list[RideOption]:
    """Flat demo fares. Missing or unavailable providers never get a made-up quote."""
    return [RideOption(**row) for row in _DATA.get("demo_ride_quotes", []) if row.get("fare") is not None][:3]


def resolve_ride(text: str) -> Optional[RideOption]:
    _, replacement = nlu.extract_correction_parts(text)
    target = replacement or text
    for r in RIDES:
        if r.matches(target):
            return r
    return None


# ---------------------------------------------------------------------------
# Paperwork
# ---------------------------------------------------------------------------

PAPERWORK: dict = _DATA["paperwork"]
PAPERWORK_FIELDS: list[str] = PAPERWORK["fields_to_confirm"]

PAPERWORK_LABELS = {
    "full_name": "naam",
    "ration_card_number": "ration card number",
    "address_landmark": "address",
    "mobile": "mobile number",
    "mock_id": "ID",
}

PAPERWORK_LABELS_TAMIL = {
    "full_name": "பெயர்",
    "ration_card_number": "ரேஷன் கார்டு எண்",
    "address_landmark": "முகவரி",
    "mobile": "மொபைல் எண்",
    "mock_id": "அடையாள எண்",
}

PAPERWORK_LABELS_MARATHI = {
    "full_name": "नाव",
    "ration_card_number": "रेशन कार्ड नंबर",
    "address_landmark": "पत्ता",
    "mobile": "मोबाईल नंबर",
    "mock_id": "ओळखपत्र",
}


# ---------------------------------------------------------------------------
# Callers
# ---------------------------------------------------------------------------

class CallerProfile:
    def __init__(self, d: dict):
        self.name: str = d["name"]
        self.phone: str = d["phone"]
        self.age: int = d["age"]
        self.language: str = d["language"]   # "haryanvi_hindi" | "tamil" | "hinglish" | "marathi"
        self.traits: list[str] = d.get("traits", [])

    @property
    def lang_code(self) -> str:
        if self.language == "tamil":
            return "ta"
        if self.language == "marathi":
            return "mr"
        if self.language == "hinglish":
            return "hinglish"
        return "hi"


CALLERS: list[CallerProfile] = [CallerProfile(d) for d in _DATA["callers"]]
_CALLER_BY_PHONE: dict[str, CallerProfile] = {normalize_phone(c.phone): c for c in CALLERS}
_CALLER_BY_NAME: dict[str, CallerProfile] = {c.name.lower(): c for c in CALLERS}


def find_caller_by_phone(phone: str) -> Optional[CallerProfile]:
    return _CALLER_BY_PHONE.get(normalize_phone(phone))


def find_caller_by_name(name: str) -> Optional[CallerProfile]:
    return _CALLER_BY_NAME.get(nlu.normalize_indic(name).lower().strip())


def all_callers() -> list[CallerProfile]:
    return CALLERS
