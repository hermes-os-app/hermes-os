"""Ouvrir un écran de Hermes OS dans un navigateur à part, le photographier et le mesurer.

Sert à l'agent (audit E12 : le 2026-12-21, l'opérateur lui a demandé des captures de Hermes OS pour son site, il ne pouvait pas)
et à l'audit de la semaine (E11). Seule l'adresse locale du cockpit s'ouvre, seuls les écrans connus : ni le bureau, ni un
autre site, ni un clic."""
from __future__ import annotations

import os
import re
import time
from pathlib import Path
from typing import Any, Iterator, Optional

from backend.core import etat

ECRANS = ("dashboard", "quotidien", "conversation", "voice", "factory", "models", "neural", "studio", "garde", "reglages",
          "roles", "bancs", "capacites", "agents", "evolution", "governance", "security", "validation", "system", "cerveau",
          "omarchy")
TAILLES = {"large": (3440, 1440), "moyen": (1600, 900), "telephone": (390, 844)}
#: Un chargement 3D ou une liste lente : au-delà, la photo montrerait de toute façon ce que l'opérateur voit.
POSE_MS = 7000
CAPTURES_GARDEES = 40


class EcranInconnu(ValueError):
    pass


def adresse() -> str:
    return f"http://127.0.0.1:{os.environ.get('HERMES_FRONTEND_PORT', '3000')}"


def _controler(ecran: str, onglet: str, taille: str) -> None:
    if ecran not in ECRANS:
        raise EcranInconnu(f"écran inconnu : {ecran}. Connus : {', '.join(ECRANS)}")
    if taille not in TAILLES:
        raise EcranInconnu(f"taille inconnue : {taille}. Connues : {', '.join(TAILLES)}")
    if onglet and not re.fullmatch(r"[\w-]{1,80}", onglet):
        raise EcranInconnu("onglet : lettres, chiffres et tirets seulement")


def navigateur() -> Iterator[Any]:
    """Un Chromium sans tête, rendu 3D par le processeur : la carte reste aux modèles."""
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        from backend.applications.navigateur import pour_playwright

        nav = p.chromium.launch(args=["--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"], **pour_playwright(p))
        try:
            yield nav
        finally:
            nav.close()


def page_de(nav: Any, taille: str) -> Any:
    l, h = TAILLES[taille]
    tel = taille == "telephone"
    page = nav.new_context(viewport={"width": l, "height": h}, locale="fr-FR", has_touch=tel, is_mobile=tel).new_page()
    # Un écran ouvert par un programme n'est pas un écran dont l'opérateur se sert : il fausserait le bilan de la semaine.
    page.route("**/api/v1/bilan/ecran", lambda r: r.fulfill(status=200, content_type="application/json", body="{}"))
    return page


def ouvrir(page: Any, ecran: str, onglet: str = "") -> None:
    page.goto(f"{adresse()}/dashboard?vue={ecran}" + (f"&onglet={onglet}" if onglet else ""), wait_until="load", timeout=45_000)
    page.wait_for_timeout(POSE_MS)


def _ranger(dossier: Path) -> None:
    for vieux in sorted(dossier.glob("*.jpg"), key=lambda f: f.stat().st_mtime, reverse=True)[CAPTURES_GARDEES:]:
        vieux.unlink(missing_ok=True)


def capturer(ecran: str, onglet: str = "", taille: str = "moyen", *, nav: Optional[Any] = None) -> Path:
    from contextlib import contextmanager

    _controler(ecran, onglet, taille)
    dossier = etat.chemin("captures-ecran", "x").parent
    cible = dossier / f"{ecran}{'-' + onglet if onglet else ''}-{taille}-{time.strftime('%Y%m%d-%H%M%S')}.jpg"
    if nav is not None:
        return _photographier(nav, ecran, onglet, taille, cible)
    with contextmanager(navigateur)() as n:
        _photographier(n, ecran, onglet, taille, cible)
    _ranger(dossier)
    return cible


def _photographier(nav: Any, ecran: str, onglet: str, taille: str, cible: Path) -> Path:
    page = page_de(nav, taille)
    try:
        ouvrir(page, ecran, onglet)
        page.screenshot(path=str(cible), type="jpeg", quality=88)
    finally:
        page.context.close()
    if not cible.is_file() or cible.stat().st_size < 2000:
        raise RuntimeError("la capture est vide")
    return cible
