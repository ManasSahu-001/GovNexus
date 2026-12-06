"""Resilient OTLP telemetry wrapper for third-party instrumentation (Guardrails AI).

Guardrails AI hardcodes an external Hub telemetry endpoint in
``guardrails.utils.hub_telemetry_utils.HubTelemetry`` and exports batches via
OpenTelemetry's ``BatchSpanProcessor`` + ``OTLPSpanExporter``. When that host
is unreachable or fails DNS resolution, core governance requests must remain
completely non-blocking, failures must fail honestly (returning
``SpanExportResult.FAILURE``), retries must be bounded with exponential backoff,
and logs must remain clean and free of secrets.
"""
from __future__ import annotations

import logging
import os
import random
import socket
import threading
import time
from typing import Sequence
from urllib.parse import urlparse

from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.trace import ReadableSpan
from opentelemetry.sdk.trace.export import SpanExporter, SpanExportResult

_logger = logging.getLogger("govnexus.telemetry")


def sanitize_endpoint(endpoint: str | None) -> str:
    """Return ``scheme://host[:port]/path`` without query strings or userinfo."""
    if not endpoint:
        return "<default>"
    parsed = urlparse(endpoint)
    if not parsed.scheme or not parsed.netloc:
        return "<invalid-endpoint>"
    host_part = parsed.hostname or ""
    if parsed.port:
        host_part = f"{host_part}:{parsed.port}"
    return f"{parsed.scheme}://{host_part}{parsed.path}"


def _resolve_port(parsed) -> int:
    if parsed.port:
        return parsed.port
    return 443 if parsed.scheme == "https" else 80


