"""Explicit API wire representations, independent of audit snapshot policy."""

from bovis.domain.cattle import Breed, Cattle, CattleStatusEvent
from bovis.domain.identity import User
from bovis.domain.transaction import Transaction, TransactionItem
from bovis.domain.treatment import Medication, Treatment, TreatmentItem
from bovis.domain.weighing import Weighing

type PresentedEntity = (
    Breed
    | Cattle
    | CattleStatusEvent
    | User
    | Transaction
    | TransactionItem
    | Medication
    | Treatment
    | TreatmentItem
    | Weighing
)


def present(entity: PresentedEntity) -> dict[str, object]:
    """Map supported entities to their public fields without generic serialization."""
    if isinstance(entity, User):
        return {
            "id": entity.id,
            "email": entity.email,
            "display_name": entity.display_name,
            "is_admin": entity.is_admin,
            "active": entity.active,
            "version": entity.version,
        }
    if isinstance(entity, Breed):
        return {
            "id": entity.id,
            "name": entity.name,
            "display_name": entity.display_name,
            "created_at": entity.created_at.isoformat(),
            "updated_at": entity.updated_at.isoformat(),
            "version": entity.version,
        }
    if isinstance(entity, Cattle):
        return {
            "cattle_id": entity.id,
            "cattle_number": entity.cattle_number,
            "breed_id": entity.breed_id,
            "origin": entity.origin.value,
            "registration_date": entity.registration_date.isoformat(),
            "birth_date": entity.birth_date.isoformat() if entity.birth_date else None,
            "status": entity.status.value,
            "notes": entity.notes,
            "archived_at": entity.archived_at.isoformat() if entity.archived_at else None,
            "created_at": entity.created_at.isoformat(),
            "updated_at": entity.updated_at.isoformat(),
            "version": entity.version,
        }
    if isinstance(entity, CattleStatusEvent):
        return {
            "id": entity.id,
            "cattle_id": entity.cattle_id,
            "previous_status": entity.previous_status.value if entity.previous_status else None,
            "new_status": entity.new_status.value,
            "effective_date": entity.effective_date.isoformat(),
            "reason": entity.reason,
            "actor_id": entity.actor_id,
            "related_transaction_id": entity.related_transaction_id,
            "created_at": entity.created_at.isoformat(),
        }
    if isinstance(entity, Weighing):
        return {
            "id": entity.id,
            "cattle_id": entity.cattle_id,
            "weight": entity.weight,
            "recorded_date": entity.recorded_date.isoformat(),
            "description": entity.description,
            "actor_id": entity.actor_id,
            "created_at": entity.created_at.isoformat(),
            "updated_at": entity.updated_at.isoformat(),
            "version": entity.version,
        }
    if isinstance(entity, Medication):
        return {
            "id": entity.id,
            "name": entity.name,
            "display_name": entity.display_name,
            "active": entity.active,
            "notes": entity.notes,
            "created_at": entity.created_at.isoformat(),
            "updated_at": entity.updated_at.isoformat(),
            "version": entity.version,
        }
    if isinstance(entity, TreatmentItem):
        return {
            "id": entity.id,
            "treatment_id": entity.treatment_id,
            "medication_id": entity.medication_id,
            "dosage": entity.dosage,
            "unit": entity.unit,
            "route": entity.route,
            "notes": entity.notes,
            "created_at": entity.created_at.isoformat(),
            "updated_at": entity.updated_at.isoformat(),
        }
    if isinstance(entity, Treatment):
        return {
            "id": entity.id,
            "cattle_id": entity.cattle_id,
            "administration_date": entity.administration_date.isoformat(),
            "description": entity.description,
            "veterinarian": entity.veterinarian,
            "withdrawal_date": (
                entity.withdrawal_date.isoformat() if entity.withdrawal_date else None
            ),
            "actor_id": entity.actor_id,
            "created_at": entity.created_at.isoformat(),
            "updated_at": entity.updated_at.isoformat(),
            "version": entity.version,
            "items": [present(item) for item in entity.items],
        }
    if isinstance(entity, TransactionItem):
        return {
            "cattle_id": entity.cattle_id,
            "cattle_number": entity.cattle_number,
            "breed_name": entity.breed_name,
            "commercial_weight": (
                str(entity.commercial_weight) if entity.commercial_weight is not None else None
            ),
            "unit_price": str(entity.unit_price),
            "item_value": str(entity.item_value),
        }
    if isinstance(entity, Transaction):
        return {
            **present_transaction_metadata(entity),
            "items": [present(item) for item in entity.items],
        }
    raise TypeError(f"unsupported API presentation type: {type(entity).__name__}")


def present_transaction_metadata(entity: Transaction) -> dict[str, object]:
    """Present the flattened transaction list metadata, without detail items."""
    return {
        "id": entity.id,
        "operation": entity.operation.value,
        "pricing_model": entity.pricing_model.value,
        "transaction_date": entity.transaction_date.isoformat(),
        "adjustment": str(entity.adjustment),
        "counterparty": entity.counterparty,
        "description": entity.description,
        "actor_id": entity.actor_id,
        "created_at": entity.created_at.isoformat(),
        "updated_at": entity.updated_at.isoformat(),
        "subtotal": str(entity.subtotal),
        "total": str(entity.total),
        "state": entity.state.value,
        "version": entity.version,
        "reversal_of_id": entity.reversal_of_id,
        "reversal_id": entity.reversal_id,
        "reversal_reason": entity.reversal_reason,
    }
