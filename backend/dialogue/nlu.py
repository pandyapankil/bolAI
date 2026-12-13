"""
Rule-based NLU: intent detection, entity extraction, and confidence scoring.
Supports Hindi (Romanized & Devanagari), Hinglish, English, Tamil, and Marathi scripts.
No ML models. No external calls. All rules are deterministic.
"""
from __future__ import annotations
import re
import unicodedata

# ---------------------------------------------------------------------------
# Intent & consent tokens
# ---------------------------------------------------------------------------

AFFIRMATIVE = {
    "haan", "ha", "han", "yes", "haa", "haanji", "haanjee", "ji",
    "theek", "theek hai", "bilkul", "zaroor", "acha", "accha",
    "okay", "ok", "confirm", "done",
    # Devanagari Hindi
    "हाँ", "हां", "जी", "ठीक", "सही", "बिल्कुल", "ज़रूर", "अच्छा", "करो", "करिए",
    # Tamil
    "ஆம்", "சரி", "ஆமா", "ஆமாம்", "செய்யுங்கள்", "ஓகே",
    # Marathi
    "हो", "होय", "बरोबर", "नक्की", "hoy", "barobar", "nakki",
}

AFFIRMATIVE_PHRASES = (
    "haan ji", "ha ji", "ji haan", "theek hai", "bilkul sahi",
    "जी हाँ", "ठीक है", "सही है",
    "ठीक आहे", "बरोबर आहे", "thik aahe", "barobar aahe", "हो करा",
)

NEGATIVE = {
    "nahi", "nahin", "naa", "no", "not", "nope", "dont", "don't", "never",
    "mat", "cancel", "band", "stop", "illai", "illa",
    # Devanagari Hindi
    "नहीं", "ना", "मत", "रद्द", "कैंसल", "बंद",
    # Tamil
    "வேண்டாம்", "வேண்டா", "இல்லை", "இல்ல", "ரத்து",
    # Marathi
    "नाही", "नाहीत", "नको", "नकोय", "nako", "nakoy", "radda",
}

NEGATIVE_PHRASES = (
    "do not", "don't", "dont", "not now",
    "mat karo", "nahi chahiye", "band karo", "cancel karo", "rahanedo", "rehne do",
    "मत करो", "नहीं चाहिए", "रहने दो", "रद्द करो",
    "வேண்டாம்", "இல்லை",
    "नको आहे", "रद्द करा", "बंद करा", "राहू द्या", "nako aahe", "radda kara",
)

NON_CONSENT_MARKERS = {
    "kya", "kyon", "kyun", "kaise", "kab", "kaun", "matlab", "meaning",
    "what", "why", "how", "when", "which", "who",
    "was", "were", "earlier", "before", "answer", "said", "quote", "asked",
    "pickup", "drop", "destination", "address", "name", "naam",
    "tha", "thi", "pehle", "pichla", "pichli", "bola", "kaha",
    "maybe", "shayad", "agar", "if",
    "क्या", "क्यों", "कैसे", "मतलब", "था", "पहले", "शायद",
    "என்ன", "ஏன்", "எப்படி", "அர்த்தம்", "முன்பு",
    "काय", "का", "कसे", "कसं", "कधी", "कोण", "म्हणजे", "आधी", "कदाचित",
}

CORRECTION_MARKERS = {
    "nahi", "nahin", "naa", "change", "correct", "instead",
    "not", "wrong", "galat", "bajaay", "bajay",
    "नहीं", "ना", "गलत", "बदलो",
    "மாற்று", "மாற்றவும்", "வேண்டாம்", "இல்லை",
    "नाही", "नको", "बदला", "ऐवजी", "चूक", "badla", "aivaji",
}

CANCEL_TOKENS = {
    "cancel", "abort", "radd", "radda", "रद्द", "कैंसल", "कॅन्सल", "ரத்து",
}

CANCEL_PHRASES = (
    "cancel karo", "cancel kar do", "cancel my", "cancel the", "cancel ride",
    "cancel order", "cancel booking", "cancel request",
    "band karo", "stop booking", "never mind", "nevermind",
    "रद्द करो", "रद्द करा", "बंद करो", "रहने दो", "राहू द्या",
    "ரத்து செய்", "வேண்டாம் ரத்து",
)

DEFERRAL_TOKENS = {
    "wait", "waiting", "hold", "pause", "defer", "postpone", "later",
    "ruko", "rukiye", "rukna", "ruk", "thairo", "thehro", "thamo",
    "रुको", "रुकिए", "ठहरो", "रुकना",
    "थांबा", "थांब", "थांबवा", "नंतर",
    "நில்லுங்கள்", "காத்திருங்கள்", "பிறகு",
}

