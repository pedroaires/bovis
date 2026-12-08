"""Reusable labels with explicit acknowledgement of operational duplicates."""

from collections.abc import Mapping, Sequence
from typing import Any

from bovis.domain.cattle import CattleNumberConflictError


class DuplicateNumberConfirmationRequiredError(CattleNumberConflictError):
    code = "DUPLICATE_CATTLE_NUMBER_CONFIRMATION_REQUIRED"

    def __init__(self, details: list[dict[str, Any]]) -> None:
        super().__init__("duplicate cattle numbers require explicit confirmation")
        self.errors = details


def confirm_duplicates(
    numbers: Sequence[str],
    matches: Mapping[str, Sequence[int]],
    *,
    confirmed: bool,
) -> list[dict[str, Any]]:
    """Check projected operational records, including repeated batch numbers."""
    details = []
    for number in sorted(set(numbers)):
        indexes = [i for i, value in enumerate(numbers) if value == number]
        ids = sorted(set(matches.get(number, ())))
        if ids or len(indexes) > 1:
            details.append({"cattle_number": number, "cattle_ids": ids, "item_indexes": indexes})
    if details and not confirmed:
        raise DuplicateNumberConfirmationRequiredError(details)
    return details
