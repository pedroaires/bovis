"""Weighing application use cases.

Command handlers for independent herd measurements. Mutating handlers stage
audit events through the provided audit store; the caller owns unit-of-work
commit. Transactions never create, own, or post weighings.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Mapping, Sequence
from datetime import date
from decimal import Decimal
from typing import Any

from bovis.application.context import CommandContext
from bovis.application.ports import (
    AuditStore,
    CattleRepository,
    CattleStatusEventRepository,
    Clock,
    Identifier,
    WeighingRepository,
)
from bovis.application.ports import (
    Weighing as WeighingEntity,
)
from bovis.application.snapshots import audit_snapshot
from bovis.application.transaction_ports import TransactionIdempotency
from bovis.domain.audit import AuditEvent
from bovis.domain.cattle import CattleNotFoundError
from bovis.domain.errors import ValidationError
from bovis.domain.lifecycle import LifecycleDateConflictError, LifecycleTimeline
from bovis.domain.pagination import Pagination
from bovis.domain.weighing import (
    BatchItemError,
    DuplicateDailyWeighingError,
    Weighing,
    WeighingBatchValidationError,
    WeighingNotFoundError,
    WeightMatrixResult,
    build_weight_matrix,
    calculate_gmd,
    normalize_weight,
    validate_batch_cattle_uniqueness,
    validate_matrix_dates,
)

DEFAULT_GROUPED_PAGE_LIMIT = 60
DEFAULT_WEIGHING_HISTORY_LIMIT = 200


def _require_non_future(recorded_date: date, current_date: date) -> None:
    """Reject business dates in the future."""
    if recorded_date > current_date:
        raise ValidationError("date cannot be in the future")


async def _require_on_farm_at(
    events: CattleStatusEventRepository,
    cattle_id: int,
    target: date,
) -> None:
    """Reject dates outside an on-farm interval for the given cattle."""
    history = await events.list_by_cattle(cattle_id)
    timeline = LifecycleTimeline.from_status_events(history)
    if not timeline.is_on_farm_at(target):
        raise LifecycleDateConflictError("weighing date is outside an on-farm period")


class CreateWeighing:
    """Record one independent weight measurement for one cattle."""

    def __init__(
        self,
        weighings: WeighingRepository,
        cattle: CattleRepository,
        events: CattleStatusEventRepository,
        identifier: Identifier,
        clock: Clock,
        audit: AuditStore,
    ) -> None:
        """Initialize with required ports."""
        self._weighings = weighings
        self._cattle = cattle
        self._events = events
        self._identifier = identifier
        self._clock = clock
        self._audit = audit

    async def __call__(
        self,
        context: CommandContext,
        *,
        cattle_id: int,
        weight: Decimal,
        recorded_date: date,
        description: str | None = None,
    ) -> Weighing:
        """Create a weighing after validating lifecycle and uniqueness."""
        _require_non_future(recorded_date, self._clock.current_date())
        cattle = await self._cattle.get(cattle_id)
        if cattle is None:
            raise CattleNotFoundError("cattle not found")
        await _require_on_farm_at(self._events, cattle_id, recorded_date)
        existing = await self._weighings.get_by_cattle_and_date(cattle_id, recorded_date)
        if existing is not None:
            raise DuplicateDailyWeighingError("a weighing already exists for this cattle and date")
        now = self._clock.now()
        weighing = Weighing(
            id=self._identifier.next_id(),
            cattle_id=cattle_id,
            weight=weight,
            recorded_date=recorded_date,
            description=description if description and description.strip() else None,
            actor_id=context.actor_id,
            created_at=now,
            updated_at=now,
            version=1,
        )
        await self._weighings.add(weighing)
        await self._audit.append(
            AuditEvent(
                actor_id=context.actor_id,
                action="WEIGHING_CREATE",
                entity_type="weighing",
                entity_id=weighing.id,
                request_id=context.request_id,
                timestamp=now,
                prior_state={},
                new_state=audit_snapshot(weighing),
            ),
        )
        return weighing


class UpdateWeighing:
    """Correct one weighing using an optimistic version."""

    def __init__(
        self,
        weighings: WeighingRepository,
        events: CattleStatusEventRepository,
        clock: Clock,
        audit: AuditStore,
    ) -> None:
        """Initialize with required ports."""
        self._weighings = weighings
        self._events = events
        self._clock = clock
        self._audit = audit

    async def __call__(
        self,
        context: CommandContext,
        *,
        weighing_id: int,
        version: int,
        weight: Decimal | None = None,
        description: str | None = None,
        recorded_date: date | None = None,
    ) -> WeighingEntity:
        """Update a weighing after revalidating date rules when changed."""
        weighing = await self._weighings.get(weighing_id)
        if weighing is None:
            raise WeighingNotFoundError("weighing not found")
        prior_state = audit_snapshot(weighing)
        if recorded_date is not None and recorded_date != weighing.recorded_date:
            _require_non_future(recorded_date, self._clock.current_date())
            await _require_on_farm_at(self._events, weighing.cattle_id, recorded_date)
            conflicting = await self._weighings.get_by_cattle_and_date(
                weighing.cattle_id,
                recorded_date,
            )
            if conflicting is not None and conflicting.id != weighing.id:
                raise DuplicateDailyWeighingError(
                    "a weighing already exists for this cattle and date",
                )
        weighing.update(version=version, weight=weight, description=description)
        if recorded_date is not None and recorded_date != weighing.recorded_date:
            weighing.recorded_date = recorded_date
        await self._weighings.save(weighing)
        now = self._clock.now()
        await self._audit.append(
            AuditEvent(
                actor_id=context.actor_id,
                action="WEIGHING_UPDATE",
                entity_type="weighing",
                entity_id=weighing.id,
                request_id=context.request_id,
                timestamp=now,
                prior_state=prior_state,
                new_state=audit_snapshot(weighing),
            ),
        )
        return weighing


class DeleteWeighing:
    """Physically delete one weighing with durable audit evidence."""

    def __init__(
        self,
        weighings: WeighingRepository,
        clock: Clock,
        audit: AuditStore,
    ) -> None:
        """Initialize with required ports."""
        self._weighings = weighings
        self._clock = clock
        self._audit = audit

    async def __call__(
        self,
        context: CommandContext,
        *,
        weighing_id: int,
        version: int | None = None,
        reason: str | None = None,
    ) -> None:
        """Delete a weighing and record its prior state."""
        weighing = await self._weighings.get(weighing_id)
        if weighing is None:
            raise WeighingNotFoundError("weighing not found")
        if version is not None and version != weighing.version:
            from bovis.domain.cattle import StaleVersionError

            raise StaleVersionError("stale version")
        prior_state = audit_snapshot(weighing)
        await self._weighings.delete(weighing_id)
        now = self._clock.now()
        await self._audit.append(
            AuditEvent(
                actor_id=context.actor_id,
                action="WEIGHING_DELETE",
                entity_type="weighing",
                entity_id=weighing.id,
                request_id=context.request_id,
                timestamp=now,
                prior_state=prior_state,
                new_state={},
                reason=reason,
            ),
        )


class CreateWeighingBatch:
    """Validate an entire batch first, then stage every weighing or none."""

    def __init__(
        self,
        weighings: WeighingRepository,
        cattle: CattleRepository,
        events: CattleStatusEventRepository,
        identifier: Identifier,
        clock: Clock,
        audit: AuditStore,
    ) -> None:
        """Initialize with required ports."""
        self._weighings = weighings
        self._cattle = cattle
        self._events = events
        self._identifier = identifier
        self._clock = clock
        self._audit = audit

    async def __call__(
        self,
        context: CommandContext,
        *,
        items: Sequence[Mapping[str, Any]],
    ) -> list[Weighing]:
        """Validate all items, then stage every weighing atomically."""
        errors: list[BatchItemError] = list(validate_batch_cattle_uniqueness(items))
        current_date = self._clock.current_date()
        for index, item in enumerate(items):
            cattle_id = int(item["cattle_id"])
            recorded_date = date.fromisoformat(str(item["recorded_date"]))
            try:
                normalize_weight(Decimal(str(item["weight"])))
            except ValidationError as exc:
                errors.append(BatchItemError(index=index, message=str(exc)))
                continue
            _require_non_future(recorded_date, current_date)
            cattle = await self._cattle.get(cattle_id)
            if cattle is None:
                errors.append(BatchItemError(index=index, message="cattle not found"))
                continue
            try:
                await _require_on_farm_at(self._events, cattle_id, recorded_date)
            except LifecycleDateConflictError as exc:
                errors.append(BatchItemError(index=index, message=str(exc)))
                continue
            existing = await self._weighings.get_by_cattle_and_date(cattle_id, recorded_date)
            if existing is not None:
                errors.append(
                    BatchItemError(index=index, message="a weighing already exists for this date"),
                )
        if errors:
            raise WeighingBatchValidationError(errors)
        now = self._clock.now()
        created: list[Weighing] = []
        for item in items:
            raw_description = item.get("description")
            weighing = Weighing(
                id=self._identifier.next_id(),
                cattle_id=int(item["cattle_id"]),
                weight=Decimal(str(item["weight"])),
                recorded_date=date.fromisoformat(str(item["recorded_date"])),
                description=(
                    str(raw_description).strip()
                    if raw_description and str(raw_description).strip()
                    else None
                ),
                actor_id=context.actor_id,
                created_at=now,
                updated_at=now,
                version=1,
            )
            await self._weighings.add(weighing)
            await self._audit.append(
                AuditEvent(
                    actor_id=context.actor_id,
                    action="WEIGHING_BATCH_CREATE",
                    entity_type="weighing",
                    entity_id=weighing.id,
                    request_id=context.request_id,
                    timestamp=now,
                    prior_state={},
                    new_state=audit_snapshot(weighing),
                ),
            )
            created.append(weighing)
        return created


class IdempotentWeighingBatch:
    """Claim, stage measurements, and store the replay inside the caller's UoW."""

    def __init__(self, handler: CreateWeighingBatch, idempotency: TransactionIdempotency) -> None:
        self.handler, self.idempotency = handler, idempotency

    async def __call__(
        self,
        context: CommandContext,
        *,
        items: Sequence[Mapping[str, Any]],
        idempotency_key: str,
    ) -> list[dict[str, Any]]:
        if not idempotency_key.strip() or len(idempotency_key) > 255:
            raise ValidationError("idempotency key must contain 1 to 255 characters")
        digest = hashlib.sha256(
            json.dumps(items, sort_keys=True, default=str, separators=(",", ":")).encode()
        ).hexdigest()
        replay = await self.idempotency.claim(
            context.actor_id, "WEIGHING_BATCH", idempotency_key, digest
        )
        if replay is not None:
            return list(replay["body"])
        created = await self.handler(context, items=items)
        body: list[dict[str, Any]] = json.loads(
            json.dumps([audit_snapshot(weighing) for weighing in created], default=str)
        )
        await self.idempotency.store(
            context.actor_id,
            "WEIGHING_BATCH",
            idempotency_key,
            digest,
            {"status": 201, "body": body},
        )
        return body


