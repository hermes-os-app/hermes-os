"""Les grands modèles sous Strata, de 6 à 96 Go de carte, sous Windows et Linux : les préparer une fois, puis les servir.

    .venv\\Scripts\\python packaging\\windows\\strata_qwen4.py preparer [--dossier D:\\HermesModeles] [--modele TAG]
    .venv\\Scripts\\python packaging\\windows\\strata_qwen4.py PORT FENETRE      (appelé par LlamaServerManager)

Le modèle fait 35 milliards de paramètres, 3 actifs à la fois : la carte garde les plus utiles, la mémoire vive le reste.
Mesuré par d'autres sous Windows avec 8 Go : 55 à 110 tok/s. Strata choisit lui-même son moteur et ses fichiers ; ce script
n'y change que ce qui a coûté cher à ces utilisateurs, voir `REGLAGES`.

Écrit pour Windows et NVIDIA ; Strata publie aussi ses moteurs pour Linux et pour les AMD RX 6000 à 9000, et choisit seul (2026-12-31).
Hors NVIDIA sous Windows, Hermes OS n'a encore rien essayé : `preparer` fait répondre le modèle avant de le dire prêt.

`preparer` laisse Strata démarrer le modèle une fois : c'est la seule preuve que cette carte et ce pilote le font marcher.
"""
from __future__ import annotations

import argparse
import json
import os
import signal
import subprocess
import sys
import tarfile
import time
import urllib.request
import zipfile
from pathlib import Path
from typing import Any, Callable, NamedTuple, Optional

RACINE = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RACINE))

from installer.emplacement import gros_fichiers  # noqa: E402 — après `sys.path`
from installer.langue import tr  # noqa: E402

DEPOT, VERSION = "Niko1221/Strata", "0.2.41"
#: Par système : nom, octets, sha256 (page de la version, 2026-12-23 et 2026-12-31).
ARCHIVES = {
    "Windows": ("strata-control-0.1.93-windows-x86_64.zip", 65514340, "837af644822d3b7ce0fd92d50ce27867bf37b4dcb275dc14329c38dbe2f618e2"),
    "Linux": ("strata-control-0.1.93-linux-x86_64.tar.gz", 97170233, "eb37a1659b203476f105cb4e023d47969affa92e31d10fe1b9c85b37beecaf59"),
}


class Paquet(NamedTuple):
    famille: str
    modele: str
    preuve: str
    #: À recevoir, et à garder libre pour la préparation, en Go.
    recu: int
    libre: int
    fenetre: str


COMPACT = "qwen4-35b-a3b-compact-8go"
PAQUETS = {
    COMPACT: Paquet("qwen4-35b-a3b", "compact", "qwen4-pret.json", 28, 36, "128k"),
    "qwen4-35b-a3b-balanced-24go": Paquet("qwen4-35b-a3b", "balanced", "qwen4-balanced-pret.json", 38, 48, "256k"),
    "qwen4-35b-a3b-ultra-32go": Paquet("qwen4-35b-a3b", "ultra", "qwen4-ultra-pret.json", 41, 52, "256k"),
    "nemochonk-95b-a7b-ultra-48go": Paquet("nemochonk", "Ultra", "nemochonk-ultra-pret.json", 54, 64, "256k"),
}
#: Ce fichier prouve que le modèle est prêt ; le catalogue (`models.yaml`) le cherche là.
PREUVE = Path.home() / ".local" / "share" / "hermes-os-strata" / "windows" / "qwen4-pret.json"
FENETRE = 131072
#: Par défaut Strata garde 5 à 8 Gio de RAM libres : avec 32 Go, trop d'experts restent alors sur le disque et la vitesse est
#: divisée par deux (retours d'utilisateurs, décembre 2026).
#: `STRATA_Q4S_PCIE_TIER=0` : pas de copie des experts en mémoire épinglée. Mesuré sur une RTX 3060 Ti avec 32 Go (2026-12-28, deux passages
#: de chaque) : cette copie de 9,7 Gio faisait attendre 41 s au lieu de 17, laissait moins de 1 Go de RAM au PC au lieu de 7 à 16, et
#: n'accélérait rien (écriture 45 à 63 jetons/s avec, 57 à 73 sans ; lecture 1 950 à 2 200 avec, 1 810 à 2 000 sans). Demandée d'un seul
#: tenant, elle échouait aussi 3 fois sur 24 quand Windows n'avait pas fini d'agrandir son fichier d'échange : « pinned-memory-exhausted ».
REGLAGES = {"STRATA_RAM_KEEP_GIB": "0", "STRATA_RESIDENT_HEADROOM_GIB": "2", "STRATA_Q4S_PCIE_TIER": "0"}
PORT_D_ESSAI = 8137
#: Un moteur qui sort avant d'être prêt est relancé : le même lancement réussit quelques secondes plus tard.
ESSAIS_AU_DEMARRAGE = 3
REPIT_S = 4.0


