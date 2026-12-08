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
    matches = {
        number: [
            record.id
            for record in await cattle.list_operational_by_number(number)
            if record.id not in exclude_ids
        ]
        for number in sorted(set(numbers))
    }
    return confirm_duplicates(numbers, matches, confirmed=confirmed)
