"""Les modèles servis par le Strata officiel, selon la carte et le système (Windows le 2026-12-23, les autres le 2026-12-31)."""
import importlib.util
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from backend.runtime import paliers
from backend.runtime.resources.materiel import AMD, GIO, NVIDIA, Carte, Materiel

RACINE = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("strata_qwen4", RACINE / "packaging" / "windows" / "strata_qwen4.py")
strata = importlib.util.module_from_spec(spec)
spec.loader.exec_module(strata)

SOURCE = {"exe": "component:strata", "args": ["--model", "x.strata", "--max-ctx", "32768"], "env": {"A": "1"}, "port": 8080}


def test_la_configuration_de_strata_prend_notre_port_et_notre_fenetre_sans_changer_l_original():
    cfg = strata.configuration(SOURCE, 8093, 131072)
    assert cfg["port"] == 8093 and cfg["host"] == "127.0.0.1" and cfg["args"][-1] == "131072"
    assert cfg["env"]["A"] == "1" and cfg["env"]["STRATA_RAM_KEEP_GIB"] == "0"
    assert SOURCE["args"][-1] == "32768"


def test_strata_se_lance_par_son_propre_python(tmp_path):
    """L'archive Windows n'a pas de `strata.exe` : le chercher aurait échoué chez le premier utilisateur."""
    mots = strata.commande(tmp_path, "serve")
    assert mots[0].endswith("python.exe" if sys.platform == "win32" else "python/bin/python3") and mots[1].endswith("strata.py")


def test_un_lanceur_python_est_servi_par_l_interpreteur(monkeypatch):
    from backend.runtime.llamacpp_server import LlamaServerManager
    source = (RACINE / "backend" / "runtime" / "llamacpp_server.py").read_text(encoding="utf-8")
    assert LlamaServerManager and 'argv.insert(0, sys.executable)' in source


def _machine(constructeur, systeme, vram, ram, modele="carte", architecture="x86_64"):
    champs = {"constructeur": constructeur, "modele": modele, "vram_totale": vram * GIO, "vram_occupee": 0, "source": "essai"}
    carte = Carte(**champs)
    return Materiel(systeme=systeme, architecture=architecture, processeur="cpu", fils=12, ram_totale=ram * GIO,
                    ram_disponible=ram * GIO, cartes=(carte,))


def test_chaque_machine_ne_se_voit_proposer_que_son_strata():
    entree = {"vram_gb": 6.6, "context": 131072}
    officiel, maison = {**entree, "lanceur": "a/b.py"}, {**entree, "lanceur": "a/b.sh"}
    les_deux = frozenset({paliers.OFFICIEL, paliers.MAISON})
    assert paliers._refus("t", officiel, True, 7.0, 32.0, frozenset({paliers.OFFICIEL})) == ""
    assert paliers._refus("t", maison, True, 7.0, 32.0, les_deux) == ""
    assert "n'est pas celui de cette machine" in paliers._refus("t", maison, True, 7.0, 32.0, frozenset({paliers.OFFICIEL}))
    assert "n'est pas celui de cette machine" in paliers._refus("t", officiel, True, 7.0, 32.0, frozenset())


@pytest.mark.parametrize("constructeur, systeme, modele, architecture, servie", [
    (NVIDIA, "Windows", "NVIDIA GeForce RTX 3060 Ti", "AMD64", True), (NVIDIA, "Linux", "NVIDIA GeForce RTX 5090", "x86_64", True),
    (AMD, "Linux", "Navi 21 [Radeon RX 6800/6800 XT / 6900 XT]", "x86_64", True),
    (AMD, "Windows", "AMD Radeon RX 7900 XTX", "AMD64", True), (AMD, "Windows", "AMD Radeon RX 9070 XT", "AMD64", True),
    (AMD, "Windows", "AMD Radeon RX 6600", "AMD64", False), (AMD, "Linux", "Navi 10 [Radeon RX 5700]", "x86_64", False),
    (NVIDIA, "Linux", "NVIDIA GH200", "aarch64", False), (NVIDIA, "Darwin", "carte", "x86_64", False)])
def test_strata_ne_se_propose_qu_aux_cartes_qu_il_sert(constructeur, systeme, modele, architecture, servie):
    """Le proposer ailleurs ferait recevoir 28 Go pour un moteur qui refuse ensuite de démarrer."""
    assert (paliers.OFFICIEL in paliers.strata_de(_machine(constructeur, systeme, 16, 32, modele, architecture))) is servie


