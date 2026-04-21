"""
MiniMax voice-cloning provider.

Used primarily as the Cantonese (yue) backend because Chatterbox Multilingual
does not natively support Cantonese — it only supports Mandarin (zh).
MiniMax supports Cantonese via `language_boost="Chinese,Yue"` in the T2A v2
API, and it supports voice cloning via uploading a reference audio file.

Flow:
  1. POST /v1/files/upload?purpose=voice_clone      (multipart WAV)
        → returns {file.file_id: ...}
  2. POST /v1/voice_clone                            (JSON: file_id + voice_id)
        → creates/overwrites a cloned voice profile
  3. POST /v1/t2a_v2                                 (JSON: text + voice_id + language_boost)
        → returns hex-encoded audio

We collapse this to a single `generate()` call for the user.
"""
from __future__ import annotations

import binascii
import json
import logging
import time
import uuid
from pathlib import Path
from typing import Any

import requests

from app.config import MinimaxProviderConfig, Settings, get_settings
from app.errors import (
    ConfigError,
    ProviderHTTPError,
    ProviderTimeoutError,
    ProviderUnavailableError,
)
from app.providers.base import GenerationResult, HealthStatus, TTSProvider

log = logging.getLogger(__name__)


# ISO-639 code → MiniMax language_boost value.
# Reference: https://platform.minimax.io/docs/api-reference/speech-t2a-http
LANGUAGE_BOOST_MAP = {
    "yue": "Chinese,Yue",
    "zh":  "Chinese",
    "en":  "English",
    "ja":  "Japanese",
    "ko":  "Korean",
    "fr":  "French",
    "es":  "Spanish",
    "de":  "German",
    "ar":  "Arabic",
    "ru":  "Russian",
    "pt":  "Portuguese",
    "tr":  "Turkish",
    "nl":  "Dutch",
    "it":  "Italian",
    "th":  "Thai",
    "vi":  "Vietnamese",
    "id":  "Indonesian",
}


