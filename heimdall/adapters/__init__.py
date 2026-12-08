"""Outbound webhook adapters for Core and Atlas.

Heimdall is advisory-only: delivery is best effort and never changes a scan.
Both adapters read their URL and credential exclusively from environment
variables, validate the verdict against the schema before sending, use short
timeouts (2s default, capped at 5s), at most 2 retries (3 attempts), and
never log credentials.

Core uses ``X-API-Key``; Atlas uses ``Authorization: Bearer``.
"""

from __future__ import annotations

import json
import logging
import os
import time
import urllib.error
import urllib.request
from collections.abc import Mapping
from urllib.parse import urlsplit

from heimdall.verdict import validate_verdict

LOGGER = logging.getLogger("heimdall.adapters")

CORE_URL_ENV = "HEIMDALL_CORE_WEBHOOK_URL"
CORE_KEY_ENV = "HEIMDALL_CORE_API_KEY"
ATLAS_URL_ENV = "HEIMDALL_ATLAS_WEBHOOK_URL"
ATLAS_TOKEN_ENV = "HEIMDALL_ATLAS_SERVICE_TOKEN"
TIMEOUT_ENV = "HEIMDALL_WEBHOOK_TIMEOUT_SECONDS"

DEFAULT_TIMEOUT_SECONDS = 2.0
MAX_TIMEOUT_SECONDS = 5.0
MAX_ATTEMPTS = 3  # 1 try + 2 retries
BACKOFF_SECONDS = (0.25, 0.5)


class DeliveryError(RuntimeError):
    """Raised when a verdict cannot be delivered after all attempts."""


class DeliveryRefused(DeliveryError):
    """Raised before any network I/O: the destination config is unsafe."""


def _timeout(env: Mapping[str, str]) -> float:
    raw = env.get(TIMEOUT_ENV)
    try:
        value = float(raw) if raw else DEFAULT_TIMEOUT_SECONDS
    except ValueError:
        value = DEFAULT_TIMEOUT_SECONDS
    return max(0.5, min(value, MAX_TIMEOUT_SECONDS))


def _check_url(url: str, target: str) -> None:
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.netloc:
        raise DeliveryRefused(f"{target}: webhook URL must be absolute http(s), got {url!r}")
    if parts.username or parts.password:
        raise DeliveryRefused(f"{target}: webhook URL must not embed credentials")
    host = parts.hostname or ""
    is_local = host in {"localhost", "127.0.0.1", "::1"} or host.endswith(".local")
    if parts.scheme != "https" and not is_local:
        LOGGER.warning("heimdall.delivery_warning target=%s reason=non_https_remote_url", target)


def _post_json(url: str, payload: bytes, headers: dict[str, str], timeout: float) -> tuple[int | None, str | None]:
    request = urllib.request.Request(url, data=payload, method="POST")
    for name, value in headers.items():
        request.add_header(name, value)
    request.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return int(response.status), None
    except urllib.error.HTTPError as error:
        return int(error.code), f"http_{error.code}"
    except urllib.error.URLError as error:
        return None, str(error.reason) if error.reason else "url_error"
    except TimeoutError:
        return None, "timeout"
    except OSError as error:
        return None, type(error).__name__


def _deliver(
    verdict: Mapping[str, object],
    *,
    url_env: str,
    credential_env: str,
    make_headers,
    target: str,
    env: Mapping[str, str] | None = None,
) -> bool:
    env = os.environ if env is None else env
    url = env.get(url_env)
    credential = env.get(credential_env)
    if not url or not credential:
        LOGGER.info(
            "heimdall.delivery_skipped target=%s reason=%s_unset",
            target,
            url_env if not url else credential_env,
        )
        return False

    # Never send an invalid verdict; never send without checking first.
    validate_verdict(verdict)
    _check_url(url, target)

    payload = json.dumps(verdict, sort_keys=True, separators=(",", ":")).encode("utf-8")
    headers = make_headers(credential)
    timeout = _timeout(env)

    for attempt in range(1, MAX_ATTEMPTS + 1):
        status, reason = _post_json(url, payload, headers, timeout)
        if status is not None and 200 <= status < 300:
            LOGGER.info("heimdall.delivery_ok target=%s status=%d attempt=%d", target, status, attempt)
            return True
        retryable = status is None or status >= 500
        if not retryable:
            LOGGER.error(
                "heimdall.delivery_failed target=%s status=%s reason=%s attempts=%d (4xx: not retried)",
                target, status, reason or "unknown", attempt,
            )
            return False
        LOGGER.warning(
            "heimdall.delivery_retry target=%s status=%s reason=%s attempt=%d/%d",
            target, status, reason or "unknown", attempt, MAX_ATTEMPTS,
        )
        if attempt < MAX_ATTEMPTS:
            time.sleep(BACKOFF_SECONDS[attempt - 1])

    LOGGER.error("heimdall.delivery_failed target=%s attempts=%d reason=exhausted_retries", target, MAX_ATTEMPTS)
    return False


def deliver_to_core(verdict: Mapping[str, object], env: Mapping[str, str] | None = None) -> bool:
    """POST the verdict to the configured Core webhook (X-API-Key)."""

    def make_headers(credential: str) -> dict[str, str]:
        return {"X-API-Key": credential}

    return _deliver(
        verdict,
        url_env=CORE_URL_ENV,
        credential_env=CORE_KEY_ENV,
        make_headers=make_headers,
        target="core",
        env=env,
    )


def deliver_to_atlas(verdict: Mapping[str, object], env: Mapping[str, str] | None = None) -> bool:
    """POST the verdict to the configured Atlas webhook (Authorization: Bearer)."""

    def make_headers(credential: str) -> dict[str, str]:
        return {"Authorization": f"Bearer {credential}"}

    return _deliver(
        verdict,
        url_env=ATLAS_URL_ENV,
        credential_env=ATLAS_TOKEN_ENV,
        make_headers=make_headers,
        target="atlas",
        env=env,
    )


__all__ = [
    "deliver_to_core",
    "deliver_to_atlas",
    "DeliveryError",
    "DeliveryRefused",
    "CORE_URL_ENV",
    "CORE_KEY_ENV",
    "ATLAS_URL_ENV",
    "ATLAS_TOKEN_ENV",
    "TIMEOUT_ENV",
]
