"""
Loads fixtures.json and provides indexed access to landmarks, restaurants,
rides, driver, paperwork, and callers. This is the single source of truth —
no data is invented anywhere in the codebase.
"""
from __future__ import annotations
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
# Landmarks
# ---------------------------------------------------------------------------

class Landmark:
    def __init__(self, d: dict):
        self.name: str = d["name"]
        self.aliases: list[str] = [a.lower() for a in d.get("aliases", [])]

    def matches(self, text: str) -> bool:
        t = text.lower().strip()
        if t == self.name.lower():
            return True
        return any(a in t for a in self.aliases)

    def match_score(self, text: str) -> float:
        """0..1 fuzzy score. 1 = exact alias, 0.5 = partial."""
        t = text.lower().strip()
        if not t:
            return 0.0
        if t == self.name.lower():
            return 1.0
        for a in self.aliases:
            if a == t:
                return 1.0
            if a in t or t in a:
                return 0.75
        name_words = set(self.name.lower().split())
        text_words = set(t.split())
        overlap = name_words & text_words
        if overlap:
            return 0.5
        return 0.0


LANDMARKS: list[Landmark] = [Landmark(d) for d in _DATA["landmarks"]]


def resolve_landmark(text: str) -> Optional[Landmark]:
    """
    Return the best-match landmark or None if score < 0.5.
    If text is a correction ('Metro nahi, Railway Station'), resolve the replacement part first.
    """
    if not text or not text.strip():
        return None
    _, replacement = nlu.extract_correction_parts(text)
    target = replacement or text
    scored = [(lm, lm.match_score(target)) for lm in LANDMARKS]
    best = max(scored, key=lambda x: x[1])
    if best[1] >= 0.5:
        return best[0]
    if replacement:
        scored_full = [(lm, lm.match_score(text)) for lm in LANDMARKS]
        best_full = max(scored_full, key=lambda x: x[1])
        return best_full[0] if best_full[1] >= 0.5 else None
    return None


def ambiguous_landmarks(text: str) -> list[Landmark]:
    """Return all landmarks that have score >= 0.5 (for ambiguity detection)."""
    return [lm for lm in LANDMARKS if lm.match_score(text) >= 0.5]


VAGUE_PICKUP_PHRASES = {
    "ghar", "ghar se", "yahin", "yahin se", "yahan", "yahan se",
    "idhar", "here", "home", "apne ghar", "apna ghar",
    "ghar pe", "ghar par",
}


def is_vague_pickup(text: str) -> bool:
    t = text.lower().strip()
    if t in VAGUE_PICKUP_PHRASES or t.startswith("ghar"):
        return True
    return any(p in t for p in ("ghar se", "ghar pe", "ghar par", "yahin se", "yahan se"))


# ---------------------------------------------------------------------------
# Restaurants and menus
# ---------------------------------------------------------------------------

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
        t = text.lower().strip()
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


def resolve_restaurant(text: str) -> Optional[Restaurant]:
    _, replacement = nlu.extract_correction_parts(text)
    t = (replacement or text).lower()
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

class RideOption:
    def __init__(self, d: dict):
        self.type: str = d["type"]          # "auto" | "car"
        self.fare: int = d["fare"]
        self.eta_minutes: int = d["eta_minutes"]

    def matches(self, text: str) -> bool:
        t = text.lower()
        return (
            self.type in t
            or (self.type == "auto" and ("auto" in t or "rickshaw" in t))
            or (self.type == "car" and ("car" in t or "cab" in t or "taxi" in t))
        )


RIDES: list[RideOption] = [RideOption(d) for d in _DATA["rides"]]
DRIVER: dict = _DATA["driver"]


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
    "mock_id": "ID",
}


# ---------------------------------------------------------------------------
# Callers
# ---------------------------------------------------------------------------

class CallerProfile:
    def __init__(self, d: dict):
        self.name: str = d["name"]
        self.phone: str = d["phone"]
        self.age: int = d["age"]
        self.language: str = d["language"]   # "haryanvi_hindi" | "tamil" | "hinglish"
        self.traits: list[str] = d.get("traits", [])

    @property
    def lang_code(self) -> str:
        if self.language == "tamil":
            return "ta"
        if self.language == "hinglish":
            return "hinglish"
        return "hi"


CALLERS: list[CallerProfile] = [CallerProfile(d) for d in _DATA["callers"]]
_CALLER_BY_PHONE: dict[str, CallerProfile] = {normalize_phone(c.phone): c for c in CALLERS}
_CALLER_BY_NAME: dict[str, CallerProfile] = {c.name.lower(): c for c in CALLERS}


def find_caller_by_phone(phone: str) -> Optional[CallerProfile]:
    return _CALLER_BY_PHONE.get(normalize_phone(phone))


def find_caller_by_name(name: str) -> Optional[CallerProfile]:
    return _CALLER_BY_NAME.get(name.lower().strip())


def all_callers() -> list[CallerProfile]:
    return CALLERS
