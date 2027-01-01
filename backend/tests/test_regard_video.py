"""Regarder une vidéo (2026-12-27) : des images fixes horodatées, un refus dit en clair, jamais un fichier hors des dossiers ouverts."""
import asyncio
import base64
import shutil
import subprocess
import types

import pytest

from backend.applications import regard_video as R
from backend.applications.service import ApplicationRefusee

pytestmark = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg absent")


@pytest.fixture()
def video(tmp_path):
    f = tmp_path / "v.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=duration=3:size=160x90:rate=12", str(f)], check=True)
    return f


@pytest.fixture()
def oeil(monkeypatch):
    vus = {}

    class Eyes:
        async def analyze(self, images, *, prompt, context):
            vus.update(images=images, prompt=prompt)

            async def flux():
                yield "à 1,1 s, une mire"
            return types.SimpleNamespace(model="oeil"), flux()
    monkeypatch.setattr("backend.core.agent_registry.get_agent_registry", lambda: types.SimpleNamespace(get=lambda n: Eyes()))
    monkeypatch.setattr("backend.mcp_server.server._hors_du_tour", lambda lire: lire())
    return vus


def test_le_modele_voit_une_planche_et_la_reponse_dit_ce_qu_elle_ignore(video, oeil, monkeypatch):
    monkeypatch.setattr(R, "_lisible", lambda c: video)
    r = asyncio.run(R.regarder(str(video), "Que voit-on ?"))
    assert r["reponse"].startswith("à 1,1 s") and "ni le son" in r["limite"] and r["duree_s"] == 3.0
    assert base64.b64decode(oeil["images"][0])[:2] == b"\xff\xd8" and "Que voit-on ?" in oeil["prompt"]


def test_un_fichier_qui_n_est_pas_une_video_se_refuse_en_clair(tmp_path, oeil, monkeypatch):
    f = tmp_path / "v.mp4"
    f.write_text("pas une vidéo")
    monkeypatch.setattr(R, "_lisible", lambda c: f)
    with pytest.raises(ApplicationRefusee, match="pas une vidéo"):
        asyncio.run(R.regarder(str(f)))
    assert oeil == {}


def test_hors_des_dossiers_ouverts_rien_n_est_lu(video, oeil):
    with pytest.raises(ApplicationRefusee, match="n'est pas ouvert"):
        asyncio.run(R.regarder(str(video)))
    assert oeil == {}
