"""Reject known legacy vocabulary in backend source, documents, and contracts.

This is a regression check, not a general-purpose language detector. English
homographs are explicitly allowed; negative-test fixtures are not scanned.
"""

from __future__ import annotations

import re
from pathlib import Path

LEGACY_TERMS = frozenset(
    [
        "boi",
        "bois",
        "lote",
        "lotes",
        "raca",
        "racas",
        "raça",
        "raças",
        "pesagem",
        "pesagens",
        "medicacao",
        "medicacoes",
        "medicação",
        "medicações",
        "usuario",
        "usuarios",
        "usuário",
        "usuários",
        "compra",
        "compras",
        "venda",
        "vendas",
        "tratamento",
        "tratamentos",
        "peso",
        "pesos",
        "nome",
        "nomes",
        "descricao",
        "descrição",
        "estado",
        "ativo",
        "cadastra",
        "edita",
        "deleta",
        "lista",
        "data",
    ]
)
ALLOWLIST = frozenset({"data"})  # Also a normal English word.
WORDS = re.compile(r"[A-Z]?[a-zà-ÿ]+|[A-Z]+(?=[A-Z][a-z]|[^A-Za-zà-ÿ]|$)", re.UNICODE)


def violations(text: str) -> set[str]:
    return {
        word.lower() for word in WORDS.findall(text) if word.lower() in LEGACY_TERMS - ALLOWLIST
    }


def check_backend(root: Path) -> list[str]:
    paths = [root / "README.md", root / ".env.example", root / "pyproject.toml"]
    for directory in ("src", "docs"):
        paths.extend(
            path
            for path in (root / directory).rglob("*")
            if path.suffix in {".py", ".md", ".json"} and "__pycache__" not in path.parts
        )
    return [
        f"{path.relative_to(root)}: {', '.join(sorted(found))}"
        for path in sorted(paths)
        if path.is_file() and (found := violations(path.read_text()))
    ]


if __name__ == "__main__":
    findings = check_backend(Path(__file__).resolve().parents[1])
    print("\n".join(findings) if findings else "English terminology check passed.")
    raise SystemExit(bool(findings))
