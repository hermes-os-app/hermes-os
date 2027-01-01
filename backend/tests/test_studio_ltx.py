"""LTX 2.5 au Studio : le pendant de H3 pour qui n'a pas le droit de l'employer (l'opérateur, 2026-12-31)."""
from __future__ import annotations

import pytest

from backend.studio import consigne, etapes, profil_leger, reglages, workflows


@pytest.fixture(autouse=True, params=["complet", "leger"])
def _profil(request, monkeypatch):
    monkeypatch.setenv("HERMES_STUDIO_PROFIL", request.param)
    return request.param


def _pendants(g: dict) -> list:
    return [(a, v) for a, n in g.items() for v in n["inputs"].values() if isinstance(v, list) and v and isinstance(v[0], str) and v[0] not in g]


@pytest.mark.parametrize("secondes, images", [(1, 25), (5, 121), (5.04, 121), (10, 241), (20, 481)])
def test_la_duree_est_de_la_forme_8n_plus_1(secondes, images):
    assert reglages.images_ltx(secondes) == images and images % 8 == 1


@pytest.mark.parametrize("valeurs", [
    {}, {"premiere_image": "a.png"}, {"derniere_image": "b.png"}, {"voix": "v.wav"},
    {"premiere_image": "a.png", "derniere_image": "b.png", "voix": "v.wav", "secondes": 8, "fidelite": 0.7, "loras": [{"nom": "ltx/x.safetensors", "force": 0.8}]}])
def test_chaque_depart_donne_un_graphe_complet(valeurs):
    g = workflows.composer("ltx_video", "a red kite rises", **valeurs)
    assert _pendants(g) == []
    assert g["vide"]["inputs"]["length"] == reglages.images_ltx(valeurs.get("secondes", 5.04))
    assert ("depart" in g) == ("premiere_image" in valeurs)
    son = g["av"]["inputs"]["audio_latent"][0]
    assert son == ("voix_fixe" if "voix" in valeurs else "son_vide") and ("son_vide" in g) != ("voix" in valeurs)
    if "derniere_image" in valeurs:
        # L'image de fin voyage dans des images de plus : non retirées, elles s'ajoutent à la vidéo.
        assert g["decode"]["inputs"]["samples"] == ["rogne", 2] and g["av"]["inputs"]["video_latent"] == ["guide_fin", 2]
    assert g["decode"]["inputs"]["temporal_size"] == 4096
    if "loras" in valeurs:
        assert g["guidage"]["inputs"]["model"] == ["lora_0", 0] and g["depart"]["inputs"]["strength"] == 0.7


def test_le_rendu_se_coupe_en_trois_etapes():
    """Encodeur (14 Gio) et modèle (13 Gio) ensemble ne tiennent pas dans 32 Go de RAM."""
    g = workflows.composer("ltx_video", "a red kite rises", premiere_image="a.png")
    encodage = etapes.noeud_d_encodage(g)
    assert encodage == "cond" and etapes.noeud_de_decodage(g) == "separe"
    a, b, _ = etapes.separer(g, encodage, "jeton")
    assert "unet" not in a and "clip" not in b and _pendants(b) == []


def test_les_tailles_sont_des_multiples_de_32():
    for tailles in (reglages.TAILLES["ltx_video"], profil_leger.TAILLES["ltx_video"]):
        assert all(l % 32 == 0 and h % 32 == 0 for _, l, h in tailles)
    with pytest.raises(workflows.WorkflowInvalide, match="multiple de 32"):
        workflows.composer("ltx_video", "x", largeur=720, hauteur=1280)


def test_l_installation_pose_tout_ce_que_le_graphe_charge():
    from installer.studio_windows import fichiers

    poses = {f.local for _, f in fichiers(h3=False, ltx=True)}
    assert set(workflows.fichiers_requis(workflows.composer("ltx_video", "x"))) <= poses
    assert not any("minimax" in n.lower() for n in poses)
    assert not {f.local for _, f in fichiers(h3=True)} & {m.fichier for m in profil_leger.MODELES_LTX}


def test_l_europe_peut_l_installer_sans_accord_a_part():
    from backend.installation import proposition
    from types import SimpleNamespace

    e = SimpleNamespace(id="studio-ltx", impossible="", condition="", groupe="outil", conseille=False)
    licence = proposition._licence(e, "", proposition._releves())
    assert licence["nom"] == "LTX 2.5" and proposition.juger(e, licence, "FR", "personnel")[0] == "possible"


def test_le_reecrivain_suit_le_guide_de_ltx():
    g = consigne.guide("video", 5.04, "ltx_video")
    assert "LTX 2.5" in g and "about 5 seconds" in g and "<Picture" not in g
