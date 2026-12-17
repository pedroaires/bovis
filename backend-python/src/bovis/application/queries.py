"""Bounded list projections shared by catalog and history APIs."""

from collections.abc import Mapping
from typing import Any, Literal, Protocol

from bovis.application.ports import CattleRepository
from bovis.domain.cattle import CattleNotFoundError
from bovis.domain.pagination import Pagination

ListResource = Literal["users", "breeds", "medications", "cattle", "status_history", "weighings"]


class PageReader(Protocol):
    async def read_page(
        self,
        resource: ListResource,
        *,
        offset: int,
        limit: int,
        cattle_id: int | None,
        filters: Mapping[str, Any],
    ) -> tuple[list[dict[str, Any]], int]: ...


class PagedQueries:
    def __init__(self, reader: PageReader, cattle: CattleRepository) -> None:
        self.reader, self.cattle = reader, cattle

    async def list(
        self,
        resource: ListResource,
        pagination: Pagination,
        *,
        cattle_id: int | None = None,
        **filters: Any,
    ) -> dict[str, Any]:
        if cattle_id is not None and await self.cattle.get(cattle_id) is None:
            raise CattleNotFoundError("cattle not found")
        items, total = await self.reader.read_page(
            resource,
            offset=(pagination.page - 1) * pagination.size,
            limit=pagination.size,
            cattle_id=cattle_id,
            filters=filters,
        )
        return {"items": items, "total": total, "page": pagination.page, "size": pagination.size}
