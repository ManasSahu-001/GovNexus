"""Single OpenAI-SDK client for all configured LLM providers.

Gemini and Groq both expose OpenAI-compatible endpoints, so we don't need a
separate SDK — just point base_url at the provider and use its API key. Shared
by the agent service, model-governance scripts, and the demo scripts so there
is exactly one place that knows how to reach each provider.
"""
from __future__ import annotations

import logging
import math
import os
import random
import re
import time
from typing import Any

from openai import (
    APIConnectionError,
    APIStatusError,
    APITimeoutError,
    AuthenticationError,
    BadRequestError,
    InternalServerError,
    NotFoundError,
    OpenAI,
    PermissionDeniedError,
    RateLimitError,
)

_logger = logging.getLogger("govnexus.llm_client")

_ENDPOINTS = {
    "openai": {"base_url": None, "api_key_env": "OPENAI_API_KEY"},
    "gemini": {
        "base_url": "https://generativelanguage.googleapis.com/v1beta/openai/",
        "api_key_env": "GEMINI_API_KEY",
    },
    "groq": {"base_url": "https://api.groq.com/openai/v1", "api_key_env": "GROQ_API_KEY"},
}

_SECRET_PATTERN = re.compile(r"(AIzaSy[0-9A-Za-z_-]+|gsk_[0-9A-Za-z_-]+|sk-[0-9A-Za-z_-]{12,}|Bearer\s+[0-9A-Za-z._-]+)")
_RETRY_SECONDS_PATTERN = re.compile(r"retry\s+in\s+([0-9]+(?:\.[0-9]+)?)\s*s", re.IGNORECASE)


class LLMCallError(RuntimeError):
    """Sanitized, HTTP-mappable error raised when an LLM provider call fails."""

    def __init__(
        self,
        safe_message: str,
        status_code: int = 503,
        error_type: str = "llm_unavailable",
        retry_after: int | None = None,
    ) -> None:
        super().__init__(safe_message)
        self.safe_message = safe_message
        self.status_code = status_code
        self.error_type = error_type
        self.retry_after = retry_after


class LLMRateLimitError(LLMCallError):
    def __init__(self, safe_message: str, retry_after: int | None = None) -> None:
        super().__init__(
            safe_message=safe_message,
            status_code=429,
            error_type="rate_limit_exceeded",
            retry_after=retry_after,
        )


class LLMQuotaExhaustedError(LLMCallError):
    def __init__(self, safe_message: str, retry_after: int | None = None) -> None:
        super().__init__(
            safe_message=safe_message,
            status_code=429,
            error_type="quota_exhausted",
            retry_after=retry_after,
        )


class LLMUpstreamTimeoutError(LLMCallError):
    def __init__(self, safe_message: str) -> None:
        super().__init__(
            safe_message=safe_message,
            status_code=503,
            error_type="upstream_timeout",
            retry_after=None,
        )


class LLMServiceUnavailableError(LLMCallError):
    def __init__(self, safe_message: str, error_type: str = "llm_unavailable") -> None:
        super().__init__(
            safe_message=safe_message,
            status_code=503,
            error_type=error_type,
            retry_after=None,
        )


def sanitize_log_text(text: str) -> str:
    """Redact any accidental API key / bearer token material before logging."""
    return _SECRET_PATTERN.sub("[REDACTED]", str(text))


def _parse_duration_seconds(raw: Any) -> float | None:
    if raw is None:
        return None
    val = str(raw).strip().lower()
    if not val:
        return None
    if val.endswith("ms"):
        try:
            return max(0.0, float(val[:-2]) / 1000.0)
        except ValueError:
            return None
    if val.endswith("s"):
        val = val[:-1]
    try:
        return max(0.0, float(val))
    except ValueError:
        return None