class MinimaxProvider(TTSProvider):
    name = "minimax"

    def __init__(
        self,
        cfg: MinimaxProviderConfig | None = None,
        settings: Settings | None = None,
    ):
        self.settings = settings or get_settings()
        self.cfg = cfg or self.settings.minimax

    # ------------------------------------------------------------------
    # Capability queries
    # ------------------------------------------------------------------
    def is_configured(self) -> bool:
        return self.cfg.is_configured

    def _headers(self, json_body: bool = False) -> dict[str, str]:
        if not self.cfg.api_key:
            raise ConfigError("MINIMAX_API_KEY is not set.")
        h = {"Authorization": f"Bearer {self.cfg.api_key}"}
        if json_body:
            h["Content-Type"] = "application/json"
        return h

    def health(self) -> HealthStatus:
        if not self.is_configured():
            return HealthStatus(self.name, reachable=False,
                                detail="MINIMAX_API_KEY not configured")
        # MiniMax doesn't expose a cheap health endpoint; a HEAD/OPTIONS to
        # the root confirms DNS + TLS reachability.
        try:
            r = requests.get(self.cfg.api_base_url + "/", timeout=5)
            reachable = r.status_code < 500
        except requests.exceptions.RequestException as e:
            return HealthStatus(self.name, reachable=False, detail=str(e))
        return HealthStatus(
            self.name,
            reachable=reachable,
            detail=f"HTTP {r.status_code}",
            languages_supported=list(LANGUAGE_BOOST_MAP.keys()),
        )

    def supported_languages(self) -> list[str]:
        return list(LANGUAGE_BOOST_MAP.keys())

    def supports_language(self, language_code: str) -> bool:
        return language_code in LANGUAGE_BOOST_MAP

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------
    def _upload_voice_file(self, reference_path: Path) -> str:
        url = f"{self.cfg.api_base_url}/v1/files/upload"
        with open(reference_path, "rb") as f:
            files = {"file": (reference_path.name, f, "audio/wav")}
            data = {"purpose": "voice_clone"}
            try:
                r = requests.post(
                    url,
                    headers=self._headers(),
                    data=data,
                    files=files,
                    timeout=self.cfg.timeout_seconds,
                )
            except requests.exceptions.Timeout as e:
                raise ProviderTimeoutError("MiniMax file upload timed out") from e
            except requests.exceptions.ConnectionError as e:
                raise ProviderUnavailableError(f"MiniMax unreachable: {e}") from e
        if r.status_code != 200:
            raise ProviderHTTPError(
                f"MiniMax file upload failed (HTTP {r.status_code})",
                status_code=r.status_code,
                provider_response=r.text[:1000],
            )
        body = r.json()
        file_id = (body.get("file") or {}).get("file_id")
        if file_id in (None, ""):
            raise ProviderHTTPError(
                "MiniMax upload response missing file_id",
                status_code=r.status_code,
                provider_response=json.dumps(body)[:1000],
            )
        # MiniMax expects file_id as an int64. Preserve the numeric type.
        try:
            return int(file_id)
        except (TypeError, ValueError):
            # If it's not numeric, return as-is and let the next call fail
            # with the real server error.
            return file_id  # type: ignore[return-value]

    def _clone_voice(self, file_id: int | str, voice_id: str) -> None:
        url = f"{self.cfg.api_base_url}/v1/voice_clone"
        payload: dict[str, Any] = {
            "file_id": file_id,
            "voice_id": voice_id,
            "need_noise_reduction": True,
        }
        if self.cfg.group_id:
            # Some MiniMax endpoints require group_id as a query param,
            # not a body field. Send it both ways for safety.
            url = f"{url}?GroupId={self.cfg.group_id}"
        log.info(
            "MiniMax voice_clone request: file_id=%s voice_id=%s",
            file_id, voice_id,
        )
        try:
            r = requests.post(
                url,
                headers=self._headers(json_body=True),
                json=payload,
                timeout=self.cfg.timeout_seconds,
            )
        except requests.exceptions.Timeout as e:
            raise ProviderTimeoutError("MiniMax voice_clone timed out") from e
        except requests.exceptions.ConnectionError as e:
            raise ProviderUnavailableError(f"MiniMax unreachable: {e}") from e
        if r.status_code != 200:
            raise ProviderHTTPError(
                f"MiniMax voice_clone failed (HTTP {r.status_code})",
                status_code=r.status_code,
                provider_response=r.text[:1000],
            )
        body = r.json()
        base = body.get("base_resp") or {}
        if base.get("status_code") not in (0, None):
            raise ProviderHTTPError(
                f"MiniMax voice_clone error: {base.get('status_msg')} "
                f"[code {base.get('status_code')}] | full response: "
                f"{json.dumps(body, ensure_ascii=False)[:500]}",
                status_code=r.status_code,
                provider_response=json.dumps(body)[:1000],
            )

    def _synthesize(
        self, *, text: str, voice_id: str, language_code: str,
        exaggeration: float, cfg_weight: float,
    ) -> bytes:
        url = f"{self.cfg.api_base_url}/v1/t2a_v2"
        # MiniMax doesn't expose `exaggeration` or `cfg_weight` directly, but
        # maps roughly via `voice_setting.speed` and emotion. We keep inputs
        # within documented ranges and surface both to the user via docs.
        # We set `emotion=neutral` and leave speed=1 unless the user pushes
        # exaggeration strongly above 1.0.
        speed = 1.0
        if exaggeration >= 1.25:
            speed = min(1.2, 1.0 + (exaggeration - 1.0) * 0.4)

        payload: dict[str, Any] = {
            "model": self.cfg.default_model,
            "text": text,
            "stream": False,
            "language_boost": LANGUAGE_BOOST_MAP.get(language_code, "auto"),
            "output_format": "hex",
            "voice_setting": {
                "voice_id": voice_id,
                "speed": speed,
                "vol": 1.0,
                "pitch": 0,
            },
            "audio_setting": {
                "sample_rate": 32000,  # MiniMax WAV default
                "bitrate": 128000,
                "format": "wav",
                "channel": 1,
            },
        }
        if self.cfg.group_id:
            payload["group_id"] = self.cfg.group_id

        try:
            r = requests.post(
                url,
                headers=self._headers(json_body=True),
                json=payload,
                timeout=self.cfg.timeout_seconds,
            )
        except requests.exceptions.Timeout as e:
            raise ProviderTimeoutError("MiniMax T2A timed out") from e
        except requests.exceptions.ConnectionError as e:
            raise ProviderUnavailableError(f"MiniMax unreachable: {e}") from e

        if r.status_code != 200:
            raise ProviderHTTPError(
                f"MiniMax T2A failed (HTTP {r.status_code})",
                status_code=r.status_code,
                provider_response=r.text[:1000],
            )

        body = r.json()
        base = body.get("base_resp") or {}
        if base.get("status_code") not in (0, None):
            raise ProviderHTTPError(
                f"MiniMax T2A error: {base.get('status_msg')}",
                status_code=r.status_code,
                provider_response=json.dumps(body)[:1000],
            )
        data = body.get("data") or {}
        hex_audio = data.get("audio")
        if not hex_audio:
            raise ProviderHTTPError(
                "MiniMax T2A response missing audio payload",
                status_code=r.status_code,
                provider_response=json.dumps(body)[:1000],
            )
        try:
            return binascii.unhexlify(hex_audio)
        except binascii.Error as e:
            raise ProviderHTTPError(
                f"MiniMax returned invalid hex audio: {e}",
                status_code=r.status_code,
                provider_response=json.dumps(body)[:500],
            ) from e

    # ------------------------------------------------------------------
    # Public generate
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
                "MiniMax provider not configured. Set MINIMAX_API_KEY "
                "(and optionally MINIMAX_GROUP_ID)."
            )

        started = time.monotonic()
        # MiniMax voice_id rules: 8–256 chars, must start with an English
        # letter, must include both letters AND digits, can use - and _,
        # cannot end with - or _. Our format: `vcc` + 16 hex chars.
        # Hex is 0-9a-f so it always contains digits, satisfying the rule.
        voice_id = f"vcc{uuid.uuid4().hex[:16]}"
        assert voice_id[0].isalpha() and len(voice_id) >= 8, voice_id

        file_id = self._upload_voice_file(reference_audio_path)
        self._clone_voice(file_id, voice_id)
        audio_bytes = self._synthesize(
            text=text, voice_id=voice_id, language_code=language_code,
            exaggeration=exaggeration, cfg_weight=cfg_weight,
        )

        latency = time.monotonic() - started
        out_path = self.settings.temp_dir / f"minimax_{uuid.uuid4().hex}.wav"
        out_path.write_bytes(audio_bytes)

        return GenerationResult(
            wav_path=out_path,
            sample_rate=32000,
            provider_name=self.name,
            language_code=language_code,
            model=self.cfg.default_model,
            latency_seconds=latency,
            raw_request_id=voice_id,
        )