class ChangeWeighingGroupDate:
    """Move every weighing recorded on one date to a new date atomically."""

    def __init__(
        self,
        weighings: WeighingRepository,
        events: CattleStatusEventRepository,
        clock: Clock,
        audit: AuditStore,
    ) -> None:
        """Initialize with required ports."""
        self._weighings = weighings
        self._events = events
        self._clock = clock
        self._audit = audit

    async def __call__(
        self,
        context: CommandContext,
        *,
        group_date: date,
        new_date: date,
    ) -> list[WeighingEntity]:
        """Validate every member against the new date, then move them all."""
        _require_non_future(new_date, self._clock.current_date())
        members = await self._weighings.list_by_date(group_date)
        member_ids = {member.id for member in members}
        for member in members:
            await _require_on_farm_at(self._events, member.cattle_id, new_date)
            conflicting = await self._weighings.get_by_cattle_and_date(
                member.cattle_id,
                new_date,
            )
            if conflicting is not None and conflicting.id not in member_ids:
                raise DuplicateDailyWeighingError(
                    "the new date already has a weighing for one selected cattle",
                )
        for member in members:
            member.update(version=member.version)
            member.recorded_date = new_date
            await self._weighings.save(member)
        now = self._clock.now()
        for member in members:
            await self._audit.append(
                AuditEvent(
                    actor_id=context.actor_id,
                    action="WEIGHING_GROUP_DATE_CHANGE",
                    entity_type="weighing",
                    entity_id=member.id,
                    request_id=context.request_id,
                    timestamp=now,
                    prior_state={**audit_snapshot(member), "recorded_date": group_date.isoformat()},
                    new_state=audit_snapshot(member),
                ),
            )
        return members


