"""Les mots de passe des comptes reliés sont chiffrés, et rien ne se perd en route (2026-12-31)."""
from __future__ import annotations

import json

import pytest

from backend.quotidien import connexions as C
from backend.security import coffre

ACCES = {"courriels": {"hote": "imap.exemple.test", "mot_de_passe": "secret-de-la-boite"}}


@pytest.fixture
def fichier(tmp_path, monkeypatch):
    f = tmp_path / "connexions.json"
    monkeypatch.setattr(C, "_fichier", lambda: f)
    return f


@pytest.fixture
def trousseau(monkeypatch):
    garde: dict[str, str] = {}

    def faux(geste, *args, entree=""):
        if geste == "store":
            garde["cle"] = entree
            return ""
        return garde.get("cle")

    monkeypatch.setattr(coffre, "_secret_tool", faux)
    return garde


def test_le_mot_de_passe_ne_se_lit_plus_sur_le_disque(fichier, trousseau):
    C.ecrire("courriels", ACCES["courriels"])
    assert "secret-de-la-boite" not in fichier.read_text() and "imap" not in fichier.read_text()
    assert trousseau["cle"] not in fichier.read_text()
    coffre._cle = None  # après un redémarrage
    assert C.lire("courriels") == ACCES["courriels"]


def test_l_ancien_fichier_est_chiffre_au_demarrage(fichier, trousseau):
    fichier.write_text(json.dumps(ACCES))
    assert C.chiffrer_l_ancien() and not C.chiffrer_l_ancien()
    assert "secret-de-la-boite" not in fichier.read_text() and C.lire("courriels") == ACCES["courriels"]
    assert fichier.stat().st_mode & 0o077 == 0


def test_sans_trousseau_tout_marche_comme_avant(fichier):
    fichier.write_text(json.dumps(ACCES))
    assert not C.chiffrer_l_ancien() and C.lire("courriels") == ACCES["courriels"]
    C.ecrire("maison", {"jeton": "x"})
    assert C.lire("maison") == {"jeton": "x"} and C.lire("courriels") == ACCES["courriels"]


def test_un_trousseau_qui_ne_garde_rien_ne_fait_rien_perdre(fichier, monkeypatch):
    monkeypatch.setattr(coffre, "_secret_tool", lambda geste, *a, entree="": "" if geste == "store" else None)
    fichier.write_text(json.dumps(ACCES))
    assert not C.chiffrer_l_ancien() and json.loads(fichier.read_text()) == ACCES


def test_trousseau_ferme_les_autres_acces_ne_sont_pas_effaces(fichier, trousseau, monkeypatch):
    C.ecrire("courriels", ACCES["courriels"])
    avant = fichier.read_text()
    monkeypatch.setattr(coffre, "_cle", None)
    monkeypatch.setattr(coffre, "_secret_tool", lambda *a, **k: None)
    with pytest.raises(C.ConnexionRefusee, match="trousseau"):
        C.ecrire("maison", {"jeton": "x"})
    assert fichier.read_text() == avant and C.lire("courriels") == {}