def preuve(tag: str) -> Path:
    return PREUVE.with_name(PAQUETS[tag].preuve)


def configuration(source: dict[str, Any], port: int, fenetre: int) -> dict[str, Any]:
    """La configuration écrite par Strata, avec notre port, notre fenêtre et nos réglages de mémoire."""
    cfg = json.loads(json.dumps(source))
    cfg.update(host="127.0.0.1", port=port, open_browser=False)
    cfg["env"] = {**(cfg.get("env") or {}), **REGLAGES}
    args = list(cfg.get("args") or [])
    for drapeau in ("--max-ctx", "--max-context"):
        if drapeau in args:
            args[args.index(drapeau) + 1] = str(fenetre)
    cfg["args"] = args
    return cfg


def commande(racine: Path, *mots: str) -> list[str]:
    """Ce que fait `bin\\strata.cmd`, sans passer par cmd.exe : l'archive n'a pas d'exécutable, et arrêter un `.cmd` laisserait
    son Python tourner."""
    python = racine / "python" / ("python.exe" if os.name == "nt" else "bin/python3")
    return [str(python), str(racine / "strata.py"), *mots]


def cartes_ensemble() -> tuple[str, ...]:
    """`--gpu 0,1` quand toutes les cartes de cette marque servent. Une petite carte d'écran à côté : Strata choisit seul, ses numéros
    ne sont pas les nôtres et le modèle partirait sur la mauvaise."""
    from backend.runtime.resources.materiel import cartes_de_service, detecter

    toutes = detecter().cartes
    servent = cartes_de_service(toutes)
    if len(servent) < 2 or len(servent) != sum(c.constructeur == servent[0].constructeur for c in toutes):
        return ()
    return "--gpu", ",".join(str(i) for i in range(len(servent)))


def _choix(paquet: Paquet) -> tuple[str, ...]:
    return "--family", paquet.famille, "--model", paquet.modele


def _strata(racine: Path, *mots: str, **options: Any) -> subprocess.CompletedProcess:
    propre = {k: v for k, v in os.environ.items() if k not in ("PYTHONHOME", "PYTHONPATH")}
    return subprocess.run(commande(racine, *mots), env={**propre, **REGLAGES, "PYTHONUTF8": "1", "PYTHONNOUSERSITE": "1"}, **options)


def installer_strata(base: Path, recevoir: Optional[Callable[..., Path]] = None) -> Path:
    from installer.bibliotheques import poser
    from installer.modeles import Fichier, telecharger

    cible = base / f"strata-{VERSION}"
    if (cible / "strata.py").is_file():
        return cible
    nom, octets, sha = ARCHIVES["Windows" if os.name == "nt" else "Linux"]
    f = Fichier(local=nom, modele="Strata", roles=(), licence="MIT", lien="", commercial="oui", octets=octets, sha256=sha)
    archive = (recevoir or telecharger)(f, base, url=f"https://github.com/{DEPOT}/releases/download/v{VERSION}/{nom}")
    if nom.endswith(".zip"):
        with zipfile.ZipFile(archive) as z:
            z.extractall(cible)
    else:
        with tarfile.open(archive) as t:
            t.extractall(cible, filter="data")
    poser(cible)
    archive.unlink(missing_ok=True)
    if not Path(commande(cible)[0]).is_file():
        raise SystemExit(tr("l'archive de Strata n'a pas la forme attendue"))
    return cible


