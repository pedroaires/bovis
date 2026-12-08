"""Domain errors use stable English codes."""

from __future__ import annotations


class DomainError(Exception):
    """Base class for all domain errors."""

    code: str = "DOMAIN_ERROR"


class ValidationError(DomainError):
    """Input failed business validation."""

    code: str = "VALIDATION_ERROR"
