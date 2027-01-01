"""H2 (Factory v4) : deux autres stratégies, chacune tracée, avant qu'un travail ne passe BLOCKED.

Un blocage d'épuisement (réparations épuisées, findings qui reviennent, incrément en échec, verdict illisible) disait
souvent « cette session, ce modèle, cette taille de tâche » plutôt que « ce travail est impossible ». Avant de rendre la
main à l'opérateur, la Factory change une seule chose à la fois et repart de la construction :

1. `session_neuve` : chaque rôle repart d'une session vierge (l'historique saturé de la tentative ratée ne suit pas) ;
2. `autre_modele` : les rôles qui écrivent passent sur le premier repli du catalogue ;
3. `tache_decoupee` : chaque tâche du plan est recoupée à un livrable par incrément.

Une stratégie inapplicable (aucun repli, plan déjà à un livrable) est sautée. Au-delà de `ESSAIS_MAX`, le blocage tient.
Hermes OS ne raisonne pas à la place de l'agent : il ne change que le cadre (session, modèle, taille), jamais le contenu.
"""
from __future__ import annotations

import re
import time
from typing import Any, Optional

ESSAIS_MAX = 2
ORDRE = ("session_neuve", "autre_modele", "tache_decoupee")
#: Les blocages d'épuisement. Les autres (contexte manquant, approbation, sécurité) ne se règlent pas en changeant de cadre.
CODES = frozenset({"reprises_epuisees", "stagnation", "increment_en_echec", "verdict_invalide"})


def tests_rouges(texte: str) -> set[str]:
    """Les tests en échec que nomme une sortie de pytest : fonctions, et fichiers qui ne se chargent pas."""
    return set(re.findall(r"^_{3,} (?:ERROR collecting )?([\w./\[\]-]+) _{3,}$", texte, re.M))


def essais(travail: dict[str, Any]) -> list[dict[str, Any]]:
    return list(((travail.get("changements") or {}).get("h2") or {}).get("essais") or [])


def _modele_de_repli(servis: tuple[str, ...] = ()) -> Optional[str]:
    from backend.factory import modeles
    from backend.factory.roles import registre

    try:
        tag = modeles.modele_du_role(registre().role("FACTORY_BUILDER"))
    except Exception:  # noqa: BLE001 — sans catalogue, la stratégie est simplement inapplicable
        return None
    return modeles.repli_ressource(tag, essayes=servis)


def _plan_recoupe(plan: list[dict[str, Any]]) -> Optional[list[dict[str, Any]]]:
    from backend.factory import consignes

    if not any(len(t.get("livrables") or []) > 1 for t in plan):
        return None
    return consignes.decouper_plan(plan, taille=1)


def suivante(travail: dict[str, Any], code: str, detail: str = "", *, repli=_modele_de_repli,
             servis: tuple[str, ...] = ()) -> Optional[dict[str, Any]]:
    """Les champs à écrire pour la stratégie suivante (`changements`, `plan`, `reprises`), ou None : le blocage tient."""
    if code not in CODES:
        return None
    faits = essais(travail)
    if len(faits) >= ESSAIS_MAX:
        return None
    deja = {e["strategie"] for e in faits}
    ch = dict(travail.get("changements") or {})
    h2 = dict(ch.get("h2") or {})
    for nom in ORDRE:
        if nom in deja:
            continue
        champs: dict[str, Any] = {}
        if nom == "autre_modele":
            # Le repli se calcule hors des modèles déjà servis aux rôles qui écrivent : m4 du 2026-11-15, Gyro refusé faute
            # de RAM était déjà remplacé par Tiel, et « autre modèle » reprenait Tiel, qui bouclait sur « / ».
            tag = repli(servis)
            if not tag or tag in servis:
                continue
            h2["modele"] = tag
        elif nom == "tache_decoupee":
            plan = _plan_recoupe(travail.get("plan") or [])
            if plan is None:
                continue
            champs["plan"] = plan
        h2["generation"] = len(faits) + 1  # toute stratégie repart de sessions vierges
        h2["essais"] = faits + [{"strategie": nom, "code": code, "detail": detail[:500], "le": time.time(),
                                 "cycle": travail.get("cycle")}]
        ch["h2"] = h2
        ch.pop("echec", None)
        return {**champs, "changements": ch, "reprises": 0, "strategie": nom}
    return None


def portee(base: str, travail: dict[str, Any]) -> str:
    g = int(((travail.get("changements") or {}).get("h2") or {}).get("generation") or 0)
    return f"{base}:h2-{g}" if g else base


def modele_impose(travail: dict[str, Any], ecrit: bool) -> str:
    return (((travail.get("changements") or {}).get("h2") or {}).get("modele") or "") if ecrit else ""
