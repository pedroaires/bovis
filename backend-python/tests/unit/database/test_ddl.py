"""Verify cattle numbers remain indexed without imposing uniqueness."""

from __future__ import annotations

from sqlalchemy import UniqueConstraint
from sqlalchemy.dialects.postgresql import dialect
from sqlalchemy.schema import CreateIndex

from bovis.infrastructure.database.models import Cattle


def test_number_lookup_index_is_not_unique() -> None:
    index = next(idx for idx in Cattle.__table__.indexes if idx.name == "ix_cattle_number")
    ddl = str(CreateIndex(index).compile(dialect=dialect()))

    assert "CREATE INDEX" in ddl and "UNIQUE" not in ddl
    assert "cattle_number" in ddl
    assert not any(i.unique and "cattle_number" in i.columns for i in Cattle.__table__.indexes)
    assert not any(
        isinstance(c, UniqueConstraint) and "cattle_number" in c.columns
        for c in Cattle.__table__.constraints
    )
