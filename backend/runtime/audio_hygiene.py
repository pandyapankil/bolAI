"""
Audio hygiene and session runtime management.
SPEC §4 rules:
- Stop audible playback within 300 ms of interruption onset.
- Start 5-second silence timer after playback ends.
- If silence expires twice, trigger callback and terminate.
"""
from __future__ import annotations
import asyncio
import time
from typing import Optional, Callable, Awaitable


class InterruptionController:
    """
    Manages active audio playback tasks and enforces the <=300ms cutoff SLA.
    """
    def __init__(self):
        self.is_playing: bool = False
        self.current_playback_task: Optional[asyncio.Task] = None
        self.last_interruption_latency_ms: Optional[float] = None
        self.on_stop_callback: Optional[Callable[[], Awaitable[None]]] = None

    def start_playback(self, task: Optional[asyncio.Task] = None):
        self.is_playing = True
        self.current_playback_task = task

    def finish_playback(self):
        self.is_playing = False
        self.current_playback_task = None

    async def interrupt(self, onset_timestamp: Optional[float] = None) -> float:
        """
        Stops active playback immediately and records stop latency.
        Returns latency in milliseconds.
        """
        t0 = onset_timestamp or time.time()
        if self.current_playback_task and not self.current_playback_task.done():
            self.current_playback_task.cancel()
            try:
                await self.current_playback_task
            except asyncio.CancelledError:
                pass
        self.is_playing = False
        self.current_playback_task = None

        if self.on_stop_callback:
            try:
                await self.on_stop_callback()
            except Exception:
                pass

        latency_ms = (time.time() - t0) * 1000.0
        self.last_interruption_latency_ms = latency_ms
        return latency_ms


class SilenceTimer:
    """
    5-second silence timer started after playback completes.
    Calls on_timeout when expired.
    """
    def __init__(self, timeout_seconds: float = 5.0, on_timeout: Optional[Callable[[], Awaitable[None]]] = None):
        self.timeout_seconds = timeout_seconds
        self.on_timeout = on_timeout
        self._timer_task: Optional[asyncio.Task] = None
        self.started_at: Optional[float] = None

    def start(self):
        self.cancel()
        self.started_at = time.time()
        self._timer_task = asyncio.create_task(self._run())

    def cancel(self):
        if self._timer_task and not self._timer_task.done():
            self._timer_task.cancel()
        self._timer_task = None
        self.started_at = None

    async def _run(self):
        try:
            await asyncio.sleep(self.timeout_seconds)
            if self.on_timeout:
                await self.on_timeout()
        except asyncio.CancelledError:
            pass
