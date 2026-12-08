"""Cattle registry application use cases.

Command and query handlers for breeds and cattle. Mutating handlers stage audit
events through the provided audit store; the caller owns unit-of-work commit.
"""

from __future__ import annotations

from datetime import date

from bovis.application.cattle_numbers import check_duplicate_numbers
from bovis.application.context import CommandContext
from bovis.application.ports import (
    AuditStore,
    BreedRepository,
    CattleRepository,
    CattleStatusEventRepository,
    Clock,
    Identifier,
)
from bovis.application.ports import (
    Breed as BreedEntity,
)
from bovis.application.ports import (
    Cattle as CattleEntity,
)
from bovis.application.snapshots import audit_snapshot
from bovis.domain.audit import AuditEvent
from bovis.domain.cattle import (
    Breed,
    BreedInUseError,
    BreedNotFoundError,
    Cattle,
    CattleNotFoundError,
    CattleNumberConflictError,
    normalize_breed_name,
)
from bovis.domain.errors import ValidationError
from bovis.domain.lifecycle import LifecycleTimeline


class CreateBreed:
    """Create an explicit breed catalog entry."""

    def __init__(
        self,
        breeds: BreedRepository,
        identifier: Identifier,
        clock: Clock,
        audit: AuditStore,
    ) -> None:
        """Initialize with required ports."""
        self._breeds = breeds
        self._identifier = identifier
        self._clock = clock
        self._audit = audit

    async def __call__(
        self,
        context: CommandContext,
        *,
        name: str,
        display_name: str,
    ) -> BreedEntity:
        """Create a breed after normalizing the name and checking uniqueness."""
        normalized = normalize_breed_name(name)
        existing = await self._breeds.get_by_name(normalized)
        if existing is not None:
            raise CattleNumberConflictError("breed name already exists")
        now = self._clock.now()
        breed = Breed(
            id=self._identifier.next_id(),
            name=normalized,
            display_name=display_name.strip(),
            created_at=now,
            updated_at=now,
        )
        await self._breeds.add(breed)
        await self._audit.append(
            AuditEvent(
                actor_id=context.actor_id,
                action="BREED_CREATE",
                entity_type="breed",
                entity_id=breed.id,
                request_id=context.request_id,
                timestamp=now,
                prior_state={},
                new_state=audit_snapshot(breed),
            ),
        )
        return breed


class DeleteBreed:
    """Delete a breed that is not referenced by any cattle."""

    def __init__(
        self,
        breeds: BreedRepository,
        cattle: CattleRepository,
        clock: Clock,
        audit: AuditStore,
    ) -> None:
        """Initialize with required ports."""
        self._breeds = breeds
        self._cattle = cattle
        self._clock = clock
        self._audit = audit

    async def __call__(self, context: CommandContext, *, breed_id: int) -> None:
        """Delete a breed after verifying it is not referenced."""
        breed = await self._breeds.get(breed_id)
        if breed is None:
            raise BreedNotFoundError("breed not found")
        references = await self._cattle.count_by_breed_id(breed_id)
        if references > 0:
            raise BreedInUseError("breed is referenced by cattle")
        await self._breeds.delete(breed_id)
        now = self._clock.now()
        await self._audit.append(
            AuditEvent(
                actor_id=context.actor_id,
                action="BREED_DELETE",
                entity_type="breed",
                entity_id=breed_id,
                request_id=context.request_id,
                timestamp=now,
                prior_state=audit_snapshot(breed),
                new_state={},
                reason="catalog cleanup",
            ),
        )


class ListBreeds:
    """List all breeds in the catalog."""

    def __init__(self, breeds: BreedRepository) -> None:
        """Initialize with breed repository."""
        self._breeds = breeds

    async def __call__(self) -> list[dict[str, object]]:
        """Return public fields for all breeds."""
        breeds = await self._breeds.list()
        return [audit_snapshot(breed) for breed in breeds]


class GetBreed:
    """Get one breed by permanent identifier."""

    def __init__(self, breeds: BreedRepository) -> None:
        """Initialize with breed repository."""
        self._breeds = breeds

    async def __call__(self, breed_id: int) -> dict[str, object]:
        """Return public fields for the requested breed."""
        breed = await self._breeds.get(breed_id)
        if breed is None:
            raise BreedNotFoundError("breed not found")
        return audit_snapshot(breed)


