"""Un modèle accélérateur livré dans un fichier à part (`brouillon:` au catalogue, 2026-12-24).

Le DFlash de Muse Glimmer n'est pas dans son GGUF, contrairement aux têtes MTP servies jusque-là. Glissé dans `extra_args`,
il aurait marché, mais « Stockage » l'aurait proposé au tri comme un modèle de 1,8 Gio que rien n'utilise.
"""
from __future__ import annotations

import dataclasses
import json
import socket
import stat
import sys
from pathlib import Path

import pytest

from backend.runtime import llamacpp_catalog
from backend.runtime.llamacpp_catalog import LlamaCppCatalogError, resolve_profile
from backend.runtime.llamacpp_server import LlamaServerManager
from backend.stockage import inventaire

_FAUX_SERVEUR = f"""#!{sys.executable}
import json, os, sys
from http.server import BaseHTTPRequestHandler, HTTPServer
open(sys.argv[0] + ".argv", "w").write(json.dumps(sys.argv[1:]))
open(sys.argv[0] + ".gemm", "w").write(os.environ.get("HERMES_LECTURE_GEMM", ""))
class H(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200); self.send_header("Content-Length", "15"); self.end_headers(); self.wfile.write(b'{{"status":"ok"}}')
    def log_message(self, *a): pass
HTTPServer(("127.0.0.1", int(sys.argv[sys.argv.index("--port") + 1])), H).serve_forever()
"""


@pytest.fixture
def catalogue(tmp_path: Path, monkeypatch) -> Path:
    (tmp_path / "gros.gguf").write_bytes(b"GGUF")
    (tmp_path / "petit.gguf").write_bytes(b"GGUF")
    entree = {"gguf_dir": str(tmp_path), "gguf": "gros.gguf", "brouillon": "petit.gguf", "context": 4096, "context_max": 4096, "lecture_gemm": 32}
    monkeypatch.setattr(llamacpp_catalog, "load_models_config", lambda: {"llamacpp": {"essai-brouillon": entree}}, raising=False)
    monkeypatch.setattr("backend.core.config.load_models_config", lambda: {"llamacpp": {"essai-brouillon": entree}})
    return tmp_path


@pytest.mark.asyncio
async def test_le_serveur_recoit_le_modele_accelerateur(catalogue: Path):
    faux = catalogue / "faux-llama-server"
    faux.write_text(_FAUX_SERVEUR, encoding="utf-8")
    faux.chmod(faux.stat().st_mode | stat.S_IEXEC)
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    gestion = LlamaServerManager(binary=str(faux), host="127.0.0.1", port=port, startup_timeout=15.0)
    try:
        await gestion.ensure(resolve_profile("essai-brouillon", None))
        recu = json.loads(Path(str(faux) + ".argv").read_text())
    finally:
        await gestion.stop()
    assert recu[recu.index("-md") + 1] == str(catalogue / "petit.gguf")
    assert recu[recu.index("-ngld") + 1] == "999", "sans quoi llama-server décide seul combien de couches vont sur la carte"


def test_un_accelerateur_absent_se_dit_avant_le_chargement(catalogue: Path):
    (catalogue / "petit.gguf").unlink()
    with pytest.raises(LlamaCppCatalogError, match="petit.gguf"):
        resolve_profile("essai-brouillon", None)


def test_le_tri_du_disque_sait_que_l_accelerateur_sert(catalogue: Path):
    assert str((catalogue / "petit.gguf").resolve()) in inventaire._fichiers_par_etiquette()["essai-brouillon"]


@pytest.mark.asyncio
@pytest.mark.parametrize("reglage, attendu", [(32, "32"), (None, "")])
async def test_la_lecture_par_rocblas_ne_s_active_que_pour_le_modele_qui_la_demande(catalogue: Path, reglage, attendu):
    """Posée pour tous, elle prendrait 0,5 Gio de plus à des modèles déjà à la limite de la carte."""
    faux = catalogue / "faux-llama-server"
    faux.write_text(_FAUX_SERVEUR, encoding="utf-8")
    faux.chmod(faux.stat().st_mode | stat.S_IEXEC)
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    gestion = LlamaServerManager(binary=str(faux), host="127.0.0.1", port=port, startup_timeout=15.0)
    try:
        await gestion.ensure(dataclasses.replace(resolve_profile("essai-brouillon", None), lecture_gemm=reglage))
        recu = Path(str(faux) + ".gemm").read_text()
    finally:
        await gestion.stop()
    assert recu == attendu


def test_le_correctif_de_lecture_epargne_la_matrice_de_sortie():
    """Dépliée en 16 bits, la matrice de sortie de Muse Glimmer demandait 2,5 Gio d'un coup : le serveur s'arrêtait à la
    première réédition (2026-12-24), alors que `llama-bench`, qui ne lit jamais la sortie par lots, passait."""
    correctif = (Path(__file__).resolve().parents[2] / "packaging/omarchy/llama-lecture-gemm.patch").read_text()
    assert "GGML_TYPE_IQ3_S" in correctif and "GGML_TYPE_IQ4_XS" not in correctif
