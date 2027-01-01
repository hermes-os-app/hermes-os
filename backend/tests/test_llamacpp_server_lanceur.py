"""Un profil peut être servi par un autre moteur que `llama-server` (2026-11-12).

Qwen3.8-Flash-Next Gyro-S ne se charge dans aucun llama.cpp officiel (`invalid ggml type 146`). Le fork qui le lit
plafonne à 7 tok/s sur la RX 6800 ; le moteur Strata, qui garde sur la carte les experts les plus utilisés, en donne 33.
Hermes OS le sert donc par un **lanceur** : un script appelé `lanceur PORT FENETRE`, qui répond comme llama-server sur
`/health` et `/v1`. Ces tests tiennent les deux pièges rencontrés en le branchant :

* les drapeaux de llama-server (`-m`, `-ngl`, `--cache-ram`, ceux de l'échantillonnage) ne doivent jamais lui arriver ;
* le serveur de Strata répond 200 sur `/health` dès que son port écoute, avec `loaded: false` : le prendre pour prêt
  faisait partir le premier tour sur un moteur absent.

Même procédé que `test_llamacpp_server_load_time.py` : un faux lanceur réel, lancé par le vrai `_start_locked`.
"""
from __future__ import annotations

import json
import socket
import stat
import sys
from pathlib import Path

import pytest

from backend.runtime import llamacpp_catalog
from backend.runtime.llamacpp_catalog import LlamaCppCatalogError, LlamaCppProfile
from backend.runtime.llamacpp_server import LlamaServerManager

_FAUX_LANCEUR = f"""#!{sys.executable}
import json, sys, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

port, temoin = int(sys.argv[1]), sys.argv[0] + ".argv"
open(temoin, "w").write(json.dumps(sys.argv[1:]))
debut = time.monotonic()

class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        # Comme Strata : 200 tout de suite, `loaded` seulement une fois le moteur chargé (ici 2 s).
        corps = json.dumps({{"status": "ok", "loaded": time.monotonic() - debut > 2.0}}).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(corps)))
        self.end_headers()
        self.wfile.write(corps)
    def log_message(self, *a):
        pass

ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()
"""


def _port_libre() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def lanceur(tmp_path: Path) -> Path:
    script = tmp_path / "faux-lanceur"
    script.write_text(_FAUX_LANCEUR, encoding="utf-8")
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    return script


def _profil(lanceur: Path) -> LlamaCppProfile:
    return LlamaCppProfile(
        tag="gyro-essai", model_path="/fake.gguf", ctk="int8", ctv="int8", context=262144,
        extra_args=("--temp", "1.0", "--top-p", "0.95"), lanceur=str(lanceur),
    )


@pytest.mark.asyncio
async def test_le_lanceur_ne_recoit_que_le_port_et_la_fenetre(lanceur: Path):
    port = _port_libre()
    gestion = LlamaServerManager(binary="/no/such/llama-server", host="127.0.0.1", port=port, startup_timeout=15.0)
    try:
        await gestion.ensure(_profil(lanceur))
        recu = json.loads(Path(str(lanceur) + ".argv").read_text())
        assert recu == [str(port), "262144"]
    finally:
        await gestion.stop()


@pytest.mark.asyncio
async def test_un_serveur_qui_ecoute_sans_modele_charge_n_est_pas_pret(lanceur: Path):
    gestion = LlamaServerManager(binary="/no/such/llama-server", host="127.0.0.1", port=_port_libre(), startup_timeout=15.0)
    try:
        await gestion.ensure(_profil(lanceur))
        # Le faux lanceur écoute en quelques dizaines de millisecondes et ne se dit chargé qu'après 2 s.
        assert gestion.last_load_time_s is not None and gestion.last_load_time_s >= 2.0
    finally:
        await gestion.stop()


def test_un_lanceur_absent_est_une_erreur_de_catalogue(tmp_path: Path):
    with pytest.raises(LlamaCppCatalogError, match="lanceur absent"):
        llamacpp_catalog._lanceur("gyro-essai", {"lanceur": str(tmp_path / "pas-la.sh")})


def test_un_lanceur_relatif_se_lit_depuis_la_racine_du_depot():
    assert llamacpp_catalog._lanceur("x", {"lanceur": "packaging/omarchy/build-llama-fa.sh"}).endswith(
        "packaging/omarchy/build-llama-fa.sh")
    assert llamacpp_catalog._lanceur("x", {}) is None


@pytest.mark.asyncio
@pytest.mark.parametrize("par_un_lanceur", [False, True])
async def test_un_modele_au_repos_ne_prend_plus_la_carte_aux_autres(lanceur: Path, monkeypatch, par_un_lanceur: bool):
    """2026-12-25 : Omni et LFM3, chargés et muets, tenaient la carte à 99 % ; Jarvis lisait deux fois moins vite. Une file
    par `llama-server` règle le cas ; Strata, déjà silencieux au repos, garde son environnement mesuré."""
    from dataclasses import replace

    from backend.runtime import llamacpp_server

    vus: list[dict] = []

    class Arret(Exception):
        pass

    def popen(_argv, **options):
        vus.append(options["env"])
        raise Arret

    monkeypatch.delenv("GPU_MAX_HW_QUEUES", raising=False)
    async def port_libre(_self):  # cherche un occupant du port par `subprocess`, elle aussi
        return None

    monkeypatch.setattr(LlamaServerManager, "_kill_foreign_squatter", port_libre)
    monkeypatch.setattr(llamacpp_server.subprocess, "Popen", popen)
    profil = _profil(lanceur)
    if not par_un_lanceur:
        profil = replace(profil, lanceur=None, ctk="q8_0", ctv="q8_0")
    gestion = LlamaServerManager(binary="/no/such/llama-server", host="127.0.0.1", port=_port_libre(), startup_timeout=1.0)
    with pytest.raises(Arret):
        await gestion.ensure(profil)
    assert vus[0].get("GPU_MAX_HW_QUEUES") == (None if par_un_lanceur else "1")
    assert vus[0]["HSA_ENABLE_SDMA"] == "0"
