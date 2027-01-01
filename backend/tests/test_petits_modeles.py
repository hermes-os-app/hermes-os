"""Les petits modèles sous Windows : réveillés par une demande, arrêtés ensuite, jamais annoncés absents du disque (2026-12-25)."""
from __future__ import annotations

import asyncio
import json
import sys
import time

import httpx
import os

import pytest

from backend.runtime import veille
from installer import a_la_demande as relais
from installer import petits_modeles as pm
from installer import windows
from installer.modeles import TelechargementRefuse
from installer.systeme import RACINE

SERVEUR = """
import http.server, sys
class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200); self.send_header("Content-Length","2"); self.end_headers(); self.wfile.write(b"ok")
    def log_message(self,*a): pass
http.server.HTTPServer(("127.0.0.1", int(sys.argv[1])), H).serve_forever()
"""


def _port() -> int:
    import socket

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test_une_demande_reveille_puis_le_silence_rend_la_memoire(tmp_path):
    present = [False]
    interne = _port()
    s = relais.Service("essai", _port(), interne, 0.2, lambda: [sys.executable, "-c", SERVEUR, str(interne)] if present[0] else None)
    etat = tmp_path / "etat.json"

    async def parcours():
        await relais.relever([s], etat)
        assert s.ecoute is None and json.loads(etat.read_text())["services"] == {}, "un port ouvert sans modèle ment au backend"
        present[0] = True
        await relais.relever([s], etat)
        assert json.loads(etat.read_text())["services"] == {str(s.port): {"tourne": False}}
        async with httpx.AsyncClient() as c:
            reponses = await asyncio.gather(*[c.get(f"http://127.0.0.1:{s.port}/x", timeout=20) for _ in range(3)])
        assert [r.text for r in reponses] == ["ok"] * 3
        pid = s.processus.pid
        await relais.relever([s], etat)
        assert s.tourne and s.processus.pid == pid
        for _ in range(50):
            await asyncio.sleep(0.1)
            await relais.relever([s], etat)
            if not s.tourne:
                break
        assert not s.tourne and s.ecoute is not None
        present[0] = False
        await relais.relever([s], etat)
        assert s.ecoute is None

    asyncio.run(parcours())


def test_un_modele_qui_ne_demarre_pas_ferme_la_demande(tmp_path):
    s = relais.Service("mort", _port(), _port(), 1, lambda: [sys.executable, "-c", "raise SystemExit(3)"])

    async def parcours():
        await relais.relever([s], tmp_path / "e.json")
        async with httpx.AsyncClient() as c:
            with pytest.raises(httpx.HTTPError):
                await c.get(f"http://127.0.0.1:{s.port}/", timeout=20)
        assert not s.tourne
        s.ecoute.close()

    asyncio.run(parcours())


def test_la_veille_de_windows_se_lit_sans_se_connecter(tmp_path, monkeypatch):
    monkeypatch.setattr(veille, "WINDOWS", True)
    monkeypatch.setattr("backend.core.etat.racine", lambda: tmp_path)
    assert not veille.a_la_demande(8095)
    f = tmp_path / "petits-services.json"
    f.write_text(json.dumps({"vu": time.time(), "services": {"8095": {"tourne": False}, "8096": {"tourne": True}}}))
    assert veille.endormi(8095) and veille.a_la_demande(8096) and not veille.endormi(8096) and not veille.a_la_demande(8099)
    f.write_text(json.dumps({"vu": time.time() - 600, "services": {"8095": {"tourne": False}}}))
    assert not veille.a_la_demande(8095), "un relais mort ne sert plus personne"


def test_les_ports_et_les_delais_sont_ceux_de_linux():
    from pathlib import Path

    par_port = {s.port: s for s in relais.services()}
    assert set(par_port) == set(veille.SOCKETS)
    for port, socket in veille.SOCKETS.items():
        texte = (RACINE / "packaging" / "omarchy" / socket.replace(".socket", "-relais.service")).read_text()
        assert f"HERMES_VEILLE_S={par_port[port].veille_s:g}" in texte
    assert {p.port for p in pm.PETITS if p.port} == set(veille.SOCKETS)
    assert Path(windows.commande_service("petits-modeles")[-1]).name == "installer.a_la_demande"


def test_chaque_fichier_est_fige():
    for p in pm.PETITS:
        if p.id == "ecoute":
            continue
        for f, _, url in pm.a_recevoir(p):
            assert url and f.octets and len(f.sha256) == 64, (p.id, f.local)


