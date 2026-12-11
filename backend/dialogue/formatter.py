"""
SpeechFormatter: converts raw data into spoken-word representations per SPEC §2.
  - Amounts/times: natural language ("₹80", "6 minutes")
  - Phone & card numbers: digit-by-digit ("9 8 7 6 5 4 3 2 1 0")
  - Plate numbers & references: character-by-character ("H R 2 6, T K, 4 3 7 1")
SentenceValidator: asserts each sentence is ≤15 spoken words.
TTS Speech Normalizer: converts all digits, currency, and ETA into consistent
spoken words for the active language (Hindi Devanagari / Tamil / Marathi / English for Hinglish).
"""
from __future__ import annotations
import re

# ---------------------------------------------------------------------------
# Digit / Character readers
# ---------------------------------------------------------------------------

def digits_spaced(s: str) -> str:
    """Render each digit/char with a space between them. Non-digit chars kept."""
    digits_only = re.sub(r"\D", "", s)
    return " ".join(list(digits_only))


def chars_spaced(s: str) -> str:
    """
    Render each character individually, space-separated.
    Used for plates (HR26 TK 4371) and references (RC-2024-1251).
    Groups are separated by commas for natural speech pauses.
    """
    groups = re.split(r"[\s\-]+", s.strip())
    spoken_groups = []
    for group in groups:
        spoken_groups.append(" ".join(list(group)))
    return ", ".join(spoken_groups)


def format_amount(rupees: int) -> str:
    return f"₹{rupees}"


def format_eta(minutes: int) -> str:
    if minutes == 1:
        return "1 minute"
    return f"{minutes} minutes"


# ---------------------------------------------------------------------------
# Consistent native-language number words for TTS
# ---------------------------------------------------------------------------

_HINDI_0_99 = [
    "शून्य", "एक", "दो", "तीन", "चार", "पांच", "छह", "सात", "आठ", "नौ",
    "दस", "ग्यारह", "बारह", "तेरह", "चौदह", "पंद्रह", "सोलह", "सत्रह", "अठारह", "उन्नीस",
    "बीस", "इक्कीस", "बाईस", "तेईस", "चौबीस", "पच्चीस", "छब्बीस", "सत्ताईस", "अट्ठाईस", "उनतीस",
    "तीस", "इकतीस", "बत्तीस", "तैंतीस", "चौंतीस", "पैंतीस", "छत्तीस", "सैंतीस", "अड़तीस", "उनतालीस",
    "चालीस", "इकतालीस", "बयालीस", "तैंतालीस", "चवालीस", "पैंतालीस", "छियालीस", "सैंतालीस", "अड़तालीस", "उनचास",
    "पचास", "इक्यावन", "बावन", "तिरेपन", "चौवन", "पचपन", "छप्पन", "सत्तावन", "अट्ठावन", "उनसठ",
    "साठ", "इकसठ", "बासठ", "तिरेसठ", "चौंसठ", "पैंसठ", "छियासठ", "सड़सठ", "अड़सठ", "उनहत्तर",
    "सत्तर", "इकहत्तर", "बहत्तर", "तिहत्तर", "चौहत्तर", "पचहत्तर", "छिहत्तर", "सतहत्तर", "अठहत्तर", "उनासी",
    "अस्सी", "इक्यासी", "बयासी", "तिरासी", "चौरासी", "पचासी", "छियासी", "सत्तासी", "अट्ठासी", "नवासी",
    "नब्बे", "इक्यानवे", "बानवे", "तिरानवे", "चौरानवे", "पचानवे", "छियानवे", "सत्तानवे", "अट्ठानवे", "निन्यानवे",
]

_MARATHI_DIGITS = [
    "शून्य", "एक", "दोन", "तीन", "चार", "पाच", "सहा", "सात", "आठ", "नऊ",
]
_MARATHI_TENS = ["", "दहा", "वीस", "तीस", "चाळीस", "पन्नास", "साठ", "सत्तर", "ऐंशी", "नव्वद"]
_MARATHI_SPECIAL = {
    10: "दहा", 11: "अकरा", 12: "बारा", 13: "तेरा", 14: "चौदा", 15: "पंधरा",
    16: "सोळा", 17: "सतरा", 18: "अठरा", 19: "एकोणीस", 20: "वीस", 30: "तीस",
    40: "चाळीस", 50: "पन्नास", 60: "साठ", 70: "सत्तर", 80: "ऐंशी", 90: "नव्वद",
}

