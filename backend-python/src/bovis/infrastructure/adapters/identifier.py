"""Production identifier generator."""

from __future__ import annotations

import random

from bovis.application.ports import Identifier


class RandomIdentifier(Identifier):
    """Generates random positive 64-bit identifiers.

    This is a simple process-local generator suitable for a single-instance
    deployment. A database-sequence-backed identifier should be introduced
    before scaling to multiple processes.
    """

    def next_id(self) -> int:
        """Return a random positive integer identifier."""
        return random.randint(1, 2**63 - 1)


__all__ = ["RandomIdentifier"]