def test_decide_n_est_pret_qu_avec_ses_outils(tmp_path, monkeypatch):
    monkeypatch.setenv("HERMES_DECIDE_PYTHON", str(tmp_path / "v" / "bin" / "python"))
    monkeypatch.setenv("DECIDE_MODEL_DIR", str(tmp_path / "m"))
    decide = next(p for p in pm.PETITS if p.id == "decide")

    def recevoir(f, dossier, *, url, avancer):
        assert "/5a7adf72a23b" in url
        cible = dossier / f.local
        with cible.open("wb") as h:
            h.truncate(f.octets)
        avancer(f.octets, f.octets)

    from types import SimpleNamespace
    monkeypatch.setattr(pm.subprocess, "run", None)
    monkeypatch.setattr(pm, "outils", lambda petit, noter: (_ for _ in ()).throw(TelechargementRefuse("pip")))
    vus = []
    with pytest.raises(TelechargementRefuse):
        pm.installer(decide, lambda m: None, lambda n, t: vus.append(n / t), recevoir=recevoir)
    assert vus[-1] == 1 and vus == sorted(vus)
    assert not pm.present(decide)
    monkeypatch.undo()
    monkeypatch.setenv("HERMES_DECIDE_PYTHON", str(tmp_path / "v" / "bin" / "python"))
    (tmp_path / "v").mkdir()
    appels = []
    pm.outils(decide, lambda m: None, lancer=lambda c, **k: appels.append(c) or SimpleNamespace(returncode=0))
    assert len(appels) == 2 and (tmp_path / "v" / "pret").is_file()


def test_la_voix_s_installe_avec_son_propre_python_et_parle(monkeypatch, tmp_path):
    """2026-12-28 : Supertonic parlait dans le Python de Hermes OS ; Pocket TTS a besoin de PyTorch, donc du sien."""
    from types import SimpleNamespace

    from backend.voice import pocket_tts as pt

    monkeypatch.setenv("HERMES_MODELS_DIR", str(tmp_path / "modeles"))
    monkeypatch.setenv("HERMES_DATA_DIR", str(tmp_path / "etat"))
    monkeypatch.setattr(pm, "langue_parlee", lambda: "fr")
    parole = next(p for p in pm.PETITS if p.id == "parole")
    listes = []

    def recevoir(f, dossier, *, url, avancer):
        assert "/a7056f505a4a" in url
        (dossier / f.local).write_bytes(b"x")

    def lancer(commande, **k):
        if "-r" in commande:
            listes.append(commande[-1])
        else:
            python = pt.python_worker()
            python.parent.mkdir(parents=True)
            python.write_text("")
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(pm.subprocess, "run", lancer)
    monkeypatch.setattr(pm.outils, "__kwdefaults__", {"lancer": lancer})
    assert not pm.present(parole) and pt.voix_pretes() == []
    pm.installer(parole, lambda m: None, recevoir=recevoir)
    assert pm.present(parole) and listes[0].endswith("pocket-requirements.txt")
    assert [v["id"] for v in pt.voix_pretes()] == ["pocket/estelle", "pocket/fabieng"]
    pm.retirer(parole)
    assert pt.voix_pretes() == []


@pytest.mark.skipif(os.name == "nt", reason="la voix posée à la main vient de Linux")
def test_une_voix_deja_posee_ne_se_retelecharge_pas(monkeypatch, tmp_path):
    """2026-12-31 : la Garde disait « absente » une voix qui parlait, et proposait 1,1 Go : elle ne regardait que le dossier des modèles."""
    from backend.voice import pocket_tts as pt

    monkeypatch.setenv("HERMES_MODELS_DIR", str(tmp_path / "modeles"))
    monkeypatch.setenv("HERMES_DATA_DIR", str(tmp_path / "etat"))
    monkeypatch.setattr(pm, "langue_parlee", lambda: "fr")
    parole = next(p for p in pm.PETITS if p.id == "parole")
    for f in pm._POCKET["fr"]:
        chemin = pt.dossier_poids() / "synthese" / f[0]
        chemin.parent.mkdir(parents=True, exist_ok=True)
        chemin.write_bytes(b"x")
    assert not pm.present(parole)
    (pt.python_worker().parent.parent / "lib/python3.12/site-packages/pocket_tts-1.0.dist-info").mkdir(parents=True)
    assert pm.present(parole) and not (tmp_path / "modeles" / "PocketTTS").exists()


@pytest.mark.skipif(os.name == "nt", reason="lit les variables de Linux")
@pytest.mark.parametrize("lue, langue", [("fr_FR.UTF-8", "fr"), ("en_US.UTF-8", "en"), ("de_DE.UTF-8", "en"), ("C.UTF-8", "en"), ("", "en")])
def test_la_voix_installee_suit_la_langue_de_la_machine(monkeypatch, lue, langue):
    monkeypatch.delenv("HERMES_LANGUE", raising=False)
    monkeypatch.delenv("LC_ALL", raising=False)
    monkeypatch.delenv("LC_MESSAGES", raising=False)
    monkeypatch.setenv("LANG", lue)
    assert pm.langue_parlee() == langue
    parole = next(p for p in pm.PETITS if p.id == "parole")
    assert all(("french" if langue == "fr" else "english") in url for _, _, url in pm.a_recevoir(parole))
