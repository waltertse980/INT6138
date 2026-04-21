"""Abstract base for TTS providers."""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path
from typing import Optional


@dataclass
class GenerationResult:
    """Return value from a provider.generate() call."""
    wav_path: Path
    sample_rate: int
    provider_name: str
    language_code: str
    model: str
    latency_seconds: float
    raw_request_id: Optional[str] = None


@dataclass
class HealthStatus:
    provider_name: str
    reachable: bool
    detail: str = ""
    languages_supported: Optional[list[str]] = None


class TTSProvider(ABC):
    """Minimal TTS provider contract shared by Chatterbox and MiniMax backends."""

    name: str = "base"

    @abstractmethod
    def is_configured(self) -> bool:
        """Return True if the provider has enough env vars to function."""

    @abstractmethod
    def health(self) -> HealthStatus:
        """Cheap health probe. Never raises — returns a HealthStatus."""

    @abstractmethod
    def supported_languages(self) -> list[str]:
        """ISO-639 codes this provider can generate. Empty if unknown."""

    @abstractmethod
    def supports_language(self, language_code: str) -> bool:
        """Quick check before routing."""

    @abstractmethod
    def generate(
        self,
        *,
        text: str,
        reference_audio_path: Path,
        language_code: str,
        exaggeration: float,
        cfg_weight: float,
        temperature: float = 0.8,
    ) -> GenerationResult:
        """Generate cloned speech; saves WAV to temp and returns its path."""
