"""Explicit medication and treatment aggregate persistence translations."""

from bovis.domain.treatment import Medication, Treatment, TreatmentItem
from bovis.infrastructure.database import models


def medication_to_domain(row: models.Medication) -> Medication:
    return Medication(
        id=row.id,
        name=row.name,
        display_name=row.display_name,
        active=row.active,
        notes=row.notes,
        created_at=row.created_at,
        updated_at=row.updated_at,
        version=row.version,
    )


def medication_to_orm(entity: Medication) -> models.Medication:
    return models.Medication(
        id=entity.id,
        name=entity.name,
        display_name=entity.display_name,
        active=entity.active,
        notes=entity.notes,
        created_at=entity.created_at,
        updated_at=entity.updated_at,
        version=entity.version,
    )


def item_to_domain(row: models.TreatmentItem) -> TreatmentItem:
    return TreatmentItem(
        id=row.id,
        treatment_id=row.treatment_id,
        medication_id=row.medication_id,
        dosage=row.dosage,
        unit=row.unit,
        route=row.route,
        notes=row.notes,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def item_to_orm(entity: TreatmentItem) -> models.TreatmentItem:
    return models.TreatmentItem(
        id=entity.id,
        treatment_id=entity.treatment_id,
        medication_id=entity.medication_id,
        dosage=entity.dosage,
        unit=entity.unit,
        route=entity.route,
        notes=entity.notes,
        created_at=entity.created_at,
        updated_at=entity.updated_at,
    )


def treatment_to_domain(row: models.Treatment) -> Treatment:
    return Treatment(
        id=row.id,
        cattle_id=row.cattle_id,
        administration_date=row.administration_date,
        description=row.description,
        veterinarian=row.veterinarian,
        withdrawal_date=row.withdrawal_date,
        actor_id=row.actor_id,
        created_at=row.created_at,
        updated_at=row.updated_at,
        version=row.version,
        items=[item_to_domain(item) for item in sorted(row.items, key=lambda item: item.id)],
    )


def treatment_to_orm(entity: Treatment) -> models.Treatment:
    return models.Treatment(
        id=entity.id,
        cattle_id=entity.cattle_id,
        administration_date=entity.administration_date,
        description=entity.description,
        veterinarian=entity.veterinarian,
        withdrawal_date=entity.withdrawal_date,
        actor_id=entity.actor_id,
        created_at=entity.created_at,
        updated_at=entity.updated_at,
        version=entity.version,
        items=[item_to_orm(item) for item in entity.items],
    )


def sync_items(row: models.Treatment, entity: Treatment) -> None:
    """Retain tracked items by identity and let delete-orphan remove absent items."""
    existing = {item.id: item for item in row.items}
    items = []
    for item in entity.items:
        retained = existing.get(item.id)
        if retained is None:
            retained = item_to_orm(item)
        else:
            retained.medication_id = item.medication_id
            retained.dosage = item.dosage
            retained.unit = item.unit
            retained.route = item.route
            retained.notes = item.notes
            retained.updated_at = item.updated_at
        items.append(retained)
    row.items = items
