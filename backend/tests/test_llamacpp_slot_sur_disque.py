"""Le slot d'un modèle survit à une bascule de modèle (proposition 6 de la Factory, 2026-11-12).

Mesuré avec le binaire servi (`experiments/slot-restauration/`) : 13 043 jetons recalculés en 24,2 s sur Tiel après chaque
rechargement, servis en 1,46 s après restauration du slot (0,22 s) ; réponse identique. Ces tests tiennent le contrat :
sauvegarde à l'arrêt, restauration au chargement du **même** profil seulement, rien pour un serveur multi-slots ni pour un
autre moteur, et un fichier illisible n'est pas reproposé.
"""
from __future__ import annotations

import dataclasses
import json
import socket
import stat
import sys
from pathlib import Path

import pytest

from backend.runtime.llamacpp_catalog import LlamaCppProfile
from backend.runtime.llamacpp_server import LlamaServerManager

_FAUX_SERVEUR = f"""#!{sys.executable}
import json, sys
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

argv = sys.argv[1:]
port = int(argv[argv.index("--port") + 1])
dossier = Path(argv[argv.index("--slot-save-path") + 1]) if "--slot-save-path" in argv else None
journal = Path(sys.argv[0] + ".journal")
with journal.open("a") as f:
    f.write(json.dumps({{"argv": argv}}) + "\\n")

class Handler(BaseHTTPRequestHandler):
    def _rendre(self, code, corps):
        b = json.dumps(corps).encode()
        self.send_response(code); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
    def do_GET(self):
        self._rendre(200, {{"status": "ok"}})
    def do_POST(self):
        action = parse_qs(urlparse(self.path).query)["action"][0]
        nom = json.loads(self.rfile.read(int(self.headers["Content-Length"])))["filename"]
        with journal.open("a") as f:
            f.write(json.dumps({{"action": action, "nom": nom}}) + "\\n")
        if action == "save":
            (dossier / nom).write_bytes(b"kv" * 100)
            self._rendre(200, {{"n_saved": 13090, "timings": {{"save_ms": 1.0}}}})
        elif (dossier / nom).read_bytes() == b"illisible":
            self._rendre(400, {{"error": "incompatible"}})
        else:
            self._rendre(200, {{"n_restored": 13090, "timings": {{"restore_ms": 1.0}}}})
    def log_message(self, *a):
        pass

ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()
"""


def _port_libre() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def faux(tmp_path: Path) -> Path:
    script = tmp_path / "faux-llama-server"
    script.write_text(_FAUX_SERVEUR, encoding="utf-8")
    script.chmod(script.stat().st_mode | stat.S_IXUSR)
    return script


def _journal(faux: Path) -> list[dict]:
    return [json.loads(x) for x in (faux.parent / (faux.name + ".journal")).read_text().splitlines()]


def _profil(tmp_path: Path, **k) -> LlamaCppProfile:
    modele = tmp_path / "m.gguf"
    modele.write_bytes(b"gguf")
    return LlamaCppProfile(**{"tag": "tiel-essai", "model_path": str(modele), "ctk": "q8_0", "ctv": "q8_0",
                              "context": 65536, **k})


@pytest.mark.asyncio
async def test_le_slot_est_sauve_a_l_arret_et_restaure_au_chargement_du_meme_profil(faux: Path, tmp_path: Path):
    slots = tmp_path / "slots"
    slots.mkdir()
    m = LlamaServerManager(binary=str(faux), port=_port_libre(), startup_timeout=20, dossier_slots=slots)
    p = _profil(tmp_path)
    try:
        await m.ensure(p)
        await m.stop()
        assert [f.name for f in slots.glob("*.bin")] == [m.nom_du_slot(p)]
        await m.ensure(p)
        autre = dataclasses.replace(p, context=131072)  # une autre fenêtre : pas le même slot
        await m.ensure(autre)
    finally:
        await m.stop()
    actions = [(e["action"], e["nom"]) for e in _journal(faux) if "action" in e]
    assert actions == [("save", m.nom_du_slot(p)), ("restore", m.nom_du_slot(p)), ("save", m.nom_du_slot(p)),
                       ("save", m.nom_du_slot(autre))]
    assert all("--slot-save-path" in e["argv"] for e in _journal(faux) if "argv" in e)
    # Un seul fichier par tag : la fenêtre précédente du même modèle ne se restaurera plus jamais.
    assert [f.name for f in slots.glob("*.bin")] == [m.nom_du_slot(autre)]


@pytest.mark.asyncio
async def test_un_slot_illisible_est_oublie(faux: Path, tmp_path: Path):
    slots = tmp_path / "slots"
    slots.mkdir()
    p = _profil(tmp_path)
    m = LlamaServerManager(binary=str(faux), port=_port_libre(), startup_timeout=20, dossier_slots=slots)
    (slots / m.nom_du_slot(p)).write_bytes(b"illisible")
    try:
        await m.ensure(p)
    finally:
        m._dossier_slots = None  # noqa: SLF001 — l'arrêt ne resauve pas : on regarde la seule restauration
        await m.stop()
    assert not (slots / m.nom_du_slot(p)).exists()