DEFERRAL_PHRASES = (
    "baad mein", "baad me", "thodi der", "ek minute", "ek second",
    "hold on", "hang on", "wait a sec", "wait a second", "wait a minute",
    "just a sec", "just a moment", "one moment", "one second", "one minute",
    "later please", "call back later", "not yet", "abhi ruk",
    "बाद में", "थोड़ी देर", "एक मिनट", "एक सेकंड", "अभी रुक",
    "थोड्या वेळाने", "नंतर बुक", "एक मिनिट",
    "பிறகு பார்க்கலாம்", "கொஞ்சம் இருங்கள்", "ஒரு நிமிடம்",
)

REPEAT_TOKENS = {
    "repeat", "pardon", "dobara", "dubara", "firse",
    "दोबारा", "दुबारा", "पुन्हा", "மீண்டும்", "மறுபடியும்",
}

REPEAT_PHRASES = (
    "say again", "say that again", "one more time", "once more",
    "phir se bolo", "phir se bolna", "phir se batao", "phir se bataiye",
    "wapas bolo", "wapas batao", "ek baar aur", "slowly repeat",
    "repeat that", "repeat slowly",
    "फिर से बोलो", "फिर से बताओ", "वापस बोलो", "एक बार और",
    "पुन्हा सांगा", "परत सांगा", "पुन्हा बोला",
    "திரும்ப சொல்லுங்கள்", "மீண்டும் சொல்லுங்கள்",
)

HELP_PHRASES = (
    "what can you do", "what do you do", "what all can you do",
    "what services", "which services", "how can you help", "what help",
    "kya kar sakte", "kya kya kar", "kya madad", "kaunsi seva", "kaun si seva",
    "क्या कर सकते", "क्या क्या कर", "कौन सी सेवा",
    "काय करू शकता", "कोणत्या सेवा",
    "என்ன செய்ய முடியும்", "என்ன சேவை",
)

HELP_STANDALONE_TOKENS = {
    "help", "menu", "options", "services", "capabilities",
    "madad", "मदद", "मदत", "உதவி",
}

HELP_FILLER_TOKENS = {
    "please", "plz", "ji", "bhai", "karo", "kariye", "batao", "bataiye",
    "kya", "hai", "chahiye", "mujhe", "me", "give", "show", "tell",
}

COVERAGE_PHRASES = (
    "which places", "what places", "which area", "which areas",
    "where do you cover", "where do you operate", "where do you work",
    "what locations", "coverage", "service area", "areas covered",
    "kaunsi jagah", "kaun si jagah", "kahan kahan", "kahan tak", "kin jagahon",
    "कौन सी जगह", "कहाँ तक", "कोणत्या भागात", "எந்த இடங்கள்",
)

NONE_OF_THESE_PHRASES = (
    "none of these", "none of those", "none of them", "not these", "not any",
    "nothing matches", "in mein se koi nahi", "inme se koi nahi", "inmein se koi nahi",
    "koi bhi nahi", "koi nahi", "koi nahin",
    "इनमें से कोई नहीं", "कोई नहीं",
    "यापैकी नाही", "यापैकी काहीही नाही", "कोणतेही नाही",
    "இதில் எதுவும் இல்லை", "எதுவும் இல்லை",
)

RIDE_INTENT = {
    "ride", "auto", "car", "cab", "taxi", "sawari", "gaadi",
    "ऑटो", "कार", "टैक्सी", "कैब", "गाड़ी", "सवारी", "जाना", "चलो",
    "சவாரி", "ஆட்டோ", "கார்", "டாக்ஸி", "வாகனம்", "ஏற", "போக",
    "रिक्षा", "गाडी", "प्रवास", "riksha", "pravas",
}

RIDE_INTENT_PHRASES = (
    "auto book", "ride book", "cab book", "car book", "taxi book",
    "book a ride", "book ride", "book an auto", "book auto", "book a cab", "book cab", "book a car", "book taxi",
    "ride chahiye", "jana hai", "jaana hai",
    "ऑटो बुक", "सवारी बुक", "कैब बुक", "कार बुक", "सवारी चाहिए", "जाना है",
    "சவாரி வேண்டும்", "ஆட்டோ வேண்டும்",
    "रिक्षा पाहिजे", "रिक्षा बुक", "गाडी पाहिजे", "जायचे आहे", "जायचं आहे", "riksha pahije",
)

