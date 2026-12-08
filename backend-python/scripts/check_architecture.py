#!/usr/bin/env python3
"""Static architecture check for backend-python package boundaries.

Enforces the dependency rules decided in the ADRs:

- The ``domain`` package must not import FastAPI or SQLAlchemy.
- The ``application`` package must not import HTTP or database infrastructure.
- ``infrastructure`` and ``api`` packages may import their respective
  dependencies.

The script scans Python source files, parses their import statements, and
reports any forbidden import. It exits with a non-zero status when violations
are found.
"""

from __future__ import annotations

import ast
import sys
from importlib.util import resolve_name
from pathlib import Path

DEFAULT_RULES: dict[str, tuple[str, ...]] = {
    "domain": (
        "fastapi",
        "sqlalchemy",
        "asyncpg",
        "bovis.application",
        "bovis.infrastructure",
        "bovis.api",
    ),
    "application": ("fastapi", "sqlalchemy", "asyncpg", "bovis.infrastructure", "bovis.api"),
}


def _package_for(path: Path, root: Path) -> str | None:
    """Return the first matching rule package for a source file."""
    relative = path.relative_to(root)
    parts = relative.parts
    if not parts:
        return None
    first = parts[0]
    return first if first in DEFAULT_RULES else None


def _forbidden_imports(
    source: str, forbidden: tuple[str, ...], *, package: str = "bovis"
) -> list[str]:
    """Parse *source* and return any top-level imports from forbidden modules."""
    violations: list[str] = []
    try:
        tree = ast.parse(source)
    except SyntaxError as exc:
        return [f"syntax error: {exc}"]

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                name = alias.name
                for prefix in forbidden:
                    if name == prefix or name.startswith(f"{prefix}."):
                        violations.append(name)
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            if node.level:
                try:
                    module = resolve_name("." * node.level + module, package)
                except ImportError:
                    violations.append("relative import outside package")
                    continue
            names = [module, *(f"{module}.{alias.name}" for alias in node.names)]
            for prefix in forbidden:
                if any(name == prefix or name.startswith(f"{prefix}.") for name in names):
                    violations.append(module)
    return violations


def check_package(root: Path, rules: dict[str, tuple[str, ...]] | None = None) -> list[str]:
    """Scan *root* for violations and return human-readable report lines."""
    rules = rules or DEFAULT_RULES
    if (root / "bovis").is_dir():
        root = root / "bovis"
    reports: list[str] = []
    for path in sorted(root.rglob("*.py")):
        package = _package_for(path, root)
        if package is None:
            continue
        forbidden = rules[package]
        source = path.read_text(encoding="utf-8")
        package_name = ".".join(("bovis", *path.relative_to(root).parts[:-1]))
        violations = _forbidden_imports(source, forbidden, package=package_name)
        for violation in violations:
            reports.append(f"{path.relative_to(root)}: forbidden import '{violation}' in {package}")
    return reports


def main(argv: list[str] | None = None) -> int:
    """Entry point for the architecture check script."""
    argv = argv if argv is not None else sys.argv[1:]
    if len(argv) != 1:
        print("Usage: check_architecture.py <src-root>", file=sys.stderr)
        return 2

    root = Path(argv[0]).resolve()
    if not root.is_dir():
        print(f"Not a directory: {root}", file=sys.stderr)
        return 2

    reports = check_package(root)
    if reports:
        print("Architecture violations found:")
        for line in reports:
            print(f"  {line}")
        return 1

    print("Architecture check passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