def _configuration_ecrite(racine: Path, paquet: Paquet) -> Path:
    rendu = _strata(racine, "models", "list", "--output", "json", capture_output=True, text=True, encoding="utf-8")
    dossiers = json.loads(rendu.stdout).get("install_dirs") or []
    # Le nom suit la famille, pas toujours la casse du modèle : le paquet demandé est le dernier écrit, `preparer` vient de le lancer.
    toutes = [f for d in dossiers for f in Path(d).glob("strata-*.json") if paquet.famille.split("-")[0] in f.name.lower()]
    trouvees = [f for f in toutes if paquet.modele.lower() in f.name.lower()] or toutes
    if not trouvees:
        raise SystemExit(tr("Strata n'a pas écrit la configuration du modèle : voir les lignes au-dessus"))
    return max(trouvees, key=lambda f: f.stat().st_mtime)


def preparer(donnees: Path, tag: str = COMPACT) -> int:
    base, paquet = PREUVE.parent, PAQUETS[tag]
    base.mkdir(parents=True, exist_ok=True)
    donnees.mkdir(parents=True, exist_ok=True)
    print(tr(f"Strata {VERSION}, puis {paquet.famille} {paquet.modele} : environ {paquet.recu} Go à recevoir, {paquet.libre} Go libres nécessaires "
          f"dans {donnees}"), flush=True)
    racine = installer_strata(base)
    lancement = ("launch", *_choix(paquet), "--context", paquet.fenetre, "--port", str(PORT_D_ESSAI), "--data-dir", str(donnees),
                 *cartes_ensemble(), "--vram-reserve-mib", "640", "--no-tui", "--yes")
    if _strata(racine, *lancement).returncode:
        print(tr("Le modèle ne démarre pas sur cette machine, raison ci-dessus."), file=sys.stderr)
        return 1
    try:
        debit = essayer(PORT_D_ESSAI, tag)
    finally:
        _strata(racine, "launch", "--stop")
    preuve(tag).write_text(json.dumps({"racine": str(racine), "configuration": str(_configuration_ecrite(racine, paquet)), "version": VERSION,
                                       "jetons_par_seconde": debit}, indent=1), encoding="utf-8")
    print(tr(f"\nLe modèle est prêt : {debit:.0f} jetons par seconde sur cette machine. Il apparaît dans l'Arsenal de Hermes OS."))
    return 0


def _nom_servi(port: int, tag: str) -> str:
    if tag == COMPACT:
        return "qwen4-35b-a3b-compact"
    with urllib.request.urlopen(f"http://127.0.0.1:{port}/v1/models", timeout=30) as r:
        return str(json.load(r)["data"][0]["id"])


def essayer(port: int, tag: str = COMPACT) -> float:
    corps = {"model": _nom_servi(port, tag), "max_tokens": 300, "temperature": 0,
             "messages": [{"role": "user", "content": "Écris une fonction Python qui trie des versions sémantiques."}]}
    debut = time.monotonic()
    with urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{port}/v1/chat/completions", json.dumps(corps).encode(),
                                                       {"Content-Type": "application/json"}), timeout=600) as r:
        jetons = json.load(r)["usage"]["completion_tokens"]
    if jetons < 20:
        raise SystemExit(f"le modèle n'a rendu que {jetons} jetons")
    return jetons / (time.monotonic() - debut)


def _pret(port: int) -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=2) as r:
            return bool(json.load(r).get("loaded", True))
    except (OSError, ValueError):
        return False