FOOD_INTENT = {
    "food", "khana", "khaana", "order", "khane", "dal", "thali",
    "dosa", "idli", "samosa", "puri", "roti", "rice", "restaurant", "delivery",
    "खाना", "ऑर्डर", "मंगाना", "भोजन", "थाली", "दाल", "रोटी", "डोसा", "इडली", "समोसा",
    "உணவு", "சாப்பாடு", "சாப்பிட", "ஆர்டர்", "தோசை", "இட்லி", "தாலி", "சமோசா",
    "जेवण", "थाळी", "पोळी", "भाकरी", "डाळ", "भात", "jevan",
}

FOOD_INTENT_PHRASES = (
    "khana order", "food order", "खाना ऑर्डर", "உணவு வேண்டும்",
    "जेवण ऑर्डर", "जेवण पाहिजे", "थाळी पाहिजे", "jevan order",
)

PAPERWORK_INTENT = {
    "ration", "card", "renew", "renewal", "kagaz", "document", "form",
    "राशन", "कार्ड", "नवीनीकरण", "कागज", "दस्तावेज", "फॉर्म",
    "ரேஷன்", "கார்டு", "புதுப்பிக்க",
    "रेशन", "कागद", "कागदपत्र",
}

PAPERWORK_INTENT_PHRASES = (
    "ration card", "राशन कार्ड", "ரேஷன் கார்டு",
    "रेशन कार्ड",
)

RIDE_TYPE_AUTO = {"auto", "rickshaw", "ऑटो", "रिक्शा", "रिक्षा", "riksha", "ஆட்டோ"}
RIDE_TYPE_CAR = {"car", "cab", "taxi", "कार", "टैक्सी", "कैब", "गाडी", "கார்", "டாக்ஸி"}

FOOD_ITEM_ALIASES: list[tuple[str, str]] = [
    ("two roti", "two roti"),
    ("do roti", "two roti"),
    ("दो रोटी", "two roti"),
    ("दोन रोटी", "two roti"),
    ("दोन पोळ्या", "two roti"),
    ("दोन चपात्या", "two roti"),
    ("2 roti", "two roti"),
    ("roti", "two roti"),
    ("रोटी", "two roti"),
    ("पोळी", "two roti"),
    ("pani puri", "pani puri"),
    ("पानी पूरी", "pani puri"),
    ("पाणी पुरी", "pani puri"),
    ("aloo tikki", "aloo tikki"),
    ("आलू टिक्की", "aloo tikki"),
    ("curd rice", "curd rice"),
    ("दही चावल", "curd rice"),
    ("दही भात", "curd rice"),
    ("தயிர் சாதம்", "curd rice"),
    ("thali", "thali"),
    ("थाली", "thali"),
    ("थाळी", "thali"),
    ("தாலி", "thali"),
    ("dal", "dal"),
    ("दाल", "dal"),
    ("डाळ", "dal"),
    ("वरण", "dal"),
    ("பருப்பு", "dal"),
    ("dosa", "dosa"),
    ("डोसा", "dosa"),
    ("தோசை", "dosa"),
    ("idli", "idli"),
    ("इडली", "idli"),
    ("இட்லி", "idli"),
    ("samosa", "samosa"),
    ("समोसा", "samosa"),
    ("சமோசா", "samosa"),
]

_WORD_QTY_MAP = {
    "1": 1, "one": 1, "ek": 1, "एक": 1, "ஒரு": 1, "ஒன்று": 1,
    "2": 2, "two": 2, "do": 2, "दो": 2, "दोन": 2, "don": 2, "இரண்டு": 2,
    "3": 3, "three": 3, "teen": 3, "तीन": 3, "மூன்று": 3,
    "4": 4, "four": 4, "char": 4, "चार": 4,
    "5": 5, "five": 5, "paanch": 5, "पांच": 5, "पाच": 5,
}

# Items that might appear in a food order flow
ITEM_QUANTITY_RE = re.compile(
    r"(\d+|one|two|three|four|five|ek|do|don|teen|char|paanch|एक|दो|दोन|तीन|चार|पाच|ஒரு|இரண்டு|மூன்று)\s+"
    r"(two roti|do roti|दो रोटी|दोन रोटी|दोन पोळ्या|दोन चपात्या|roti|रोटी|पोळी|thali|थाली|थाळी|தாலி|dal|दाल|डाळ|वरण|dosa|डोसा|தோசை|"
    r"idli|इडली|இட்லி|curd rice|दही चावल|दही भात|samosa|समोसा|சமோசா|pani puri|पानी पूरी|पाणी पुरी|aloo tikki|आलू टिक्की)",
    re.IGNORECASE | re.UNICODE,
)

