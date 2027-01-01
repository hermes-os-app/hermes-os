"""Ouvre chaque écran de la version construite comme sur un PC neuf : aucun modèle, carte de 8 Go, dossiers vides.

    python scripts/validation/ecrans_pc_neuf.py <dossier de la version construite>

Le 2026-12-29, un onglet du Studio tombait dès qu'un modèle manquait. Sur le PC de l'auteur, qui les a tous, rien ne le montrait :
la première mise à jour reçue par un autre PC l'a appris à son utilisateur. Cet essai se met à la place de cet autre PC, dans un vrai
navigateur, sur le code qui part et non sur le dépôt. Trois passes : le serveur neuf, le même avec un film déjà commencé, puis coupé.

Rien ne sort de ce PC et rien n'y est touché : dossier personnel provisoire, ports libres, et toute demande qui agirait (autre que GET)
est refusée avant d'atteindre le serveur. Le serveur n'exécute pas son démarrage : il ne prend ni la carte ni les ports des services.
Sortie : 0 si tout s'affiche, 1 avec la liste des défauts. `backend/maj/controles.py` le lance avant chaque publication.
"""
from __future__ import annotations

import contextlib
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from pathlib import Path

LIEUX = ("Foyer", "Dialogue", "Atelier", "Arsenal", "Mémoire", "Studio", "Garde", "Réglages")
FILM = "Essai"
TOMBE = ("Ce panneau n'a pas pu s'afficher", "Application error")
#: Une panne que l'essai provoque lui-même : ce serveur n'a pas fait son démarrage.
SANS_DEMARRAGE = (503,)


def _port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _film() -> dict:
    """Un bloc par sorte de rendu : chaque onglet du Studio a de quoi s'afficher, même quand son outil manque sur ce PC."""
    sortes = (("image", "h3_image_cle"), ("image", "krea2_image"), ("video", "h3_brouillon"), ("suite", "h3_brouillon"),
              ("finition", "h3_visages"), ("finition", "recavsr"))
    fiche = {"nom": "", "consigne": "Un phare dans la brume", "source": "", "minutes": "", "parametres": {}}
    commun = {"rendus": [], "fichiers": [], "choisi": "", "source": "", "fiche": fiche}
    return {"revision": 1, "plans": [{"id": "p1", "nom": "Le phare"}, {"id": "p2", "nom": "La mer"}],
            "blocs": [{"id": f"b{i}", "plan": "p1", "colonne": c, "workflow": w, **commun} for i, (c, w) in enumerate(sortes)],
            "bibliotheque": [{"id": "f1", "genre": "personnage", "workflow": "krea2_image", **commun}]}


def _maison() -> Path:
    maison = Path(tempfile.mkdtemp(prefix="hermes-pc-neuf-", dir="/var/tmp"))
    films = maison / "films" / "Projets" / FILM
    films.mkdir(parents=True)
    (films / ".studio.json").write_text(json.dumps(_film(), ensure_ascii=False), encoding="utf-8")
    (maison / "donnees").mkdir()
    return maison


def _environnement(maison: Path) -> None:
    navigateurs = os.environ.get("PLAYWRIGHT_BROWSERS_PATH") or str(Path.home() / ".cache" / "ms-playwright")
    for cle in [k for k in os.environ if k.startswith("HERMES_") or k in ("XDG_DATA_HOME", "XDG_CONFIG_HOME", "XDG_CACHE_HOME")]:
        del os.environ[cle]
    os.environ.update(HOME=str(maison), HERMES_DATA_DIR=str(maison / "donnees"), HERMES_API_TOKEN="essai", HERMES_STUDIO_PROFIL="leger",
                      HERMES_STUDIO_GENERATIONS=str(maison / "films"), PLAYWRIGHT_BROWSERS_PATH=navigateurs)


def _serveur() -> int:
    import uvicorn

    from backend.main import app

    port = _port()
    # `lifespan="off"` : ni reprise de travaux, ni modèle chargé, ni port de service pris.
    serveur = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, lifespan="off", log_level="critical"))
    threading.Thread(target=serveur.run, daemon=True).start()
    return port