def test_l_installation_annonce_la_taille_que_strata_recoit():
    from backend.installation import principal

    assert set(principal.OCTETS_STRATA) == set(strata.PAQUETS)
    assert all(principal.OCTETS_STRATA[t] == p.recu * 10**9 for t, p in strata.PAQUETS.items())


def test_chaque_paquet_a_sa_fiche_et_sa_preuve():
    import yaml

    fiches = yaml.safe_load((RACINE / "config" / "models.yaml").read_text(encoding="utf-8"))["llamacpp"]
    for tag, paquet in strata.PAQUETS.items():
        assert fiches[tag]["gguf"] == strata.preuve(tag).name and fiches[tag]["context"] == int(paquet.fenetre[:-1]) * 1024, tag
    assert len({p.preuve for p in strata.PAQUETS.values()}) == len(strata.PAQUETS)


def test_le_modele_de_8_go_tient_sur_la_machine_visee():
    import yaml

    entree = yaml.safe_load((RACINE / "config" / "models.yaml").read_text(encoding="utf-8"))["llamacpp"]["qwen4-35b-a3b-compact-8go"]
    place = 8 * 0.95 - paliers.REPOS_GIO
    assert paliers._refus("qwen4", entree, True, place, 32.0, frozenset({paliers.OFFICIEL})) == ""
    assert (RACINE / entree["lanceur"]).is_file()


@pytest.mark.skipif(sys.platform == "win32", reason="sous Windows, l'arbre entier est arrêté par `tuer_arbre`")
def test_arreter_le_lanceur_arrete_aussi_strata_et_son_moteur(tmp_path):
    """Hors Windows, seul le lanceur reçoit l'arrêt : Strata serait resté sur la carte, et le modèle suivant refusé."""
    import os
    import signal
    import subprocess
    import time

    faux = tmp_path / "strata.py"
    faux.write_text("import pathlib, subprocess, sys, time\n"
                    "m = subprocess.Popen([sys.executable, '-c', 'import signal,time; signal.signal(signal.SIGTERM, signal.SIG_IGN); time.sleep(60)'])\n"
                    f"pathlib.Path({str(tmp_path / 'pid')!r}).write_text(str(m.pid))\ntime.sleep(60)\n", encoding="utf-8")
    script = (f"import importlib.util, pathlib, sys\ns = importlib.util.spec_from_file_location('s', {str(RACINE / 'packaging/windows/strata_qwen4.py')!r})\n"
              "m = importlib.util.module_from_spec(s); s.loader.exec_module(m)\n"
              f"m.commande = lambda racine, *mots: [sys.executable, {str(faux)!r}]\n"
              f"m._servir_une_fois(pathlib.Path({str(tmp_path)!r}), pathlib.Path('x'), 1)\n")
    lanceur = subprocess.Popen([sys.executable, "-c", script], cwd=RACINE)
    try:
        fin = time.monotonic() + 15
        while not (tmp_path / "pid").exists() or not (tmp_path / "pid").read_text():
            assert time.monotonic() < fin, "le faux Strata n'a pas démarré"
            time.sleep(0.05)
        moteur = int((tmp_path / "pid").read_text())
        lanceur.send_signal(signal.SIGTERM)
        lanceur.wait(4)
        time.sleep(0.2)
        etat = Path(f"/proc/{moteur}/stat")
        assert not etat.exists() or etat.read_text().rsplit(")", 1)[1].split()[0] == "Z"
    finally:
        lanceur.kill()
        if (tmp_path / "pid").exists():
            try:
                os.kill(int((tmp_path / "pid").read_text()), signal.SIGKILL)
            except (ProcessLookupError, ValueError):
                pass


def test_le_placement_automatique_ne_fixe_plus_les_couches(monkeypatch):
    """`-ngl` donné, llama.cpp ne règle rien lui-même : une carte de 8 Go refusait le modèle au lieu d'en laisser une part en RAM."""
    from backend.runtime import llamacpp_catalog

    monkeypatch.setattr(Path, "exists", lambda self: True)
    assert llamacpp_catalog.resolve_profile("bonsai2.5-27b-partage-64k", None).gpu_layers == -1
    source = (RACINE / "backend" / "runtime" / "llamacpp_server.py").read_text(encoding="utf-8")
    assert '"-fitc", str(profile.context)] if profile.gpu_layers < 0' in source