# Numbered choices: "1", "1.", "option 1", "number 2", "1st", "first", "pehla", etc.
NUMBER_CHOICE_RE = re.compile(
    r"^\s*(?:(?:option|number|no\.?|choice|विकल्प|पर्याय|நம்பர்)\s*)?([1-9])\.?\s*$",
    re.IGNORECASE | re.UNICODE,
)

ORDINAL_WORDS = {
    "first": 0, "1st": 0, "one": 0, "pehla": 0, "pehli": 0, "pehle": 0, "ek": 0,
    "पहला": 0, "पहली": 0, "पहिले": 0, "पहिला": 0, "pahila": 0, "pahile": 0, "एक": 0, "முதல்": 0, "ஒன்று": 0,
    "second": 1, "2nd": 1, "two": 1, "doosra": 1, "doosri": 1, "dusra": 1, "dusri": 1, "do": 1,
    "दूसरा": 1, "दूसरी": 1, "दुसरे": 1, "दुसरा": 1, "dusre": 1, "दो": 1, "दोन": 1, "இரண்டாவது": 1, "இரண்டு": 1,
    "third": 2, "3rd": 2, "three": 2, "teesra": 2, "teesri": 2, "tisra": 2, "tisri": 2, "teen": 2,
    "तीसरा": 2, "तीसरी": 2, "तिसरे": 2, "तिसरा": 2, "तीन": 2, "மூன்றாவது": 2, "மூன்று": 2,
}

_CHOICE_PREFIX_TOKENS = {
    "option", "number", "no", "choice", "ऑप्शन", "नंबर", "विकल्प", "पर्याय", "நம்பர்",
}
_CHOICE_SUFFIX_TOKENS = {
    "one", "wala", "wali", "waala", "waali", "option", "choice",
    "वाला", "वाली", "पर्याय", "विकल्प",
}
_CHOICE_BLOCK_PATTERN = re.compile(
    r"(?:₹|\brs\.?\b|rupee|rupay|रुप|ரூபா|\b\d{2,}\b|\?|\uff1f)",
    re.IGNORECASE | re.UNICODE,
)


def normalize_indic(text: str) -> str:
    """Normalize Unicode NFC while preserving Indic combining marks."""
    return unicodedata.normalize("NFC", text or "")


def _is_token_char(ch: str) -> bool:
    if ch.isalnum() or ch == "_":
        return True
    cat = unicodedata.category(ch)
    return cat.startswith("M")


def _tokenise_list(text: str) -> list[str]:
    """Tokenise text into lowercase words without stripping Indic combining marks."""
    norm = normalize_indic(text).lower()
    tokens: list[str] = []
    buf: list[str] = []
    for ch in norm:
        if _is_token_char(ch):
            buf.append(ch)
        elif buf:
            tokens.append("".join(buf))
            buf.clear()
    if buf:
        tokens.append("".join(buf))
    return tokens


def _tokenise(text: str) -> set[str]:
    return set(_tokenise_list(text))


def _has_negative(text: str) -> bool:
    norm = normalize_indic(text).lower().strip()
    if norm in NEGATIVE:
        return True
    if any(p in norm for p in NEGATIVE_PHRASES):
        return True
    tokens = _tokenise(norm)
    return bool(tokens & NEGATIVE)


def extract_correction_parts(text: str) -> tuple[str | None, str | None]:
    """
    For utterances like 'Metro nahi, Railway Station', 'Pickup Mandir nahi, Metro',
    or 'Auto नहीं, Car', return (negated_part, replacement_part).
    """
    norm = normalize_indic(text).strip()
    m = re.split(
        r"(?:^|\s)(?:nahi|nahin|naa|not|instead of|नहीं|की जगह|नाही|नको|ऐवजी|च्या\s+ऐवजी|வேண்டாம்|இல்லை|பதிலாக)(?:\s+|[,:;]+|$)",
        norm,
        maxsplit=1,
        flags=re.IGNORECASE | re.UNICODE,
    )
    if len(m) == 2 and m[1].strip(" ,:;-"):
        return m[0].strip(" ,:;-"), m[1].strip(" ,:;-")
    return None, None


def extract_correction_slot_hint(text: str) -> str | None:
    """Detect whether the utterance explicitly names 'pickup' or 'destination'."""
    norm = normalize_indic(text).lower()
    tokens = set(_tokenise_list(norm))
    if tokens & {"pickup", "pick", "from", "पिकअप", "कुठून", "புறப்படும்"} or any(
        p in norm for p in ("kahan se", "कहाँ से", "कहां से", "pick up")
    ):
        return "pickup"
    if tokens & {"destination", "drop", "to", "ड्रॉप", "कुठे", "செல்லும்"} or any(
        p in norm for p in ("kahan jaana", "कहाँ जाना", "कहां जाना")
    ):
        return "destination"
    return None