class DeleteWeighingGroup:
    """Delete every weighing recorded on one date with audit evidence."""

    def __init__(
        self,
        weighings: WeighingRepository,
        clock: Clock,
        audit: AuditStore,
    ) -> None:
        """Initialize with required ports."""
        self._weighings = weighings
        self._clock = clock
        self._audit = audit

    async def __call__(
        self,
        context: CommandContext,
        *,
        group_date: date,
        reason: str | None = None,
    ) -> list[int]:
        """Delete all weighings on the date and record their prior states."""
        members = await self._weighings.list_by_date(group_date)
        now = self._clock.now()
        deleted: list[int] = []
        for member in members:
            prior_state = audit_snapshot(member)
            await self._weighings.delete(member.id)
            await self._audit.append(
                AuditEvent(
                    actor_id=context.actor_id,
                    action="WEIGHING_GROUP_DELETE",
                    entity_type="weighing",
                    entity_id=member.id,
                    request_id=context.request_id,
                    timestamp=now,
                    prior_state=prior_state,
                    new_state={},
                    reason=reason,
                ),
            )
            deleted.append(member.id)
        return deleted


class GetLatestWeight:
    """Return the latest measurement for one cattle, if any."""

    def __init__(self, weighings: WeighingRepository, cattle: CattleRepository) -> None:
        """Initialize with required ports."""
        self._weighings = weighings
        self._cattle = cattle

    async def __call__(self, cattle_id: int) -> dict[str, object] | None:
        """Return the latest weighing or ``None`` when none exists."""
        cattle = await self._cattle.get(cattle_id)
        if cattle is None:
            raise CattleNotFoundError("cattle not found")
        history = await self._weighings.list_by_cattle(cattle_id)
        return audit_snapshot(history[-1]) if history else None


