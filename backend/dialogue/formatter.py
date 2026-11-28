"""
SpeechFormatter: converts raw data into spoken-word representations per SPEC §2.
  - Amounts/times: natural language ("₹80", "6 minutes")
  - Phone & card numbers: digit-by-digit ("9 8 7 6 5 4 3 2 1 0")
  - Plate numbers & references: character-by-character ("H R 2 6, T K, 4 3 7 1")
SentenceValidator: asserts each sentence is ≤15 spoken words.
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