def is_affirmative(text: str) -> bool:
    """
    Explicit consent check:
    - Any negative token/phrase ('do not book, yes') overrides affirmation -> False.
    - Questions ('haan ka matlab kya hai', 'yes?') or meta/past-slot references
      ('yes was my answer for pickup') are rejected -> False.
    - Requires a concise, direct affirmative reply (<= 5 tokens).
    """
    norm = normalize_indic(text).lower().strip()
    if not norm:
        return False
    if _has_negative(norm):
        return False
    if "?" in norm or "？" in norm:
        return False
    if is_repeat_request(norm):
        return False
    tokens_list = _tokenise_list(norm)
    if not tokens_list:
        return False
    tokens = set(tokens_list)
    if tokens & NON_CONSENT_MARKERS:
        return False
    if len(tokens_list) > 5:
        return False
    if norm in AFFIRMATIVE or any(p in norm for p in AFFIRMATIVE_PHRASES):
        return True
    return bool(tokens & AFFIRMATIVE)


_RIDE_APPROVAL_FILLER = {
    "hai", "है", "आहे", "aahe", "sure",
    "ab", "abhi", "now", "अब", "अभी",
    "book", "kar", "karo", "kariye", "kardo", "karna", "dijiye", "do", "de", "dena",
    "it", "please", "pls", "go", "ahead", "kara",
    "बुक", "कर", "करो", "करिए", "करदो", "दीजिए", "दो", "करा",
    "பதிவு", "செய்யுங்கள்",
}
_RIDE_APPROVAL_ALLOWED = AFFIRMATIVE | _RIDE_APPROVAL_FILLER


def is_ride_confirm_approval(text: str) -> bool:
    """
    Whole-reply explicit approval for final ride confirmation.
    Rejects replies that merely contain 'yes'/'haan'/'okay' alongside other words.
    """
    if not is_affirmative(text) or is_wait_or_deferral(text):
        return False
    tokens_list = _tokenise_list(normalize_indic(text).lower().strip())
    if not tokens_list:
        return False
    tokens = set(tokens_list)
    return tokens <= _RIDE_APPROVAL_ALLOWED and bool(tokens & AFFIRMATIVE)


def is_negative(text: str) -> bool:
    return _has_negative(text)


def is_wait_or_deferral(text: str) -> bool:
    """True when caller asks to wait/pause/defer confirmation rather than approve or cancel."""
    norm = normalize_indic(text).lower().strip()
    if not norm:
        return False
    tokens = _tokenise(norm)
    if tokens & DEFERRAL_TOKENS:
        return True
    return any(p in norm for p in DEFERRAL_PHRASES)


def is_cancel_request(text: str) -> bool:
    """True when caller asks to cancel/abort a booking or order (distinct from slot correction)."""
    norm = normalize_indic(text).lower().strip()
    if not norm:
        return False
    tokens = _tokenise(norm)
    if tokens & CANCEL_TOKENS:
        return True
    return any(p in norm for p in CANCEL_PHRASES)


def is_repeat_request(text: str) -> bool:
    """True when caller asks BolAI to repeat its last prompt (must stay read-only)."""
    norm = normalize_indic(text).lower().strip()
    if not norm:
        return False
    tokens = _tokenise(norm)
    if tokens & REPEAT_TOKENS:
        return True
    return any(p in norm for p in REPEAT_PHRASES)


def is_help_request(text: str) -> bool:
    """True for explicit capability/service queries without catching arbitrary unknown tasks."""
    norm = normalize_indic(text).lower().strip()
    if not norm:
        return False
    if any(p in norm for p in HELP_PHRASES):
        return True
    tokens_list = _tokenise_list(norm)
    tokens = set(tokens_list)
    if not (tokens & HELP_STANDALONE_TOKENS):
        return False
    leftover = [t for t in tokens_list if t not in HELP_STANDALONE_TOKENS and t not in HELP_FILLER_TOKENS]
    return len(leftover) == 0


def is_coverage_request(text: str) -> bool:
    """True when caller asks which places/areas BolAI covers."""
    norm = normalize_indic(text).lower().strip()
    if not norm:
        return False
    return any(p in norm for p in COVERAGE_PHRASES)


def is_none_of_these(text: str) -> bool:
    """True when caller rejects offered landmark/option suggestions."""
    norm = normalize_indic(text).lower().strip()
    if not norm:
        return False
    if any(p in norm for p in NONE_OF_THESE_PHRASES):
        return True
    tokens = _tokenise(norm)
    return tokens <= {"none", "neither", "नहीं", "नाही"} and bool(tokens & {"none", "neither"})


