"""La corbeille des rushes : écarter un rendu depuis l'écran sans le perdre (2026-12-16, demande de l'opérateur).

Trier des centaines de rushes se faisait au gestionnaire de fichiers, donc sans la jumelle muette ni la recette, et sans
retour. Un rush jeté ici part sous `.travail/corbeille/<jeton>/` avec tout ce qui l'accompagne et une fiche qui dit d'où
il vient : le reprendre le remet exactement à sa place, recette et tableau compris. Il y reste 30 jours.

La corbeille est sur le même disque que les rendus : jeter est un renommage, immédiat, mais il ne rend pas de place. Seul
`vider` libère le disque, et l'écran le demande toujours.
"""
from __future__ import annotations

import json
import logging
import os
import shutil
import time
import uuid
from typing import Any, Iterable

from backend.studio import emplacements, projets

logger = logging.getLogger("hermes_os.studio.corbeille")

JOURS = 30
_FICHE = "fiche.json"


def _racine() -> str:
    return emplacements.travail("corbeille")


def jeter(relatif: str, occupes: Iterable[str] = ()) -> str:
    """Déplace un rush et ses jumeaux dans la corbeille. Rend le jeton qui le reprend.

    `occupes` : les fichiers que la file attend encore ; les jeter ferait échouer un rendu des heures plus tard.
    """
    racine = os.path.realpath(emplacements.generations())
    source = os.path.realpath(os.path.join(racine, relatif))
    travail = os.path.realpath(emplacements.travail())
    if not source.startswith(racine + os.sep) or source.startswith(travail + os.sep) or not os.path.isfile(source):
        raise projets.ProjetInvalide(f"rush introuvable : {relatif}")
    fichiers = projets.jumeaux(source)
    if not any(os.path.splitext(f)[0].endswith("-audio") for f in fichiers):
        # Sans jumelle sonore, l'écran montre chaque fichier à part : dans les anciens projets, `scene3.png` est une image
        # clé et `scene3.mp4` son plan. Jeter l'une emporterait l'autre sans que rien ne l'ait annoncé.
        fichiers = [source]
    pris = {os.path.realpath(x) for x in occupes} & set(fichiers)
    if pris:
        raise projets.ProjetInvalide(f"« {os.path.basename(next(iter(pris)))} » sert à un plan de la file")
    jeton = f"{int(time.time())}-{uuid.uuid4().hex[:8]}"
    dossier = os.path.join(_racine(), jeton)
    os.makedirs(dossier)
    fiche = {"le": time.time(), "origine": source, "fichiers": [{"origine": f, "nom": os.path.basename(f)} for f in fichiers]}
    # La fiche d'abord : un arrêt au milieu laisse des fichiers qu'on sait encore remettre à leur place.
    with open(os.path.join(dossier, _FICHE), "w", encoding="utf-8") as f:
        json.dump(fiche, f, ensure_ascii=False)
    # Recettes et tableaux gardent l'ancien chemin : repris, le rush les retrouve tels quels.
    for f in fichiers:
        os.rename(f, os.path.join(dossier, os.path.basename(f)))
    return jeton


def _lire(jeton: str) -> dict[str, Any]:
    dossier = os.path.join(_racine(), os.path.basename(jeton))
    try:
        with open(os.path.join(dossier, _FICHE), encoding="utf-8") as f:
            fiche = json.load(f)
    except (OSError, ValueError) as e:
        raise projets.ProjetInvalide("cet élément n'est plus dans la corbeille") from e
    return {**fiche, "jeton": os.path.basename(jeton), "dossier": dossier}


def lister() -> list[dict[str, Any]]:
    """Le contenu, du plus récent au plus ancien ; ce qui a plus de 30 jours est vidé au passage."""
    try:
        jetons = os.listdir(_racine())
    except OSError:
        return []
    limite, sortie = time.time() - JOURS * 86400, []
    for j in jetons:
        try:
            f = _lire(j)
        except projets.ProjetInvalide:
            continue
        if float(f.get("le") or 0) < limite:
            vider([j])
            continue
        principal = os.path.join(f["dossier"], os.path.basename(f["origine"]))
        octets = sum(os.path.getsize(p) for x in f["fichiers"] if os.path.isfile(p := os.path.join(f["dossier"], x["nom"])))
        sortie.append({"jeton": f["jeton"], "le": f["le"], "nom": os.path.basename(f["origine"]), "absolu": principal,
                       "projet": projets.projet_de(os.path.relpath(f["origine"], os.path.realpath(emplacements.generations()))),
                       "octets": octets, "jours_restants": max(0, int((float(f["le"]) - limite) // 86400))})
    return sorted(sortie, key=lambda x: x["le"], reverse=True)


def reprendre(jeton: str) -> str:
    """Remet le rush d'où il vient. Refuse d'écraser un fichier qui a pris sa place."""
    fiche = _lire(jeton)
    paires = [(os.path.join(fiche["dossier"], x["nom"]), x["origine"]) for x in fiche["fichiers"]]
    paires = [(ici, la) for ici, la in paires if os.path.isfile(ici)]
    prise = next((la for _, la in paires if os.path.exists(la)), None)
    if prise:
        raise projets.ProjetInvalide(f"un autre fichier a pris sa place : {os.path.basename(prise)}")
    for ici, la in paires:
        os.makedirs(os.path.dirname(la), exist_ok=True)
        os.rename(ici, la)
    shutil.rmtree(fiche["dossier"], ignore_errors=True)
    return fiche["origine"]


def vider(jetons: Iterable[str]) -> int:
    """Suppression définitive. Rend les octets libérés."""
    liberes = 0
    for j in jetons:
        fiche = _lire(j)
        for x in fiche["fichiers"]:
            p = os.path.join(fiche["dossier"], x["nom"])
            liberes += os.path.getsize(p) if os.path.isfile(p) else 0
        shutil.rmtree(fiche["dossier"])
        logger.info("corbeille vidée : %s", fiche["origine"])
    return liberes


__all__ = ["JOURS", "jeter", "lister", "reprendre", "vider"]
