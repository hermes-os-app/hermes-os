"""Mini-applications du chat : un formulaire, un calculateur, un tableau à trier, affichés sous la réponse (2026-12-26).

Le HTML vient d'un modèle : il s'affiche dans un cadre sans réseau, sans accès à Hermes OS ni à ses jetons (`mini-application.tsx`). Le
dialogue avec la page suit la norme MCP Apps ; ce que la mini-application renvoie remplit la saisie, et l'opérateur envoie.
"""
from __future__ import annotations

import hashlib
import json
import re
from html import unescape
from typing import Any

from backend.applications.service import ApplicationRefusee
from backend.core import etat
from backend.core.ecriture_atomique import ecrire_texte

TAILLE_MAX = 200_000


def _fichier(ident: str):
    if not re.fullmatch(r"mini_[0-9a-f]{12}", ident):
        raise ApplicationRefusee("mini-application inconnue")
    return etat.chemin("applications", "mini", f"{ident}.json")


def deposer(titre: str, html: str) -> dict[str, Any]:
    # Un modèle rend volontiers son HTML dans un bloc de code.
    html = re.sub(r"^\s*```(?:html)?\s*\n|\n```\s*$", "", html).strip()
    if not re.search(r"<[a-z][^>]*>", html, re.I):
        raise ApplicationRefusee("`html` doit contenir la page à afficher")
    if len(html) > TAILLE_MAX:
        raise ApplicationRefusee("mini-application trop longue (200 000 caractères au plus)")
    if m := re.search(r"<(?:script|link)[^>]+(?:src|href)\s*=\s*[\"']?(https?:)?//", html, re.I):
        raise ApplicationRefusee(f"rien ne se charge d'internet ici ({m[0][:60]}…) : écris le script et le style dans la page")
    # Qwen4 écrit le titre dans la page et l'oublie à côté : deux allers-retours pour rien (2026-12-26).
    if not titre.strip() and (m := re.search(r"<title[^>]*>(.*?)</title>", html, re.I | re.S)):
        titre = unescape(" ".join(m[1].split()))
    titre = titre.strip()[:80] or "Mini-application"
    # L'identifiant vient du contenu : Qwen4 a redemandé 25 fois la même page, et 25 identifiants neufs passaient pour des
    # progrès aux yeux du garde-boucle de l'agent (2026-12-26). La même page rend la même réponse, sans double sur le disque.
    empreinte = hashlib.sha256(f"{titre}\n{html}".encode()).hexdigest()[:12]
    d = {"id": f"mini_{empreinte}", "titre": titre}
    ecrire_texte(_fichier(d["id"]), json.dumps({**d, "html": html}, ensure_ascii=False))
    return d


def lire(ident: str) -> dict[str, Any]:
    f = _fichier(ident)
    try:
        return json.loads((f if f.is_file() else f.parent / "retirees" / f.name).read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError) as exc:
        raise ApplicationRefusee("cette mini-application n'est plus là") from exc


def lister() -> list[dict[str, Any]]:
    """Les mini-pages gardées, la plus récente d'abord."""
    lignes = []
    for f in _fichier("mini_" + "0" * 12).parent.glob("mini_*.json"):
        try:
            lignes.append({"id": f.stem, "titre": json.loads(f.read_text(encoding="utf-8"))["titre"], "quand": f.stat().st_mtime, "octets": f.stat().st_size})
        except (OSError, ValueError, KeyError):
            continue
    return sorted(lignes, key=lambda x: -x["quand"])


def retirer(ident: str) -> dict[str, Any]:
    """Hors de la galerie, pas hors du disque : la conversation qui l'a faite la montre toujours."""
    f = _fichier(ident)
    if not f.is_file():
        raise ApplicationRefusee("cette mini-application n'est plus là")
    a_part = f.parent / "retirees"
    a_part.mkdir(exist_ok=True)
    f.replace(a_part / f.name)
    return {"retiree": True}