class RegisterCattleDirectly:
    """Register cattle directly as on-farm with an initial status event."""

    def __init__(
        self,
        breeds: BreedRepository,
        cattle: CattleRepository,
        events: CattleStatusEventRepository,
        identifier: Identifier,
        clock: Clock,
        audit: AuditStore,
    ) -> None:
        """Initialize with required ports."""
        self._breeds = breeds
        self._cattle = cattle
        self._events = events
        self._identifier = identifier
        self._clock = clock
        self._audit = audit

    async def __call__(
        self,
        context: CommandContext,
        *,
        cattle_number: str,
        breed_id: int,
        registration_date: date,
        notes: str | None = None,
        birth_date: date | None = None,
        confirm_duplicate_numbers: bool = False,
    ) -> CattleEntity:
        """Create on-farm cattle after validating breed, date, and number."""
        breed = await self._breeds.get(breed_id)
        if breed is None:
            raise BreedNotFoundError("breed not found")
        if registration_date > self._clock.current_date():
            raise ValidationError("registration date cannot be in the future")
        cattle_number = cattle_number.strip()
        duplicates = await check_duplicate_numbers(
            self._cattle,
            [cattle_number],
            confirmed=confirm_duplicate_numbers,
        )
        now = self._clock.now()
        cattle_id = self._identifier.next_id()
        event_id = self._identifier.next_id()
        cattle, event = Cattle.register_directly(
            cattle_id=cattle_id,
            cattle_number=cattle_number,
            breed_id=breed_id,
            registration_date=registration_date,
            actor_id=context.actor_id,
            notes=notes,
            birth_date=birth_date,
            event_id=event_id,
            created_at=now,
        )
        await self._cattle.add(cattle)
        await self._events.add(event)
        await self._audit.append(
            AuditEvent(
                actor_id=context.actor_id,
                action="CATTLE_REGISTER",
                entity_type="cattle",
                entity_id=cattle.id,
                request_id=context.request_id,
                timestamp=now,
                prior_state={},
                new_state={
                    **audit_snapshot(cattle),
                    **(
                        {
                            "duplicate_number_confirmation": {
                                "confirmed": True,
                                "duplicates": duplicates,
                            }
                        }
                        if duplicates
                        else {}
                    ),
                },
            ),
        )
        return cattle


class GetCattle:
    """Get one cattle record by permanent identifier."""

    def __init__(self, cattle: CattleRepository) -> None:
        """Initialize with cattle repository."""
        self._cattle = cattle

    async def __call__(self, cattle_id: int) -> dict[str, object]:
        """Return public fields for the requested cattle."""
        cattle = await self._cattle.get(cattle_id)
        if cattle is None:
            raise CattleNotFoundError("cattle not found")
        return audit_snapshot(cattle)


class ListCattle:
    """List all cattle records."""

    def __init__(self, cattle: CattleRepository) -> None:
        """Initialize with cattle repository."""
        self._cattle = cattle

    async def __call__(self) -> list[dict[str, object]]:
        """Return public fields for all cattle."""
        cattle_list = await self._cattle.list_all()
        return [audit_snapshot(cattle) for cattle in cattle_list]


class UpdateCattleMetadata:
    """Update mutable cattle metadata using optimistic versioning."""

    def __init__(
        self,
        cattle: CattleRepository,
        clock: Clock,
        audit: AuditStore,
    ) -> None:
        """Initialize with required ports."""
        self._cattle = cattle
        self._clock = clock
        self._audit = audit

    async def __call__(
        self,
        context: CommandContext,
        *,
        cattle_id: int,
        version: int,
        notes: str | None = None,
        birth_date: date | None = None,
    ) -> CattleEntity:
        """Update allowed fields after loading the current cattle record."""
        cattle = await self._cattle.get(cattle_id)
        if cattle is None:
            raise CattleNotFoundError("cattle not found")
        prior_state = audit_snapshot(cattle)
        cattle.update_metadata(version=version, notes=notes, birth_date=birth_date)
        await self._cattle.save(cattle)
        now = self._clock.now()
        await self._audit.append(
            AuditEvent(
                actor_id=context.actor_id,
                action="CATTLE_UPDATE",
                entity_type="cattle",
                entity_id=cattle.id,
                request_id=context.request_id,
                timestamp=now,
                prior_state=prior_state,
                new_state=audit_snapshot(cattle),
            ),
        )
        return cattle