_TAMIL_DIGITS = [
    "பூஜ்ஜியம்", "ஒன்று", "இரண்டு", "மூன்று", "நான்கு",
    "ஐந்து", "ஆறு", "ஏழு", "எட்டு", "ஒன்பது",
]

_TAMIL_0_19 = _TAMIL_DIGITS + [
    "பத்து", "பதினொன்று", "பன்னிரண்டு", "பதின்மூன்று", "பதினான்கு",
    "பதினைந்து", "பதினாறு", "பதினேழு", "பதினெட்டு", "பத்தொன்பது",
]

_TAMIL_TENS_EXACT = {
    2: "இருபது", 3: "முப்பது", 4: "நாற்பது", 5: "ஐம்பது",
    6: "அறுபது", 7: "எழுபது", 8: "எண்பது", 9: "தொண்ணூறு",
}

_TAMIL_TENS_PREFIX = {
    2: "இருபத்து", 3: "முப்பத்து", 4: "நாற்பத்து", 5: "ஐம்பத்து",
    6: "அறுபத்து", 7: "எழுபத்து", 8: "எண்பத்து", 9: "தொண்ணூற்று",
}

_TAMIL_HUNDREDS_EXACT = {
    1: "நூறு", 2: "இருநூறு", 3: "முந்நூறு", 4: "நானூறு", 5: "ஐந்நூறு",
    6: "அறுநூறு", 7: "எழுநூறு", 8: "எண்ணூறு", 9: "தொள்ளாயிரம்",
}

_TAMIL_HUNDREDS_PREFIX = {
    1: "நூற்று", 2: "இருநூற்று", 3: "முந்நூற்று", 4: "நானூற்று", 5: "ஐந்நூற்று",
    6: "அறுநூற்று", 7: "எழுநூற்று", 8: "எண்ணூற்று", 9: "தொள்ளாயிரத்து",
}

_TAMIL_THOUSANDS_EXACT = {
    1: "ஆயிரம்", 2: "இரண்டாயிரம்", 3: "மூவாயிரம்", 4: "நான்காயிரம்", 5: "ஐந்தாயிரம்",
    6: "ஆறாயிரம்", 7: "ஏழாயிரம்", 8: "எட்டாயிரம்", 9: "ஒன்பதாயிரம்",
}

_TAMIL_THOUSANDS_PREFIX = {
    1: "ஆயிரத்து", 2: "இரண்டாயிரத்து", 3: "மூவாயிரத்து", 4: "நான்காயிரத்து", 5: "ஐந்தாயிரத்து",
    6: "ஆறாயிரத்து", 7: "ஏழாயிரத்து", 8: "எட்டாயிரத்து", 9: "ஒன்பதாயிரத்து",
}

_ENGLISH_0_19 = [
    "zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine",
    "ten", "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen",
    "seventeen", "eighteen", "nineteen",
]

_ENGLISH_TENS = ["", "", "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety"]


def number_to_hindi_words(n: int) -> str:
    if n < 0:
        return "माइनस " + number_to_hindi_words(-n)
    if n < 100:
        return _HINDI_0_99[n]
    if n < 1000:
        h, rem = divmod(n, 100)
        head = f"{_HINDI_0_99[h]} सौ"
        return head if rem == 0 else f"{head} {number_to_hindi_words(rem)}"
    if n < 100000:
        t, rem = divmod(n, 1000)
        head = f"{number_to_hindi_words(t)} हज़ार"
        return head if rem == 0 else f"{head} {number_to_hindi_words(rem)}"
    return " ".join(_HINDI_0_99[int(ch)] for ch in str(n))


def number_to_marathi_words(n: int) -> str:
    if n < 0:
        return "मायनस " + number_to_marathi_words(-n)
    if n < 10:
        return _MARATHI_DIGITS[n]
    if n in _MARATHI_SPECIAL:
        return _MARATHI_SPECIAL[n]
    if n < 100:
        t, rem = divmod(n, 10)
        return f"{_MARATHI_TENS[t]} {_MARATHI_DIGITS[rem]}"
    if n < 1000:
        h, rem = divmod(n, 100)
        head = "शंभर" if h == 1 and rem == 0 else ("एकशे" if h == 1 else f"{_MARATHI_DIGITS[h]}शे")
        return head if rem == 0 else f"{head} {number_to_marathi_words(rem)}"
    if n < 100000:
        th, rem = divmod(n, 1000)
        head = f"{number_to_marathi_words(th)} हजार"
        return head if rem == 0 else f"{head} {number_to_marathi_words(rem)}"
    return " ".join(_MARATHI_DIGITS[int(ch)] for ch in str(n))