def test_ni_multi_slots_ni_autre_moteur_ni_gestionnaire_sans_dossier(tmp_path: Path):
    m = LlamaServerManager(binary="x", dossier_slots=tmp_path)
    p = _profil(tmp_path)
    assert m._slot_persistant(p)  # noqa: SLF001
    assert not m._slot_persistant(dataclasses.replace(p, slots=2))  # noqa: SLF001
    assert not m._slot_persistant(dataclasses.replace(p, lanceur="/strata"))  # noqa: SLF001
    assert not m._slot_persistant(dataclasses.replace(p, extra_args=("--no-cache-idle-slots",)))  # noqa: SLF001
    assert not LlamaServerManager(binary="x")._slot_persistant(p)  # noqa: SLF001
    assert m.nom_du_slot(p) != m.nom_du_slot(dataclasses.replace(p, ctk="q4_0"))


def test_m11_pas_de_slot_sur_disque_avec_un_projecteur_de_vision(tmp_path: Path):
    """m5 et m11 du 2026-11-13 : Saluki (`--mmproj`), son slot restauré, ne rendait plus que « //// », même à « Dis
    bonjour », et l'effacer ne le guérissait pas. 8 revues perdues, deux travaux justes au juge bloqués en
    `verdict_invalide`. Le 27B-bs et Tiel, sans projecteur, ont répondu juste après leur restauration."""
    m = LlamaServerManager(binary="x", dossier_slots=tmp_path)
    p = _profil(tmp_path)
    assert m._slot_persistant(p)  # noqa: SLF001
    assert not m._slot_persistant(dataclasses.replace(p, mmproj_path="/m/mmproj-Qwen3.8-27B-F16.gguf"))  # noqa: SLF001


@pytest.mark.asyncio
async def test_boucle_tiel_2026_11_15_un_arret_qui_oublie_le_slot_ne_le_sauve_pas_et_l_efface(faux: Path, tmp_path: Path):
    """2026-11-15 : chaque appel du constructeur Factory sur Tiel bouclait sur « //// » dès le premier jeton. Rejoué au
    banc (`experiments/tiel-boucle/rejeu.py`) : 0/2 boucles sur un serveur neuf, 0/2 après restauration d'un slot sain,
    **2/2 après restauration du slot de production**. Le redémarrage que le relais fait après une boucle sauvait ce slot
    empoisonné à l'arrêt et le restaurait au chargement : la boucle survivait à tous les redémarrages."""
    slots = tmp_path / "slots"
    slots.mkdir()
    m = LlamaServerManager(binary=str(faux), port=_port_libre(), startup_timeout=20, dossier_slots=slots)
    p = _profil(tmp_path)
    try:
        await m.ensure(p)
        await m.stop()  # un arrêt ordinaire sauve le slot
        await m.ensure(p)  # et le chargement le restaure
        await m.stop(oublier_le_slot=True)
        assert not list(slots.glob("*.bin"))
        await m.ensure(p)  # plus rien à restaurer
    finally:
        m._dossier_slots = None  # noqa: SLF001 — l'arrêt final ne resauve pas : on regarde les seules actions précédentes
        await m.stop()
    actions = [e["action"] for e in _journal(faux) if "action" in e]
    assert actions == ["save", "restore"]


def test_un_contexte_ecrit_par_une_version_de_strata_ne_se_reprend_pas_dans_la_suivante(monkeypatch, tmp_path):
    """2026-12-29 : Strata change de version sans changer le profil ; un contexte au format d'avant aurait été rendu tel quel."""
    from backend.runtime import llamacpp_catalog as cat
    from backend.runtime.llamacpp_server import LlamaServerManager

    base = cat.LlamaCppProfile("t", "/m.gguf", "q4_0", "q4_0", 65536)
    noms = {}
    for v in ("moteur-0.2.41", "moteur-0.2.44"):
        monkeypatch.setattr(cat, "STRATA_ACTIF", tmp_path / v)
        noms[v] = [LlamaServerManager.nom_du_slot(p) for p in (base, dataclasses.replace(base, lanceur="/strata.sh"))]
    a, b = noms.values()
    assert a[0] == b[0] and a[1] != b[1]


def test_un_modele_garde_sa_version_de_strata_quand_mistral_avance(monkeypatch, tmp_path):
    """2026-12-29 : la 0.2.45 accélère Mistral et ralentit Agent-Venus de 10 % en écriture ; chacun a la sienne."""
    from backend.runtime import llamacpp_catalog as cat

    for v in ("moteur-0.2.41", "moteur-0.2.45"):
        (tmp_path / v).mkdir()
    (tmp_path / "actif").symlink_to(tmp_path / "moteur-0.2.45")
    monkeypatch.setattr(cat, "STRATA_ACTIF", tmp_path / "actif")
    version = lambda nom: cat.moteur_strata(f"/depot/packaging/omarchy/{nom}").rsplit("-", 1)[-1]
    # 2026-12-30 : Agent-Venus et Heretic partis, le même contrat se tient sur Swift-Heretic, seul à garder un lien.
    assert version("strata-swift-heretic.sh") == "0.2.45", "sans lien à part, tout le monde suit"
    (tmp_path / "actif-swift-heretic").symlink_to(tmp_path / "moteur-0.2.41")
    assert [version(n) for n in ("strata-swift-heretic.sh", "strata-mistral.sh")] == ["0.2.41", "0.2.45"]
