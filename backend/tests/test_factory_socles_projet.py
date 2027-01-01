"""Les socles de projet vérifiés (proposition 8 du 2026-11-11).

m4 (API FastAPI de notes avec comptes) a échoué trois fois sur sa tâche de fondation au banc du 2026-11-07 (v3p, v3q, v3r) :
`create_app`, base SQLite, dépendances, authentification, « aucun fichier modifié ». Un socle se pose déjà vert ; il ne vaut
que s'il l'est vraiment, que s'il n'écrase rien, et que si le planificateur l'a nommé.
"""
from __future__ import annotations

import asyncio
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from backend.factory import consignes, socles_projet
from backend.tests.test_factory_v3 import ROUGE, TESTS, _a_vide, _neuf
from backend.tests.test_software_factory import FauxExecuteur, _orch, _travail, store  # noqa: F401


def _copie(socle_id: str, tmp_path: Path) -> Path:
    ws = tmp_path / socle_id
    ws.mkdir()
    socles_projet.poser(socle_id, str(ws))
    return ws


def test_le_socle_d_api_est_vert_tel_qu_il_est_pose(tmp_path):
    ws = _copie("api_fastapi", tmp_path)
    r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-p", "no:randomly", "tests"],
                       cwd=ws, capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stdout[-2000:] + r.stderr[-2000:]
    assert "5 passed" in r.stdout


def test_le_socle_node_est_vert_tel_qu_il_est_pose(tmp_path):
    node = shutil.which("node")
    assert node, "node est requis par le socle module_node et par les tests d'acceptation JavaScript"
    r = subprocess.run([node, "--test"], cwd=_copie("module_node", tmp_path), capture_output=True, text=True, timeout=60)
    assert r.returncode == 0 and "# pass 1" in r.stdout.replace("ℹ", "#"), r.stdout[-2000:]


def test_le_socle_statique_est_une_page_accessible(tmp_path):
    html = (_copie("site_statique", tmp_path) / "index.html").read_text(encoding="utf-8")
    for attendu in ('lang="fr"', 'name="viewport"', "<main", "<h1>", 'href="styles.css"'):
        assert attendu in html


def test_un_socle_n_ecrase_jamais_et_ne_copie_aucun_cache(tmp_path):
    ws = tmp_path / "ws"
    (ws / "app").mkdir(parents=True)
    (ws / "app" / "main.py").write_text("# le mien\n", encoding="utf-8")
    crees = socles_projet.poser("api_fastapi", str(ws))
    assert "app/main.py" not in crees and (ws / "app" / "main.py").read_text(encoding="utf-8") == "# le mien\n"
    assert "app/db.py" in crees and not [c for c in crees if "__pycache__" in c or c.endswith(".db")]
    with pytest.raises(KeyError):
        socles_projet.poser("inconnu", str(ws))


def test_le_catalogue_va_au_planificateur_d_un_projet_neuf_seulement():
    neuf = consignes.consigne("MISSION_PLANNING", neuf=True)
    assert "api_fastapi" in neuf and '"socle"' in neuf
    assert "api_fastapi" not in consignes.consigne("MISSION_PLANNING", neuf=False)
    assert "api_fastapi" not in consignes.consigne("SPEC_WRITER", neuf=True)
    assert consignes.lire_socle('```json\n{"socle": "api_fastapi", "taches": []}\n```') == "api_fastapi"
    assert consignes.lire_socle('{"socle": "rails", "taches": []}') == ""
    assert consignes.lire_socle('{"taches": []}') == ""


PLAN_AVEC_SOCLE = ('```json\n{"socle": "api_fastapi", "taches": [{"id": "t1", "titre": "Notes", "objectif": "notes", '
                   '"depend_de": [], "livrables": ["app/notes.py"], "validation": "pytest"}]}\n```')


def test_le_socle_nomme_est_pose_apres_les_tests_rouges_et_avant_la_construction(store, tmp_path):
    vu_par_le_constructeur = []

    class Executeur(FauxExecuteur):
        async def executer(self, d):
            if d.role.id == "FACTORY_BUILDER":
                vu_par_le_constructeur.append((Path(d.workspace) / "app" / "db.py").is_file())
            return await super().executer(d)

    joues = []

    def tester(workspace, *a):
        joues.append((Path(workspace) / "app").exists())
        return ROUGE

    ex = Executeur({"MISSION_PLANNING": [PLAN_AVEC_SOCLE], "TEST_DESIGNER": [TESTS]})
    t = _travail(store, _neuf(tmp_path), titre="API de notes", demande="Construis une API FastAPI de notes avec comptes.")
    fin = asyncio.run(_orch(store, ex, tester_acceptation=tester).derouler(t["id"]))
    assert joues and joues[0] is False  # les tests rouges d'abord, sur le projet encore vide
    assert _a_vide(store, fin["id"])["rouges"] == 1
    assert vu_par_le_constructeur and vu_par_le_constructeur[0] is True
    pose = (store.lire(fin["id"])["changements"] or {})["socle"]
    assert pose["id"] == "api_fastapi" and "app/main.py" in pose["pose"]
