"""Dépôt existant : worktree, diff et fusion au clic (Factory v4, A4/E2/F4), sur de vrais dépôts git temporaires.

Incidents empêchés : la Factory qui écrit sur la branche de l'opérateur ; une fusion lancée sur conflit qui laisse le dépôt
à moitié fusionné ; le `.hermes/` de l'atelier (venv, worktrees) commité dans le dépôt de l'opérateur ; un refus motivé de
l'opérateur oublié au travail suivant.
"""
from __future__ import annotations

import subprocess

import pytest

from backend.factory import fusion, memoire


def _git(d, *a):
    return subprocess.run(["git", *a], cwd=d, capture_output=True, text=True, check=True).stdout.strip()


@pytest.fixture
def depot(tmp_path):
    d = tmp_path / "depot"
    d.mkdir()
    _git(d, "init", "-q", "-b", "main")
    _git(d, "config", "user.email", "o@x")
    _git(d, "config", "user.name", "Opérateur")
    (d / "app.py").write_text("x = 1\n")
    _git(d, "add", "-A")
    _git(d, "commit", "-q", "-m", "départ")
    return d


def test_le_travail_ecrit_sur_sa_branche_jamais_sur_celle_de_l_operateur(depot):
    etat = fusion.preparer(str(depot), "fact_abc")
    w = depot / ".hermes/worktrees/fact_abc"
    (w / "app.py").write_text("x = 2\n")
    (w / "nouveau.py").write_text("y = 1\n")
    (w / ".hermes").mkdir(exist_ok=True)
    (w / ".hermes" / "venv.txt").write_text("atelier")
    d = fusion.diff(etat, "Ajout")
    assert {f["fichier"] for f in d["fichiers"]} == {"app.py", "nouveau.py"}  # rien de .hermes
    assert (depot / "app.py").read_text() == "x = 1\n"
    assert _git(depot, "rev-parse", "--abbrev-ref", "HEAD") == "main"
    assert _git(depot, "status", "--porcelain") == ""  # le worktree ne salit pas le dépôt de l'opérateur
    assert fusion.etat_de(str(w), "fact_abc")["branche"] == "factory/fact_abc"


def test_la_fusion_au_clic_arrive_sur_la_branche_de_l_operateur_et_nettoie(depot):
    etat = fusion.preparer(str(depot), "fact_ok")
    (depot / ".hermes/worktrees/fact_ok/nouveau.py").write_text("y = 1\n")
    res = fusion.fusionner(etat, "fact_ok", "Ajout")
    assert res["fusionne"] and (depot / "nouveau.py").read_text() == "y = 1\n"
    assert not (depot / ".hermes/worktrees/fact_ok").exists()
    assert "factory/fact_ok" not in _git(depot, "branch")
    assert fusion.fusionner(etat, "fact_ok", "Ajout")["fusionne"] is False  # pas deux fois


def test_un_conflit_refuse_la_fusion_sans_rien_ecrire(depot):
    etat = fusion.preparer(str(depot), "fact_conflit")
    (depot / ".hermes/worktrees/fact_conflit/app.py").write_text("x = 'factory'\n")
    (depot / "app.py").write_text("x = 'operateur'\n")
    _git(depot, "commit", "-qam", "l'opérateur avance")
    avant = _git(depot, "rev-parse", "HEAD")
    res = fusion.fusionner(etat, "fact_conflit", "Ajout")
    assert res["fusionne"] is False and res["conflits"] == ["app.py"]
    assert _git(depot, "rev-parse", "HEAD") == avant
    assert _git(depot, "status", "--porcelain") == "" and (depot / "app.py").read_text() == "x = 'operateur'\n"


def test_la_fusion_attend_un_depot_propre_sur_la_bonne_branche(depot):
    etat = fusion.preparer(str(depot), "fact_sale")
    (depot / ".hermes/worktrees/fact_sale/b.py").write_text("b = 1\n")
    (depot / "app.py").write_text("x = 'en cours'\n")
    assert "non commitées" in fusion.fusionner(etat, "fact_sale", "t")["raison"]
    _git(depot, "checkout", "-q", "--", "app.py")
    _git(depot, "checkout", "-q", "-b", "autre")
    assert "reviens sur cette branche" in fusion.fusionner(etat, "fact_sale", "t")["raison"]


def test_un_refus_motive_devient_un_retour_prioritaire_du_projet(depot, tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "etat"))
    etat = fusion.preparer(str(depot), "fact_non")
    assert fusion.refuser(etat, "fact_non")["refuse"]
    assert "factory/fact_non" not in _git(depot, "branch")
    memoire.noter_retour("proj", "fact_non", "Refonte", "garde les noms de fonctions existants")
    texte = memoire.connaissances({"id": "fact_suivant", "projet_id": "proj"})
    assert texte.startswith("Retours de l'opérateur sur ce projet (ils priment")
    assert "garde les noms de fonctions existants" in texte
    assert memoire.connaissances({"id": "x", "projet_id": "autre"}) == ""


def test_un_projet_neuf_n_est_pas_un_depot_existant(tmp_path):
    assert fusion.est_depot_existant(str(tmp_path)) is False
    _git(tmp_path, "init", "-q")
    assert fusion.est_depot_existant(str(tmp_path)) is False  # sans commit, pas d'histoire à protéger
