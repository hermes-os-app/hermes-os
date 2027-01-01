"""Une tâche ne réécrit pas en entier le fichier d'une autre tâche.

Incident nommé : mission Pong du 2026-10-08. Le manifeste attribuait
`MainActivity.kt` et `PongView.kt` à d'autres tâches et le disait dans le
prompt ; la tâche PongGame les a réécrits de mémoire, rendus à leur version
d'origine, effaçant une correction faite quatre minutes plus tôt.
"""
from __future__ import annotations

import asyncio
import importlib.util
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest


def _garde():
    spec = importlib.util.spec_from_file_location("garde_workspace", Path("config/hooks/garde_workspace.py"))
    module = importlib.util.module_from_spec(spec)
    sys.modules["garde_workspace"] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def ws(tmp_path):
    (tmp_path / ".hermes").mkdir()
    (tmp_path / "app").mkdir()
    (tmp_path / "app" / "MainActivity.kt").write_text("class MainActivity")
    (tmp_path / ".hermes" / "perimetre.txt").write_text(
        "# commentaire\napp/MainActivity.kt\tCorriger MainActivity pour le plein écran\n"
        "README.md\tÉcrire le README de livraison\n", encoding="utf-8")
    return tmp_path


def _ecrire(outil, chemin):
    return {"tool_name": outil, "tool_input": {"path": chemin, "content": "x", "old_string": "a", "new_string": "b"}}


def test_reecrire_en_entier_le_fichier_d_une_autre_tache_est_refuse(ws):
    refus = _garde().verdict(_ecrire("write_file", "app/MainActivity.kt"), str(ws))
    assert refus["action"] == "block"
    assert "Corriger MainActivity" in refus["message"] and "patch" in refus["message"]


def test_un_chemin_absolu_est_reconnu_aussi(ws):
    assert _garde().verdict(_ecrire("write_file", str(ws / "app" / "MainActivity.kt")), str(ws))


def test_une_modification_ciblee_reste_permise(ws):
    assert _garde().verdict(_ecrire("patch", "app/MainActivity.kt"), str(ws)) is None


def test_creer_un_fichier_encore_absent_reste_permis(ws):
    # Le livrable d'une autre tâche qui n'existe pas encore : rien à effacer.
    assert _garde().verdict(_ecrire("write_file", "README.md"), str(ws)) is None


def test_ses_propres_fichiers_et_hors_mission_rien_n_est_refuse(ws):
    garde = _garde()
    assert garde.verdict(_ecrire("write_file", "app/PongGame.kt"), str(ws)) is None
    (ws / ".hermes" / "perimetre.txt").unlink()
    assert garde.verdict(_ecrire("write_file", "app/MainActivity.kt"), str(ws)) is None


def test_le_perimetre_vient_des_autres_taches_du_manifeste(monkeypatch):
    from backend.core.bootstrap import service_registry as sr
    import backend.mission.routes as routes

    noeud = lambda i, titre, sorties: SimpleNamespace(node_id=i, title=titre, expected_outputs=sorties)
    mission = SimpleNamespace(nodes=[
        noeud("n1", "Corriger MainActivity", ["app/MainActivity.kt"]),
        noeud("n2", "Corriger PongGame", ["app/PongGame.kt", "app/Commun.kt"]),
        noeud("n3", "Ajuster PongView", ["app/PongView.kt", "app/Commun.kt"]),
    ])
    monkeypatch.setattr(routes, "get_mission_by_id", lambda _id: mission)
    perimetre = sr._perimetre_pour(SimpleNamespace(mission_id="m", node_id="n2"))
    # Un fichier que la tâche déclare aussi reste le sien.
    assert perimetre == {"app/MainActivity.kt": "Corriger MainActivity", "app/PongView.kt": "Ajuster PongView"}


def test_le_perimetre_ne_vit_que_le_temps_du_tour(tmp_path, monkeypatch):
    from backend.execution.task_executor import RealTaskExecutor
    from backend.ral.adapters.sessions_de_mission import Tour
    import backend.ral.adapters.prerequis_harnais as pre
    import backend.ral.adapters.sessions_de_mission as sess

    from backend.tests.test_harnais_dans_les_missions import _RegistreFactice

    vu_pendant = []

    class _Registre(_RegistreFactice):
        async def tour(self, cle, ws, texte, **kw):
            vu_pendant.append((Path(ws) / ".hermes" / "perimetre.txt").read_text(encoding="utf-8"))
            return await super().tour(cle, ws, texte, **kw)

    monkeypatch.setattr(pre, "verifier", lambda **_: SimpleNamespace(pret=True))
    monkeypatch.setattr(sess, "registre", lambda: _Registre(Tour(texte="fait", stop="end_turn")))
    executeur = RealTaskExecutor(chat=lambda **_: None, harnais_actif=True,
                                 perimetre_pour=lambda _t: {"app/MainActivity.kt": "Corriger MainActivity"})
    try:
        asyncio.run(executeur._par_le_harnais(
            [{"role": "user", "content": "x"}], model="m",
            runtime_ctx={"mission_id": "m", "workspace": str(tmp_path), "task_id": "t"}, task=object()))
    finally:
        executeur.close()
    assert "app/MainActivity.kt\tCorriger MainActivity" in vu_pendant[0]
    assert not (tmp_path / ".hermes" / "perimetre.txt").exists()
