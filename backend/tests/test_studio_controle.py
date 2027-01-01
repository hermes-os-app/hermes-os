"""La planche de contrôle au Studio (2026-12-13, montage-video §0 bis, portes 3 et 4).

Orphée (2026-11-26) a été monté avec un trône en double et un regard vers un trône placé dans le dos : aucun outil ne
voit ces fautes, il faut une planche sous les yeux et un verdict écrit avant le montage.
"""
from __future__ import annotations

import os
import subprocess

import pytest

from backend.studio import controle, routes
from backend.studio.relecteur import ffmpeg

pytestmark = pytest.mark.skipif(not ffmpeg(), reason="ffmpeg absent")


@pytest.fixture
def racine(tmp_path, monkeypatch):
    monkeypatch.setenv("HERMES_STUDIO_GENERATIONS", str(tmp_path))
    return tmp_path


def _video(racine, rel="Studio-sans-projet/brouillons/p.mp4", images=48):
    f = racine / rel
    f.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run([ffmpeg(), "-v", "error", "-f", "lavfi", "-i", f"testsrc2=size=320x180:rate=24",
                    "-frames:v", str(images), "-pix_fmt", "yuv420p", "-y", str(f)], check=True)
    return f


def test_la_planche_couvre_tout_le_plan_et_pose_les_questions(racine):
    f = _video(racine)
    r = routes.controle_planche(str(f))
    assert r["success"], r.get("error")
    assert r["images"] == 48 and r["pas"] == 4, "douze images réparties sur toute la durée, fin comprise"
    assert os.path.isfile(r["planche"]) and r["planche"].startswith(str(racine / ".travail"))
    assert len(r["questions"]) == 8 and r["verdict"] == "absent"


def test_un_verdict_negatif_dit_ce_qui_ne_va_pas(racine):
    f = _video(racine)
    assert routes.controle_verdict({"chemin": str(f), "verdict": "refaire"})["success"] is False
    r = routes.controle_verdict({"chemin": str(f), "verdict": "refaire", "note": "trône en double"})
    assert r["success"] and r["verdict"] == "refaire"
    assert controle.lire(str(f))["note"] == "trône en double"


def test_le_montage_signale_les_plans_non_relus(racine):
    a, b = _video(racine, "Studio-sans-projet/brouillons/a.mp4"), _video(racine, "Studio-sans-projet/brouillons/b.mp4")
    controle.ecrire(str(a), "ok")
    assert controle.sans_verdict_ok([str(a), str(b)]) == [str(b)]
    controle.ecrire(str(b), "reserve", "main floue image 30")
    assert controle.sans_verdict_ok([str(a), str(b)]) == []


def test_rien_hors_des_generations(racine, tmp_path_factory):
    dehors = tmp_path_factory.mktemp("dehors") / "x.mp4"
    dehors.write_bytes(b"x")
    assert routes.controle_planche(str(dehors))["success"] is False
    assert routes.controle_verdict({"chemin": str(dehors), "verdict": "ok"})["success"] is False
