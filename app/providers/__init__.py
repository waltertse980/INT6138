"""Provider interfaces for TTS backends."""
from app.providers.base import TTSProvider, GenerationResult, HealthStatus
from app.providers.chatterbox_provider import ChatterboxProvider
from app.providers.minimax_provider import MinimaxProvider

__all__ = [
    "TTSProvider",
    "GenerationResult",
    "HealthStatus",
    "ChatterboxProvider",
    "MinimaxProvider",
]
