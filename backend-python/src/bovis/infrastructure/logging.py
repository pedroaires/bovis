"""Structured logging and sensitive-field redaction.

This module configures structlog for JSON-style structured logs and provides
pure functions to redact credentials, tokens, and database URLs before logging.
"""

from __future__ import annotations

import logging
from urllib.parse import urlparse, urlunparse

import structlog

SENSITIVE_KEYS = {
    "password",
    "token",
    "refresh_token",
    "access_token",
    "secret",
    "secret_key",
    "api_key",
    "authorization",
    "database_url",
}

REDACTED = "[REDACTED]"


def redact_value(key: str, value: object) -> object:
    """Return a redacted placeholder for known sensitive keys.

    Args:
        key: Field name being inspected.
        value: Original value.

    Returns:
        The original value or a redacted placeholder.
    """
    normalized = key.lower().strip().replace("-", "_")
    if normalized in SENSITIVE_KEYS:
        return REDACTED
    if any(marker in normalized for marker in ("token", "secret", "password")):
        return REDACTED
    return value


def redact_mapping(data: dict[str, object]) -> dict[str, object]:
    """Redact sensitive values in a flat mapping.

    Args:
        data: Mapping to redact.

    Returns:
        New mapping with sensitive values replaced.
    """
    return {key: redact_value(key, value) for key, value in data.items()}


def redact_database_url(url: str) -> str:
    """Return a database URL with the password removed.

    Args:
        url: Database connection URL.

    Returns:
        URL with password replaced by ``[REDACTED]``.
    """
    try:
        parsed = urlparse(url)
    except ValueError:
        return REDACTED

    if parsed.password is None:
        return url

    netloc = parsed.netloc.replace(f":{parsed.password}", f":{REDACTED}", 1)
    return urlunparse(
        (parsed.scheme, netloc, parsed.path, parsed.params, parsed.query, parsed.fragment),
    )


def configure_logging(log_level: str = "INFO") -> None:
    """Configure shared standard-library and structlog loggers."""
    logging.basicConfig(
        format="%(message)s",
        level=getattr(logging, log_level.upper()),
        stream=None,
    )
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso"),
            structlog.processors.dict_tracebacks,
            structlog.processors.JSONRenderer(),
        ],
        wrapper_class=structlog.make_filtering_bound_logger(
            getattr(logging, log_level.upper()),
        ),
        context_class=dict,
        logger_factory=structlog.PrintLoggerFactory(),
        cache_logger_on_first_use=True,
    )


__all__ = [
    "SENSITIVE_KEYS",
    "REDACTED",
    "redact_value",
    "redact_mapping",
    "redact_database_url",
    "configure_logging",
]
