"""Une exécution, vue d'un seul tenant — Mission ou Objectif, même forme.

## Pourquoi une projection

La vue d'une mission recomposait son état depuis cinq routes (`/missions/
{id}`, `/graph`, `/report`…) dont aucune ne disait le modèle réellement
servi, l'accord attendu, ni si quelqu'un faisait encore tourner la
mission. Mission et Objectif avaient chacun leurs routes, leurs statuts et
leur rapport — deux produits pour un seul moteur. L'objectif ne naît plus
(le moteur autonome est retiré) ; ceux qu'il a laissés se lisent ici, en
lecture seule.

Ce module **ne calcule rien de neuf**. Il assemble, sous une forme unique,
ce que les sources de vérité savent déjà :

* la mission (`MagasinMissions`) — plan, nœuds, vérification, point de
  reprise ;
* l'objectif archivé (`runs/archives_objectifs.py`) — demande, interprétation, rapport ;
* le registre des runs — modèle servi, runtime, fournisseur, décision de
  routage, cause d'échec ;
* le journal d'exécution — ce qui s'est passé, dans l'ordre ;
* la file d'approbations — ce qui attend un humain ;
* le pilote — si une marche de ce processus porte encore l'exécution.

## Ce qu'elle refuse de confondre

* **demandé / servi** — un modèle recommandé par le planificateur n'est
  jamais présenté comme le modèle qui a tourné (`recommande` vs `servi`) ;
* **prévu / appelé** — les outils d'une tâche sont ceux que le journal a
  vus passer, jamais ceux qu'un plan citait ;
* **non mesuré / partiel / échec / vérifié** — la qualité garde ses
  quatre états (`AutonomousReport.qualite`, HOS-121/122) ;
* **en cours / interrompue** — `running` sans marche vivante est dit
  `interrompue`, pas montré comme actif.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from typing import Any, Optional

logger = logging.getLogger("hermes_os.runs.projection")

TERMINAUX_MISSION = ("completed", "failed", "cancelled")


def _iso(valeur: Any) -> Optional[str]:
    if valeur is None:
        return None
    if isinstance(valeur, datetime):
        return valeur.isoformat()
    return str(valeur)


def _qualite(verification: Optional[dict]) -> str:
    # Le calcul partagé (2026-10-14) — avant cette date, bâtir un
    # `AutonomousReport` juste pour lire sa propriété était le seul moyen
    # d'obtenir ce verdict pour une mission, qui n'en a pas.
    from backend.mission.verification import qualite_de

    return qualite_de(verification)


def _projet(project_id: str, local_path: str, repository: str, branch: str) -> Optional[dict]:
    if not (project_id or local_path or repository):
        return None
    info: dict[str, Any] = {"id": project_id or "", "nom": "", "racine": local_path or "",
                            "depot": repository or "", "branche": branch or "",
                            "validation": "inconnue", "actif": None}
    if project_id:
        try:
            from backend.projects.store import get_project_store

            projet = get_project_store().get(project_id)
        except Exception:  # noqa: BLE001
            projet = None
        if projet is not None:
            brut = projet.to_dict() if hasattr(projet, "to_dict") else {}
            info.update({
                "nom": getattr(projet, "name", "") or brut.get("name", ""),
                "racine": getattr(projet, "root_path", "") or info["racine"],
                "depot": getattr(projet, "repository", "") or brut.get("repository") or info["depot"],
                "branche": getattr(projet, "branch", "") or brut.get("branch") or info["branche"],
                "validation": str(getattr(getattr(projet, "validation_status", ""), "value",
                                          getattr(projet, "validation_status", "")) or "inconnue"),
                "actif": str(getattr(getattr(projet, "status", ""), "value",
                                     getattr(projet, "status", ""))) == "active",
            })
    return info


def _runs_de(mission_id: str) -> list[dict]:
    if not mission_id:
        return []
    try:
        from backend.runs.registre import Registre
        from backend.runs.taxonomie import remede

        runs = []
        for run in Registre().de_la_mission(mission_id):
            d = run.to_dict()
            try:
                d["decision"] = json.loads(run.decision) if run.decision else None
            except (TypeError, ValueError):
                d["decision"] = None
            d["remede"] = remede(run.cause).explication if run.cause else ""
            d.pop("contrat", None)
            runs.append(d)
        return runs
    except Exception:  # noqa: BLE001
        logger.debug("runs de %s illisibles", mission_id, exc_info=True)
        return []


def _phase(statut: str, *, vivant: bool, attente_accord: bool, mode: str) -> str:
    """Un seul vocabulaire de phase pour les deux modes."""
    s = statut.lower()
    if attente_accord:
        return "attente_approbation"
    if s in ("completed",):
        return "terminee"
    if s in ("failed",):
        return "echouee"
    if s in ("cancelled",):
        return "annulee"
    if s in ("paused",):
        return "pause"
    if s in ("created", "validated", "ready", "received"):
        return "preparation"
    if s in ("analyzing", "planning"):
        return "planification" if vivant else "interrompue"
    if s in ("running", "executing", "validating", "learning"):
        return "en_cours" if vivant else "interrompue"
    return s or "inconnue"


def _taches(mission: Any, journal: list[dict], runs: list[dict]) -> tuple[list[dict], list[list[str]]]:
    from backend.mission.dependency_resolver import DependencyResolver

    try:
        vagues = DependencyResolver().get_parallel_groups(mission)
    except Exception:  # noqa: BLE001
        vagues = []
    vague_de = {nid: i for i, groupe in enumerate(vagues) for nid in groupe}

    par_noeud: dict[str, dict[str, Any]] = {}
    for entree in journal:
        nid = entree.get("node_id") or ""
        if not nid:
            continue
        acc = par_noeud.setdefault(nid, {"outils": 0, "modifications": 0, "tentatives": 0,
                                         "routage": None, "erreurs": [], "runs": set(),
                                         "editions": set()})
        genre = entree.get("genre")
        if genre == "outil" and entree.get("type") == "agent.tool.completed":
            # Les écritures de l'agent passent par ses propres outils
            # (`write_file`, `patch` : genre ACP `edit`), jamais par
            # `filesystem.write` — run 8 du 2026-10-07 : cinq fichiers écrits,
            # « 0 modification » à chaque tâche. Comptées une fois par appel :
            # le flux publie des complétions en double.
            donnees = entree.get("donnees") or {}
            if donnees.get("kind") == "edit" and donnees.get("status") == "completed":
                acc["editions"].add(donnees.get("tool_call_id") or entree.get("seq"))
        elif genre == "outil" and entree.get("type") == "agent.tool.started":
            acc["outils"] += 1
        elif genre == "outil" and entree.get("type") == "filesystem.read":
            acc["outils"] += 1
        elif genre == "modification":
            acc["modifications"] += 1
        elif genre == "routage":
            acc["routage"] = entree.get("donnees")
        elif entree.get("type") == "execution.task_started":
            acc["tentatives"] = max(acc["tentatives"], int(entree.get("attempt") or 1))
        elif genre == "erreur":
            donnees = entree.get("donnees") or {}
            acc["erreurs"].append({
                "titre": entree.get("titre"), "cause": donnees.get("cause", ""),
                "remede": donnees.get("remede", ""), "indice": donnees.get("indice", ""),
            })
        if entree.get("run_id"):
            acc["runs"].add(entree["run_id"])

    run_par_id = {r["identifiant"]: r for r in runs}
    taches = []
    for n in mission.nodes:
        acc = par_noeud.get(n.node_id, {})
        runs_noeud = [run_par_id[r] for r in sorted(acc.get("runs", set())) if r in run_par_id]
        if not runs_noeud:
            # Sans journal (exécution antérieure à ce module) : le run porte
            # l'objectif de la tâche, qui est son titre.
            runs_noeud = [r for r in runs if r.get("objectif") == n.title]
        dernier = runs_noeud[-1] if runs_noeud else None
        a_tourne = n.status.value in ("completed", "failed") or bool(n.model_used)
        routage = acc.get("routage") or {}
        taches.append({
            "id": n.node_id,
            "titre": n.title,
            "description": n.description,
            "statut": n.status.value,
            "depend_de": list(n.depends_on),
            "vague": vague_de.get(n.node_id),
            # Avant exécution, `preferred_runtime` porte la recommandation du
            # planificateur ; après, ce qui a servi. On ne les mélange pas.
            "recommande": "" if a_tourne else (n.preferred_runtime or ""),
            "modele_servi": n.model_used or routage.get("modele") or (dernier or {}).get("modele", ""),
            "modele_demande": routage.get("modele_demande", ""),
            "runtime_servi": routage.get("runtime_servi") or ((n.preferred_runtime or "") if a_tourne else ""),
            "duree_ms": round(n.actual_duration_ms or 0.0, 1),
            "tentatives": acc.get("tentatives", 0),
            "outils_appeles": acc.get("outils", 0),
            "modifications": acc.get("modifications", 0) + len(acc.get("editions") or ()),
            "resultat": n.result_summary or "",
            "erreurs": acc.get("erreurs", []),
            "routage": routage or None,
            "run": dernier,
            "competences": list(getattr(n, "required_skills", []) or []),
            "type": n.type,
            # Un redémarrage l'a trouvé `RUNNING` sans marche vivante, et
            # il a été rejoué sans que l'effet qu'il avait peut-être déjà
            # produit ait été re-vérifié (`routes._remettre_les_noeuds_
            # orphelins`, 2026-10-14) — l'état réel, pas de supposition
            # d'idempotence silencieuse.
            "a_revalider": bool(getattr(n, "a_revalider", False)),
        })
    return taches, vagues


def _recuperation(taches: list[dict], runs: list[dict]) -> list[dict]:
    """Le plan de reprise : cause et remède **déduits par le backend**
    (`runs.taxonomie`), jamais rédigés ici. Une tâche échouée sans cause
    classée le dit."""
    plan = []
    for t in taches:
        if t["statut"] != "failed":
            continue
        erreur = (t["erreurs"] or [{}])[-1]
        run = t.get("run") or {}
        plan.append({
            "tache": t["id"], "titre": t["titre"],
            "cause": erreur.get("cause") or run.get("cause") or "",
            "indice": erreur.get("indice", ""),
            "remede": erreur.get("remede") or run.get("remede") or "",
            "raison": run.get("raison") or t["resultat"],
        })
    return plan


def _approbations(cle: str, mission_id: str, journal: list[dict]) -> list[dict]:
    from backend.security.porte_execution import demandes_de, statut_de

    vues: dict[str, dict] = {}
    for demande in demandes_de(cle) + (demandes_de(mission_id) if mission_id and mission_id != cle else []):
        vues[demande["id"]] = demande
    for entree in journal:
        donnees = entree.get("donnees") or {}
        identifiant = (donnees.get("id") if entree.get("type") == "validation.request"
                       else donnees.get("approbation_id"))
        if identifiant and identifiant not in vues:
            etat = statut_de(identifiant)
            if etat:
                vues[identifiant] = etat
    return sorted(vues.values(), key=lambda d: d.get("created_at") or "")


def _budget(mission: Any) -> Optional[dict]:
    if mission is None:
        return None
    try:
        from backend.execution.execution_models import budget_de

        total = float(budget_de(mission))
    except Exception:  # noqa: BLE001
        return None
    depart = getattr(mission, "started_at", None)
    if depart is None:
        return {"budget_s": total, "consomme_s": None}
    fin = getattr(mission, "completed_at", None) or datetime.now(timezone.utc)
    return {"budget_s": total, "consomme_s": round((fin - depart).total_seconds(), 1)}


def _porte_previsionnelle(mission: Any) -> Optional[dict]:
    """Ce qu'Aegis dirait **si** on lançait maintenant — sans rien déposer.

    `AegisEngine.evaluate` est pur : l'appeler ne crée aucune demande. C'est
    l'aperçu de risque du plan, pas une décision.
    """
    if mission is None or not (mission.context.local_path or mission.context.repository):
        return {"verdict": "allow", "raison": "aucun projet réel lié : pas de porte de lancement"}
    try:
        from backend.mission import routes as mission_routes
        from backend.projects.store import active_validated_project_roots
        from backend.security.aegis_engine import ActionRequest

        decision = mission_routes._get_aegis_engine().evaluate(ActionRequest(  # noqa: SLF001
            action_type="mission_execute", description=f"start mission {mission.mission_id}",
            target_path=mission.context.local_path or None,
        ), extra_allowed_paths=active_validated_project_roots())
        return {"verdict": decision.verdict.value, "raison": decision.reason}
    except Exception:  # noqa: BLE001
        return None


def _actions(phase: str, mode: str) -> dict[str, bool]:
    if mode == "objectif":
        # Un objectif archivé se lit : plus aucun moteur ne le fait avancer.
        return {"demarrer": False, "pause": False, "reprendre": False, "annuler": False}
    return {
        "demarrer": phase == "preparation" and mode == "mission",
        "pause": phase in ("en_cours", "planification"),
        "reprendre": phase in ("pause", "interrompue"),
        "annuler": phase not in ("terminee", "echouee", "annulee"),
    }


def projeter(cle: str) -> Optional[dict]:
    """La projection d'une exécution, ou `None` si la clé ne désigne rien.

    Une mission qui appartient à un objectif est projetée **comme
    l'objectif** : c'est une seule exécution, et la vue la retrouve sous la
    même clé quel que soit le chemin par lequel on y arrive.
    """
    from backend.mission import pilote
    from backend.mission import routes as mission_routes
    from backend.runs.contexte_execution import objectif_de
    from backend.runs.journal_execution import journal

    from backend.runs.archives_objectifs import archive

    goal = None
    try:
        goal = archive().lire(cle)
        if goal is None:
            parent = objectif_de(cle)
            if parent:
                goal = archive().lire(parent)
    except Exception:  # noqa: BLE001 - une archive illisible ne cache pas les missions
        logger.debug("archive des objectifs illisible", exc_info=True)

    mission_id = goal.mission_id if goal is not None else cle
    mission = mission_routes.get_mission_by_id(mission_id) if mission_id else None
    if goal is None and mission is None:
        return None

    mode = "objectif" if goal is not None else "mission"
    canonique = goal.goal_id if goal is not None else mission.mission_id
    entrees = journal().lire(canonique)
    runs = _runs_de(mission.mission_id if mission is not None else "")

    if goal is not None:
        statut = goal.statut
        if (mission is not None and mission.status.value in ("running", "paused")
                and statut in ("executing", "paused")):
            statut = mission.status.value if mission.status.value == "paused" else statut
        attente = bool(goal.approbation) and goal.statut == "paused"
    else:
        statut = mission.status.value
        attente = bool(mission.metadata.get("approbation")) and statut == "paused"
    vivant = pilote.est_vivant(canonique) or (mission is not None and pilote.est_vivant(mission.mission_id))
    phase = _phase(statut, vivant=vivant, attente_accord=attente, mode=mode)

    taches, vagues = _taches(mission, entrees, runs) if mission is not None else ([], [])
    total = len(taches)
    compte = {s: sum(1 for t in taches if t["statut"] == s)
              for s in ("completed", "failed", "running", "pending", "ready", "blocked", "skipped")}
    verification = (mission.metadata.get("verification") if mission is not None else None)
    rapport = None
    if goal is not None:
        rapport = goal.rapport
        if verification is None and rapport:
            verification = rapport.get("verification")
    approbations = _approbations(canonique, mission.mission_id if mission is not None else "", entrees)
    en_attente = next((a for a in reversed(approbations) if a.get("status") == "pending"), None)
    if en_attente is not None and phase in ("en_cours", "pause", "planification"):
        phase = "attente_approbation"

    projet = None
    if mission is not None:
        projet = _projet(mission.context.project_id, mission.context.local_path,
                         mission.context.repository, mission.context.branch)
    elif goal is not None:
        projet = _projet("", goal.chemin_local, goal.depot, goal.branche)

    resultat = None
    if mission is not None and mission.status.value in TERMINAUX_MISSION:
        from backend.core.audit_log import redact
        from backend.mission.mission_models import build_mission_report

        rep = build_mission_report(mission).to_dict()
        resultat = redact({
            "resume": (rapport or {}).get("execution_summary") or rep.get("summary"),
            "sorties": rep.get("outputs") or [],
            "erreurs": rep.get("errors") or [],
            "duree_ms": rep.get("total_duration_ms"),
            "lecons": (rapport or {}).get("lessons") or [],
            "ameliorations": (rapport or {}).get("improvements") or [],
        })
    elif goal is not None and rapport:
        from backend.core.audit_log import redact

        # Le rapport d'un objectif archivé a été écrit avant tout masquage : il
        # passe par `redact` ici, comme celui d'une mission (item 17, 2026-09-30).
        resultat = redact({"resume": rapport.get("execution_summary"), "sorties": [],
                           "erreurs": [], "duree_ms": rapport.get("total_duration_ms"),
                           "lecons": rapport.get("lessons") or [],
                           "ameliorations": rapport.get("improvements") or []})

    return {
        "id": canonique,
        "mode": mode,
        "mission_id": mission.mission_id if mission is not None else "",
        "goal_id": goal.goal_id if goal is not None else "",
        "titre": (goal.interprete or goal.demande) if goal is not None and not mission
                 else (mission.title if mission is not None else goal.demande),
        "demande": goal.demande if goal is not None else (mission.description or mission.title),
        "interpretation": ({"texte": goal.interprete, "domaine": goal.domaine,
                            "langue": goal.langue, "complexite": goal.complexite,
                            "contraintes": goal.contraintes,
                            "memoire": goal.memoire}
                           if goal is not None else None),
        "statut": statut,
        "phase": phase,
        "vivant": vivant,
        "raison": (goal.raison if goal is not None else "") or (
            mission.metadata.get("refus", "") if mission is not None else ""),
        "cree_le": _iso(goal.cree_le if goal is not None else mission.created_at),
        "demarre_le": _iso(getattr(mission, "started_at", None)) if mission is not None else None,
        "fini_le": _iso(getattr(mission, "completed_at", None) if mission is not None
                        else goal.fini_le),
        "projet": projet,
        "plan": ({"taches": taches, "vagues": vagues,
                  "decomposition": mission.metadata.get("decomposition_method", "llm"),
                  "generique": mission.metadata.get("decomposition_method") == "generic_fallback",
                  "tentatives_mission": int(mission.metadata.get("attempts", 1))}
                 if mission is not None else None),
        "progression": {
            "total": total, "terminees": compte["completed"], "echouees": compte["failed"],
            "en_cours": compte["running"],
            "en_attente": compte["pending"] + compte["ready"],
            "bloquees": compte["blocked"] + compte["skipped"],
            "pct": round(100.0 * compte["completed"] / total, 1) if total else 0.0,
        },
        "tache_courante": next((t["id"] for t in taches if t["statut"] == "running"), None),
        "runs": runs,
        "approbations": approbations,
        "approbation_en_attente": en_attente,
        "porte_previsionnelle": (_porte_previsionnelle(mission)
                                 if phase == "preparation" and mission is not None else None),
        "verification": verification,
        "qualite": _qualite(verification),
        "fichiers": ({"crees": verification.get("created", []),
                      "modifies": verification.get("modified", []),
                      "supprimes": verification.get("deleted", [])}
                     if isinstance(verification, dict) else None),
        "checkpoint": mission.metadata.get("checkpoint") if mission is not None else None,
        "budget": _budget(mission),
        "recuperation": _recuperation(taches, runs),
        "resultat": resultat,
        "journal": {"dernier_seq": entrees[-1]["seq"] if entrees else 0,
                    "entrees": len(entrees)},
        "actions": _actions(phase, mode),
    }


def lister(limite: int = 100) -> list[dict]:
    """Missions et objectifs, une seule liste, une seule forme courte.

    Une mission lancée par un objectif n'apparaît qu'une fois — sous son
    objectif.
    """
    from backend.mission import pilote
    from backend.mission import routes as mission_routes
    from backend.runs.contexte_execution import objectif_de

    from backend.runs.archives_objectifs import archive

    lignes: list[dict] = []
    vues_missions: set[str] = set()
    try:
        for goal in archive().tous(limite):
            mission_id = goal.mission_id
            vues_missions.add(mission_id)
            mission = mission_routes.get_mission_by_id(mission_id) if mission_id else None
            vivant = pilote.est_vivant(goal.goal_id)
            verification = mission.metadata.get("verification") if mission is not None else None
            if verification is None:
                verification = (goal.rapport or {}).get("verification")
            lignes.append({
                "id": goal.goal_id, "mode": "objectif", "titre": goal.demande,
                "statut": goal.statut,
                "phase": _phase(goal.statut, vivant=vivant,
                                attente_accord=bool(goal.approbation) and goal.statut == "paused",
                                mode="objectif"),
                "vivant": vivant, "cree_le": _iso(goal.cree_le),
                "fini_le": _iso(goal.fini_le or (mission.completed_at if mission is not None else None)),
                "qualite": _qualite(verification),
                "progression": mission.progress_pct() if mission is not None else 0.0,
                "taches": mission.total_nodes() if mission is not None else 0,
                "projet": goal.chemin_local or goal.depot or "",
            })
    except Exception:  # noqa: BLE001
        logger.debug("objectifs non listés", exc_info=True)

    for mission in mission_routes._missions.values():  # noqa: SLF001
        if mission.mission_id in vues_missions or objectif_de(mission.mission_id):
            continue
        vivant = pilote.est_vivant(mission.mission_id)
        statut = mission.status.value
        lignes.append({
            "id": mission.mission_id, "mode": "mission", "titre": mission.title,
            "statut": statut,
            "phase": _phase(statut, vivant=vivant,
                            attente_accord=bool(mission.metadata.get("approbation")) and statut == "paused",
                            mode="mission"),
            "vivant": vivant, "cree_le": _iso(mission.created_at),
            "fini_le": _iso(mission.completed_at),
            "qualite": _qualite(mission.metadata.get("verification")),
            "progression": mission.progress_pct(), "taches": mission.total_nodes(),
            "projet": mission.context.local_path or mission.context.repository or "",
        })
    lignes.sort(key=lambda l: l.get("cree_le") or "", reverse=True)
    return lignes[:limite]


def diff_fichier(cle: str, chemin: str) -> Optional[dict]:
    """Le diff d'un fichier entre le point de reprise et le disque.

    Seul le point de reprise posé **avant** la mission sert de base : c'est
    la seule photographie que Hermes ait prise sans rien supposer. Sans
    point de reprise, pas de diff — et la réponse le dit.
    """
    import difflib
    from pathlib import Path

    projection = projeter(cle)
    if projection is None:
        return None
    point_id = projection.get("checkpoint")
    if not point_id:
        return {"chemin": chemin, "disponible": False,
                "raison": "aucun point de reprise n'a été posé avant cette exécution"}
    from backend.checkpoints import checkpoint as _cp

    try:
        point = _cp.lire(point_id)
    except Exception as exc:  # noqa: BLE001
        return {"chemin": chemin, "disponible": False, "raison": f"point de reprise illisible : {exc}"}
    racine = Path(point.workspace).resolve()
    cible = (racine / chemin).resolve()
    try:
        cible.relative_to(racine)
    except ValueError:
        return {"chemin": chemin, "disponible": False, "raison": "chemin hors du workspace"}

    avant: Optional[str] = None
    try:
        if point.mecanisme == "git":
            from backend.checkpoints import git_ref

            relatif = cible.relative_to(racine).as_posix()
            try:
                avant = git_ref._git(point.workspace, ["show", f"{point.commit}:{relatif}"])  # noqa: SLF001
            except Exception:  # noqa: BLE001 - absent au point de reprise : créé depuis
                avant = None
        else:
            from backend.checkpoints import repli_fichiers

            ancien = _cp._dossier(point.identifiant) / repli_fichiers.NOM_CONTENU / cible.relative_to(racine)  # noqa: SLF001
            avant = ancien.read_text(encoding="utf-8", errors="replace") if ancien.exists() else None
    except Exception as exc:  # noqa: BLE001
        return {"chemin": chemin, "disponible": False, "raison": f"lecture impossible : {exc}"}
    apres = cible.read_text(encoding="utf-8", errors="replace") if cible.exists() else None
    lignes = list(difflib.unified_diff(
        (avant or "").splitlines(keepends=True), (apres or "").splitlines(keepends=True),
        fromfile=f"avant/{chemin}", tofile=f"apres/{chemin}", n=3))
    from backend.core.audit_log import redact

    texte = "".join(lignes)
    return {"chemin": chemin, "disponible": True,
            "etat": "cree" if avant is None else "supprime" if apres is None else "modifie",
            "diff": redact(texte[:200_000]), "tronque": len(texte) > 200_000}


__all__ = ["diff_fichier", "lister", "projeter"]
