"""Fake unit of work for unit tests."""

from __future__ import annotations

from bovis.application.ports import UnitOfWork


class FakeUnitOfWork(UnitOfWork):
    """In-memory unit of work that records commits, rollbacks, and lock requests."""

    def __init__(self) -> None:
        """Initialize tracking state."""
        self.committed = False
        self.rolled_back = False
        self.lock_requests: list[tuple[str, int]] = []
        self.repositories: dict[str, object] = {}

    async def commit(self) -> None:
        """Mark the unit of work as committed and propagate to repositories."""
        self.committed = True
        for repo in self.repositories.values():
            if hasattr(repo, "commit"):
                repo.commit()

    async def rollback(self) -> None:
        """Mark the unit of work as rolled back and propagate to repositories."""
        self.rolled_back = True
        for repo in self.repositories.values():
            if hasattr(repo, "rollback"):
                repo.rollback()

    def request_lock(self, resource_type: str, resource_id: int) -> None:
        """Record a lock request for later assertion."""
        self.lock_requests.append((resource_type, resource_id))

    def register_repository(self, name: str, repository: object) -> None:
        """Attach a repository to be committed/rolled back together."""
        self.repositories[name] = repository

    @property
    def lock_order(self) -> list[tuple[str, int]]:
        """Return lock requests in the order they were requested."""
        return self.lock_requests.copy()
