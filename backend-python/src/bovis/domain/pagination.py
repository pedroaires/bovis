"""Pagination value object."""

from __future__ import annotations

from .errors import ValidationError


class Pagination:
    """Bounded pagination parameters.

    Page and size are validated to be positive integers. Requested size is
    capped at ``max_size``.
    """

    def __init__(self, page: int = 1, size: int = 20, max_size: int = 100) -> None:
        """Initialize pagination with validated, capped values."""
        if page < 1:
            raise ValidationError("page must be at least 1")
        if size < 1:
            raise ValidationError("size must be at least 1")
        if max_size < 1:
            raise ValidationError("max_size must be at least 1")

        self._page = page
        self._size = min(size, max_size)
        self._max_size = max_size

    @property
    def page(self) -> int:
        """Current page number."""
        return self._page

    @property
    def size(self) -> int:
        """Bounded page size."""
        return self._size

    @property
    def max_size(self) -> int:
        """Maximum allowed page size."""
        return self._max_size

    def __repr__(self) -> str:
        return f"Pagination(page={self.page}, size={self.size}, max_size={self.max_size})"

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, Pagination):
            return NotImplemented
        return (
            self.page == other.page and self.size == other.size and self.max_size == other.max_size
        )

    def __hash__(self) -> int:
        return hash((self.page, self.size, self.max_size))