def is_correction(text: str) -> bool:
    tokens = _tokenise(text)
    if tokens & CORRECTION_MARKERS:
        return True
    negated, replacement = extract_correction_parts(text)
    return bool(replacement)


def detect_intent(text: str) -> str:
    """Returns 'ride' | 'food' | 'paperwork' | 'unknown'."""
    t_lower = normalize_indic(text).lower()
    tokens = _tokenise(t_lower)
    if (tokens & RIDE_INTENT) or any(p in t_lower for p in RIDE_INTENT_PHRASES):
        return "ride"
    if (tokens & FOOD_INTENT) or any(p in t_lower for p in FOOD_INTENT_PHRASES):
        return "food"
    if (tokens & PAPERWORK_INTENT) or any(p in t_lower for p in PAPERWORK_INTENT_PHRASES):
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


def parse_vehicle_preference(text: str) -> str | None:
    """
    Extract explicit vehicle preference ('auto' | 'car') without treating
    negations like 'Car nahi chahiye' as selecting 'car', and without treating
    digits like '1'/'2' as vehicle preferences.
    """
    negated, replacement = extract_correction_parts(text)
    if replacement:
        tokens = _tokenise(replacement)
        if tokens & RIDE_TYPE_AUTO:
            return "auto"
        if tokens & RIDE_TYPE_CAR:
            return "car"
        return None
    if negated is None and is_negative(text):
        return None
    tokens = _tokenise(text)
    has_auto = bool(tokens & RIDE_TYPE_AUTO)
    has_car = bool(tokens & RIDE_TYPE_CAR)
    if has_auto and not has_car:
        return "auto"
    if has_car and not has_auto:
        return "car"
    return None


def parse_excluded_vehicle(text: str) -> str | None:
    """Detect mandatory vehicle exclusion like 'Car nahi chahiye' -> 'car'."""
    norm = normalize_indic(text).lower().strip()
    if not norm:
        return None
    _, replacement = extract_correction_parts(text)
    if replacement and (_tokenise(replacement) & (RIDE_TYPE_AUTO | RIDE_TYPE_CAR)):
        # Replacement names another vehicle ("Auto nahi car"), not a pure exclusion
        return None
    tokens = _tokenise(norm)
    if is_negative(norm) or any(p in norm for p in ("nahi chahiye", "mat", "नहीं चाहिए", "नको", "வேண்டாம்")):
        if tokens & RIDE_TYPE_CAR and not (tokens & RIDE_TYPE_AUTO):
            return "car"
        if tokens & RIDE_TYPE_AUTO and not (tokens & RIDE_TYPE_CAR):
            return "auto"
    return None


def parse_slot_change_request(text: str) -> str | None:
    """
    Detect explicit requests to edit a booking slot without yet supplying a new value:
    e.g. 'Pickup change karna hai', 'Drop location change karni hai', 'Vehicle badalna hai'.
    Returns 'pickup' | 'destination' | 'ride_type' | None.
    """
    norm = normalize_indic(text).lower().strip()
    if not norm:
        return None
    tokens = _tokenise(norm)
    change_cues = {
        "change", "badalna", "badalni", "badlo", "badal", "edit", "update", "modify",
        "बदलो", "बदलना", "बदलनी", "बदल", "மாற்று", "மாற்றவும்", "बदला", "बदलायचे",
    }
    if not (tokens & change_cues):
        return None
    if tokens & {"pickup", "पिकअप", "புறப்படும்"} or "pick up" in norm:
        return "pickup"
    if tokens & {"drop", "destination", "ड्रॉप", "செல்லும்"}:
        return "destination"
    if tokens & (RIDE_TYPE_AUTO | RIDE_TYPE_CAR | {"vehicle", "gaadi", "गाड़ी", "गाडी", "வாகனம்"}):
        return "ride_type"
    return None


