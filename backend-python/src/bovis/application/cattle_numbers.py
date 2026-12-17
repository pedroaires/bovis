"""Resolve all existing operational matches before applying label policy."""

from collections.abc import Sequence
from typing import Any

from bovis.application.ports import CattleRepository
from bovis.domain.cattle_numbers import confirm_duplicates


async def check_duplicate_numbers(
    cattle: CattleRepository,
    numbers: Sequence[str],
    *,
    confirmed: bool,
    exclude_ids: Sequence[int] = (),
) -> list[dict[str, Any]]:
    grouped = await cattle.list_operational_by_numbers(sorted(set(numbers)))
    excluded = set(exclude_ids)
    matches = {
        number: [
            record.id
            for record in grouped.get(number, ())
            if record.id not in excluded
        ]
        for number in sorted(set(numbers))
    }
    return confirm_duplicates(numbers, matches, confirmed=confirmed)
