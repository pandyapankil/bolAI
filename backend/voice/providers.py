"""
Pluggable Speech Provider Registry for BolAI.
Documents and inspects active vs. optional Indic ASR/TTS adapters without
claiming unconfigured third-party services as live.
"""
from __future__ import annotations
from dataclasses import dataclass, asdict
from .. import config


@dataclass(frozen=True)
class SpeechProviderInfo:
    id: str
    name: str
    roles: tuple[str, ...]
    languages: tuple[str, ...]
    configured: bool
    reason: str

    def to_dict(self) -> dict:
        d = asdict(self)
        d["roles"] = list(self.roles)
        d["languages"] = list(self.languages)
        return d


def list_speech_providers() -> list[dict]:
    vertex_tts = bool(config.VERTEX_TTS_PROJECT)
    vertex_asr = bool(config.VERTEX_ASR_PROJECT or config.VERTEX_TTS_PROJECT)
    vertex_live = bool(config.VERTEX_LIVE_PROJECT or config.VERTEX_TTS_PROJECT or config.VERTEX_ASR_PROJECT)
    sarvam_key = bool(getattr(config, "SARVAM_API_KEY", ""))
    bhashini_key = bool(getattr(config, "BHASHINI_API_KEY", ""))

    providers = [
        SpeechProviderInfo(
            id="vertex_ai",
            name="Google Vertex AI (IAM ADC)",
            roles=("asr", "tts", "live_ws"),
            languages=("hi", "hinglish", "ta", "mr"),
            configured=vertex_tts or vertex_asr or vertex_live,
            reason="Active via Cloud Run IAM ADC (zero API keys)" if (vertex_tts or vertex_asr or vertex_live) else "VERTEX_*_PROJECT unset",
        ),
        SpeechProviderInfo(
            id="edge_tts",
            name="Microsoft Edge Neural TTS",
            roles=("tts",),
            languages=("hi", "hinglish", "ta", "mr"),
            configured=not vertex_tts and not config.GEMINI_CONFIGURED,
            reason="Zero-key prototype fallback (hi-IN, ta-IN, mr-IN)",
        ),
        SpeechProviderInfo(
            id="browser_web_speech",
            name="Browser Web Speech API",
            roles=("asr", "tts"),
            languages=("hi", "hinglish", "ta", "mr"),
            configured=True,
            reason="Zero-key client mic fallback (hi-IN, en-IN, ta-IN, mr-IN)",
        ),
        SpeechProviderInfo(
            id="sarvam_adapter",
            name="Sarvam AI Indic Adapter",
            roles=("asr", "tts"),
            languages=("hi", "ta", "mr"),
            configured=sarvam_key,
            reason="Active" if sarvam_key else "Adapter interface defined; SARVAM_API_KEY not provisioned",
        ),
        SpeechProviderInfo(
            id="bhashini_adapter",
            name="BHASHINI / ULCA Indic Adapter",
            roles=("asr", "tts"),
            languages=("hi", "ta", "mr"),
            configured=bhashini_key,
            reason="Active" if bhashini_key else "Adapter interface defined; BHASHINI_API_KEY not provisioned",
        ),
    ]
    return [p.to_dict() for p in providers]
