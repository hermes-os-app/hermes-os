"""Les rendus rangés par projet, et leurs dossiers pilotés depuis l'écran (2026-12-12, demande de l'opérateur).

Tout tombait dans `Generations/studio/<étape>/`, quel que soit le film : les plans d'Orphée, d'Achille et des essais se
mêlaient, et ranger un rush voulait dire le déplacer à la main en perdant sa recette (`rendus.jsonl` le cherche par son
chemin). Ici, un rendu part dans `Projets/<projet>/<type>/` ou `Studio-sans-projet/<type>/`, et créer, renommer ou
déplacer passe par ces fonctions, qui emmènent avec le fichier sa jumelle muette, sa vignette et sa recette.
"""
from __future__ import annotations

import json
import logging
import os
import re
from typing import Any

from backend.studio import emplacements, rendus

logger = logging.getLogger("hermes_os.studio.projets")


class ProjetInvalide(ValueError):
    pass


_NOM = re.compile(r"^[\w][\w .-]{0,63}$")


def nom_valide(nom: Any) -> str:
    """Un nom de dossier sûr : lettres, chiffres, espace, `.`, `-`, `_` ; ni `/`, ni point en tête, ni `..`."""
    propre = str(nom or "").strip()
    if not _NOM.match(propre) or ".." in propre:
        raise ProjetInvalide(f"nom de projet refusé : « {propre} » (lettres, chiffres, espace, . - _)")
    return propre


def _racine_projets() -> str:
    return emplacements.sous(emplacements.PROJETS)


#: Ce qui peut représenter un projet à l'écran.
_VISIBLES = (".png", ".jpg", ".jpeg", ".webp", ".mp4", ".webm", ".mov")
#: Un projet ainsi nommé garde son image pour lui : l'accueil du Studio s'ouvre devant n'importe qui.
_DISCRET = re.compile(r"xxx|nsfw|adulte", re.IGNORECASE)


def _plans(dossier: str) -> tuple[int, int]:
    """Plans du film et plans qui ont une vidéo, d'après son `.studio.json` : ce qu'affiche l'accueil « Tes films »."""
    try:
        with open(os.path.join(dossier, ".studio.json"), encoding="utf-8") as f:
            t = json.load(f)
        plans = {p["id"] for p in t.get("plans", []) if not p.get("ecarte")}
        prets = {b.get("plan") for b in t.get("blocs", []) if str(b.get("choisi") or "").lower().endswith((".mp4", ".webm", ".mov"))}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):  # pas de film, ou un fichier abîmé : l'accueil s'ouvre quand même
        return 0, 0
    return len(plans), len(plans & prets)


def lister() -> list[dict[str, Any]]:
    """Les projets, par ordre alphabétique : nombre de rendus, date du dernier et image qui le représente.

    `apercu` est la dernière image ou vidéo rangée dans le projet : sans elle, quatorze projets se présentaient comme
    quatorze boutons identiques (2026-12-26). Un seul parcours du dossier sert aux trois.
    """
    racine = _racine_projets()
    try:
        noms = sorted(n for n in os.listdir(racine) if os.path.isdir(os.path.join(racine, n)) and not n.startswith("."))
    except OSError:
        return []
    sortie = []
    for n in noms:
        total, dernier, apercu = 0, 0.0, None
        for dossier, _, fichiers in os.walk(os.path.join(racine, n)):
            for x in fichiers:
                if x.startswith("."):
                    continue
                total += 1
                if not x.lower().endswith(_VISIBLES):
                    continue
                chemin = os.path.join(dossier, x)
                try:
                    date = os.stat(chemin).st_mtime
                except OSError:  # déplacé pendant le parcours
                    continue
                if date > dernier:
                    dernier, apercu = date, chemin
        plans, prets = _plans(os.path.join(racine, n))
        sortie.append({"nom": n, "plans": plans, "prets": prets, "fichiers": total, "modifie": dernier or None, "apercu": None if _DISCRET.search(n) else apercu})
    return sortie


def creer(nom: Any) -> str:
    propre = nom_valide(nom)
    dossier = os.path.join(_racine_projets(), propre)
    if os.path.exists(dossier):
        raise ProjetInvalide(f"le projet « {propre} » existe déjà")
    for s in emplacements.SOUS_DOSSIERS:
        os.makedirs(os.path.join(dossier, s), exist_ok=True)
    return propre


def suivre(correspondances: dict[str, str]) -> None:
    """Après un déplacement : recettes, verdicts, tableaux, conversations et plans préparés suivent leurs fichiers."""
    from backend.studio import controle, conversation, tableau

    rendus.reecrire(correspondances)
    controle.suivre(correspondances)
    tableau.suivre(correspondances)
    conversation.suivre(correspondances)
    preparee = emplacements.travail("nuit", "sequence.json")
    try:
        with open(preparee, encoding="utf-8") as f:
            avant = json.load(f)
        apres = rendus.remplacer(avant, correspondances)
        if apres != avant:
            with open(preparee + ".part", "w", encoding="utf-8") as f:
                json.dump(apres, f, ensure_ascii=False, indent=1)
            os.replace(preparee + ".part", preparee)
    except FileNotFoundError:
        pass
    except (OSError, ValueError):
        logger.warning("plans préparés non suivis", exc_info=True)


