"""Un seul modèle partout, et les choix par rôle reviennent quand on l'éteint (2026-12-26)."""
import pytest

from backend.execution import reglages_executeur
from backend.factory import modeles
from backend.factory.roles import registre
from backend.runtime import modele_unique


@pytest.fixture(autouse=True)
def isole(tmp_path, monkeypatch):
    monkeypatch.setattr(modele_unique, "_fichier", lambda: tmp_path / "m.json")
    monkeypatch.setattr(modeles, "candidats", lambda: ["a", "b"])
    monkeypatch.delenv("HERMES_MISSION_MODEL", raising=False)


def _role(jarvis: bool):
    return next(r.id for r in registre().roles.values() if (r.declenchement == "jarvis") is jarvis)


def test_il_vaut_pour_les_missions_et_l_atelier_puis_s_efface():
    avant = modeles.modele_impose(_role(False))
    modele_unique.regler("a")
    assert reglages_executeur.modele_impose("general") == "a"
    assert modeles.modele_impose(_role(False)) == "a"
    modele_unique.regler("")
    assert reglages_executeur.modele_impose("general") == ""
    assert modeles.modele_impose(_role(False)) == avant


def test_jarvis_garde_les_siens():
    modele_unique.regler("a")
    assert modeles.modele_impose(_role(True)) != "a"


def test_la_variable_d_environnement_reste_prioritaire(monkeypatch):
    modele_unique.regler("a")
    monkeypatch.setenv("HERMES_MISSION_MODEL", "b")
    assert reglages_executeur.modele_impose("general") == "b"


def test_un_modele_retire_n_arrete_rien(monkeypatch):
    modele_unique.regler("a")
    monkeypatch.setattr(modeles, "candidats", lambda: ["b"])
    assert modele_unique.actif() == "" and modele_unique.vue() == {"modele": "a", "servable": False, "candidats": ["b"]}


def test_un_modele_incapable_est_refuse():
    with pytest.raises(ValueError):
        modele_unique.regler("ocr")