def parse_numbered_choice(text: str, options: list) -> int | None:
    """Return 0-based index from numbered/ordinal choice like '1', 'Pehla wala', 'Option two', or None."""
    norm = normalize_indic(text).strip()
    if not norm or _CHOICE_BLOCK_PATTERN.search(norm):
        return None
    t = norm.lower().strip(" \t\r\n.,!।")
    if not t:
        return None
    m = NUMBER_CHOICE_RE.match(t)
    if m:
        idx = int(m.group(1)) - 1
        if 0 <= idx < len(options):
            return idx
    if t in ORDINAL_WORDS:
        idx = ORDINAL_WORDS[t]
        if 0 <= idx < len(options):
            return idx

    words = _tokenise_list(t)
    if not words or len(words) > 4:
        return None
    while words and words[0] in _CHOICE_PREFIX_TOKENS:
        words.pop(0)
    if len(words) > 1 and words[-1] in _CHOICE_SUFFIX_TOKENS and words[0] != words[-1]:
        words.pop()
    if len(words) == 1:
        tok = words[0]
        if tok.isdigit() and len(tok) == 1 and tok != "0":
            idx = int(tok) - 1
            if 0 <= idx < len(options):
                return idx
        if tok in ORDINAL_WORDS:
            idx = ORDINAL_WORDS[tok]
            if 0 <= idx < len(options):
                return idx
    return None


def _canonical_food_name(raw: str) -> str | None:
    low = normalize_indic(raw).lower().strip()
    for alias, canon in FOOD_ITEM_ALIASES:
        if alias == low or alias in low:
            return canon
    return None


def parse_food_items(text: str) -> list[tuple[str, int]]:
    """
    Returns list of (item_name, quantity). E.g. '2 thali' -> [('thali', 2)].
    Supports Romanized, Devanagari, Marathi, and Tamil menu items and number words.
    """
    norm = normalize_indic(text)
    matches = ITEM_QUANTITY_RE.findall(norm)
    if matches:
        normalized: list[tuple[str, int]] = []
        for qty_raw, name in matches:
            canon = _canonical_food_name(name)
            if not canon:
                continue
            qty_int = _WORD_QTY_MAP.get(qty_raw.lower())
            if qty_int is None:
                try:
                    qty_int = int(qty_raw)
                except ValueError:
                    qty_int = 1
            # Spec fixture: "two roti" is priced as one ₹40 menu unit unless >2 requested
            if canon == "two roti" and qty_int == 2:
                qty_int = 1
            normalized.append((canon, max(1, qty_int)))
        if normalized:
            return normalized

    t = norm.lower()
    found: list[tuple[str, int]] = []
    seen: set[str] = set()
    for alias, canon in FOOD_ITEM_ALIASES:
        if alias in t and canon not in seen:
            seen.add(canon)
            found.append((canon, 1))
    return found


def compute_confidence(text: str, is_obscured: bool = False) -> float:
    """
    Heuristic confidence score 0..1.
    Valid short replies like '1', '2', 'ok', 'ha', 'हाँ', 'होय', 'ஆம்' are high-confidence.
    """
    if is_obscured:
        return 0.4
    t = normalize_indic(text).strip()
    if len(t) == 0:
        return 0.0
    if NUMBER_CHOICE_RE.match(t) or t.lower() in AFFIRMATIVE or t.lower() in NEGATIVE:
        return 0.9
    if len(t) <= 2:
        return 0.5
    return 0.9
# ---------------------------------------------------------------------------
# Multi-slot route & natural-language extraction
# ---------------------------------------------------------------------------

_ROUTE_SPLIT_RE = re.compile(
    r"\s+(?:se|से|to|tak|तक|->|→|-|இல்\s+இருந்து|இருந்து|पासून|पर्यंत|ते)\s+",
    re.IGNORECASE | re.UNICODE,
)

_DEST_ONLY_MARKERS = (
    "jaana", "jana", "jaunga", "jaungi", "pahunchna", "drop",
    "destination", "जाना", "जाऊंगा", "जाऊंगी", "पहुंचना", "போக", "செல்ல",
    "जायचे", "जायचं", "पोहोचायचे", "jayche",
)

_PICKUP_ONLY_MARKERS = (
    "pickup", "pick up", "from", "sawaar", "uthao", "uthana",
    "पिकअप", "सवार", "புறப்படும்", "ஏற",
    "पासून", "कुठून", "pasun", "kuthun",
)


def has_route_pattern(text: str) -> bool:
    if not text or not text.strip():
        return False
    norm = normalize_indic(text).strip()
    _, replacement = extract_correction_parts(norm)
    if replacement:
        return False
    cleaned = re.sub(r"^\s*from\s+", "", norm, flags=re.IGNORECASE).strip()
    parts = [p.strip(" ,.;:!?") for p in _ROUTE_SPLIT_RE.split(cleaned) if p.strip(" ,.;:!?")]
    return len(parts) >= 2