@contextlib.contextmanager
def _cockpit(version: Path):
    port = _port()
    p = subprocess.Popen(["node", str(version / "frontend" / "node_modules" / "next" / "dist" / "bin" / "next"), "start",
                          "--hostname", "127.0.0.1", "--port", str(port)],
                         cwd=version / "frontend", stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(120):
            with contextlib.suppress(OSError):
                urllib.request.urlopen(f"http://127.0.0.1:{port}/dashboard", timeout=5).close()
                break
            time.sleep(0.5)
        else:
            raise RuntimeError("le cockpit construit ne répond pas")
        yield f"http://127.0.0.1:{port}"
    finally:
        p.terminate()
        p.wait(timeout=20)


class Visite:
    def __init__(self, page, nom: str, serveur: int, coupe: bool) -> None:
        self.page, self.nom, self.serveur, self.coupe = page, nom, serveur, coupe
        self.defauts: list[str] = []
        self.vus = 0
        self.ou = "ouverture"
        page.on("pageerror", lambda e: self.noter(f"erreur : {str(e)[:200]}"))
        page.route("**/api/v1/**", self._api)
        page.route("**/mobile/**", lambda r: r.abort())

    def noter(self, quoi: str) -> None:
        ligne = f"{self.nom}, {self.ou} : {quoi}"
        if ligne not in self.defauts:
            self.defauts.append(ligne)

    def _api(self, route) -> None:
        demande = route.request
        if self.coupe:
            return route.abort()
        if demande.method != "GET":
            return route.fulfill(status=503, json={"detail": "essai : lecture seule"})
        chemin = "/" + demande.url.split("/", 3)[3]
        try:
            rep = route.fetch(url=f"http://127.0.0.1:{self.serveur}{chemin}", headers={**demande.headers, "x-hermes-token": "essai"}, timeout=20_000)
        except Exception:  # noqa: BLE001 - page quittée avant la réponse, ou flux sans fin : l'écran, lui, doit tenir
            with contextlib.suppress(Exception):
                route.abort()
            return None
        if rep.status >= 500 and rep.status not in SANS_DEMARRAGE:
            self.noter(f"le serveur répond {rep.status} à {chemin.split('?')[0]}")
        with contextlib.suppress(Exception):
            route.fulfill(response=rep)
        return None

    def regarder(self, ou: str, attente: int) -> None:
        self.ou = ou
        self.page.wait_for_timeout(attente)
        self.vus += 1
        texte = self.page.inner_text("body").replace("\u2019", "'")
        if any(t in texte for t in TOMBE):
            self.noter("l'écran est tombé")

    def onglets(self, ou: str, liste: str = "[role=tablist]") -> None:
        """Chaque onglet, puis chaque onglet qu'il contient : c'est là qu'était le défaut."""
        noms = self.page.locator(f"{liste} [role=tab]")
        for i in range(noms.count()):
            if i >= noms.count() or not noms.nth(i).is_visible():
                continue
            nom = " ".join(noms.nth(i).inner_text().split())
            self.ou = f"{ou} > {nom}"
            # L'événement lui-même : un décor animé posé dessus retiendrait la souris de l'essai, pas celle de l'utilisateur.
            noms.nth(i).dispatch_event("click")
            self.regarder(f"{ou} > {nom}", 500)

    def tout(self, adresse: str, film: bool) -> None:
        self.page.goto(f"{adresse}/dashboard", wait_until="domcontentloaded")
        self.page.wait_for_selector(".b-lieux button", timeout=30_000)
        for lieu in LIEUX:
            if film and lieu != "Studio":
                continue
            self.ou = lieu
            self.page.locator(f'.b-rail button[aria-label^="{lieu}"]').first.click()
            self.regarder(lieu, 1500)
            if film:
                self.studio()
            else:
                self.onglets(lieu)

    def studio(self) -> None:
        self.page.get_by_role("button", name=f"Ouvrir {FILM}").first.click(timeout=10_000)
        self.regarder("Studio, film ouvert", 1200)
        self.page.get_by_role("button", name="Nouveau", exact=True).first.click(timeout=10_000)
        self.regarder("Studio, menu Nouveau", 300)
        self.page.keyboard.press("Escape")
        self.onglets("Studio", '[aria-label="Étapes du plan"]')
        # La colonne de gauche ouvre tout ce que contient le film, et chaque chose a ses réglages, son avis et son fichier à droite.
        for ligne in ("Personnages", "Décors", "Accessoires"):
            self.ou = f"Studio > {ligne}"
            self.page.locator(f'[aria-label="Contenu du film"] section[aria-label="{ligne}"] h3 button').first.dispatch_event("click")
            self.regarder(self.ou, 400)
        self.page.get_by_role("button", name="Tous les rushes du film").dispatch_event("click")
        self.ou = "Studio > Rushes"
        self.regarder(self.ou, 600)
        self.page.locator(".st-bouton-file").first.dispatch_event("click")
        self.ou = "Studio > File"
        self.regarder(self.ou, 400)
        self.page.keyboard.press("Escape")
        self.onglets("Studio", '[aria-label="Le film"]')


def essayer(version: Path) -> tuple[list[str], int]:
    from playwright.sync_api import sync_playwright

    serveur, defauts, vus = _serveur(), [], 0
    with _cockpit(version) as adresse, sync_playwright() as p:
        navigateur = p.chromium.launch()
        for nom, coupe, film in (("PC neuf", False, False), ("film commencé", False, True), ("serveur coupé", True, False)):
            contexte = navigateur.new_context(viewport={"width": 1440, "height": 900}, locale="fr-FR")
            v = Visite(contexte.new_page(), nom, serveur, coupe)
            try:
                v.tout(adresse, film)
            except Exception as exc:  # noqa: BLE001 - un écran qu'on ne peut plus parcourir est un défaut, pas une panne de l'essai
                v.noter(f"parcours interrompu : {str(exc).splitlines()[0][:200]}")
            defauts, vus = defauts + v.defauts, vus + v.vus
            contexte.close()
        navigateur.close()
    return defauts, vus


def main() -> int:
    version = Path(sys.argv[1]).resolve()
    maison = _maison()
    _environnement(maison)
    sys.path.insert(0, str(version))
    os.chdir(version)
    try:
        defauts, vus = essayer(version)
    finally:
        shutil.rmtree(maison, ignore_errors=True)
    print(f"{vus} écrans ouverts, {len(defauts)} défaut(s)")
    print("\n".join(defauts))
    # `_exit` : le serveur d'essai tourne dans un fil que rien n'attend.
    sys.stdout.flush()
    os._exit(1 if defauts else 0)


if __name__ == "__main__":
    main()
