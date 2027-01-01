"""Garde contre la régression : un livrable validé qui a disparu ou été vidé est rétabli depuis son point de restauration.

Chaque incrément validé pose un point de restauration (`points[tâche]`). Une réparation ou un incrément suivant qui efface
ou vide un fichier déjà validé empile sinon des correctifs sur un socle amputé : la Factory le sait par le contrôle, mais
rien ne le rétablissait. Ici, lecture seule du point (`contenu_avant`) puis réécriture du seul fichier perdu — pas de
restauration globale, qui défairait aussi le travail légitime de l'incrément en cours.
"""
from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)


def retablir(plan: list[dict], faites: list[str], points: dict[str, str], workspace: str) -> list[str]:
    """Les livrables rétablis (chemins relatifs) ; `[]` si rien n'était perdu ou si le point manque."""
    from backend.checkpoints import checkpoint as cp

    racine = Path(workspace).resolve()
    retablis: list[str] = []
    for tache in plan:
        point = points.get(tache.get("id", ""))
        if tache.get("id") not in faites or not point:
            continue
        for livrable in tache.get("livrables") or []:
            chemin = (racine / livrable).resolve()
            if livrable.endswith("/") or not chemin.is_relative_to(racine):
                continue
            if chemin.is_file() and chemin.stat().st_size > 0:
                continue
            try:
                avant = cp.contenu_avant(point, livrable)
            except Exception:  # noqa: BLE001 — un point illisible ne bloque pas la construction
                logger.warning("point %s illisible pour %s", point, livrable, exc_info=True)
                continue
            if not avant or not avant.strip():
                continue
            chemin.parent.mkdir(parents=True, exist_ok=True)
            chemin.write_text(avant, encoding="utf-8")
            retablis.append(livrable)
    if retablis:
        logger.warning("livrables validés perdus, rétablis depuis leur point de restauration : %s", ", ".join(retablis))
    return retablis


def dire(retablis: list[str]) -> str:
    """La phrase ajoutée au problème de la réparation suivante."""
    return ("Hermes OS a rétabli des fichiers déjà validés que l'incrément avait effacés ou vidés : "
            + ", ".join(retablis) + ". Ne les supprime pas et ne les vide pas.") if retablis else ""
