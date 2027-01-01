"""L'icône de Hermes OS près de l'horloge (Linux) : où il en est, l'ouvrir, le démarrer, l'arrêter, sans terminal.

Proposition 54 (2026-12-26). La fenêtre existait déjà (`hermes-os-session`, Edge ou Brave en application). Elle garde ce
qu'une fenêtre WebKit de Tauri n'aurait pas sous Linux : le micro et la 3D. Il manquait ce qui vit quand elle est fermée.
Windows a la même icône, par `packaging/windows/icone.ps1`.

Python du système, avec GTK et AyatanaAppIndicator ; aucun paquet à installer, et rien du backend n'est importé.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import urllib.error
import urllib.request
from pathlib import Path

BACKEND = f"http://127.0.0.1:{os.environ.get('HERMES_BACKEND_PORT') or 8000}/api/v1"
UNITES = ("hermes-os-backend.service", "hermes-os-frontend.service")
PERIODE_S = 15
ICONE = Path(__file__).resolve().parent / "icone"


def _lire(route: str) -> dict | None:
    try:
        jeton = (Path.home() / ".config" / "hermes-os" / "api_token").read_text(encoding="utf-8").strip()
        r = urllib.request.Request(f"{BACKEND}{route}", headers={"X-Hermes-Token": jeton})
        with urllib.request.urlopen(r, timeout=5) as rep:
            return json.load(rep)
    except (OSError, ValueError):
        return None


def _active() -> bool:
    r = subprocess.run(["systemctl", "--user", "is-active", UNITES[0]], capture_output=True, text=True, check=False, encoding="utf-8", errors="replace")
    return r.stdout.strip() in ("active", "activating")


def etat(active: bool, sante: dict | None, attente: dict | None) -> tuple[str, str]:
    """`(genre, phrase)`. Un service actif qui ne répond pas encore démarre : ce n'est ni « prêt », ni « arrêté »."""
    if not active and sante is None:
        return "arret", "Hermes OS est arrêté"
    if sante is None:
        return "demarrage", "Hermes OS démarre…"
    n = int((attente or {}).get("compte") or 0)
    if n:
        return "attente", f"{n} chose{'s' if n > 1 else ''} t'attend{'ent' if n > 1 else ''}"
    return "marche", "Hermes OS est prêt"


def relever() -> tuple[str, str]:
    sante = _lire("/health")
    return etat(_active(), sante, _lire("/mobile/attente") if sante is not None else None)


def lancer(*commande: str) -> None:
    subprocess.Popen(commande, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)


def principal() -> int:
    try:
        import gi

        gi.require_version("Gtk", "3.0")
        gi.require_version("AyatanaAppIndicator3", "0.1")
        from gi.repository import AyatanaAppIndicator3 as Ind
        from gi.repository import GLib, Gtk
    except (ImportError, ValueError) as e:
        print(f"icône indisponible : il manque python-gobject, gtk3 ou libayatana-appindicator ({e})", file=sys.stderr)
        return 0  # une machine sans zone d'icônes n'est pas en panne : systemd ne doit pas relancer en boucle

    icone = Ind.Indicator.new_with_path("hermes-os", "marche", Ind.IndicatorCategory.APPLICATION_STATUS, str(ICONE))
    icone.set_title("Hermes OS")
    icone.set_status(Ind.IndicatorStatus.ACTIVE)
    menu = Gtk.Menu()

    def ligne(texte: str, faire=None, dans=menu) -> "Gtk.MenuItem":
        m = Gtk.MenuItem(label=texte)
        m.set_sensitive(faire is not None)
        if faire:
            m.connect("activate", lambda _: faire())
        dans.append(m)
        return m

    dit = ligne("Hermes OS")
    menu.append(Gtk.SeparatorMenuItem())
    ligne("Ouvrir Hermes OS", lambda: lancer("hermes-os-session"))
    rapide = ligne("Question rapide", lambda: lancer("hermes-os-rapide"))
    menu.append(Gtk.SeparatorMenuItem())
    demarrer = ligne("Démarrer", lambda: agir("start"))
    # Un second clic, dans un sous-menu : un geste raté dans la barre ne doit pas couper un travail en cours.
    arreter = Gtk.MenuItem(label="Arrêter")
    sous = Gtk.Menu()
    ligne("Oui, arrêter : les travaux en cours s'interrompent", lambda: agir("stop"), sous)
    arreter.set_submenu(sous)
    menu.append(arreter)
    menu.append(Gtk.SeparatorMenuItem())
    ligne("Retirer cette icône", Gtk.main_quit)
    menu.show_all()
    icone.set_menu(menu)

    def montrer(e: tuple[str, str]) -> bool:
        genre, phrase = e
        dit.set_label(phrase)
        icone.set_icon_full(genre, phrase)
        demarrer.set_visible(genre == "arret")
        arreter.set_visible(genre != "arret")
        rapide.set_sensitive(genre in ("marche", "attente"))
        return False

    def relire() -> bool:
        # Hors du fil de GTK : un backend qui démarre fait attendre cinq secondes, et le menu se figerait.
        threading.Thread(target=lambda: GLib.idle_add(montrer, relever()), daemon=True).start()
        return True

    def agir(verbe: str) -> None:
        montrer(("demarrage", "Hermes OS démarre…" if verbe == "start" else "Hermes OS s'arrête…"))
        lancer("systemctl", "--user", verbe, *(UNITES if verbe == "start" else reversed(UNITES)))
        GLib.timeout_add_seconds(3, lambda: relire() and False)

    relire()
    GLib.timeout_add_seconds(PERIODE_S, relire)
    Gtk.main()
    return 0


if __name__ == "__main__":
    raise SystemExit(principal())
