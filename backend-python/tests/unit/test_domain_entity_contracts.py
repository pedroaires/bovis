"""Repository contracts expose the actual domain entities, not ORM facades."""

import pytest

from bovis.application import ports
from bovis.domain.cattle import Breed, Cattle, CattleStatusEvent
from bovis.domain.identity import RefreshSession, User
from bovis.domain.treatment import Medication, Treatment, TreatmentItem
from bovis.domain.weighing import Weighing


@pytest.mark.parametrize(
    "name, entity",
    [
        ("Breed", Breed),
        ("Cattle", Cattle),
        ("CattleStatusEvent", CattleStatusEvent),
        ("User", User),
        ("RefreshSession", RefreshSession),
        ("Medication", Medication),
        ("Treatment", Treatment),
        ("TreatmentItem", TreatmentItem),
        ("Weighing", Weighing),
    ],
)
def test_ports_reference_domain_entities_without_duplicate_entity_protocols(name, entity):
    assert getattr(ports, name) is entity
    assert not getattr(entity, "_is_protocol", False)


@pytest.mark.parametrize(
    "entity",
    [Breed, Cattle, CattleStatusEvent, User, Medication, Treatment, TreatmentItem, Weighing],
)
def test_entities_do_not_own_transport_serialization(entity):
    assert not hasattr(entity, "public_dict")
    assert not hasattr(entity, "to_dict")
