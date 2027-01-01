"""La situation opérationnelle que lit le Cockpit — une projection, rien de plus.

## Pourquoi une route de plus

Le Cockpit doit dire, d'un regard, ce qui travaille, ce qui attend un
humain et si le dernier résultat est vérifié. Ces trois réponses vivent
dans `projection.projeter`, une exécution à la fois ; `lister` n'en
donne que la forme courte, sans qualité ni tâche courante. Les obtenir
depuis le navigateur coûtait une requête par exécution, recomposées dans
le désordre — et la liste `/missions`, la seule que le Cockpit lisait,
annonçait `RUNNING` pour une mission qu'aucun processus ne portait plus
(`interrompue` côté projection, mesuré le 2026-10-08).

## Ce qu'elle s'interdit

Elle **n'invente aucun état** : chaque champ vient de `projeter`/`lister`
ou du `ResourceManager`. Elle ne recopie pas la santé, les approbations
ni les ressources, que le Cockpit lit déjà par leurs routes — les
dupliquer ici ferait deux instantanés du même fait, à deux âges
différents. Elle ne mute rien : pas d'appel à `check_thresholds`, qui
publie des événements.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Optional

logger = logging.getLogger("hermes_os.runs.situation")

#: Une exécution que quelque chose fait — ou devrait faire — avancer.
PHASES_ACTIVES = ("en_cours", "planification", "attente_approbation", "pause")
#: Connue comme active, mais plus aucune marche ne la porte.
PHASE_INTERROMPUE = "interrompue"
PHASES_TERMINALES = ("terminee", "echouee", "annulee")

#: Les défauts que `mission/verification.py` sait nommer (voir
#: `types/hermes.ts::MissionVerification`). Seuls leurs noms remontent :
#: le détail reste dans la vue d'exécution.
DEFAUTS_NOMMES = ("livrable_vide", "sql_casse", "test_tautologique",
                  "faux_paquet", "imports_remontent")


def _executions(listees: int) -> int:
    """Tout l'historique du registre. La liste des travaux s'arrête à cent : le Foyer annonçait « 100 exécutions » pour
    1 613 (2026-12-23)."""
    try:
        from backend.runs.registre import Registre

        return max(Registre().compter(), listees)
    except Exception:  # noqa: BLE001 — le registre illisible ne prive pas le Foyer du reste
        logger.debug("registre des exécutions non compté", exc_info=True)
        return listees


def _routage_recent(projection: dict) -> Optional[dict]:
    """La dernière décision de routage **enregistrée** pour cette exécution.

    Lue sur la tâche, telle que le journal `execution.routage` l'a posée ;
    jamais la recommandation du planificateur (`recommande`), qui n'est pas
    ce qui a tourné.
    """
    meilleure: Optional[dict] = None
    for tache in (projection.get("plan") or {}).get("taches") or []:
        routage = tache.get("routage")
        if not routage:
            continue
        candidat = {
            "execution": projection["id"],
            "tache": tache.get("titre") or tache.get("id"),
            "horodatage": routage.get("timestamp"),
            "modele": routage.get("modele") or tache.get("modele_servi") or "",
            "modele_demande": routage.get("modele_demande") or "",
            "runtime_servi": routage.get("runtime_servi") or "",
            "runtime_demande": routage.get("runtime_demande") or "",
            "fournisseur": routage.get("fournisseur") or "",
            "raison": routage.get("raison") or "",
            "arbitrage": routage.get("arbitrage") or None,
            "contexte_requis": routage.get("contexte_requis"),
            "contexte_servi": routage.get("contexte_servi"),
        }
        if meilleure is None or (candidat["horodatage"] or "") >= (meilleure["horodatage"] or ""):
            meilleure = candidat
    return meilleure


def _verification(v: Any) -> Optional[dict]:
    if not isinstance(v, dict):
        return None
    tests = v.get("tests") if isinstance(v.get("tests"), dict) else None
    manifeste = v.get("manifeste") if isinstance(v.get("manifeste"), dict) else None
    return {
        "verdict": v.get("verdict"),
        "measured": v.get("measured"),
        "verified": v.get("verified"),
        "contradicted": v.get("contradicted"),
        "mesure_impossible": v.get("mesure_impossible"),
        "summary": v.get("summary"),
        "tests": ({"ran": tests.get("ran"), "passed": tests.get("passed"),
                   "reason": tests.get("reason")} if tests else None),
        "manquants": len((manifeste or {}).get("manquants") or []) if manifeste else None,
        "defauts": [nom for nom in DEFAUTS_NOMMES if v.get(nom)],
        "tests_echouent": bool(v.get("tests_echouent")),
    }


def _resume(p: dict) -> dict:
    """La part d'une projection qu'un regard peut lire."""
    taches = (p.get("plan") or {}).get("taches") or []
    # Une exécution annulée garde des nœuds `running` que plus rien ne
    # fait tourner (mesuré : objectif annulé, cinq tâches « en cours ») :
    # passé une phase terminale, il n'y a plus de tâche courante.
    terminale = p.get("phase") in PHASES_TERMINALES
    courante = None if terminale else next(
        (t for t in taches if t.get("id") == p.get("tache_courante")), None)
    if courante is None and p.get("phase") in PHASES_ACTIVES + (PHASE_INTERROMPUE,):
        # Pas de tâche `running` (pause, accord attendu, interruption) : la
        # tâche où l'exécution s'est arrêtée est la première non terminée.
        courante = next((t for t in taches if t.get("statut") not in ("completed", "skipped")), None)
    run = (courante or {}).get("run") or {}
    projet = p.get("projet") or None
    resultat = p.get("resultat") or {}
    return {
        "id": p["id"],
        "mode": p["mode"],
        "mission_id": p.get("mission_id") or "",
        "goal_id": p.get("goal_id") or "",
        "titre": p.get("titre") or "",
        "statut": p.get("statut"),
        "phase": p.get("phase"),
        "vivant": bool(p.get("vivant")),
        "raison": p.get("raison") or "",
        "cree_le": p.get("cree_le"),
        "demarre_le": p.get("demarre_le"),
        "fini_le": p.get("fini_le"),
        "projet": ({"id": projet.get("id"), "nom": projet.get("nom"),
                    "racine": projet.get("racine"), "validation": projet.get("validation")}
                   if projet else None),
        "progression": p.get("progression"),
        "tache": ({
            "id": courante.get("id"),
            "titre": courante.get("titre"),
            "statut": courante.get("statut"),
            "en_cours": courante.get("id") == p.get("tache_courante"),
            "modele": courante.get("modele_servi") or "",
            "runtime": courante.get("runtime_servi") or "",
            "agent": run.get("agent") or "",
            "tentatives": courante.get("tentatives") or 0,
            "erreurs": len(courante.get("erreurs") or []),
        } if courante else None),
        "approbation_en_attente": p.get("approbation_en_attente"),
        "approbations": [a.get("id") for a in p.get("approbations") or [] if a.get("id")],
        "porte_previsionnelle": p.get("porte_previsionnelle"),
        "qualite": p.get("qualite"),
        "verification": _verification(p.get("verification")),
        "budget": p.get("budget"),
        "recuperation": p.get("recuperation") or [],
        "erreurs": len(resultat.get("erreurs") or []),
        "routage": _routage_recent(p),
    }


def _seuils_ressources() -> Optional[dict]:
    """Les seuils que le `ResourceManager` applique, lus — jamais redits.

    Le Cockpit qualifie la pression VRAM avec **ces** chiffres : une
    seconde règle écrite côté navigateur divergerait de celle qui décide
    vraiment des alertes.
    """
    try:
        from backend.runtime.resources import routes as ressources
        from backend.runtime.resources.resource_manager import TEMPERATURE_ALERTE_C
        from backend.runtime.resources.resource_models import ResourceType

        gestionnaire = ressources._manager  # noqa: SLF001
        if gestionnaire is None:
            return None
        limites = gestionnaire._limits  # noqa: SLF001
        sortie = {}
        for cle, type_ in (("vram", ResourceType.VRAM), ("ram", ResourceType.RAM)):
            limite = limites.get(type_)
            if limite is not None:
                sortie[cle] = {"alerte_pct": round(limite.warning_threshold_pct * 100, 1),
                               "critique_pct": round(limite.critical_threshold_pct * 100, 1)}
        sortie["temperature_alerte_c"] = TEMPERATURE_ALERTE_C
        return sortie
    except Exception:  # noqa: BLE001
        logger.debug("seuils de ressources illisibles", exc_info=True)
        return None


def situation(recents: int = 6, preparation: int = 3) -> dict:
    from backend.runs.projection import lister, projeter

    lignes = lister(100)
    actives = [l for l in lignes if l["phase"] in PHASES_ACTIVES or l.get("vivant")]
    interrompues = [l for l in lignes if l["phase"] == PHASE_INTERROMPUE and not l.get("vivant")]
    en_preparation = [l for l in lignes if l["phase"] == "preparation"][:preparation]
    terminales = [l for l in lignes if l["phase"] in PHASES_TERMINALES][:recents]

    def projeter_resume(ligne: dict) -> Optional[dict]:
        try:
            p = projeter(ligne["id"])
        except Exception:  # noqa: BLE001 - une exécution illisible ne coûte pas le reste
            logger.debug("projection de %s impossible", ligne["id"], exc_info=True)
            return None
        return _resume(p) if p is not None else None

    def bloc(liste: list[dict]) -> list[dict]:
        return [r for r in (projeter_resume(l) for l in liste) if r is not None]

    blocs = {
        "actives": bloc(actives),
        "interrompues": bloc(interrompues),
        "preparation": bloc(en_preparation),
        "recentes": bloc(terminales),
    }
    approbations_liees: dict[str, str] = {}
    routages = []
    for resumes in blocs.values():
        for r in resumes:
            for identifiant in r["approbations"]:
                approbations_liees.setdefault(identifiant, r["id"])
            if r["routage"]:
                routages.append(r["routage"])
    routages.sort(key=lambda d: d.get("horodatage") or "", reverse=True)

    return {
        "genere_le": datetime.now(timezone.utc).isoformat(),
        "travail": blocs,
        "compte": {
            "executions": _executions(len(lignes)),
            "actives": len(actives),
            "interrompues": len(interrompues),
            "preparation": sum(1 for l in lignes if l["phase"] == "preparation"),
        },
        "approbations_liees": approbations_liees,
        "dernier_routage_mission": routages[0] if routages else None,
        "seuils": _seuils_ressources(),
    }


__all__ = ["situation", "PHASES_ACTIVES", "PHASES_TERMINALES"]