def _arreter_avec_nous(moteur: subprocess.Popen) -> None:
    """Hors Windows, `LlamaServerManager` n'arrête que ce processus : sans relais, Strata et son moteur garderaient la carte."""
    if os.name == "nt":
        return

    def rendre(*_: Any) -> None:
        for signal_envoye in (signal.SIGTERM, signal.SIGKILL):  # 4 s nous sont laissées avant d'être tués à notre tour
            try:
                os.killpg(moteur.pid, signal_envoye)
            except ProcessLookupError:
                break
            fin = time.monotonic() + 2.5
            while signal_envoye == signal.SIGTERM and moteur.poll() is None and time.monotonic() < fin:
                time.sleep(0.05)
        os._exit(0)

    signal.signal(signal.SIGTERM, rendre)


def _servir_une_fois(racine: Path, fichier: Path, port: int) -> tuple[int, bool]:
    """`(code de sortie, il a été prêt)`, une fois le moteur sorti."""
    propre = {k: v for k, v in os.environ.items() if k not in ("PYTHONHOME", "PYTHONPATH")}
    moteur = subprocess.Popen(commande(racine, "serve", "--profile", str(fichier), "--port", str(port)),
                              env={**propre, **REGLAGES, "PYTHONUTF8": "1", "PYTHONNOUSERSITE": "1"}, start_new_session=os.name != "nt")
    _arreter_avec_nous(moteur)
    while moteur.poll() is None:
        if _pret(port):
            return moteur.wait(), True
        time.sleep(1)
    return moteur.returncode, False


def servir(port: int, fenetre: int, tag: str = COMPACT) -> int:
    pret = json.loads(preuve(tag).read_text(encoding="utf-8"))
    cfg = configuration(json.loads(Path(pret["configuration"]).read_text(encoding="utf-8")), port, fenetre)
    fichier = PREUVE.with_name(f"{PAQUETS[tag].preuve.removesuffix('-pret.json')}-{port}.json")
    fichier.write_text(json.dumps(cfg, ensure_ascii=False, indent=1), encoding="utf-8")
    # Au premier plan : `LlamaServerManager` arrête l'arbre de ce processus, et la carte est rendue avec lui.
    for essai in range(1, ESSAIS_AU_DEMARRAGE + 1):
        code, a_servi = _servir_une_fois(Path(pret["racine"]), fichier, port)
        if a_servi or not code or essai == ESSAIS_AU_DEMARRAGE:
            return code
        print(f"[hermes-os] le moteur est sorti avant d'être prêt (code {code}) : nouvel essai dans {REPIT_S:.0f} s", flush=True)
        time.sleep(REPIT_S)
    return 1


def controler() -> int:
    """Sans rien recevoir du modèle : Strata s'installe, se lance, et dit ce qu'il ferait ici."""
    PREUVE.parent.mkdir(parents=True, exist_ok=True)
    racine = installer_strata(PREUVE.parent)
    if _strata(racine, "models", "list", "--output", "json").returncode:
        return 1
    _strata(racine, "launch", *_choix(PAQUETS[COMPACT]), "--context", "128k", "--no-tui", "--yes", "--plan")  # sans carte, il peut refuser
    return 0


if __name__ == "__main__":
    if sys.argv[1:2] == ["controler"]:
        raise SystemExit(controler())
    if sys.argv[1:2] == ["preparer"]:
        p = argparse.ArgumentParser()
        p.add_argument("--dossier", type=Path)
        p.add_argument("--modele", choices=PAQUETS, default=COMPACT)
        a = p.parse_args(sys.argv[2:])
        raise SystemExit(preparer(a.dossier or gros_fichiers(PREUVE.parents[1]), a.modele))
    # `LlamaServerManager` appelle « PORT FENETRE » et dit le modèle dans l'environnement ; sans lui, celui qui existait seul.
    demande = os.environ.get("HERMES_MODELE", COMPACT)
    raise SystemExit(servir(int(sys.argv[1]), int(sys.argv[2]) if len(sys.argv) > 2 else FENETRE, demande if demande in PAQUETS else COMPACT))