class GetWeighingHistory:
    """Return the bounded measurement history for one cattle."""

    def __init__(
        self,
        weighings: WeighingRepository,
        cattle: CattleRepository,
        limit: int = DEFAULT_WEIGHING_HISTORY_LIMIT,
    ) -> None:
        """Initialize with required ports and result limit."""
        self._weighings = weighings
        self._cattle = cattle
        self._limit = limit

    async def __call__(self, cattle_id: int) -> list[dict[str, object]]:
        """Return history entries in deterministic date order."""
        cattle = await self._cattle.get(cattle_id)
        if cattle is None:
            raise CattleNotFoundError("cattle not found")
        history = await self._weighings.list_by_cattle(cattle_id)
        return [audit_snapshot(weighing) for weighing in history[: self._limit]]


class GetCattlePerformance:
    """Return latest weight, previous weight, and GMD for one cattle."""

    def __init__(self, weighings: WeighingRepository, cattle: CattleRepository) -> None:
        """Initialize with required ports."""
        self._weighings = weighings
        self._cattle = cattle

    async def __call__(self, cattle_id: int) -> dict[str, object]:
        """Return the single-cattle performance summary."""
        cattle = await self._cattle.get(cattle_id)
        if cattle is None:
            raise CattleNotFoundError("cattle not found")
        history = await self._weighings.list_by_cattle(cattle_id)
        latest = history[-1] if history else None
        previous = history[-2] if len(history) >= 2 else None
        gmd = None
        if latest is not None and previous is not None:
            gmd = calculate_gmd(
                previous_weight=previous.weight,
                previous_date=previous.recorded_date,
                latest_weight=latest.weight,
                latest_date=latest.recorded_date,
            )
        return {
            "cattle_id": cattle_id,
            "measurement_count": len(history),
            "latest_weight": latest.weight if latest else None,
            "latest_date": latest.recorded_date.isoformat() if latest else None,
            "previous_weight": previous.weight if previous else None,
            "gmd": gmd,
        }


class GetGroupedSummaries:
    """Summarize weighings grouped by calendar date."""

    def __init__(
        self,
        weighings: WeighingRepository,
        max_size: int = 100,
    ) -> None:
        """Initialize with required ports and group limit."""
        self._weighings = weighings
        self._max_size = max_size

    async def __call__(self, *, page: int = 1, size: int = 20) -> dict[str, Any]:
        """Page complete daily aggregates, never a truncated measurement set."""
        pagination = Pagination(page=page, size=size, max_size=self._max_size)
        items, total = await self._weighings.grouped_summary_page(
            offset=(pagination.page - 1) * pagination.size, limit=pagination.size
        )
        return {"items": items, "total": total, "page": pagination.page, "size": pagination.size}