def extract_retry_after_seconds(exc: Exception) -> float | None:
    """Extract Retry-After / retryDelay seconds from headers or Gemini RPC body."""
    response = getattr(exc, "response", None)
    headers = getattr(response, "headers", None) if response is not None else None
    if headers:
        for header_name in ("retry-after-ms", "Retry-After-Ms"):
            ms = headers.get(header_name)
            if ms is not None:
                parsed = _parse_duration_seconds(f"{ms}ms")
                if parsed is not None:
                    return parsed
        for header_name in ("retry-after", "Retry-After"):
            val = headers.get(header_name)
            if val is not None:
                parsed = _parse_duration_seconds(val)
                if parsed is not None:
                    return parsed

    body = getattr(exc, "body", None)
    items = body if isinstance(body, list) else [body]
    for item in items:
        if not isinstance(item, dict):
            continue
        err_obj = item.get("error", item)
        if isinstance(err_obj, dict):
            for detail in err_obj.get("details") or []:
                if isinstance(detail, dict) and "RetryInfo" in str(detail.get("@type", "")):
                    parsed = _parse_duration_seconds(detail.get("retryDelay"))
                    if parsed is not None:
                        return parsed

    msg = str(exc)
    match = _RETRY_SECONDS_PATTERN.search(msg)
    if match:
        try:
            return max(0.0, float(match.group(1)))
        except ValueError:
            return None
    return None


def is_hard_quota_exhaustion(exc: Exception) -> bool:
    """Detect billing / daily quota depletion vs transient per-minute throttling."""
    text = f"{getattr(exc, 'body', '')} {exc}".lower()
    if any(marker in text for marker in ("insufficient_quota", "billing", "generaterequestsperday", "perday")):
        return True
    if "quota" in text and "limit: 0" in text:
        return True
    return False


def is_provider_configured(provider: str) -> bool:
    """Return True if `provider` is known and its API key env var is non-empty."""
    cfg = _ENDPOINTS.get(provider)
    if not cfg:
        return False
    return bool(os.environ.get(cfg["api_key_env"], "").strip())


def get_client(provider: str) -> OpenAI:
    if provider not in _ENDPOINTS:
        raise ValueError(f"unknown provider '{provider}', expected one of {list(_ENDPOINTS)}")
    cfg = _ENDPOINTS[provider]
    api_key = os.environ.get(cfg["api_key_env"])
    if not api_key:
        raise RuntimeError(f"{cfg['api_key_env']} is not set — copy .env.example to .env and fill it in")
    kwargs = {"api_key": api_key, "timeout": 30.0, "max_retries": 0}
    if cfg["base_url"]:
        kwargs["base_url"] = cfg["base_url"]
    return OpenAI(**kwargs)


