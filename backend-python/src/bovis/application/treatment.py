"""Medication catalog and structured treatment application use cases.

Command and query handlers for medications and auditable cattle treatments.
Mutating handlers stage audit events through the provided audit store; the
caller owns unit-of-work commit. Treatments never create, update, associate
with, or delete weighings.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from bovis.application.context import CommandContext
from bovis.application.ports import (
    AuditStore,
    CattleRepository,
    CattleStatusEventRepository,
    Clock,
    Identifier,
    MedicationRepository,
    TreatmentRepository,
)
from bovis.application.ports import (
    Medication as MedicationEntity,
)
from bovis.application.ports import (
    Treatment as TreatmentEntity,
)
from bovis.application.snapshots import audit_snapshot
from bovis.domain.audit import AuditEvent
from bovis.domain.cattle import CattleNotFoundError
from bovis.domain.errors import ValidationError
from bovis.domain.lifecycle import LifecycleTimeline
from bovis.domain.pagination import Pagination
from bovis.domain.treatment import (
    Medication,
    MedicationNameConflictError,
    MedicationNotFoundError,
    Treatment,
    TreatmentItem,
    TreatmentNotFoundError,
    normalize_dosage,
    normalize_medication_name,
    validate_administration_against_timeline,
    validate_administration_date,
)

DEFAULT_TREATMENT_HISTORY_LIMIT = 200


def _require_non_future(administration_date: date, current_date: date) -> None:
    """Reject administration dates in the future."""
    validate_administration_date(administration_date, current_date=current_date)


async def _require_on_farm_at(
    events: CattleStatusEventRepository,
    cattle_id: int,
    target: date,
) -> None:
    """Reject administration dates outside an on-farm interval."""
    history = await events.list_by_cattle(cattle_id)
    timeline = LifecycleTimeline.from_status_events(history)
    validate_administration_against_timeline(timeline, target)


def _clean_optional(value: str | None) -> str | None:
    """Return a stripped optional string or ``None`` when blank."""
    return value.strip() if value and value.strip() else None


class CreateMedication:
    """Create an explicit medication catalog entry."""

    def __init__(
        self,
        medications: MedicationRepository,
        identifier: Identifier,
        clock: Clock,
        audit: AuditStore,
    ) -> None:
        """Initialize with required ports."""
        self._medications = medications
        self._identifier = identifier
        self._clock = clock
        self._audit = audit

    async def __call__(
        self,
        context: CommandContext,
        *,
        name: str,
        display_name: str,
        notes: str | None = None,
    ) -> MedicationEntity:
        """Create a medication after normalizing the name and checking uniqueness."""
        normalized = normalize_medication_name(name)
        existing = await self._medications.get_by_name(normalized)
        if existing is not None:
            raise MedicationNameConflictError("medication name already exists")
        now = self._clock.now()
        medication = Medication(
            id=self._identifier.next_id(),
            name=normalized,
            display_name=display_name.strip(),
            notes=_clean_optional(notes),
            created_at=now,
            updated_at=now,
        )
        await self._medications.add(medication)
        await self._audit.append(
            AuditEvent(
                actor_id=context.actor_id,
                action="MEDICATION_CREATE",
                entity_type="medication",
                entity_id=medication.id,
                request_id=context.request_id,
                timestamp=now,
                prior_state={},
                new_state=audit_snapshot(medication),
            ),
        )
        return medication


class UpdateMedication:
    """Update mutable medication catalog metadata."""

    def __init__(
        self,
        medications: MedicationRepository,
        clock: Clock,
        audit: AuditStore,
    ) -> None:
        """Initialize with required ports."""
        self._medications = medications
        self._clock = clock
        self._audit = audit

    async def __call__(
        self,
        context: CommandContext,
        *,
        medication_id: int,
        version: int | None = None,
        display_name: str | None = None,
        notes: str | None = None,
        active: bool | None = None,
    ) -> MedicationEntity:
        """Update a medication and record an audit event."""
        medication = await self._medications.get(medication_id)
        if medication is None:
            raise MedicationNotFoundError("medication not found")
        if version is not None and version != medication.version:
            from bovis.domain.cattle import StaleVersionError

            raise StaleVersionError("stale version")
        prior_state = audit_snapshot(medication)
        medication.update(display_name=display_name, notes=notes, active=active)
        now = self._clock.now()
        medication.updated_at = now
        await self._medications.save(medication)
        await self._audit.append(
            AuditEvent(
                actor_id=context.actor_id,
                action="MEDICATION_UPDATE",
                entity_type="medication",
                entity_id=medication.id,
                request_id=context.request_id,
                timestamp=now,
                prior_state=prior_state,
                new_state=audit_snapshot(medication),
            ),
        )
        return medication


class ListMedications:
    """List every medication in the catalog."""

    def __init__(self, medications: MedicationRepository) -> None:
        """Initialize with medication repository."""
        self._medications = medications

    async def __call__(self) -> list[dict[str, object]]:
        """Return public fields for all medications."""
        medications = await self._medications.list()
        return [audit_snapshot(medication) for medication in medications]


class GetMedication:
    """Get one medication by permanent identifier."""

    def __init__(self, medications: MedicationRepository) -> None:
        """Initialize with medication repository."""
        self._medications = medications

    async def __call__(self, medication_id: int) -> dict[str, object]:
        """Return public medication fields."""
        medication = await self._medications.get(medication_id)
        if medication is None:
            raise MedicationNotFoundError("medication not found")
        return audit_snapshot(medication)


async def _validate_item_payloads(
    items: Sequence[Mapping[str, Any]],
    medications: MedicationRepository,
) -> None:
    """Validate every item payload, including explicit medication references."""
    if not items:
        raise ValidationError("at least one medication item is required")
    for item in items:
        try:
            medication_id = int(item["medication_id"])
            dosage = Decimal(str(item["dosage"]))
            unit = item["unit"]
        except (KeyError, ValueError, TypeError, InvalidOperation) as exc:
            raise ValidationError(
                "each item requires a medication ID, valid dosage, and unit"
            ) from exc
        medication = await medications.get(medication_id)
        if medication is None:
            raise MedicationNotFoundError("medication not found")
        normalize_dosage(dosage)
        if not isinstance(unit, str) or not unit.strip():
            raise ValidationError("unit is required")


def _build_items(
    items: Sequence[Mapping[str, Any]],
    *,
    treatment_id: int,
    identifier: Identifier,
    now: datetime,
) -> list[TreatmentItem]:
    """Build validated treatment-item entities from request mappings."""
    built: list[TreatmentItem] = []
    for item in items:
        built.append(
            TreatmentItem(
                id=identifier.next_id(),
                treatment_id=treatment_id,
                medication_id=int(item["medication_id"]),
                dosage=Decimal(str(item["dosage"])),
                unit=str(item["unit"]),
                route=_clean_optional(str(item["route"]) if item.get("route") else None),
                notes=_clean_optional(str(item["notes"]) if item.get("notes") else None),
                created_at=now,
                updated_at=now,
            ),
        )
    return built


class CreateTreatment:
    """Record one structured treatment with medication items atomically."""

    def __init__(
        self,
        treatments: TreatmentRepository,
        medications: MedicationRepository,
        cattle: CattleRepository,
        events: CattleStatusEventRepository,
        identifier: Identifier,
        clock: Clock,
        audit: AuditStore,
    ) -> None:
        """Initialize with required ports."""
        self._treatments = treatments
        self._medications = medications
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
        administration_date: date,
        description: str,
        items: Sequence[Mapping[str, Any]],
        veterinarian: str | None = None,
        withdrawal_date: date | None = None,
    ) -> Treatment:
        """Create a treatment after validating dates, items, and references."""
        _require_non_future(administration_date, self._clock.current_date())
        cattle = await self._cattle.get(cattle_id)
        if cattle is None:
            raise CattleNotFoundError("cattle not found")
        await _require_on_farm_at(self._events, cattle_id, administration_date)
        await _validate_item_payloads(items, self._medications)
        now = self._clock.now()
        treatment_id = self._identifier.next_id()
        treatment = Treatment(
            id=treatment_id,
            cattle_id=cattle_id,
            administration_date=administration_date,
            description=description.strip(),
            veterinarian=_clean_optional(veterinarian),
            withdrawal_date=withdrawal_date,
            actor_id=context.actor_id,
            created_at=now,
            updated_at=now,
            version=1,
            items=_build_items(
                items, treatment_id=treatment_id, identifier=self._identifier, now=now
            ),
        )
        await self._treatments.add(treatment)
        await self._audit.append(
            AuditEvent(
                actor_id=context.actor_id,
                action="TREATMENT_CREATE",
                entity_type="treatment",
                entity_id=treatment.id,
                request_id=context.request_id,
                timestamp=now,
                prior_state={},
                new_state=audit_snapshot(treatment),
            ),
        )
        return treatment


class UpdateTreatment:
    """Correct one treatment using an optimistic version."""

    def __init__(
        self,
        treatments: TreatmentRepository,
        medications: MedicationRepository,
        events: CattleStatusEventRepository,
        identifier: Identifier,
        clock: Clock,
        audit: AuditStore,
    ) -> None:
        """Initialize with required ports."""
        self._treatments = treatments
        self._medications = medications
        self._events = events
        self._identifier = identifier
        self._clock = clock
        self._audit = audit

    async def __call__(
        self,
        context: CommandContext,
        *,
        treatment_id: int,
        version: int,
        administration_date: date | None = None,
        description: str | None = None,
        veterinarian: str | None = None,
        withdrawal_date: date | None = None,
        items: Sequence[Mapping[str, Any]] | None = None,
    ) -> TreatmentEntity:
        """Update a treatment after revalidating date rules when changed."""
        treatment = await self._treatments.get(treatment_id)
        if treatment is None:
            raise TreatmentNotFoundError("treatment not found")
        prior_state = audit_snapshot(treatment)
        if administration_date is not None and administration_date != treatment.administration_date:
            _require_non_future(administration_date, self._clock.current_date())
            await _require_on_farm_at(self._events, treatment.cattle_id, administration_date)
        if items is not None:
            await _validate_item_payloads(items, self._medications)
        now = self._clock.now()
        replacement = (
            _build_items(items, treatment_id=treatment.id, identifier=self._identifier, now=now)
            if items is not None
            else None
        )
        treatment.update(
            version=version,
            description=description,
            veterinarian=veterinarian,
            withdrawal_date=withdrawal_date,
            items=replacement,
        )
        if administration_date is not None:
            treatment.administration_date = administration_date
        treatment.updated_at = now
        await self._treatments.save(treatment)
        await self._audit.append(
            AuditEvent(
                actor_id=context.actor_id,
                action="TREATMENT_UPDATE",
                entity_type="treatment",
                entity_id=treatment.id,
                request_id=context.request_id,
                timestamp=now,
                prior_state=prior_state,
                new_state=audit_snapshot(treatment),
            ),
        )
        return treatment


class DeleteTreatment:
    """Physically delete one treatment and its items with audit evidence."""

    def __init__(
        self,
        treatments: TreatmentRepository,
        clock: Clock,
        audit: AuditStore,
    ) -> None:
        """Initialize with required ports."""
        self._treatments = treatments
        self._clock = clock
        self._audit = audit

    async def __call__(
        self,
        context: CommandContext,
        *,
        treatment_id: int,
        reason: str | None = None,
    ) -> None:
        """Delete a treatment after requiring a reason; record its prior state."""
        treatment = await self._treatments.get(treatment_id)
        if treatment is None:
            raise TreatmentNotFoundError("treatment not found")
        if reason is None or not reason.strip():
            raise ValidationError("reason is required")
        prior_state = audit_snapshot(treatment)
        await self._treatments.delete(treatment_id)
        now = self._clock.now()
        await self._audit.append(
            AuditEvent(
                actor_id=context.actor_id,
                action="TREATMENT_DELETE",
                entity_type="treatment",
                entity_id=treatment.id,
                request_id=context.request_id,
                timestamp=now,
                prior_state=prior_state,
                new_state={},
                reason=reason.strip(),
            ),
        )


class GetTreatmentHistory:
    """Return the bounded treatment history for one cattle."""

    def __init__(
        self,
        treatments: TreatmentRepository,
        cattle: CattleRepository,
        limit: int = DEFAULT_TREATMENT_HISTORY_LIMIT,
        default_size: int = 20,
    ) -> None:
        """Initialize with required ports and result limit."""
        self._treatments = treatments
        self._cattle = cattle
        self._limit = limit
        self._default_size = min(default_size, limit)

    async def __call__(
        self, cattle_id: int, *, page: int = 1, size: int | None = None
    ) -> dict[str, object]:
        """Return history entries in deterministic reverse-chronological order."""
        pagination = Pagination(
            page=page, size=size if size is not None else self._default_size, max_size=self._limit
        )
        cattle = await self._cattle.get(cattle_id)
        if cattle is None:
            raise CattleNotFoundError("cattle not found")
        history = await self._treatments.list_by_cattle(
            cattle_id, offset=(pagination.page - 1) * pagination.size, limit=pagination.size
        )
        return {
            "items": [audit_snapshot(treatment) for treatment in history],
            "total": await self._treatments.count_by_cattle(cattle_id),
            "page": pagination.page,
            "size": pagination.size,
        }


__all__ = [
    "CreateMedication",
    "UpdateMedication",
    "ListMedications",
    "GetMedication",
    "CreateTreatment",
    "UpdateTreatment",
    "DeleteTreatment",
    "GetTreatmentHistory",
    "DEFAULT_TREATMENT_HISTORY_LIMIT",
]
