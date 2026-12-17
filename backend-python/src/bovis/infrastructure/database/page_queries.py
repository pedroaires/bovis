"""Set-based, counted list projections. No repository-level commits."""

from collections.abc import Mapping
from datetime import date, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from bovis.application.queries import ListResource
from bovis.infrastructure.database import models
from bovis.infrastructure.database.cattle_repositories import SQLAlchemyCattleRepository


class SQLAlchemyPageReader:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    def queries(
        self,
        resource: ListResource,
        *,
        offset: int,
        limit: int,
        cattle_id: int | None = None,
        filters: Mapping[str, Any] | None = None,
    ) -> tuple[Any, Any]:
        model: Any = {
            "users": models.User,
            "breeds": models.Breed,
            "medications": models.Medication,
            "cattle": models.Cattle,
            "status_history": models.CattleStatusEvent,
            "weighings": models.Weighing,
        }[resource]
        query: Any
        if resource == "cattle":
            query = SQLAlchemyCattleRepository(self.session)._search_query(**(filters or {}))
        else:
            query = select(model).order_by(model.id)
        if resource == "status_history":
            query = query.where(models.CattleStatusEvent.cattle_id == cattle_id).order_by(None)
            query = query.order_by(
                models.CattleStatusEvent.effective_date,
                models.CattleStatusEvent.created_at,
                models.CattleStatusEvent.id,
            )
        elif resource == "weighings":
            if cattle_id is not None:
                query = query.where(models.Weighing.cattle_id == cattle_id)
            recorded_date = (filters or {}).get("recorded_date")
            if recorded_date is not None:
                query = query.where(models.Weighing.recorded_date == recorded_date)
            query = query.order_by(None)
            query = query.order_by(models.Weighing.recorded_date.desc(), models.Weighing.id.desc())
        count = select(func.count()).select_from(query.order_by(None).subquery())
        return query.offset(offset).limit(limit), count

    async def read_page(
        self,
        resource: ListResource,
        *,
        offset: int,
        limit: int,
        cattle_id: int | None,
        filters: Mapping[str, Any],
    ) -> tuple[list[dict[str, Any]], int]:
        query, count = self.queries(
            resource,
            offset=offset,
            limit=limit,
            cattle_id=cattle_id,
            filters=filters,
        )
        rows = await self.session.execute(query)
        items = [_public_projection(resource, row) for row in rows.scalars()]
        total = await self.session.scalar(count)
        return items, int(total or 0)


def _public_projection(resource: ListResource, row: Any) -> dict[str, Any]:
    """Project the existing public list shape without entity serialization."""
    fields = {
        "users": ("id", "email", "display_name", "is_admin", "active", "version"),
        "breeds": ("id", "name", "display_name", "created_at", "updated_at", "version"),
        "medications": (
            "id",
            "name",
            "display_name",
            "active",
            "notes",
            "created_at",
            "updated_at",
            "version",
        ),
        "cattle": (
            "id",
            "cattle_number",
            "breed_id",
            "origin",
            "registration_date",
            "birth_date",
            "status",
            "notes",
            "archived_at",
            "created_at",
            "updated_at",
            "version",
        ),
        "status_history": (
            "id",
            "cattle_id",
            "previous_status",
            "new_status",
            "effective_date",
            "reason",
            "actor_id",
            "related_transaction_id",
            "created_at",
        ),
        "weighings": (
            "id",
            "cattle_id",
            "weight",
            "recorded_date",
            "description",
            "actor_id",
            "created_at",
            "updated_at",
            "version",
        ),
    }[resource]
    result = {}
    for field in fields:
        value = getattr(row, field)
        key = "cattle_id" if resource == "cattle" and field == "id" else field
        result[key] = value.isoformat() if isinstance(value, date | datetime) else value
    return result
