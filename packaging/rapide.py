#!/usr/bin/env python3
"""La barre rapide de Hermes OS (2026-12-26), depuis un raccourci clavier, un clic droit ou un terminal.

    hermes-os-rapide                    ouvre la barre avec le texte sélectionné, s'il y en a un
    hermes-os-rapide capture            choisir une zone de l'écran, puis poser sa question
    hermes-os-rapide fichier A [B…]     « Envoyer à Hermes » : jusqu'à cinq fichiers
    hermes-os-rapide raccourci          ajoute Super + Alt + H et Super + Alt + C à Hyprland (Omarchy)

Bibliothèque standard seulement : il part avant tout le reste, sans environnement Python à charger.
"""
from __future__ import annotations

import base64
import json
import os
import shutil
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

BACKEND = f"http://127.0.0.1:{os.environ.get('HERMES_BACKEND_PORT', '8000')}/api/v1"
ECRAN = f"http://127.0.0.1:{os.environ.get('HERMES_FRONTEND_PORT', '3000')}/rapide"
TAILLE = (720, 560)
MARQUE = "-- Hermes OS : barre rapide"


def dire(titre: str, detail: str = "") -> None:
    if os.name == "nt":  # sans console ni notify-send, l'échec restait muet (2026-12-28)
        import ctypes

        ctypes.windll.user32.MessageBoxW(None, detail or titre, titre if detail else "Hermes OS", 0x10040)
    elif shutil.which("notify-send"):
        subprocess.run(["notify-send", "-a", "Hermes OS", titre, detail], check=False)
    print(f"{titre} {detail}".strip(), file=sys.stderr)


def selection() -> str:
    """La sélection de la souris : rien à copier d'abord. Ailleurs que sous Wayland, la barre s'ouvre vide."""
    if not shutil.which("wl-paste"):
        return ""
    try:
        types = subprocess.run(["wl-paste", "-p", "--list-types"], capture_output=True, text=True, timeout=1, encoding="utf-8", errors="replace").stdout
        if "text" not in types and "UTF8_STRING" not in types:
            return ""
        return subprocess.run(["wl-paste", "-p", "-n"], capture_output=True, timeout=1).stdout.decode("utf-8", "replace")[:200_000]
    except (subprocess.SubprocessError, OSError):
        return ""


def capture() -> dict | None:
    if not (shutil.which("slurp") and shutil.which("grim")):
        dire("Capture impossible", "slurp et grim sont nécessaires")
        return None
    zone = subprocess.run(["slurp"], capture_output=True, text=True, encoding="utf-8", errors="replace")
    if zone.returncode != 0:
        return None  # Échap
    png = subprocess.run(["grim", "-g", zone.stdout.strip(), "-"], capture_output=True, check=True).stdout
    return {"nom": "capture.png", "donnees_b64": base64.b64encode(png).decode()}


def piece(chemin: str) -> dict:
    f = Path(chemin.removeprefix("file://")).expanduser()
    if f.is_dir():
        raise ValueError(f"{f.name} est un dossier : envoie plutôt ses fichiers.")
    if f.stat().st_size > 25_000_000:
        raise ValueError(f"{f.name} dépasse 25 Mo")
    return {"nom": f.name, "donnees_b64": base64.b64encode(f.read_bytes()).decode()}


def deposer(envoi: dict) -> str:
    jeton = (Path.home() / ".config" / "hermes-os" / "api_token").read_text(encoding="utf-8").strip()
    r = urllib.request.Request(f"{BACKEND}/envois", data=json.dumps(envoi).encode(), headers={"Content-Type": "application/json", "X-Hermes-Token": jeton})
    with urllib.request.urlopen(r, timeout=10) as rep:
        return json.load(rep)["id"]


def ouvrir(url: str) -> None:
    taille = [f"--window-size={TAILLE[0]},{TAILLE[1]}"]
    if os.name == "nt":
        sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
        from installer.fenetre import PROFIL, navigateur

        nav = navigateur()
        if nav is None:
            os.startfile(url)  # type: ignore[attr-defined]
            return
        commande = [str(nav), f"--app={url}", f"--user-data-dir={Path(os.environ['LOCALAPPDATA'], 'HermesOS', PROFIL)}", "--force-dark-mode", *taille]
    elif shutil.which("omarchy-launch-webapp"):
        commande = ["omarchy-launch-webapp", url, *taille]
    else:
        nav = next((n for n in ("chromium", "google-chrome-stable", "google-chrome", "brave") if shutil.which(n)), "")
        commande = [nav, f"--app={url}", *taille] if nav else ["xdg-open", url]
    subprocess.Popen(commande, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)


def raccourci() -> int:
    """Ajoute les deux touches à la configuration personnelle de Hyprland, une seule fois, sans rien remplacer."""
    f = Path.home() / ".config" / "hypr" / "bindings.lua"
    if not f.is_file():
        print("Pas de configuration Hyprland Omarchy ici : associe `hermes-os-rapide` à une touche dans les réglages de ton bureau.")
        return 1
    if MARQUE in f.read_text(encoding="utf-8"):
        print("Déjà en place : Super + Alt + H, et Super + Alt + C pour une zone de l'écran.")
        return 0
    with f.open("a", encoding="utf-8") as sortie:
        sortie.write(f'\n{MARQUE}\no.bind("SUPER + ALT + H", "Hermes : question rapide", "hermes-os-rapide")\n'
                     'o.bind("SUPER + ALT + C", "Hermes : question sur une zone de l\'écran", "hermes-os-rapide capture")\n'
                     'o.window(".*127\\\\.0\\\\.0\\\\.1__rapide.*", { float = true, center = true, size = { 720, 560 } })\n')
    print("Ajouté : Super + Alt + H, et Super + Alt + C pour une zone de l'écran.")
    return 0


def principal(args: list[str]) -> int:
    mode, reste = (args[0], args[1:]) if args else ("texte", [])
    if mode == "raccourci":
        return raccourci()
    try:
        if mode == "capture":
            image = capture()
            if image is None:
                return 0
            envoi: dict = {"pieces": [image]}
        elif mode == "fichier":
            envoi = {"pieces": [piece(c) for c in reste[:5]]}
        else:
            envoi = {"texte": " ".join(reste) or selection()}
        vide = not envoi.get("texte", "").strip() and not envoi.get("pieces")
        if vide and os.name == "nt":
            urllib.request.urlopen(ECRAN, timeout=10).close()  # éteint : le dire, plutôt que la page d'erreur d'Edge
        ouvrir(ECRAN if vide else f"{ECRAN}?envoi={deposer(envoi)}")
    except (urllib.error.URLError, ConnectionError, TimeoutError):
        dire("Hermes OS est éteint", "Ouvre Hermes OS, puis recommence.")
        return 1
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        dire("Envoi impossible", str(exc))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(principal(sys.argv[1:]))
