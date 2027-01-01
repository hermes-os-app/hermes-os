"""Le contexte d'un espace projet, injecté dans une conversation liée.

Borné et rapporté (lot 6, 2026-10-14) : un budget de caractères, les
instructions d'abord, puis les documents dans l'ordre de dépôt — et un
rapport qui dit, pour chacun, ce qui est réellement parti au modèle :
complet, tronqué, ou omis avec sa raison. L'inspecteur de contexte affiche
ce rapport ; il ne suppose rien de plus.

Ne lit **jamais** le dossier de travail du projet : l'association d'une
conversation à un projet n'est pas une permission de fichier. Le dossier
reste l'affaire des outils de workspace, sous Aegis.
"""
from __future__ import annotations

import hashlib
from typing import Any

#: ~1 500 jetons à 4 caractères par jeton : de quoi porter des consignes et
#: un ou deux documents courts, sans manger la fenêtre d'un modèle à 32k.
BUDGET_CAR = 6000


def contexte_projet(project_id: str, budget: int = BUDGET_CAR) -> tuple[str, dict[str, Any]]:
    """(texte à injecter, rapport). Texte vide si rien à dire ; ne lève jamais."""
    if not project_id:
        return "", {}
    try:
        from backend.projects.documents import lister
        from backend.projects.store import get_project_store

        projet = get_project_store().get(project_id)
        if projet is None:
            return "", {"projet": project_id, "erreur": "projet introuvable"}
        documents = lister(project_id, avec_contenu=True)
    except Exception as exc:  # noqa: BLE001 - une conversation ne casse pas pour ça
        return "", {"projet": project_id, "erreur": f"contexte illisible : {type(exc).__name__}"}

    reste = budget
    parties: list[str] = [f"--- Espace projet : {projet.name} ({projet.type_effectif}) ---"]
    rapport: dict[str, Any] = {"projet": project_id, "nom": projet.name, "type": projet.type_effectif,
                               "budget_car": budget, "instructions": None, "documents": []}
    instructions = (projet.instructions or "").strip()
    if instructions:
        pris = instructions[:reste]
        parties += ["Consignes de l'opérateur pour ce projet :", pris]
        reste -= len(pris)
        rapport["instructions"] = {"car": len(instructions), "injecte_car": len(pris),
                                   "etat": "complet" if len(pris) == len(instructions) else "tronque"}
    for d in documents:
        entree = {"nom": d["nom"], "taille": d["taille"]}
        if d["etat"] != "intact":
            entree.update(etat="omis", raison=f"fichier {d['etat'].replace('_', ' ')}")
        elif reste < 200:
            entree.update(etat="omis", raison="budget de contexte épuisé")
        else:
            texte = d.get("contenu", "")
            pris = texte[:reste - 40]
            parties += [f"### Document : {d['nom']}", pris]
            reste -= len(pris) + 40
            entree.update(etat="complet" if len(pris) == len(texte) else "tronque", injecte_car=len(pris))
        rapport["documents"].append(entree)
    if not instructions and not any(e.get("etat") in ("complet", "tronque") for e in rapport["documents"]):
        rapport["injecte_car"] = 0
        return "", rapport
    texte = "\n".join(parties)
    rapport["injecte_car"] = len(texte)
    rapport["empreinte"] = hashlib.sha256(texte.encode()).hexdigest()[:16]
    return texte, rapport