class MarkCattleDead:
    """Mark on-farm cattle as dead with a status event."""

    def __init__(
        self,
        cattle: CattleRepository,
        events: CattleStatusEventRepository,
        identifier: Identifier,
        clock: Clock,
        audit: AuditStore,
    ) -> None:
        """Initialize with required ports."""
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
        effective_date: date,
        reason: str,
    ) -> CattleEntity:
        """Mark cattle dead after validating the effective date."""
        if effective_date > self._clock.current_date():
            raise ValidationError("effective date cannot be in the future")
        cattle = await self._cattle.get(cattle_id)
        if cattle is None:
            raise CattleNotFoundError("cattle not found")
        history = await self._events.list_by_cattle(cattle_id)
        timeline = LifecycleTimeline.from_status_events(history)
        timeline.validate_transition_date(target=effective_date)
        prior_state = audit_snapshot(cattle)
        event_id = self._identifier.next_id()
        event = cattle.mark_dead(
            effective_date=effective_date,
            reason=reason,
            actor_id=context.actor_id,
            event_id=event_id,
        )
        await self._events.add(event)
        await self._cattle.save(cattle)
        now = self._clock.now()
        await self._audit.append(
            AuditEvent(
                actor_id=context.actor_id,
                action="CATTLE_DEATH",
                entity_type="cattle",
                entity_id=cattle.id,
                request_id=context.request_id,
                timestamp=now,
                prior_state=prior_state,
                new_state=audit_snapshot(cattle),
                reason=reason,
            ),
        )
        return cattle


class ArchiveCattle:
    """Archive a cattle record without changing lifecycle status."""

    def __init__(
        self,
        cattle: CattleRepository,
        clock: Clock,
        audit: AuditStore,
    ) -> None:
        """Initialize with required ports."""
        self._cattle = cattle
        self._clock = clock
        self._audit = audit

    async def __call__(
        self,
        context: CommandContext,
        *,
        cattle_id: int,
    ) -> CattleEntity:
        """Archive cattle after loading the current record."""
        cattle = await self._cattle.get(cattle_id)
        if cattle is None:
            raise CattleNotFoundError("cattle not found")
        prior_state = audit_snapshot(cattle)
        now = self._clock.now()
        cattle.archive(archived_at=now)
        await self._cattle.save(cattle)
        await self._audit.append(
            AuditEvent(
                actor_id=context.actor_id,
                action="CATTLE_ARCHIVE",
                entity_type="cattle",
                entity_id=cattle.id,
                request_id=context.request_id,
                timestamp=now,
                prior_state=prior_state,
                new_state=audit_snapshot(cattle),
                reason="archival",
            ),
        )
        return cattle


class GetCattleHistory:
    """Return the append-only lifecycle history for one cattle record."""

    def __init__(
        self,
        cattle: CattleRepository,
        events: CattleStatusEventRepository,
    ) -> None:
        """Initialize with required ports."""
        self._cattle = cattle
        self._events = events

    async def __call__(self, cattle_id: int) -> list[dict[str, object]]:
        """Return all status events for the requested cattle."""
        cattle = await self._cattle.get(cattle_id)
        if cattle is None:
            raise CattleNotFoundError("cattle not found")
        events = await self._events.list_by_cattle(cattle_id)
        return [audit_snapshot(event) for event in events]


class SearchCattle:
    """Search cattle using deterministic filters."""

    def __init__(self, cattle: CattleRepository) -> None:
        """Initialize with cattle repository."""
        self._cattle = cattle

    async def __call__(
        self,
        *,
        cattle_number: str | None = None,
        breed_id: int | None = None,
        status: str | None = None,
        origin: str | None = None,
        archived: bool | None = None,
    ) -> list[dict[str, object]]:
        """Return public fields for matching cattle."""
        from bovis.domain.cattle import CattleOrigin as Origin
        from bovis.domain.cattle import CattleStatus as Status

        status_value = Status(status) if status else None
        origin_value = Origin(origin) if origin else None
        results = await self._cattle.search(
            cattle_number=cattle_number,
            breed_id=breed_id,
            status=status_value,
            origin=origin_value,
            archived=archived,
        )
        return [audit_snapshot(cattle) for cattle in results]


__all__ = [
    "CreateBreed",
    "DeleteBreed",
    "ListBreeds",
    "GetBreed",
    "RegisterCattleDirectly",
    "GetCattle",
    "ListCattle",
    "UpdateCattleMetadata",
    "MarkCattleDead",
    "ArchiveCattle",
    "GetCattleHistory",
    "SearchCattle",
]