def number_to_tamil_words(n: int) -> str:
    if n < 0:
        return "மைனஸ் " + number_to_tamil_words(-n)
    if n < 20:
        return _TAMIL_0_19[n]
    if n < 100:
        t, rem = divmod(n, 10)
        return _TAMIL_TENS_EXACT[t] if rem == 0 else f"{_TAMIL_TENS_PREFIX[t]} {_TAMIL_0_19[rem]}"
    if n < 1000:
        h, rem = divmod(n, 100)
        return _TAMIL_HUNDREDS_EXACT[h] if rem == 0 else f"{_TAMIL_HUNDREDS_PREFIX[h]} {number_to_tamil_words(rem)}"
    if n < 10000:
        th, rem = divmod(n, 1000)
        return _TAMIL_THOUSANDS_EXACT[th] if rem == 0 else f"{_TAMIL_THOUSANDS_PREFIX[th]} {number_to_tamil_words(rem)}"
    return " ".join(_TAMIL_DIGITS[int(ch)] for ch in str(n))


def number_to_english_words(n: int) -> str:
    if n < 0:
        return "minus " + number_to_english_words(-n)
    if n < 20:
        return _ENGLISH_0_19[n]
    if n < 100:
        t, rem = divmod(n, 10)
        return _ENGLISH_TENS[t] if rem == 0 else f"{_ENGLISH_TENS[t]} {_ENGLISH_0_19[rem]}"
    if n < 1000:
        h, rem = divmod(n, 100)
        head = f"{_ENGLISH_0_19[h]} hundred"
        return head if rem == 0 else f"{head} {number_to_english_words(rem)}"
    if n < 100000:
        th, rem = divmod(n, 1000)
        head = f"{number_to_english_words(th)} thousand"
        return head if rem == 0 else f"{head} {number_to_english_words(rem)}"
    return " ".join(_ENGLISH_0_19[int(ch)] for ch in str(n))


def number_to_words(n: int, lang: str = "hi") -> str:
    if lang == "ta":
        return number_to_tamil_words(n)
    if lang == "mr":
        return number_to_marathi_words(n)
    if lang == "hinglish":
        return number_to_english_words(n)
    return number_to_hindi_words(n)


def digit_to_word(d: str, lang: str = "hi") -> str:
    idx = int(d)
    if lang == "ta":
        return _TAMIL_DIGITS[idx]
    if lang == "mr":
        return _MARATHI_DIGITS[idx]
    if lang == "hinglish":
        return _ENGLISH_0_19[idx]
    return _HINDI_0_99[idx]


_TAMIL_SPOKEN_LEXICON: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\btwo roti\b", re.IGNORECASE), "இரண்டு ரொட்டி"),
    (re.compile(r"\bcurd rice\b", re.IGNORECASE), "தயிர் சாதம்"),
    (re.compile(r"\bpani puri\b", re.IGNORECASE), "பானி பூரி"),
    (re.compile(r"\baloo tikki\b", re.IGNORECASE), "ஆலு டிக்கி"),
    (re.compile(r"\bthali\b", re.IGNORECASE), "தாலி"),
    (re.compile(r"\bdosa\b", re.IGNORECASE), "தோசை"),
    (re.compile(r"\bidli\b", re.IGNORECASE), "இட்லி"),
    (re.compile(r"\bsamosa\b", re.IGNORECASE), "சமோசா"),
    (re.compile(r"\bdal\b", re.IGNORECASE), "தால்"),
    (re.compile(r"\bAuto\b", re.IGNORECASE), "ஆட்டோ"),
    (re.compile(r"\bCar\b", re.IGNORECASE), "கார்"),
    (re.compile(r"\bDriver\b", re.IGNORECASE), "ஓட்டுநர்"),
    (re.compile(r"\bOrder\b", re.IGNORECASE), "ஆர்டர்"),
    (re.compile(r"\bconfirm\b", re.IGNORECASE), "உறுதி"),
    (re.compile(r"\bDelivery\b", re.IGNORECASE), "டெலிவரி"),
]

_MARATHI_SPOKEN_LEXICON: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\bAuto\b", re.IGNORECASE), "रिक्षा"),
    (re.compile(r"\bCar\b", re.IGNORECASE), "गाडी"),
    (re.compile(r"\bDriver\b", re.IGNORECASE), "ड्रायव्हर"),
    (re.compile(r"\bDelivery\b", re.IGNORECASE), "डिलिव्हरी"),
]

