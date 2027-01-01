"""Le navigateur de l'assistant (2026-12-24) : une vraie fenêtre, et un profil à lui.

Hermes Agent ouvre déjà un Chromium pour lire les pages, mais caché et neuf à chaque session : l'opérateur ne voyait pas ce qu'il
y faisait, et un site qui demande un compte restait fermé. Les deux réglages existent dans l'agent (`browser.headed`,
`browser.user_data_dir`) ; Hermes OS les pose dans le profil du **chat** seulement (`lanceur_agent.profil_avec_pythonpath`). Une
mission, un rôle de la Factory ou une routine gardent un navigateur caché et vide : personne ne les regarde.

Le profil est à part de Brave : l'assistant n'a que les comptes où l'opérateur s'est connecté dans cette fenêtre-là.
"""
from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path
from typing import Any

from backend.core import etat

DEFAUT = {"visible": True, "garder": True}
#: Ce que ce navigateur ne peut pas atteindre, quelle que soit l'écriture de l'adresse (essayé : nom, IPv6, entier). `localhost:3000`
#: y serait un cockpit déjà authentifié, avec le bouton « Autoriser » des demandes de l'agent lui-même ; ComfyUI exécute du code.
PORTS_FERMES = (3000, 3010, 8000, 8020, 8021, *range(8090, 8101), 8188, 11434)
ARGUMENTS = ["--host-resolver-rules=" + ",".join(f"MAP {h} ~NOTFOUND" for h in (*(f"*:{p}" for p in PORTS_FERMES), "*.ts.net", "100.*", "[fd7a:*"))]


def _fichier() -> Path:
    return etat.chemin("config", "navigateur.json")


def profil() -> Path:
    return etat.chemin("navigateur", "profil", "x").parent


def lire() -> dict[str, Any]:
    try:
        lus = json.loads(_fichier().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        lus = {}
    return {k: bool(lus.get(k, v)) for k, v in DEFAUT.items()}


def regler(*, visible: Any = None, garder: Any = None) -> dict[str, Any]:
    r = lire()
    if visible is not None:
        r["visible"] = bool(visible)
    if garder is not None:
        r["garder"] = bool(garder)
    f = _fichier()
    provisoire = f.with_suffix(".tmp")
    provisoire.write_text(json.dumps(r), encoding="utf-8")
    provisoire.replace(f)
    return r


def pour_l_agent() -> dict[str, Any]:
    """Les clés `browser:` à poser dans le profil du chat."""
    r = lire()
    return {"headed": r["visible"], "chromium_args": list(ARGUMENTS), **({"user_data_dir": str(profil())} if r["garder"] else {})}


def _chromium() -> str:
    """Le Chromium de l'agent, et pas celui du système : un profil ouvert par une version plus récente ne se rouvre plus par l'autre."""
    motif = "chrome-win64/chrome.exe" if os.name == "nt" else "chrome-linux64/chrome"
    trouves = sorted(Path.home().glob(f".hermes/tools/chromium-*/{motif}"), key=lambda p: p.stat().st_mtime)
    return str(trouves[-1]) if trouves else ""


def pour_playwright(p: Any) -> dict[str, str]:
    """L'installation de Windows n'apporte pas le Chromium de Playwright : l'Atelier ne photographiait aucune page (2026-12-28). Celui de l'agent
    ouvre les mêmes ; à défaut, Edge."""
    if os.name != "nt" or Path(p.chromium.executable_path).is_file():
        return {}
    exe = _chromium()
    return {"executable_path": exe} if exe else {"channel": "msedge"}


def ouvrir() -> dict[str, Any]:
    """La même fenêtre, ouverte par l'opérateur pour s'y connecter. L'agent s'y rattache : même profil, port annoncé dans le profil."""
    from backend.applications.service import ApplicationRefusee

    exe = _chromium()
    if not exe:
        raise ApplicationRefusee("le navigateur de l'agent n'est pas encore installé : il l'est à sa première recherche dans une page")
    if os.name != "nt" and not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
        raise ApplicationRefusee("aucun écran : cette fenêtre s'ouvre sur le PC")
    from backend.security.sous_processus import environnement_minimal

    cmd = [exe, f"--user-data-dir={profil()}", "--remote-debugging-port=0", "--no-first-run", "--no-default-browser-check", "--test-type",
           "--disk-cache-size=268435456", *ARGUMENTS]
    import shutil

    if shutil.which("systemd-run"):  # sa propre unité : elle survit à un redémarrage de Hermes OS
        cmd = ["systemd-run", "--user", "--collect", "-q", *cmd]
    env = {**environnement_minimal(), **{k: v for k, v in os.environ.items()
                                         if k in ("DISPLAY", "WAYLAND_DISPLAY", "XDG_RUNTIME_DIR", "XDG_SESSION_TYPE", "DBUS_SESSION_BUS_ADDRESS")}}
    subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True, env=env)
    return {"ouvert": True}
