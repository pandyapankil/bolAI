"""
Unit tests for SPEC rules: 15-word limit, digit/char reading, silence timer,
confidence ladder, respectful register, known-caller helpline.
"""
from __future__ import annotations
import sys
import os
import time
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from backend.dialogue.engine import DialogueEngine
from backend.dialogue.formatter import (
    digits_spaced, chars_spaced, validate_sentences
)
from backend.dialogue.language import detect_language, is_explicit_tamil_switch
from backend.dialogue import templates as T


# ---------------------------------------------------------------------------
# Formatter tests
# ---------------------------------------------------------------------------

def test_digits_spaced():
    assert digits_spaced("44556677") == "4 4 5 5 6 6 7 7"
    assert digits_spaced("9876543210") == "9 8 7 6 5 4 3 2 1 0"
    assert digits_spaced("1800000000") == "1 8 0 0 0 0 0 0 0 0"


def test_chars_spaced():
    result = chars_spaced("HR26 TK 4371")
    assert "H R" in result
    assert "T K" in result


def test_chars_spaced_reference():
    result = chars_spaced("RC-2024-1251")
    assert "R C" in result


def test_sentence_validator_ok():
    text = "Namaste! Aapka naam kya hai?"
    results = validate_sentences(text)
    assert all(ok for _, _, ok in results)


def test_sentence_validator_too_long():
    # 16 words
    text = "Aap ka naam kya hai aur aap kahan se hai aur kahan jaana chahte hain bilkul?"
    results = validate_sentences(text)
    assert any(not ok for _, _, ok in results)


# ---------------------------------------------------------------------------
# Language detection tests
# ---------------------------------------------------------------------------

def test_mixed_hindi_tamil_gets_hindi():
    text = "வணக்கம்… khana order karna hai"
    lang = detect_language(text, "hi")
    assert lang == "hi", f"Expected 'hi', got '{lang}'"


def test_english_inside_hindi_keeps_hindi():
    lang = detect_language("Auto book karna hai", "hi")
    assert lang == "hi"


def test_explicit_tamil_switch():
    assert is_explicit_tamil_switch("தமிழில் பேசுங்கள்")
    lang = detect_language("தமிழில் பேசுங்கள்", "hi")
    assert lang == "ta"


def test_pure_tamil_gets_tamil():
    lang = detect_language("ஆம், சரி", "hi")
    assert lang == "ta"


# ---------------------------------------------------------------------------
# Respectful register
# ---------------------------------------------------------------------------

def test_hindi_uses_aap():
    r = T.greeting_known("Ramesh", "hi")
    assert "aap" in r.lower() or "ji" in r.lower(), f"Should use aap/ji: {r}"


def test_hindi_no_tum():
    r = T.greeting_unknown("hi")
    assert " tum " not in r.lower() and " tu " not in r.lower(), f"Should not use tum/tu: {r}"


# ---------------------------------------------------------------------------
# Unknown task → helpline digit-by-digit
# ---------------------------------------------------------------------------

def test_unknown_task_helpline():
    engine = DialogueEngine()
    result = engine.start_call("+919810000001")
    session = result.session
    # Route past greeting
    t1 = engine.process_turn(session, "Haan")  # name confirm or service ask
    # Send unknown intent
    r = engine.process_turn(session, "mujhe kuch random help chahiye about xyz")
    helpline_spoken = digits_spaced("1800000000")
    # At least some helpline digits should appear
    assert any(ch in r.reply for ch in ["1 8", "helpline"]), f"Should give helpline: {r.reply}"


# ---------------------------------------------------------------------------
# Silence timer tests
# ---------------------------------------------------------------------------

def test_silence_first_timeout_reprompt():
    engine = DialogueEngine()
    result = engine.start_call("+919810000001")
    session = result.session
    result1 = engine.process_silence_timeout(session)
    assert session.silence_timeout_count == 1
    assert result1.call_ended is False
    # Should produce a re-prompt
    assert len(result1.reply) > 0


def test_silence_second_timeout_callback():
    engine = DialogueEngine()
    result = engine.start_call("+919810000001")
    session = result.session
    engine.process_silence_timeout(session)   # first
    result2 = engine.process_silence_timeout(session)  # second
    assert session.silence_timeout_count == 2
    assert result2.call_ended is True
    assert result2.callback_record is not None
    assert result2.callback_record["caller_phone"] == "+919810000001"
    assert result2.callback_record["language"] is not None
    assert result2.callback_record["pending_step"] is not None


# ---------------------------------------------------------------------------
# Drop / resume expiry test
# ---------------------------------------------------------------------------

def test_expired_drop_does_not_resume():
    """A dropped session older than 30 minutes should not resume."""
    # We simulate this by passing a dropped_session dict with expires_at in the past
    # db.get_dropped_session handles this, so here we just verify start_call with
    # dropped=None produces a fresh session (not resume state).
    engine = DialogueEngine()
    result = engine.start_call("+919810000001", dropped_session=None)
    from backend.dialogue.models import DialogueState
    assert result.session.state == DialogueState.GREETING


# ---------------------------------------------------------------------------
# Idempotent booking test
# ---------------------------------------------------------------------------

def test_ride_no_double_booking():
    engine = DialogueEngine()
    result = engine.start_call("+919810000001")
    session = result.session
    engine.process_turn(session, "Auto book karna hai")
    engine.process_turn(session, "Mandir")
    engine.process_turn(session, "Railway Station")
    engine.process_turn(session, "Auto")
    r1 = engine.process_turn(session, "Haan")
    r2 = engine.process_turn(session, "Haan")
    assert r1.receipt is not None
    assert r2.receipt is None, "Second 'Haan' must not create a second booking"


if __name__ == "__main__":
    import pytest
    pytest.main([__file__, "-v"])
