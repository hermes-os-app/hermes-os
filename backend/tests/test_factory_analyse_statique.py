"""L'analyse statique passe avant les revues (2026-11-11).

m9 du 2026-11-07 : 841 s de revue de sécurité à chercher à la main ce qu'un outil lit en une seconde.
"""
from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from backend.factory import analyse_statique
from backend.tests.test_factory_v3 import ROUGE, TESTS, VERT, _neuf, _spec, _testeur  # noqa: F401
from backend.tests.test_software_factory import FauxExecuteur, VERIF_OK, _orch, _travail, store  # noqa: F401

FAUTIF = ('import pickle\n\n\ndef total(lignes):\n    return somme + len(lignes)\n\n\n'
          'def chercher(cur, nom):\n    cur.execute("select * from t where nom = \'%s\'" % nom)\n    return eval(nom)\n')
PROPRE = "def add(a, b):\n    return a + b\n"


def _ecrire(ws: Path, **fichiers: str) -> list[str]:
    for nom, contenu in fichiers.items():
        f = ws / nom.replace("__", "/")
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(contenu)
    return [n.replace("__", "/") for n in fichiers]


def test_un_nom_indefini_et_une_requete_concatenee_sont_des_constats_exacts(tmp_path):
    mesure = analyse_statique.analyser(str(tmp_path), _ecrire(tmp_path, **{"app__db.py": FAUTIF}))
    assert mesure["ran"] and mesure["outil"] == "ruff"
    assert [(c["fichier"], c["ligne"], c["regle"]) for c in mesure["bugs"]] == [("app/db.py", 5, "F821")]
    assert {c["regle"] for c in mesure["securite"]} == {"S608", "S307"}
    lu = analyse_statique.texte(mesure)
    assert "app/db.py:5 [F821]" in lu and "exacts" in lu and "Sécurité" in lu


def test_un_code_propre_dit_au_relecteur_de_ne_pas_chercher_a_la_main(tmp_path):
    mesure = analyse_statique.analyser(str(tmp_path), _ecrire(tmp_path, **{"add.py": PROPRE}))
    assert mesure["ran"] and not mesure["bugs"] and not mesure["securite"]
    assert "Ne les recherche pas à la main" in analyse_statique.texte(mesure)


def test_une_erreur_de_syntaxe_est_un_defaut_pas_une_panne(tmp_path):
    mesure = analyse_statique.analyser(str(tmp_path), _ecrire(tmp_path, **{"casse.py": "def f(:\n    pass\n"}))
    assert mesure["ran"] and mesure["bugs"] and mesure["bugs"][0]["fichier"] == "casse.py"


def test_les_tests_du_projet_ne_remplissent_pas_la_liste_de_securite(tmp_path):
    """Un test fabrique des mots de passe et des requêtes exprès : y chercher une faille noie les vraies."""
    chemins = _ecrire(tmp_path, **{"tests__test_db.py": FAUTIF, "test_x.py": FAUTIF, "conftest.py": FAUTIF})
    mesure = analyse_statique.analyser(str(tmp_path), chemins)
    assert mesure["securite"] == [] and len(mesure["bugs"]) == 3, "un nom indéfini reste un bug, même dans un test"


def test_sans_mesure_le_relecteur_ne_lit_pas_aucun_defaut(tmp_path, monkeypatch):
    assert analyse_statique.analyser(str(tmp_path), ["index.html", "absent.py"])["ran"] is False
    monkeypatch.setattr(analyse_statique, "_ruff", lambda: "")
    mesure = analyse_statique.analyser(str(tmp_path), _ecrire(tmp_path, **{"add.py": PROPRE}))
    assert mesure["ran"] is False and "ruff absent" in mesure["raison"]
    assert analyse_statique.texte(mesure) == "" and analyse_statique.texte(None) == ""


def test_un_ruff_qui_plante_ne_bloque_pas_le_travail(tmp_path, monkeypatch):
    monkeypatch.setattr(analyse_statique, "_ruff", lambda: "/bin/false")
    mesure = analyse_statique.analyser(str(tmp_path), _ecrire(tmp_path, **{"add.py": PROPRE}))
    assert mesure["ran"] is False or (mesure["bugs"] == [] and mesure["securite"] == [])


def _verif(*crees: str) -> dict:
    return {**VERIF_OK, "created": list(crees), "modified": [], "deleted": []}


def test_les_revues_recoivent_les_constats_dans_leurs_changements_mesures(store, tmp_path):  # noqa: F811
    ws = _neuf(tmp_path)
    ex = FauxExecuteur({"SPEC_WRITER": [_spec()], "TEST_DESIGNER": [TESTS]})
    ex.verification = _verif("app/db.py")
    t = _travail(store, ws, titre="Script d'addition", demande="Écris un script en ligne de commande add.py qui additionne.")

    # Le constructeur est une doublure : son fichier est posé au moment où Hermes OS mesure le workspace.
    asyncio.run(_orch(store, ex, tester_acceptation=_testeur(ROUGE, VERT),
                      mesurer_cumul=lambda c: (_ecrire(ws, **{"app__db.py": FAUTIF}), ex.verification)[1]).derouler(t["id"]))
    revue = next(d for d in ex.appels if d.role.id == "CODE_REVIEW")
    assert "app/db.py:5 [F821]" in revue.prompt and "analyse statique" in revue.prompt
    # Un motif de faille prouvé garde la revue de sécurité, même tests verts.
    assert "SECURITY_REVIEW" in ex.roles()
    assert store.lire(t["id"])["changements"]["analyse_statique"]["ran"] is True
