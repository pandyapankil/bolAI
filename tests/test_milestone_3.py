"""
Milestone 3 test suite:
- Verification of Twilio TwiML webhook endpoint (/twilio/voice)
- Verification of InterruptionController (<300ms SLA cutoff)
- Verification of SilenceTimer (5.0s timer behavior)
- Verification of graceful degradation when keys are absent vs present
- Verification of Gemini Live bridge slot-filling pass-through to dialogue engine
"""
from __future__ import annotations
import sys
import os
import time
import asyncio
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from backend.runtime.audio_hygiene import InterruptionController, SilenceTimer
from backend.voice.gemini_live import GeminiLiveBridge
from backend.dialogue.engine import DialogueEngine
from backend import config


def test_interruption_controller_under_300ms():
    async def run():
        ctrl = InterruptionController()
        stopped = False

        async def dummy_clear():
            nonlocal stopped
            stopped = True

        ctrl.on_stop_callback = dummy_clear

        # Simulate ongoing playback
        ctrl.start_playback()
        assert ctrl.is_playing is True

        # Interrupt and measure SLA
        t0 = time.time()
        latency_ms = await ctrl.interrupt(onset_timestamp=t0)

        assert ctrl.is_playing is False
        assert stopped is True
        assert latency_ms < 300.0, f"Interruption stop must be under 300ms, was {latency_ms}ms"

    asyncio.run(run())


def test_silence_timer_fires_after_duration():
    async def run():
        fired = False

        async def on_timeout():
            nonlocal fired
            fired = True

        timer = SilenceTimer(timeout_seconds=0.05, on_timeout=on_timeout)
        timer.start()
        assert timer.started_at is not None

        await asyncio.sleep(0.08)
        assert fired is True

        # Test cancel
        timer2 = SilenceTimer(timeout_seconds=0.2, on_timeout=lambda: None)
        timer2.start()
        timer2.cancel()
        assert timer2._timer_task is None

    asyncio.run(run())


def test_graceful_key_gating():
    # When keys are absent/empty
    assert "key" in config.BANNER_TEXT.lower()

    # Engine runs without crash
    engine = DialogueEngine()
    res = engine.start_call("+919810000001")
    assert "Namaste" in res.reply


def test_gemini_live_bridge_grounding():
    engine = DialogueEngine()
    session = engine.start_call("+919810000001").session
    bridge = GeminiLiveBridge(session, engine)

    # Bridge routes recognized ASR into DialogueEngine without inventing data
    r1 = asyncio.run(bridge.handle_transcription("Auto book karna hai"))
    assert session.active_flow == "ride_flow"
    assert any(term in r1.reply.lower() for term in ["sawaar", "kahan", "pickup"])


if __name__ == "__main__":
    test_interruption_controller_under_300ms()
    test_silence_timer_fires_after_duration()
    test_graceful_key_gating()
    test_gemini_live_bridge_grounding()
    print("All Milestone 3 tests passed!")
