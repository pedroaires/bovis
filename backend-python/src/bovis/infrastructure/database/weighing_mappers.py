"""Explicit weighing persistence translations."""

from bovis.domain.weighing import Weighing
from bovis.infrastructure.database.models import Weighing as WeighingORM


def weighing_to_domain(row: WeighingORM) -> Weighing:
    return Weighing(
        id=row.id,
        cattle_id=row.cattle_id,
        weight=row.weight,
        recorded_date=row.recorded_date,
        description=row.description,
        actor_id=row.actor_id,
        created_at=row.created_at,
        updated_at=row.updated_at,
        version=row.version,
    )


def weighing_to_orm(entity: Weighing) -> WeighingORM:
    return WeighingORM(
        id=entity.id,
        cattle_id=entity.cattle_id,
        weight=entity.weight,
        recorded_date=entity.recorded_date,
        description=entity.description,
        actor_id=entity.actor_id,
        created_at=entity.created_at,
        updated_at=entity.updated_at,
        version=entity.version,
    )
