"""Ce que les verdicts de l'opérateur ont appris : réglages gardés, réglages refusés, et pourquoi (2026-12-23, audit D5).

Sur 535 rendus, un seul avait un verdict écrit : les raisons d'un refus vivaient dans la conversation, et le même
réglage repartait trois semaines plus tard. Chaque verdict garde désormais la recette du rendu jugé. Le Studio s'en sert
à trois endroits : la fiche propose ce qui a marché pour ce type de plan, le contrôle de méthode reconnaît un réglage déjà
refusé, et la conversation cite les raisons.

Rien n'est déduit d'un plan non jugé : un rendu gardé sur le disque n'est pas un rendu aimé.
"""
from __future__ import annotations

import json
import os
import re
from collections import Counter
from typing import Any, Optional

from backend.studio import controle, projets, reglages

#: Ce qui change à chaque plan sans rien dire du réglage : fichiers, place de sortie, durée, graine.
_PROPRES_AU_PLAN = {"graine", "prefixe", "secondes", "largeur", "hauteur", "suite_debut_s", "suite_fin_s", "debut_image", "images_max"}
_MEDIAS = {"image", "images", "audio", "video"}

_COMBAT = re.compile(r"\b(?:punch|kick|strike|slash|sword|blade|katana|fight|impact|dodge|parr(?:y|ies)|blow|claw)\w*\b", re.I)
_PAYSAGE = re.compile(r"\b(?:landscape|establishing|aerial|panorama|empty (?:street|room|hall)|skyline)\b", re.I)
TYPES_DE_PLAN = {"parole": "plans parlés", "combat": "plans d'action", "suite": "plans prolongés", "decor": "décors",
                 "jeu": "plans joués"}


def type_de_plan(consigne: str, parametres: dict[str, Any]) -> str:
    """Une famille grossière, lue dans la fiche : assez pour ne pas proposer à une réplique le réglage d'un combat."""
    if parametres.get("suite"):
        return "suite"
    if "<d>" in consigne:
        return "parole"
    if len(_COMBAT.findall(consigne)) >= 2:
        return "combat"
    return "decor" if _PAYSAGE.search(consigne) else "jeu"


def _comparables(workflow: str, p: dict[str, Any]) -> dict[str, Any]:
    """Les réglages qui font la différence d'un rendu à l'autre, sans ce qui est propre au plan."""
    genres = {r.nom: r.genre for r in reglages.REGLAGES.get(workflow, ())}
    return {k: v for k, v in (p or {}).items()
            if k in genres and genres[k] not in _MEDIAS and k not in _PROPRES_AU_PLAN and v not in (None, "")}


def _cle(v: Any) -> str:
    return json.dumps(v, ensure_ascii=False, sort_keys=True)


def lire(workflow: str = "", projet: Optional[str] = None) -> list[dict[str, Any]]:
    """Les rendus jugés, du plus récent au plus ancien. `projet` : nom, `""` pour ceux sans projet, `None` pour tous."""
    from backend.studio import emplacements

    racine = os.path.realpath(emplacements.generations())
    sortie = []
    for chemin, v in controle.tous().items():
        d = projets.projet_de(os.path.relpath(chemin, racine))
        if (workflow and v.get("workflow") != workflow) or (projet is not None and d != projet):
            continue
        sortie.append({**v, "chemin": chemin, "projet": d})
    return sorted(sortie, key=lambda v: float(v.get("quand") or 0), reverse=True)


def ce_qui_marche(workflow: str, consigne: str, parametres: dict[str, Any], projet: str = "") -> dict[str, Any]:
    """Les réglages gardés pour ce type de plan, et les raisons des derniers refus. Le projet ouvert passe d'abord."""
    genre = type_de_plan(consigne, parametres)
    juges = [v for v in lire(workflow) if v.get("type") == genre]
    juges.sort(key=lambda v: v["projet"] != projet)
    gardes = [v for v in juges if v["verdict"] == "ok"]
    refuses = [v for v in juges if v["verdict"] == "refaire"]
    fiche = {r.nom: r for r in reglages.REGLAGES.get(workflow, ())}
    actuels = _comparables(workflow, parametres)
    pour, contre = Counter(), Counter()
    valeurs: dict[tuple[str, str], Any] = {}
    for compte, lot in ((pour, gardes), (contre, refuses)):
        for v in lot:
            for k, x in _comparables(workflow, v.get("parametres") or {}).items():
                compte[(k, _cle(x))] += 1
                valeurs[(k, _cle(x))] = x
    # Deux plans gardés au moins, et plus souvent gardé que refusé : un seul essai réussi peut ne rien devoir au réglage.
    bons = [(k, n) for k, n in pour.most_common() if n >= 2 and n > contre[k] and _cle(actuels.get(k[0])) != k[1]]
    vus: set[str] = set()
    propositions = []
    for (nom, cle), n in bons:
        if nom in vus:
            continue
        vus.add(nom)
        propositions.append({"nom": nom, "libelle": fiche[nom].libelle, "valeur": valeurs[(nom, cle)], "gardes": n,
                             "refuses": contre[(nom, cle)]})
    return {"type": genre, "libelle": TYPES_DE_PLAN[genre], "gardes": len(gardes), "refuses": len(refuses),
            "reglages": propositions[:5],
            "raisons": [{"identifiant": v.get("identifiant") or os.path.basename(v["chemin"]), "verdict": v["verdict"],
                         "note": v["note"]} for v in juges if v.get("note")][:5]}


def deja_refuse(workflow: str, consigne: str, parametres: dict[str, Any]) -> Optional[dict[str, Any]]:
    """La règle « déjà refusé » du contrôle de méthode : même consigne, mêmes réglages, même graine, donc même image."""
    genres = {r.nom: r.genre for r in reglages.REGLAGES.get(workflow, ())}

    def empreinte(c: str, p: dict[str, Any]) -> str:
        # Les fichiers se comparent par leur nom : un rendu choisi à l'écran voyage sous sa copie dans l'entrée de ComfyUI.
        return _cle([" ".join(c.split()), {k: v for k, v in (p or {}).items()
                                           if k in genres and genres[k] not in _MEDIAS and v not in (None, "")}])

    voulue = empreinte(consigne, parametres)
    for v in lire(workflow):
        if v["verdict"] == "refaire" and v.get("consigne") and empreinte(str(v["consigne"]), v.get("parametres") or {}) == voulue:
            return {"id": "deja_refuse", "titre": "Un essai différent de ceux déjà refusés", "etat": "a_revoir", "mots": "",
                    "explication": f"Même consigne, mêmes réglages, même graine que « {v.get('identifiant')} », refusé : {v['note']}",
                    "source": "tes verdicts",
                    "correction": {"libelle": "Changer la graine", "champ": "graine",
                                   "valeur": (int((parametres or {}).get("graine") or 0) + 101) % 2**31}}
    return None


__all__ = ["TYPES_DE_PLAN", "ce_qui_marche", "deja_refuse", "lire", "type_de_plan"]