def call_chat_completions(
    client: Any,
    *,
    max_retries: int = 2,
    initial_backoff: float = 1.0,
    max_retry_wait: float = 10.0,
    jitter: float = 0.5,
    sleep_fn=time.sleep,
    **create_kwargs,
):
    """Execute ``client.chat.completions.create`` with bounded jittered retries.

    Handles temporary rate limits (HTTP 429), hard quota exhaustion, timeouts,
    connection/5xx errors, and empty/malformed responses, always raising a
    sanitized ``LLMCallError`` when unable to obtain a valid response.
    """
    attempts = max(1, int(max_retries) + 1)
    model_name = create_kwargs.get("model", "unknown")

    for attempt in range(attempts):
        is_last = attempt == attempts - 1
        try:
            resp = client.chat.completions.create(**create_kwargs)
        except RateLimitError as exc:
            if is_hard_quota_exhaustion(exc):
                _logger.warning("LLM quota exhausted for model=%s (%s)", model_name, sanitize_log_text(type(exc).__name__))
                raise LLMQuotaExhaustedError(
                    "LLM provider quota is exhausted. Verify API quota/billing before retrying."
                ) from exc

            retry_after = extract_retry_after_seconds(exc)
            retry_header = math.ceil(retry_after) if retry_after is not None else None
            if retry_after is not None and retry_after > max_retry_wait:
                _logger.warning(
                    "LLM rate limit retry delay %.1fs exceeds interactive cap %.1fs for model=%s; failing fast.",
                    retry_after,
                    max_retry_wait,
                    model_name,
                )
                raise LLMRateLimitError(
                    f"LLM provider rate limit exceeded; retry after {retry_header}s.",
                    retry_after=retry_header,
                ) from exc

            if is_last:
                _logger.warning("LLM rate limit retries (%d) exhausted for model=%s.", attempts, model_name)
                msg = (
                    f"LLM provider rate limit exceeded after {attempts} attempts; retry after {retry_header}s."
                    if retry_header
                    else f"LLM provider rate limit exceeded after {attempts} attempts. Please try again shortly."
                )
                raise LLMRateLimitError(msg, retry_after=retry_header) from exc

            exp_wait = initial_backoff * (2**attempt) + (random.uniform(0.0, jitter) if jitter > 0 else 0.0)
            wait_s = min(max(retry_after or 0.0, exp_wait), max_retry_wait)
            _logger.info("LLM 429 rate limit on attempt %d/%d for model=%s; waiting %.2fs.", attempt + 1, attempts, model_name, wait_s)
            sleep_fn(wait_s)

        except APITimeoutError as exc:
            if is_last:
                _logger.warning("LLM request timed out after %d attempts for model=%s.", attempts, model_name)
                raise LLMUpstreamTimeoutError(
                    "LLM provider request timed out after bounded retries. Please try again shortly."
                ) from exc
            wait_s = min(initial_backoff * (2**attempt) + (random.uniform(0.0, jitter) if jitter > 0 else 0.0), max_retry_wait)
            _logger.info("LLM timeout on attempt %d/%d for model=%s; retrying in %.2fs.", attempt + 1, attempts, model_name, wait_s)
            sleep_fn(wait_s)

        except (APIConnectionError, InternalServerError) as exc:
            if is_last:
                _logger.warning("LLM upstream connection/server failure (%s) for model=%s.", type(exc).__name__, model_name)
                raise LLMServiceUnavailableError(
                    "LLM provider is temporarily unavailable. Please try again shortly."
                ) from exc
            wait_s = min(initial_backoff * (2**attempt) + (random.uniform(0.0, jitter) if jitter > 0 else 0.0), max_retry_wait)
            _logger.info("LLM transient %s on attempt %d/%d for model=%s; retrying in %.2fs.", type(exc).__name__, attempt + 1, attempts, model_name, wait_s)
            sleep_fn(wait_s)

        except APIStatusError as exc:
            status = getattr(exc, "status_code", None)
            if status == 429:
                if is_last:
                    raise LLMRateLimitError("LLM provider rate limit exceeded. Please try again shortly.") from exc
                wait_s = min(initial_backoff * (2**attempt), max_retry_wait)
                sleep_fn(wait_s)
                continue
            if status is not None and status >= 500 and not is_last:
                wait_s = min(initial_backoff * (2**attempt), max_retry_wait)
                sleep_fn(wait_s)
                continue
            if isinstance(exc, (AuthenticationError, PermissionDeniedError, BadRequestError, NotFoundError)):
                _logger.error("LLM non-retryable client error (%s status=%s) for model=%s.", type(exc).__name__, status, model_name)
                raise LLMServiceUnavailableError(
                    "LLM provider rejected the request configuration; no governance decision was finalized.",
                    error_type="llm_provider_rejected",
                ) from exc
            _logger.error("LLM APIStatusError (status=%s) for model=%s.", status, model_name)
            raise LLMServiceUnavailableError("LLM provider error occurred; request was safely aborted.") from exc

        except LLMCallError:
            raise
        except Exception as exc:
            _logger.error("Unexpected LLM client error (%s) for model=%s.", type(exc).__name__, model_name)
            raise LLMServiceUnavailableError("Unexpected error communicating with LLM provider.") from exc
        else:
            choices = getattr(resp, "choices", None)
            if not choices or getattr(choices[0], "message", None) is None:
                _logger.warning("LLM returned empty or malformed response structure for model=%s.", model_name)
                raise LLMServiceUnavailableError(
                    "LLM provider returned an invalid or empty response.",
                    error_type="llm_malformed_response",
                )
            return resp

    raise LLMServiceUnavailableError("LLM provider call did not complete.")


def chat(provider: str, model_id: str, prompt: str, system: str | None = None) -> str:
    """One real, non-streaming chat completion. Used wherever we need a plain
    text-in/text-out call (MLflow pyfunc model, demo scripts)."""
    client = get_client(provider)
    messages = []
    if system:
        messages.append({"role": "system", "content": system})
    messages.append({"role": "user", "content": prompt})
    resp = call_chat_completions(
        client,
        max_retries=2,
        initial_backoff=15.0,
        max_retry_wait=45.0,
        model=model_id,
        messages=messages,
        temperature=0.2,
    )
    return resp.choices[0].message.content or ""