_PLATE_RE = re.compile(r"\b[A-Z]{2}\d{1,2}\s+[A-Z]{1,3}\s+\d{3,4}\b")
_REF_RE = re.compile(r"\b[A-Z]{2,}(?:-[A-Z0-9]+)+\b")


def format_tts_text(text: str, lang: str = "hi") -> str:
    """
    Normalize dialogue/receipt text before TTS synthesis so every number,
    currency amount, ETA, and alphanumeric plate/code is spoken consistently
    in the active language (no mid-sentence English/Indic digit switching).
    """
    out = re.sub(r"\[SMS Receipt\]", "", text, flags=re.IGNORECASE)
    out = re.sub(r"\[DEMO Receipt\]", "", out, flags=re.IGNORECASE)
    if lang == "ta":
        for pattern, repl in _TAMIL_SPOKEN_LEXICON:
            out = pattern.sub(repl, out)
    elif lang == "mr":
        for pattern, repl in _MARATHI_SPOKEN_LEXICON:
            out = pattern.sub(repl, out)

    out = _PLATE_RE.sub(lambda m: chars_spaced(m.group(0)), out)
    out = _REF_RE.sub(lambda m: chars_spaced(m.group(0)), out)

    rupee_unit = "रुपये" if lang in ("hi", "mr") else "ரூபாய்" if lang == "ta" else "rupees"
    minute_unit = "मिनिटे" if lang == "mr" else "मिनट" if lang == "hi" else "நிமிடம்" if lang == "ta" else "minutes"

    out = re.sub(
        r"₹\s*(\d+)",
        lambda m: f"{number_to_words(int(m.group(1)), lang)} {rupee_unit}",
        out,
    )
    out = re.sub(
        r"\b(\d+)\s*minutes?\b",
        lambda m: f"{number_to_words(int(m.group(1)), lang)} {minute_unit}",
        out,
        flags=re.IGNORECASE,
    )
    out = re.sub(
        r"\b(\d+)x\b",
        lambda m: number_to_words(int(m.group(1)), lang),
        out,
        flags=re.IGNORECASE,
    )
    out = re.sub(
        r"\b\d{2,}\b",
        lambda m: number_to_words(int(m.group(0)), lang),
        out,
    )
    out = re.sub(
        r"\b\d\b",
        lambda m: digit_to_word(m.group(0), lang),
        out,
    )
    out = re.sub(r"\n+", ". ", out)
    return re.sub(r"\s{2,}", " ", out).strip()


# ---------------------------------------------------------------------------
# Sentence validator & enforcer
# ---------------------------------------------------------------------------

_SENTENCE_SPLITTER = re.compile(r"(?<=[।.!?])\s+")


def count_spoken_words(text: str) -> int:
    """Count words as they would be spoken."""
    return len(text.strip().split())


def validate_sentences(text: str) -> list[tuple[str, int, bool]]:
    """
    Returns list of (sentence, word_count, ok) tuples.
    ok=True iff word_count <= 15.
    """
    raw_sentences = _SENTENCE_SPLITTER.split(text)
    results = []
    for s in raw_sentences:
        s = s.strip()
        if not s:
            continue
        wc = count_spoken_words(s)
        results.append((s, wc, wc <= 15))
    return results


def assert_sentences_ok(text: str) -> bool:
    return all(ok for _, _, ok in validate_sentences(text))


def chunk_to_sentences(text: str, max_words: int = 15) -> list[str]:
    """
    Split a potentially long text into <=max_words-per-sentence chunks.
    """
    sentences = _SENTENCE_SPLITTER.split(text)
    result = []
    for s in sentences:
        s = s.strip()
        if not s:
            continue
        words = s.split()
        if len(words) <= max_words:
            result.append(s)
        else:
            for i in range(0, len(words), max_words):
                chunk = " ".join(words[i:i + max_words])
                if not chunk.endswith((".", "!", "?", "।")):
                    chunk += "."
                result.append(chunk)
    return result


def clamp_spoken_sentences(text: str, max_words: int = 15) -> str:
    """
    Ensure every sentence across every line stays <= max_words spoken words,
    while preserving original formatting and line breaks for already-valid lines.
    """
    out_lines: list[str] = []
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped:
            out_lines.append("")
            continue
        chunks = chunk_to_sentences(stripped, max_words=max_words)
        out_lines.append(" ".join(chunks))
    return "\n".join(out_lines)
