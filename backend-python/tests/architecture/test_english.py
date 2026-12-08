from pathlib import Path

from scripts.check_english import check_backend, violations


def test_backend_uses_english_terms():
    assert check_backend(Path(__file__).resolve().parents[2]) == []


def test_check_detects_legacy_identifiers_in_multiple_styles():
    assert violations("listBois estado_boi Raca PESAGEM ESTADO_BOI") == {
        "bois",
        "estado",
        "boi",
        "raca",
        "pesagem",
    }
    assert violations("data cattle registration status") == set()
