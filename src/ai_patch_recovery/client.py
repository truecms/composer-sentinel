"""OpenAI client wrapper with retry and dry-run support."""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

try:
    from openai import (  # type: ignore[import-untyped]
        APIConnectionError,
        APIError,
        APITimeoutError,
        OpenAI,
        RateLimitError,
    )
    _OPENAI_AVAILABLE = True
except ModuleNotFoundError:  # pragma: no cover - exercised in CI sanity checks
    APIConnectionError = APIError = APITimeoutError = RateLimitError = RuntimeError  # type: ignore[assignment]

    class _OpenAIStub:  # pragma: no cover - only used when dependency missing
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            raise ModuleNotFoundError(
                "The 'openai' package is required for live AI requests. "
                "Install it or configure SENTINEL_AI_PATCH_MOCK_RESPONSE_PATH for dry-run tests."
            )

    OpenAI = _OpenAIStub  # type: ignore[assignment]
    _OPENAI_AVAILABLE = False

from .logging import record_rate_limit_event


class OpenAIClient:
    """Thin wrapper around the OpenAI SDK tuned for Sentinel workflows."""

    DEFAULT_MODEL = "gpt-4.1-mini"

    def __init__(
        self,
        *,
        api_key: Optional[str] = None,
        model: str | None = None,
        organization: Optional[str] = None,
        base_url: Optional[str] = None,
        timeout_seconds: float = 30.0,
        max_retries: int = 2,
        dry_run_path: Optional[Path] = None,
        sleep_fn: Callable[[float], None] = time.sleep,
    ) -> None:
        """Initialise the client.

        Args:
            api_key: API key; defaults to environment configuration when None.
            model: Preferred OpenAI model identifier.
            organization: Optional OpenAI organisation override.
            base_url: Optional base URL override for self-hosted proxies.
            timeout_seconds: Request timeout in seconds.
            max_retries: Number of retry attempts for transient failures.
            dry_run_path: When provided (or via SENTINEL_AI_PATCH_MOCK_RESPONSE_PATH),
                bypasses API calls and returns the JSON payload from that file.
            sleep_fn: Injectable sleep function (facilitates testing).
        """

        mock_path_env = os.environ.get("SENTINEL_AI_PATCH_MOCK_RESPONSE_PATH")
        if dry_run_path is None and mock_path_env:
            dry_run_path = Path(mock_path_env)

        self._dry_run_path = Path(dry_run_path) if dry_run_path else None
        self._sleep_fn = sleep_fn
        self._max_retries = max_retries
        self._model = model or self.DEFAULT_MODEL

        if self._dry_run_path is None:
            # Only instantiate the SDK client when we intend to hit the network.
            client_kwargs: Dict[str, Any] = {}
            if api_key is not None:
                client_kwargs["api_key"] = api_key
            if organization is not None:
                client_kwargs["organization"] = organization
            if base_url is not None:
                client_kwargs["base_url"] = base_url
            if timeout_seconds is not None:
                client_kwargs["timeout"] = timeout_seconds

            self._client = OpenAI(**client_kwargs)
        else:
            self._client = None

    def create_chat_completion(
        self,
        *,
        session_id: Optional[str],
        messages: List[Dict[str, Any]],
        temperature: float = 0.0,
        response_format: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Call the OpenAI chat completions API with retry logic.

        Returns:
            Parsed JSON response payload (dict) produced by the model or
            read from the dry-run file when configured.
        """

        if self._dry_run_path is not None:
            if not self._dry_run_path.exists():
                raise FileNotFoundError(
                    f"Dry-run response path does not exist: {self._dry_run_path}"
                )
            text = self._dry_run_path.read_text(encoding="utf-8")
            return json.loads(text)

        if self._client is None:
            raise RuntimeError("OpenAI client is not configured for live requests")

        attempt = 0
        backoff_seconds = 2
        while True:
            try:
                response = self._client.chat.completions.create(
                    model=self._model,
                    messages=messages,
                    temperature=temperature,
                    response_format=response_format or {"type": "json_object"},
                )
                content = response.choices[0].message.content or ""
                return json.loads(content)
            except RateLimitError as exc:
                retry_after = self._extract_retry_after_seconds(exc) or backoff_seconds
                if session_id:
                    record_rate_limit_event(
                        session_id=session_id,
                        retry_after_seconds=int(retry_after),
                        details=str(exc),
                    )
                if attempt >= self._max_retries:
                    raise
                self._sleep_fn(retry_after)
            except (APITimeoutError, APIConnectionError, APIError) as exc:
                if attempt >= self._max_retries:
                    raise
                self._sleep_fn(backoff_seconds)
            except json.JSONDecodeError as exc:
                raise ValueError("OpenAI response was not valid JSON") from exc

            attempt += 1
            backoff_seconds *= 2

    @staticmethod
    def _extract_retry_after_seconds(error: RateLimitError) -> Optional[float]:
        """Attempt to read the retry-after header from the error."""

        response = getattr(error, "response", None)
        headers = getattr(response, "headers", {}) if response else {}
        retry_after = headers.get("retry-after") or headers.get("Retry-After")
        if retry_after is None:
            return None
        try:
            return float(retry_after)
        except (TypeError, ValueError):
            return None
