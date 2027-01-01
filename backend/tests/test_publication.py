"""Publier un site livré (`backend/runs/publication.py`).

Incident nommé : pour l'essai du site vitrine du 2026-10-07, le tunnel a
été monté à la main sur une copie filtrée — servir le workspace tel quel
aurait exposé `.hermes/` (l'objectif complet, le journal de l'agent) à
quiconque devinait l'URL.
"""
from __future__ import annotations

import asyncio

import pytest

from backend.runs import publication as pub


def _workspace(racine):
    (racine / ".hermes").mkdir(parents=True)
    (racine / ".hermes" / "objectif.md").write_text("secret")
    (racine / "assets" / "images").mkdir(parents=True)
    (racine / "assets" / "images" / "logo.png").write_bytes(b"\x89PNG")
    (racine / "index.html").write_text("<h1>ok</h1>")
    (racine / "css").mkdir()
    (racine / "css" / "styles.css").write_text("body{}")
    (racine / ".env").write_text("CLE=1")
    (racine / "MAQUETTE.md").write_text("notes")
    (racine / "node_modules").mkdir()
    (racine / "node_modules" / "x.js").write_text("")
    return racine


def test_la_copie_ne_garde_que_le_site(tmp_path):
    source = _workspace(tmp_path / "ws")
    copie = tmp_path / "copie"
    assert pub.copier(source, copie) == 3
    publies = sorted(str(p.relative_to(copie)) for p in copie.rglob("*") if p.is_file())
    assert publies == ["assets/images/logo.png", "css/styles.css", "index.html"]


def test_sans_index_rien_n_est_publie(tmp_path):
    (tmp_path / "ws").mkdir()
    with pytest.raises(pub.PublicationImpossible, match="index.html"):
        pub.copier(tmp_path / "ws", tmp_path / "copie")


def test_sans_cloudflared_la_raison_est_dite(tmp_path, monkeypatch):
    monkeypatch.setattr(pub.shutil, "which", lambda _: None)
    with pytest.raises(pub.PublicationImpossible, match="cloudflared"):
        asyncio.run(pub.publier("m-1", str(_workspace(tmp_path / "ws"))))


def test_l_url_du_tunnel_est_lue_et_l_arret_nettoie(tmp_path, monkeypatch):
    # Un faux cloudflared qui annonce son URL sur stderr, comme le vrai.
    faux = tmp_path / "cloudflared"
    faux.write_text("#!/bin/sh\necho 'INF |  https://essai-jade-42.trycloudflare.com  |' >&2\nsleep 30\n")
    faux.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}:{__import__('os').environ['PATH']}")
    monkeypatch.setattr(pub, "_RACINE_COPIES", tmp_path / "copies")

    async def scenario():
        etat = await pub.publier("m-1", str(_workspace(tmp_path / "ws")))
        assert etat["url"] == "https://essai-jade-42.trycloudflare.com" and etat["publiee"]
        assert (tmp_path / "copies" / "m-1" / "index.html").is_file()
        assert (await pub.arreter("m-1"))["publiee"] is False
        assert not (tmp_path / "copies" / "m-1").exists()
        assert pub.etat("m-1")["publiee"] is False

    asyncio.run(scenario())
