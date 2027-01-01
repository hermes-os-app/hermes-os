"""Accorder depuis la notification (2026-12-26) : une clé, une demande, un téléphone, une fois ; jamais une action grave."""
import pytest
from fastapi import HTTPException

from backend.mobile import accord_direct as A


@pytest.fixture(autouse=True)
def demandes(monkeypatch):
    d = {"d1": {"status": "pending", "action_type": "cockpit_action", "description": "Abandonner un travail"},
         "cmd": {"status": "pending", "action_type": "system_command", "description": "commande: npm test", "target_path": "/tmp/projet"},
         "sudo": {"status": "pending", "action_type": "system_command", "description": "commande: sudo rm -rf /", "target_path": "/tmp/projet"},
         "fini": {"status": "approved", "action_type": "cockpit_action"}}
    monkeypatch.setattr("backend.security.porte_execution.statut_de", d.get)
    A._cles.clear()


def test_une_action_grave_ou_inconnue_n_a_pas_de_bouton():
    assert A.cle_pour("d1", "tel", "factory.annuler") and A.cle_pour("cmd", "tel")
    for demande, action in (("d1", "amelioration.installer"), ("d1", "fichiers.ecrire"), ("d1", ""), ("sudo", ""), ("fini", "factory.annuler"), ("absente", "")):
        assert A.cle_pour(demande, "tel", action) == "", (demande, action)


def test_la_cle_sert_une_fois_et_tranche_pour_tous_les_telephones(monkeypatch):
    un, deux = A.cle_pour("d1", "tel1", "factory.annuler"), A.cle_pour("d1", "tel2", "factory.annuler")
    assert A.depenser(un) == ("d1", "tel1")
    for cle in (un, deux, "inventée", ""):
        with pytest.raises(LookupError):
            A.depenser(cle)
    vieille = A.cle_pour("d1", "tel1", "factory.annuler")
    monkeypatch.setattr(A.time, "time", lambda: 9e12)
    with pytest.raises(LookupError):
        A.depenser(vieille)


async def test_un_telephone_revoque_ne_decide_plus(monkeypatch):
    from types import SimpleNamespace as S

    from backend.mobile import routes

    faits = []

    async def decider(ident, decision):
        faits.append((ident, decision.approved, decision.portee))
    monkeypatch.setattr("backend.api.routes.security.decide_approval", decider)
    monkeypatch.setattr(routes, "registre", lambda: S(obtenir=lambda i: S(actif=i == "bon", portees=("approvals",))))
    with pytest.raises(HTTPException) as refus:
        await routes.decider_depuis_la_notification({"cle": A.cle_pour("d1", "revoque", "factory.annuler"), "accorder": True})
    assert refus.value.status_code == 403 and not faits
    assert await routes.decider_depuis_la_notification({"cle": A.cle_pour("d1", "bon", "factory.annuler"), "accorder": "oui"}) == {"accorde": False}
    await routes.decider_depuis_la_notification({"cle": A.cle_pour("d1", "bon", "factory.annuler"), "accorder": True})
    assert faits == [("d1", False, "action"), ("d1", True, "action")]


def test_un_jour_nomme_avec_sa_date_garde_la_date():
    from datetime import datetime

    from backend.jarvis.dates import quand

    assert quand("rdv dentiste mardi 5 janvier a 14h30", datetime(2026, 12, 26, 14))[0] == datetime(2027, 1, 5, 14, 30)
