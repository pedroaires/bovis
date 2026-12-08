"""Set-based, counted list projections. No repository-level commits."""

from collections.abc import Mapping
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
            query = query.where(models.Weighing.cattle_id == cattle_id).order_by(None)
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
        items = [
            row.to_dict() if resource == "status_history" else row.public_dict()
            for row in rows.scalars()
        ]
        total = await self.session.scalar(count)
        return items, int(total or 0)
