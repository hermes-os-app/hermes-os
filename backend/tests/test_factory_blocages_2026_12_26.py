"""Les deux causes des neuf blocages d'épuisement de l'Atelier (novembre 2026) : une revue muette, un test d'acceptation faux."""
import asyncio

import pytest

from backend.factory import modeles, strategies
from backend.factory.orchestrateur import Orchestrateur
from backend.tests.test_factory_v3 import ROUGE, TESTS, VERT, _deroule, _orch, _spec, _travail, store  # noqa: F401
from backend.tests.test_software_factory import FauxExecuteur


def test_une_revue_muette_change_de_relecteur_sans_reconstruire(store, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setattr(Orchestrateur, "_modele_de_revue", lambda self, rid: "saluki")
    monkeypatch.setattr(modeles, "repli_ressource", lambda tag, essayes=(): "tiel" if tag == "saluki" else None)
    ex = FauxExecuteur({"SPEC_WRITER": [_spec()], "CODE_REVIEW": ["je vérifie…", "je vérifie…", "VERDICT: PASS"]})
    t = _travail(store, tmp_path)
    fin = asyncio.run(_orch(store, ex).derouler(t["id"]))
    revues = [d.modele for d in ex.appels if d.role.id == "CODE_REVIEW"]
    assert revues[-1] == "tiel" and len(revues) == 3
    assert fin["raison_blocage"] != "verdict_invalide", fin["detail_blocage"]
    assert ex.roles().count("FACTORY_BUILDER") == 1


def test_sans_autre_relecteur_le_travail_se_bloque_toujours(store, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setattr("backend.factory.strategies.ESSAIS_MAX", 0)
    monkeypatch.setattr(Orchestrateur, "_modele_de_revue", lambda self, rid: "saluki")
    monkeypatch.setattr(modeles, "repli_ressource", lambda tag, essayes=(): None)
    ex = FauxExecuteur({"SPEC_WRITER": [_spec()], "CODE_REVIEW": ["je vérifie…"]})
    fin = asyncio.run(_orch(store, ex).derouler(_travail(store, tmp_path)["id"]))
    assert fin["raison_blocage"] == "verdict_invalide"


def test_deux_constructeurs_en_echec_sur_le_meme_test_l_accusent(store, tmp_path):  # noqa: F811
    sortie = "FF\n=== FAILURES ===\n______________ test_add ______________\nassert 0 == 3"
    rouge = {**ROUGE, "sortie": sortie, "output": sortie, "resume": sortie}
    ex, _ = _deroule(store, tmp_path, lambda *a: rouge)
    demandes = [d.prompt for d in ex.appels if d.role.id == "TEST_DESIGNER"]
    suspects = [p for p in demandes if "premier suspect" in p]
    assert len(suspects) == 1 and "test_add" in suspects[0], [p[-300:] for p in demandes]


@pytest.mark.parametrize("texte, noms", [
    ("____ test_a ____\nx\n___ ERROR collecting .hermes/acceptation/test_t1.py ___", {"test_a", ".hermes/acceptation/test_t1.py"}),
    ("____________________", set()), ("2 verts", set())])
def test_les_noms_des_tests_rouges_se_lisent(texte, noms):
    assert strategies.tests_rouges(texte) == noms