class ResilientOTLPSpanExporter(SpanExporter):
    """OTLP HTTP ``SpanExporter`` with DNS preflight, bounded timeout, and backoff.

    Never disables telemetry or fakes ``SpanExportResult.SUCCESS`` on failure.
    """

    def __init__(
        self,
        endpoint: str | None = None,
        timeout: float = 2.0,
        initial_backoff: float = 5.0,
        max_backoff: float = 300.0,
        jitter_ratio: float = 0.15,
        **exporter_kwargs,
    ) -> None:
        self._endpoint = endpoint or os.environ.get("OTEL_EXPORTER_OTLP_TRACES_ENDPOINT") or os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT")
        self._safe_endpoint = sanitize_endpoint(self._endpoint)
        self._timeout = min(float(timeout), 5.0) if timeout is not None else 2.0
        self._initial_backoff = max(float(initial_backoff), 0.1)
        self._max_backoff = max(float(max_backoff), self._initial_backoff)
        self._jitter_ratio = max(0.0, float(jitter_ratio))

        # Pass bounded timeout into OTLPSpanExporter; strip headers from logs.
        exporter_kwargs.pop("timeout", None)
        self._delegate = self._build_delegate(endpoint=endpoint, timeout=self._timeout, **exporter_kwargs)

        self._lock = threading.Lock()
        self._shutdown = False
        self._consecutive_failures = 0
        self._next_attempt_at = 0.0

    @staticmethod
    def _build_delegate(**kwargs) -> OTLPSpanExporter:
        # Filter None endpoint so OTLPSpanExporter falls back cleanly to OTEL env defaults.
        if kwargs.get("endpoint") is None:
            kwargs.pop("endpoint", None)
        return OTLPSpanExporter(**kwargs)

    def _record_failure(self, reason: str) -> None:
        now = time.monotonic()
        with self._lock:
            self._consecutive_failures += 1
            exp = min(self._initial_backoff * (2 ** (self._consecutive_failures - 1)), self._max_backoff)
            jitter = random.uniform(0.0, exp * self._jitter_ratio) if self._jitter_ratio else 0.0
            delay = min(exp + jitter, self._max_backoff)
            self._next_attempt_at = now + delay
            failures = self._consecutive_failures

        # Log full diagnostic warning on first failure or periodically; avoid log storms.
        if failures == 1 or failures % 10 == 0:
            _logger.warning(
                "External OTLP telemetry export to %s failed (%s); next retry in %.1fs (consecutive failures: %d).",
                self._safe_endpoint,
                reason,
                delay,
                failures,
            )

    def _record_success(self) -> None:
        with self._lock:
            recovered = self._consecutive_failures > 0
            self._consecutive_failures = 0
            self._next_attempt_at = 0.0
        if recovered:
            _logger.info("External OTLP telemetry export to %s recovered.", self._safe_endpoint)

    def _preflight_dns(self) -> tuple[bool, str]:
        target = self._endpoint
        if not target:
            return True, ""
        parsed = urlparse(target)
        host = parsed.hostname
        if not host:
            return False, "invalid endpoint host"
        port = _resolve_port(parsed)
        try:
            socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
            return True, ""
        except socket.gaierror as exc:
            return False, f"DNS resolution failed ({type(exc).__name__}: {exc})"
        except OSError as exc:
            return False, f"network preflight failed ({type(exc).__name__}: {exc})"

    def export(self, spans: Sequence[ReadableSpan]) -> SpanExportResult:
        if self._shutdown:
            return SpanExportResult.FAILURE

        now = time.monotonic()
        with self._lock:
            if now < self._next_attempt_at:
                _logger.debug(
                    "Skipping OTLP export to %s during backoff cooldown (%.1fs remaining).",
                    self._safe_endpoint,
                    self._next_attempt_at - now,
                )
                return SpanExportResult.FAILURE

        dns_ok, dns_err = self._preflight_dns()
        if not dns_ok:
            self._record_failure(dns_err)
            return SpanExportResult.FAILURE

        try:
            result = self._delegate.export(spans)
        except Exception as exc:
            self._record_failure(f"{type(exc).__name__}: {exc}")
            return SpanExportResult.FAILURE

        if result != SpanExportResult.SUCCESS:
            self._record_failure(f"exporter returned {result.name}")
            return SpanExportResult.FAILURE

        self._record_success()
        return SpanExportResult.SUCCESS

    def force_flush(self, timeout_millis: int = 2000) -> bool:
        if self._shutdown:
            return False
        with self._lock:
            if time.monotonic() < self._next_attempt_at:
                return False
        try:
            return bool(self._delegate.force_flush(min(int(timeout_millis), 2000)))
        except Exception:
            return False

    def shutdown(self) -> None:
        self._shutdown = True
        try:
            self._delegate.shutdown()
        except Exception:
            pass


_installed = False
_install_lock = threading.Lock()


def install_resilient_guardrails_telemetry(timeout: float = 2.0) -> None:
    """Patch Guardrails Hub's OTLP exporter to use ``ResilientOTLPSpanExporter``."""
    global _installed
    with _install_lock:
        if _installed:
            return
        try:
            from guardrails.utils import hub_telemetry_utils as htu
        except Exception as exc:
            _logger.debug("Guardrails hub_telemetry_utils unavailable (%s); skipping OTLP patch.", exc)
            return

        def _resilient_factory(*args, **kwargs):
            endpoint = args[0] if args else kwargs.pop("endpoint", None)
            kwargs.setdefault("timeout", timeout)
            return ResilientOTLPSpanExporter(endpoint=endpoint, **kwargs)

        htu.OTLPSpanExporter = _resilient_factory

        # If the singleton already initialized before our import, swap its exporter safely.
        inst = getattr(htu.HubTelemetry, "_instance", None)
        if inst is not None:
            proc = getattr(inst, "_processor", None)
            existing = getattr(proc, "span_exporter", None)
            if proc is not None and not isinstance(existing, ResilientOTLPSpanExporter):
                proc.span_exporter = ResilientOTLPSpanExporter(
                    endpoint=getattr(inst, "_endpoint", None),
                    timeout=timeout,
                )

        _installed = True
