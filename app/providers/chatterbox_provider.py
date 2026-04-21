"""
Chatterbox-compatible HTTP backend client.

Targets the documented endpoints:
  - GET  /health                 → reachability + model readiness
  - GET  /languages              → supported language discovery
  - GET  /v1/models              → available models (OpenAI compat)
  - POST /audio/speech/upload    → synthesise with uploaded reference audio

The concrete server we deploy on Modal (see deploy/modal_app.py) exposes
exactly these routes. If a different Chatterbox-compatible server uses
slightly different paths, tweak `ENDPOINTS` below.
"""
from __future__ import annotations

import logging
import time
import uuid
from pathlib import Path
from typing import Any

import requests

from app.config import ChatterboxProviderConfig, Settings, get_settings
from app.errors import (
    ConfigError,
    ProviderHTTPError,
    ProviderTimeoutError,
    ProviderUnavailableError,
)
from app.providers.base import GenerationResult, HealthStatus, TTSProvider

log = logging.getLogger(__name__)


ENDPOINTS = {
    "health":    "/health",
    "languages": "/languages",
    "models":    "/v1/models",
    "generate":  "/audio/speech/upload",
    "status":    "/status",
}


class ChatterboxProvider(TTSProvider):
    name = "chatterbox"

    def __init__(
        self,
        cfg: ChatterboxProviderConfig | None = None,
        settings: Settings | None = None,
    ):
        self.settings = settings or get_settings()
        self.cfg = cfg or self.settings.chatterbox
        self._cached_languages: list[str] | None = None

    # ------------------------------------------------------------------
    # Capability queries
    # ------------------------------------------------------------------
    def is_configured(self) -> bool:
        return self.cfg.is_configured

    def _headers(self) -> dict[str, str]:
        h: dict[str, str] = {}
        if self.cfg.api_key:
            h["Authorization"] = f"Bearer {self.cfg.api_key}"
        return h

    def _url(self, key: str) -> str:
        if not self.cfg.base_url:
            raise ConfigError(
                "CHATTERBOX_API_BASE_URL is not set. Deploy the Modal backend "
                "and export the URL, or set it in .env."
            )
        return self.cfg.base_url + ENDPOINTS[key]

    def health(self) -> HealthStatus:
        if not self.is_configured():
            return HealthStatus(self.name, reachable=False,
                                detail="CHATTERBOX_API_BASE_URL not configured")
        try:
            r = requests.get(self._url("health"),
                             headers=self._headers(), timeout=10)
        except requests.exceptions.Timeout:
            return HealthStatus(self.name, reachable=False, detail="timeout")
        except requests.exceptions.RequestException as e:
            return HealthStatus(self.name, reachable=False, detail=str(e))
        if r.status_code != 200:
            return HealthStatus(
                self.name, reachable=False,
                detail=f"HTTP {r.status_code}: {r.text[:200]}",
            )
        langs = None
        try:
            langs = self.supported_languages()
        except Exception:  # noqa: BLE001
            pass
        return HealthStatus(self.name, reachable=True, detail="ok",
                            languages_supported=langs)

    def supported_languages(self) -> list[str]:
        if self._cached_languages is not None:
            return self._cached_languages
        if not self.is_configured():
            return []
        try:
            r = requests.get(self._url("languages"),
                             headers=self._headers(), timeout=10)
            r.raise_for_status()
            data = r.json()
        except requests.exceptions.RequestException as e:
            log.warning("Chatterbox /languages failed: %s", e)
            return []
        codes: list[str] = []
        if isinstance(data, dict) and "languages" in data:
            for entry in data["languages"]:
                if isinstance(entry, dict) and "code" in entry:
                    codes.append(entry["code"])
                elif isinstance(entry, str):
                    codes.append(entry)
        elif isinstance(data, list):
            codes = [e if isinstance(e, str) else e.get("code") for e in data if e]
        self._cached_languages = [c for c in codes if c]
        return self._cached_languages

    def supports_language(self, language_code: str) -> bool:
        supported = self.supported_languages()
        return bool(supported) and language_code in supported

    # ------------------------------------------------------------------
    # Generation
    # ------------------------------------------------------------------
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
        if not self.is_configured():
            raise ConfigError(
                "Chatterbox backend is not configured. "
                "Set CHATTERBOX_API_BASE_URL (and optionally CHATTERBOX_API_KEY)."
            )
        url = self._url("generate")

        # Per our Modal server contract:
        #   form fields:  input (text), language (ISO code), exaggeration,
        #                 cfg_weight, temperature
        #   file:         voice_file  (multipart WAV)
        data: dict[str, Any] = {
            "input": text,
            "language": language_code,
            "exaggeration": f"{exaggeration:.3f}",
            "cfg_weight": f"{cfg_weight:.3f}",
            "temperature": f"{temperature:.3f}",
        }
        if self.settings.disable_watermark:
            data["apply_watermark"] = "false"

        with open(reference_audio_path, "rb") as f:
            files = {"voice_file": (reference_audio_path.name, f, "audio/wav")}
            started = time.monotonic()
            try:
                resp = requests.post(
                    url,
                    headers=self._headers(),
                    data=data,
                    files=files,
                    timeout=self.cfg.timeout_seconds,
                )
            except requests.exceptions.Timeout as e:
                raise ProviderTimeoutError(
                    f"Chatterbox backend timed out after {self.cfg.timeout_seconds}s"
                ) from e
            except requests.exceptions.ConnectionError as e:
                raise ProviderUnavailableError(
                    f"Chatterbox backend unreachable: {e}"
                ) from e

        latency = time.monotonic() - started

        if resp.status_code != 200:
            raise ProviderHTTPError(
                f"Chatterbox backend returned HTTP {resp.status_code}.",
                status_code=resp.status_code,
                provider_response=resp.text[:1000],
            )

        ctype = resp.headers.get("content-type", "")
        if "audio/wav" not in ctype and not resp.content.startswith(b"RIFF"):
            raise ProviderHTTPError(
                f"Expected audio/wav, got {ctype}. First 200 chars: {resp.text[:200]}",
                status_code=resp.status_code,
                provider_response=resp.text[:1000],
            )

        out_path = self.settings.temp_dir / f"chatterbox_{uuid.uuid4().hex}.wav"
        out_path.write_bytes(resp.content)

        return GenerationResult(
            wav_path=out_path,
            sample_rate=24000,
            provider_name=self.name,
            language_code=language_code,
            model=self.cfg.default_model,
            latency_seconds=latency,
            raw_request_id=resp.headers.get("x-request-id"),
        )