class GetHerdSummary:
    """Return a bounded per-cattle performance page for the whole herd."""

    def __init__(
        self,
        weighings: WeighingRepository,
        cattle: CattleRepository,
        max_size: int = 100,
    ) -> None:
        """Initialize with required ports and pagination bounds."""
        self._weighings = weighings
        self._cattle = cattle
        self._max_size = max_size

    async def __call__(self, *, page: int = 1, size: int = 20) -> dict[str, object]:
        """Return one performance row per measured cattle, paginated."""
        pagination = Pagination(page=page, size=size, max_size=self._max_size)
        latest_list = await self._weighings.list_latest_per_cattle()
        previous_map = {
            weighing.cattle_id: weighing
            for weighing in await self._weighings.list_previous_per_cattle()
        }
        total = len(latest_list)
        start = (pagination.page - 1) * pagination.size
        page_items = latest_list[start : start + pagination.size]
        items: list[dict[str, object]] = []
        for latest in page_items:
            previous = previous_map.get(latest.cattle_id)
            gmd = None
            if previous is not None:
                gmd = calculate_gmd(
                    previous_weight=previous.weight,
                    previous_date=previous.recorded_date,
                    latest_weight=latest.weight,
                    latest_date=latest.recorded_date,
                )
            items.append(
                {
                    "cattle_id": latest.cattle_id,
                    "latest_weight": latest.weight,
                    "latest_date": latest.recorded_date.isoformat(),
                    "gmd": gmd,
                },
            )
        return {"total": total, "page": pagination.page, "size": pagination.size, "items": items}


class GetWeightMatrix:
    """Build the deterministic weight comparison matrix."""

    def __init__(
        self, weighings: WeighingRepository, cattle: CattleRepository, clock: Clock
    ) -> None:
        """Initialize with required ports."""
        self._weighings = weighings
        self._cattle = cattle
        self._clock = clock

    async def __call__(
        self,
        *,
        dates: Sequence[date],
        cattle_ids: Sequence[int] | None = None,
    ) -> WeightMatrixResult:
        """Return the validated, bounded matrix for the selected dates."""
        ordered_dates = validate_matrix_dates(dates, current_date=self._clock.current_date())
        if cattle_ids is not None:
            labels: dict[int, str] = {}
            for cattle_id in cattle_ids:
                cattle = await self._cattle.get(cattle_id)
                if cattle is None:
                    raise CattleNotFoundError("cattle not found")
                labels[cattle_id] = cattle.cattle_number
        else:
            measured = await self._weighings.list_latest_per_cattle()
            labels = {}
            for weighing in measured:
                cattle = await self._cattle.get(weighing.cattle_id)
                if cattle is not None:
                    labels[weighing.cattle_id] = cattle.cattle_number
        records = await self._weighings.list_by_cattle_ids_and_dates(
            list(labels),
            list(ordered_dates),
        )
        weight_lookup = {
            (record.cattle_id, record.recorded_date): record.weight for record in records
        }
        return build_weight_matrix(
            cattle_labels=labels,
            dates=ordered_dates,
            weights=weight_lookup,
        )


class ExportWeightComparison:
    """Build the XLSX weight comparison from the same matrix result model."""

    def __init__(
        self,
        matrix: GetWeightMatrix,
        renderer: Callable[[WeightMatrixResult], bytes],
    ) -> None:
        """Initialize with the matrix query service and a workbook renderer."""
        self._matrix = matrix
        self._renderer = renderer

    async def __call__(
        self,
        *,
        dates: Sequence[date],
        cattle_ids: Sequence[int] | None = None,
    ) -> bytes:
        """Return bounded XLSX bytes matching the matrix report."""
        result = await self._matrix(dates=dates, cattle_ids=cattle_ids)
        return self._renderer(result)


__all__ = [
    "CreateWeighing",
    "UpdateWeighing",
    "DeleteWeighing",
    "CreateWeighingBatch",
    "ChangeWeighingGroupDate",
    "DeleteWeighingGroup",
    "GetLatestWeight",
    "GetWeighingHistory",
    "GetCattlePerformance",
    "GetGroupedSummaries",
    "GetHerdSummary",
    "GetWeightMatrix",
    "ExportWeightComparison",
    "DEFAULT_GROUPED_PAGE_LIMIT",
]
