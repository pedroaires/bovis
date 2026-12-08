"""Explicit cattle persistence translations; lifecycle history is independent."""

from bovis.domain.cattle import Breed, Cattle, CattleOrigin, CattleStatus, CattleStatusEvent
from bovis.infrastructure.database import models


def breed_to_domain(row: models.Breed) -> Breed:
    return Breed(
        id=row.id,
        name=row.name,
        display_name=row.display_name,
        created_at=row.created_at,
        updated_at=row.updated_at,
        version=row.version,
    )


def breed_to_orm(entity: Breed) -> models.Breed:
    return models.Breed(
        id=entity.id,
        name=entity.name,
        display_name=entity.display_name,
        created_at=entity.created_at,
        updated_at=entity.updated_at,
        version=entity.version,
    )


def cattle_to_domain(row: models.Cattle) -> Cattle:
    return Cattle(
        id=row.id,
        cattle_number=row.cattle_number,
        breed_id=row.breed_id,
        origin=CattleOrigin(row.origin),
        registration_date=row.registration_date,
        birth_date=row.birth_date,
        status=CattleStatus(row.status),
        notes=row.notes,
        archived_at=row.archived_at,
        created_at=row.created_at,
        updated_at=row.updated_at,
        version=row.version,
    )


def cattle_to_orm(entity: Cattle) -> models.Cattle:
    return models.Cattle(
        id=entity.id,
        cattle_number=entity.cattle_number,
        breed_id=entity.breed_id,
        origin=entity.origin.value,
        registration_date=entity.registration_date,
        birth_date=entity.birth_date,
        status=entity.status.value,
        notes=entity.notes,
        archived_at=entity.archived_at,
        created_at=entity.created_at,
        updated_at=entity.updated_at,
        version=entity.version,
    )


def event_to_domain(row: models.CattleStatusEvent) -> CattleStatusEvent:
    return CattleStatusEvent(
        id=row.id,
        cattle_id=row.cattle_id,
        previous_status=CattleStatus(row.previous_status) if row.previous_status else None,
        new_status=CattleStatus(row.new_status),
        effective_date=row.effective_date,
        reason=row.reason,
        actor_id=row.actor_id,
        related_transaction_id=row.related_transaction_id,
        created_at=row.created_at,
    )


def event_to_orm(entity: CattleStatusEvent) -> models.CattleStatusEvent:
    return models.CattleStatusEvent(
        id=entity.id,
        cattle_id=entity.cattle_id,
        previous_status=entity.previous_status.value if entity.previous_status else None,
        new_status=entity.new_status.value,
        effective_date=entity.effective_date,
        reason=entity.reason,
        actor_id=entity.actor_id,
        related_transaction_id=entity.related_transaction_id,
        created_at=entity.created_at,
    )
