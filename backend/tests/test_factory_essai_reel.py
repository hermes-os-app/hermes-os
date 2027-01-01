"""L'essai réel (Factory v4, B2) : l'app livrée est lancée, pas seulement testée en mémoire.

Incident empêché : tests verts et README cohérent, mais une route lève 500 en vrai, ou le serveur ne démarre pas avec la
commande annoncée ; jusqu'ici la porte de vérification ne lançait jamais le livrable. Preuve réelle du 2026-11-14 :
`essai-p5-api`, `GET /casse rend 500` relevé en 8 s dans le conteneur sans réseau, trace de l'exception comprise.
"""
from __future__ import annotations

import asyncio

from backend.factory import essai_reel
from backend.tests.test_factory_v3 import _spec
from backend.tests.test_software_factory import FauxExecuteur, VERIF_OK, _orch, _travail, store  # noqa: F401


def test_detecte_l_api_annoncee_par_le_readme(tmp_path):
    (tmp_path / "README.md").write_text("Lancer : uvicorn serveur.app:api --reload\n")
    plan = essai_reel.detecter(str(tmp_path))
    assert plan["genre"] == "api" and plan["cible"] == "serveur.app:api"
    assert "serveur.app:api" in plan["argv"]


def test_detecte_une_app_fastapi_sans_readme_mais_jamais_dans_les_tests(tmp_path):
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "faux.py").write_text("from fastapi import FastAPI\nleurre = FastAPI()\n")
    (tmp_path / "api").mkdir()
    (tmp_path / "api" / "__init__.py").write_text("import fastapi\napplication = fastapi.FastAPI()\n")
    assert essai_reel.detecter(str(tmp_path))["cible"] == "api:application"


def test_detecte_une_cli_et_un_projet_node(tmp_path):
    (tmp_path / "outil.py").write_text("import argparse\nif __name__ == '__main__':\n    argparse.ArgumentParser().parse_args()\n")
    assert essai_reel.detecter(str(tmp_path))["argv"][-2:] == ["outil.py", "--help"]
    (tmp_path / "package.json").write_text('{"scripts": {"start": "node server.js"}}')
    assert essai_reel.detecter(str(tmp_path))["genre"] == "node"


def test_rien_a_lancer_n_est_pas_un_defaut(tmp_path):
    (tmp_path / "index.html").write_text("<h1>x</h1>")
    res = essai_reel.essayer(str(tmp_path))
    assert res["ran"] is False and essai_reel.probleme(res) == ""


def test_une_route_en_500_devient_le_defaut_a_reparer_avec_sa_trace():
    res = {"ran": True, "genre": "api", "cible": "app.main:app", "demarrage_s": 0.5,
           "requetes": [{"methode": "GET", "chemin": "/sante", "code": 200}, {"methode": "GET", "chemin": "/casse", "code": 500}],
           "defauts": ["GET /casse rend 500"], "sortie": 'File "/workspace/app/main.py", line 8\nRuntimeError: boum'}
    assert essai_reel.resume(res) == "essai réel (api) : 2 requête(s), 1 en erreur, démarré en 0.5 s"
    pb = essai_reel.probleme(res)
    assert "GET /casse rend 500" in pb and "RuntimeError: boum" in pb


def test_la_porte_envoie_en_reparation_ce_que_l_essai_reel_casse(store, tmp_path):
    ex = FauxExecuteur({"SPEC_WRITER": [_spec()]})
    ex.verification = {**VERIF_OK, "created": ["app/main.py"]}
    t = _travail(store, tmp_path, titre="API de notes", demande="Crée une API FastAPI de notes.")
    essais = [{"ran": True, "genre": "api", "cible": "app.main:app", "requetes": [{"methode": "GET", "chemin": "/notes", "code": 500}],
               "defauts": ["GET /notes rend 500"], "sortie": "KeyError: 'notes'"},
              {"ran": True, "genre": "api", "cible": "app.main:app", "requetes": [{"methode": "GET", "chemin": "/notes", "code": 200}],
               "defauts": []}]
    asyncio.run(_orch(store, ex, essayer=lambda *a: essais.pop(0)).derouler(t["id"]))
    repare = next(d for d in ex.appels if d.role.id == "TARGETED_REPAIR")
    assert "GET /notes rend 500" in repare.prompt and "KeyError" in repare.prompt
    assert store.lire(t["id"])["changements"]["essai_reel"]["resume"].startswith("essai réel (api) : 1 requête(s), 0 en erreur")


def test_le_readme_ne_dit_que_ce_qui_a_ete_lance_et_garde_le_texte_du_constructeur(tmp_path):
    from backend.factory import readme

    (tmp_path / "requirements.txt").write_text("fastapi\n")
    (tmp_path / "test_api.py").write_text("def test_x(): pass\n")
    (tmp_path / "README.md").write_text("# Notes\n\nTexte du constructeur.\n")
    essai = {"ran": True, "genre": "api", "cible": "app.main:app",
             "requetes": [{"methode": "GET", "chemin": "/notes", "code": 200}], "defauts": []}
    assert readme.ecrire(str(tmp_path), "API", "x", essai) == "README.md"
    readme.ecrire(str(tmp_path), "API", "x", essai)  # réécrite, jamais dupliquée
    texte = (tmp_path / "README.md").read_text()
    assert texte.startswith("# Notes\n\nTexte du constructeur.")
    assert texte.count(readme.DEBUT) == 1
    assert "uvicorn app.main:app" in texte and "pip install -r requirements.txt" in texte
    assert "pytest -q" in texte and "`GET /notes` → 200" in texte


def test_sans_essai_mesure_aucun_readme_n_est_ecrit(tmp_path):
    from backend.factory import readme

    assert readme.ecrire(str(tmp_path), "x", "y", {"ran": False}) == ""
    assert not (tmp_path / "README.md").exists()


def test_m4_une_app_construite_par_une_fonction_usine_est_reconnue(tmp_path):
    """m4 du 2026-11-07 : `app = create_app()` ; l'aperçu répondait « rien à prévisualiser » sur une API qui tournait."""
    (tmp_path / "app").mkdir()
    (tmp_path / "app" / "main.py").write_text(
        "from fastapi import FastAPI\n\ndef create_app():\n    application = FastAPI()\n    return application\n\napp = create_app()\n")
    assert essai_reel.detecter(str(tmp_path))["cible"] == "app.main:app"