def renommer(ancien: Any, nouveau: Any) -> str:
    """Renomme le dossier et réécrit les chemins de ses rendus dans `rendus.jsonl`."""
    a, n = nom_valide(ancien), nom_valide(nouveau)
    source, cible = os.path.join(_racine_projets(), a), os.path.join(_racine_projets(), n)
    if not os.path.isdir(source):
        raise ProjetInvalide(f"projet introuvable : « {a} »")
    if os.path.exists(cible):
        raise ProjetInvalide(f"le projet « {n} » existe déjà")
    os.rename(source, cible)
    suivre({source: cible})
    return n


def prefixe_pour(prefixe: Any, projet: Any) -> Any:
    """Le préfixe de sortie d'un plan rangé dans `projet` : `Studio-sans-projet/<type>/x` → `Projets/<projet>/<type>/x`."""
    if not projet or not isinstance(prefixe, str):
        return prefixe
    p = nom_valide(projet)
    tete = emplacements.SANS_PROJET + "/"
    return f"{emplacements.PROJETS}/{p}/{prefixe[len(tete):]}" if prefixe.startswith(tete) else prefixe


def projet_de(relatif: str) -> str:
    """Le projet d'un chemin relatif à la racine : son nom, `""` pour Studio-sans-projet ou ailleurs."""
    parties = relatif.replace("\\", "/").split("/")
    return parties[1] if len(parties) > 2 and parties[0] == emplacements.PROJETS else ""


def jumeaux(chemin: str) -> list[str]:
    """Le rendu et ce qui l'accompagne : `x-audio.mp4` va avec `x.mp4` et `x.png` (même dossier), et un export avec sa
    couverture et sa fiche de publication."""
    dossier, nom = os.path.split(chemin)
    base, _ = os.path.splitext(nom)
    tige = base.removesuffix("-audio")
    try:
        voisins = os.listdir(dossier)
    except OSError:
        return [chemin]
    return sorted(os.path.join(dossier, f) for f in voisins
                  if os.path.isfile(os.path.join(dossier, f))
                  and (os.path.splitext(f)[0] in (tige, f"{tige}-audio", f"{tige}_couverture", f"{tige}.publication")))


def deplacer(relatif: str, projet: Any, type_: Any = "") -> list[str]:
    """Déplace un rush (et ses jumeaux) vers `Projets/<projet>/<type>` ou `Studio-sans-projet/<type>` ; sa recette suit.

    `type_` vide garde le sous-dossier actuel (`brouillons`, `cles`…). Rend les nouveaux chemins relatifs.
    """
    racine = os.path.realpath(emplacements.generations())
    source = os.path.realpath(os.path.join(racine, relatif))
    if not source.startswith(racine + os.sep) or not os.path.isfile(source):
        raise ProjetInvalide(f"rush introuvable : {relatif}")
    p = nom_valide(projet) if projet else ""
    t = nom_valide(type_) if type_ else os.path.basename(os.path.dirname(source))
    cible = os.path.join(racine, emplacements.dossier_rendu(p, t))
    if p and not os.path.isdir(os.path.join(racine, emplacements.PROJETS, p)):
        raise ProjetInvalide(f"projet introuvable : « {p} »")
    fichiers = jumeaux(source)
    deja = [f for f in fichiers if os.path.exists(os.path.join(cible, os.path.basename(f)))]
    if os.path.dirname(source) == cible:
        return [os.path.relpath(f, racine) for f in fichiers]
    if deja:
        raise ProjetInvalide(f"déjà présent à l'arrivée : {os.path.basename(deja[0])}")
    os.makedirs(cible, exist_ok=True)
    correspondances = {}
    for f in fichiers:
        arrivee = os.path.join(cible, os.path.basename(f))
        os.rename(f, arrivee)
        correspondances[f] = arrivee
    suivre(correspondances)
    return [os.path.relpath(a, racine) for a in correspondances.values()]


def renommer_rush(relatif: str, nom: Any) -> str:
    """Renomme un rush et ses jumeaux sans changer de dossier ; sa recette et son plan suivent. Rend le nouveau chemin."""
    racine = os.path.realpath(emplacements.generations())
    source = os.path.realpath(os.path.join(racine, relatif))
    if not source.startswith(racine + os.sep) or not os.path.isfile(source):
        raise ProjetInvalide(f"rush introuvable : {relatif}")
    base, ext = os.path.splitext(os.path.basename(source))
    propre = nom_valide(os.path.splitext(str(nom or "").strip())[0] if str(nom or "").strip().lower().endswith(ext.lower()) else nom)
    tige = base.removesuffix("-audio")
    if propre in (tige, base):
        return relatif
    dossier = os.path.dirname(source)
    correspondances = {}
    for f in jumeaux(source):
        suite = os.path.basename(f)[len(tige):]
        correspondances[f] = os.path.join(dossier, propre + suite)
    prise = next((c for c in correspondances.values() if os.path.exists(c)), None)
    if prise:
        raise ProjetInvalide(f"« {os.path.basename(prise)} » existe déjà")
    for avant, apres in correspondances.items():
        os.rename(avant, apres)
    suivre(correspondances)
    return os.path.relpath(correspondances[source], racine)
