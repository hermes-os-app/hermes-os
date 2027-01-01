"""Agrandir une image : Kandinsky pour le détail, ReCaVSR en quatre tuiles pour aller vite (2026-12-12, validé par
l'opérateur). ReCaVSR refuse une image entière de 1536×2720 (19 Gio) ; en tuiles recollées en fondu, elle passe."""
from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

from backend.studio import workflows

NOEUDS = Path(__file__).resolve().parents[2] / "packaging" / "comfyui" / "noeuds"
PYTHON_COMFY = Path.home() / "AI" / "ComfyUI" / ".venv" / "bin" / "python"


def test_deux_moteurs_dans_le_meme_noeud_kandinsky_d_abord():
    d = workflows.DESCRIPTIONS
    assert d["kandinsky_image"]["etape"] == d["recavsr_image"]["etape"] == "image_agrandie"
    assert d["kandinsky_image"]["sortie"] == d["recavsr_image"]["sortie"] == "image"


def test_kandinsky_lit_son_modele_sous_models_de_l_installation(monkeypatch):
    monkeypatch.setenv("HERMES_COMFYUI_ROOT", "/opt/comfy")
    g = workflows.composer("kandinsky_image", "", image="cle.png", echelle="x4")
    assert g["modele"]["inputs"]["model"] == os.path.join("/opt/comfy", "models", "kandinsky", "imagesr-bf16")
    assert g["agrandir"]["inputs"]["scale"] == "x4" and g["lire"]["inputs"]["image"] == "cle.png"


def test_recavsr_agrandit_les_quatre_tuiles_a_la_meme_echelle():
    g = workflows.composer("recavsr_image", "", image="cle.png", echelle=2.5)
    assert {g[f"agrandir_{i}"]["inputs"]["scale"] for i in range(4)} == {2.5}
    assert g["recoller"]["inputs"]["source"] == ["lire", 0]
    assert g["sortie"]["inputs"]["images"] == ["recoller", 0]


def test_les_rendus_vont_dans_agrandis():
    for nom in ("kandinsky_image", "recavsr_image"):
        assert workflows.parametres(nom)["prefixe"]["defaut"] == "Studio-sans-projet/agrandis/image"


@pytest.mark.skipif(not PYTHON_COMFY.exists(), reason="pas de ComfyUI (torch) sur cette machine")
def test_le_recollage_ne_laisse_pas_de_jointure():
    """Agrandies à l'identique, les quatre tuiles recollées doivent redonner l'image agrandie d'un bloc."""
    code = f"""
import sys, types, torch
sys.modules['folder_paths'] = types.ModuleType('folder_paths')
c = types.ModuleType('comfy'); n = types.ModuleType('comfy.nested_tensor'); n.NestedTensor = object
sys.modules['comfy'] = c; sys.modules['comfy.nested_tensor'] = n
sys.path.insert(0, {str(NOEUDS)!r})
import hermes_etapes as h
img = torch.rand(1, 680, 384, 3)
up = lambda t: torch.nn.functional.interpolate(t.permute(0, 3, 1, 2), scale_factor=2, mode='bilinear').permute(0, 2, 3, 1)
tuiles = h.HermesDecouperTuiles().decouper(img, 64)
assert [tuple(t.shape[1:3]) for t in tuiles] == [(404, 256)] * 4
sortie = h.HermesRecollerTuiles().recoller(img, *[up(t) for t in tuiles], 64, 256)[0]
assert tuple(sortie.shape) == (1, 1360, 768, 3)
print(float((sortie - up(img)).abs().mean()))
"""
    r = subprocess.run([str(PYTHON_COMFY), "-c", code], capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stderr[-2000:]
    assert float(r.stdout.strip().splitlines()[-1]) < 1e-4
