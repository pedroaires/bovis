"""Metadata inspection tests for SQLAlchemy mappings.

These tests do not require a running PostgreSQL instance. They verify that the
ORM metadata contains every expected table, column, constraint, index, and
relationship declared in the disposable schema.
"""

from __future__ import annotations

import pytest
from sqlalchemy import ForeignKeyConstraint, UniqueConstraint
from sqlalchemy.dialects.postgresql import dialect
from sqlalchemy.schema import CreateIndex

from bovis.infrastructure.database import models


class TestSchemaMetadata:
    """The ORM metadata defines all backend-owned tables."""

    EXPECTED_TABLES = {
        "users",
        "refresh_sessions",
        "breeds",
        "cattle",
        "cattle_status_events",
        "weighings",
        "medications",
        "treatments",
        "treatment_items",
        "transactions",
        "transaction_items",
        "idempotency_records",
        "audit_events",
    }

    def test_all_expected_tables_exist(self) -> None:
        tables = set(models.metadata.tables.keys())
        missing = self.EXPECTED_TABLES - tables
        assert not missing, f"missing tables: {missing}"

    @pytest.mark.parametrize(
        ("table_name", "column_name"),
        [
            ("users", "id"),
            ("users", "email"),
            ("users", "normalized_email"),
            ("users", "display_name"),
            ("users", "password_hash"),
            ("users", "is_admin"),
            ("users", "active"),
            ("users", "version"),
            ("refresh_sessions", "user_id"),
            ("refresh_sessions", "token_hash"),
            ("refresh_sessions", "family_id"),
            ("refresh_sessions", "revoked"),
            ("refresh_sessions", "expires_at"),
            ("breeds", "name"),
            ("breeds", "display_name"),
            ("cattle", "cattle_number"),
            ("cattle", "breed_id"),
            ("cattle", "origin"),
            ("cattle", "registration_date"),
            ("cattle", "status"),
            ("cattle", "archived_at"),
            ("cattle_status_events", "cattle_id"),
            ("cattle_status_events", "previous_status"),
            ("cattle_status_events", "new_status"),
            ("cattle_status_events", "effective_date"),
            ("cattle_status_events", "actor_id"),
            ("cattle_status_events", "related_transaction_id"),
            ("weighings", "cattle_id"),
            ("weighings", "weight"),
            ("weighings", "recorded_date"),
            ("medications", "name"),
            ("medications", "active"),
            ("treatments", "cattle_id"),
            ("treatments", "administration_date"),
            ("treatment_items", "treatment_id"),
            ("treatment_items", "medication_id"),
            ("treatment_items", "dosage"),
            ("treatment_items", "unit"),
            ("transactions", "operation"),
            ("transactions", "pricing_model"),
            ("transactions", "state"),
            ("transactions", "transaction_date"),
            ("transactions", "counterparty"),
            ("transactions", "subtotal"),
            ("transactions", "adjustment"),
            ("transactions", "total"),
            ("transactions", "reversal_of_id"),
            ("transaction_items", "transaction_id"),
            ("transaction_items", "cattle_id"),
            ("transaction_items", "cattle_number"),
            ("transaction_items", "breed_name"),
            ("transaction_items", "commercial_weight"),
            ("transaction_items", "unit_price"),
            ("transaction_items", "item_value"),
            ("idempotency_records", "user_id"),
            ("idempotency_records", "operation"),
            ("idempotency_records", "key"),
            ("idempotency_records", "request_hash"),
            ("idempotency_records", "response_status"),
            ("idempotency_records", "response_body"),
            ("audit_events", "actor_id"),
            ("audit_events", "action"),
            ("audit_events", "entity_type"),
            ("audit_events", "entity_id"),
            ("audit_events", "request_id"),
            ("audit_events", "timestamp"),
            ("audit_events", "prior_state"),
            ("audit_events", "new_state"),
            ("audit_events", "reason"),
            ("audit_events", "related_transaction_id"),
        ],
    )
    def test_expected_columns_exist(self, table_name: str, column_name: str) -> None:
        table = models.metadata.tables[table_name]
        assert column_name in table.columns

    def test_cattle_has_breed_foreign_key(self) -> None:
        table = models.metadata.tables["cattle"]
        fks = [fk for fk in table.foreign_keys if fk.column.table.name == "breeds"]
        assert any(fk.parent.name == "breed_id" for fk in fks)

    def test_cattle_status_event_has_transaction_foreign_key(self) -> None:
        table = models.metadata.tables["cattle_status_events"]
        constraints = [c for c in table.constraints if isinstance(c, ForeignKeyConstraint)]
        assert any("transactions.id" in str(c) for c in constraints)

    def test_weighing_unique_cattle_date_constraint(self) -> None:
        table = models.metadata.tables["weighings"]
        unique = [c for c in table.constraints if isinstance(c, UniqueConstraint)]
        assert any(set(c.columns.keys()) == {"cattle_id", "recorded_date"} for c in unique)

    def test_transaction_reversal_is_unique(self) -> None:
        table = models.metadata.tables["transactions"]
        unique = [c for c in table.constraints if isinstance(c, UniqueConstraint)]
        assert any("reversal_of_id" in c.columns for c in unique)

    def test_idempotency_unique_user_operation_key(self) -> None:
        table = models.metadata.tables["idempotency_records"]
        unique = [c for c in table.constraints if isinstance(c, UniqueConstraint)]
        assert any(set(c.columns.keys()) == {"user_id", "operation", "key"} for c in unique)

    def test_cattle_number_lookup_is_indexed_but_not_unique(self) -> None:
        table = models.metadata.tables["cattle"]
        index = next(idx for idx in table.indexes if idx.name == "ix_cattle_number")
        assert list(index.columns.keys()) == ["cattle_number"]
        assert not index.unique
        ddl = str(CreateIndex(index).compile(dialect=dialect()))
        assert ddl == "CREATE INDEX ix_cattle_number ON cattle (cattle_number)"
        assert not any(idx.unique and "cattle_number" in idx.columns for idx in table.indexes)
        assert not any(
            isinstance(constraint, UniqueConstraint) and "cattle_number" in constraint.columns
            for constraint in table.constraints
        )

    def test_user_refresh_sessions_relationship(self) -> None:
        assert models.User.refresh_sessions.property.mapper.class_ is models.RefreshSession

    def test_cattle_relationships(self) -> None:
        assert models.Cattle.status_events.property.mapper.class_ is models.CattleStatusEvent
        assert models.Cattle.weighings.property.mapper.class_ is models.Weighing
        assert models.Cattle.treatments.property.mapper.class_ is models.Treatment

    def test_treatment_items_relationship(self) -> None:
        assert models.Treatment.items.property.mapper.class_ is models.TreatmentItem

    def test_transaction_items_relationship(self) -> None:
        assert models.Transaction.items.property.mapper.class_ is models.TransactionItem
