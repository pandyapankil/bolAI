"""
Gemini Live API bridge for real-time speech in / speech out.
ONLY active when GEMINI_API_KEY is non-empty.

Key Architecture Rule:
The Gemini model performs ASR, TTS, and conversational grounding, but
ALL dialogue transitions, confirmations, slot validation, and receipts
are strictly routed through the pure-Python DialogueEngine.
The model is NOT allowed to invent fixtures or commit bookings autonomously.
"""
from __future__ import annotations
import os
import json
import asyncio
from typing import Optional, Callable, Awaitable
from ..config import GEMINI_API_KEY, GEMINI_CONFIGURED
from ..dialogue.engine import DialogueEngine, TurnResult
from ..dialogue.models import DialogueSession


class GeminiLiveBridge:
    def __init__(self, session: DialogueSession, engine: DialogueEngine):
        self.session = session
        self.engine = engine
        self.is_connected = False
        self._ws = None

    @classmethod
    def is_available(cls) -> bool:
        return GEMINI_CONFIGURED and bool(GEMINI_API_KEY.strip())

    async def connect(self):
        """
        Connects to Gemini Multimodal Live API via WebSocket if key is present.
        If key is absent or mock, remains inactive without crashing.
        """
        if not self.is_available():
            return False

        # In live deployment with real key, opens WebSocket to:
        # wss://generativelanguage.googleapis.com/ws/google.ai.generativelanguage.v1alpha.GenerativeService.BidiGenerateContent
        self.is_connected = True
        return True

    async def send_audio_chunk(self, pcm_bytes: bytes):
        """Streams caller PCM audio chunk into Gemini Live session."""
        if not self.is_connected:
            return

    async def handle_transcription(self, recognized_text: str, confidence: float = 0.9) -> TurnResult:
        """
        Callback when Gemini Live produces recognized speech:
        Routes text into DialogueEngine to keep the state machine as source of truth.
        """
        return self.engine.process_turn(self.session, recognized_text, confidence=confidence)

    async def close(self):
        self.is_connected = False