def extract_route_partial_landmarks(text: str, resolve_landmark_fn) -> tuple[str | None, str | None]:
    """Split '<pickup> se <dest>' and resolve whichever side matches a supported landmark."""
    if not text or not text.strip():
        return None, None
    norm = normalize_indic(text).strip()
    _, replacement = extract_correction_parts(norm)
    if replacement:
        return None, None
    cleaned = re.sub(r"^\s*from\s+", "", norm, flags=re.IGNORECASE).strip()
    parts = [p.strip(" ,.;:!?") for p in _ROUTE_SPLIT_RE.split(cleaned) if p.strip(" ,.;:!?")]
    if len(parts) >= 2:
        for idx in range(len(parts) - 1):
            left = " ".join(parts[: idx + 1])
            right = " ".join(parts[idx + 1 :])
            lm_left = resolve_landmark_fn(left)
            lm_right = resolve_landmark_fn(right)
            if lm_left or lm_right:
                return (lm_left.name if lm_left else None, lm_right.name if lm_right else None)
    return None, None


def extract_route_analysis(
    text: str,
    inspect_fn,
    is_vague_fn,
    is_external_fn,
    is_home_fn,
) -> dict | None:
    """
    Analyze '<pickup> se <destination>' route utterances into structured endpoint status
    without guessing or conflating vague, qualified, and known external places.
    """
    if not text or not text.strip():
        return None
    norm = normalize_indic(text).strip()
    _, replacement = extract_correction_parts(norm)
    if replacement:
        return None
    cleaned = re.sub(r"^\s*from\s+", "", norm, flags=re.IGNORECASE).strip()
    parts = [p.strip(" ,.;:!?") for p in _ROUTE_SPLIT_RE.split(cleaned) if p.strip(" ,.;:!?")]
    if len(parts) < 2:
        return None

    best: tuple[int, dict] | None = None
    for idx in range(len(parts) - 1):
        left = " ".join(parts[: idx + 1])
        right = " ".join(parts[idx + 1 :])
        lm_l, qual_l = inspect_fn(left)
        lm_r, qual_r = inspect_fn(right)
        vague_l = is_vague_fn(left)
        home_l = is_home_fn(left)
        ext_l = is_external_fn(left)
        ext_r = is_external_fn(right)
        score = (
            (3 if lm_l else 0)
            + (3 if lm_r else 0)
            + (2 if qual_l or qual_r else 0)
            + (1 if vague_l or ext_l or ext_r else 0)
        )
        candidate = {
            "pickup": lm_l.name if lm_l else None,
            "destination": lm_r.name if lm_r else None,
            "pickup_qualified": qual_l,
            "dest_qualified": qual_r,
            "pickup_vague": vague_l,
            "pickup_home": home_l,
            "pickup_external": ext_l,
            "dest_external": ext_r,
        }
        if best is None or score > best[0]:
            best = (score, candidate)
    return best[1] if best else None


def extract_route_landmarks(text: str, resolve_landmark_fn) -> tuple[str | None, str | None]:
    """
    Extract (pickup_name, destination_name) from natural single-turn route utterances:
    - "Mandir se Railway Station auto book karo" -> ("Sai Baba Mandir", "Railway Station")
    - "from Mandir to Metro" -> ("Sai Baba Mandir", "Rajiv Chowk Metro")
    - "Station jaana hai" -> (None, "Railway Station")
    Returns (None, None) on correction utterances so targeted correction handles them cleanly.
    """
    if not text or not text.strip():
        return None, None
    norm = normalize_indic(text).strip()
    _, replacement = extract_correction_parts(norm)
    if replacement:
        return None, None

    cleaned = re.sub(r"^\s*from\s+", "", norm, flags=re.IGNORECASE).strip()
    parts = [p.strip(" ,.;:!?") for p in _ROUTE_SPLIT_RE.split(cleaned) if p.strip(" ,.;:!?")]
    if len(parts) >= 2:
        # Handle 3+ splits by trying consecutive pairs for two distinct landmarks
        for idx in range(len(parts) - 1):
            left = " ".join(parts[: idx + 1])
            right = " ".join(parts[idx + 1 :])
            lm_left = resolve_landmark_fn(left)
            lm_right = resolve_landmark_fn(right)
            if lm_left and lm_right and lm_left.name != lm_right.name:
                return lm_left.name, lm_right.name

    lm_single = resolve_landmark_fn(norm)
    if lm_single:
        low = norm.lower()
        has_dest_cue = any(m in low for m in _DEST_ONLY_MARKERS)
        has_pickup_cue = any(m in low for m in _PICKUP_ONLY_MARKERS) or low.endswith(" se") or " se " in low
        if has_dest_cue and not has_pickup_cue:
            return None, lm_single.name
        if has_pickup_cue and not has_dest_cue:
            return lm_single.name, None
    return None, None
