"""Le contrat d'un adaptateur de benchmark.

Un adaptateur sait trois choses et rien d'autre : quels items jouer
(`items`), comment obtenir la réponse du modèle (`generer`), et comment la
noter (`evaluer`, `agreger`). L'ordonnancement, le budget, l'annulation,
la persistance et les événements appartiennent à `campagne.py` — un
nouveau benchmark n'ajoute aucune branche au moteur.

La note est séparée de la génération parce que plusieurs scorers officiels
(IFBench, LiveCodeBench, BFCL) notent un lot de réponses déjà écrites, dans
leur propre environnement : une panne du scorer devient alors
`ERREUR_EVALUATION` sur les items concernés, jamais un échec du modèle.
"""
from __future__ import annotations

import statistics
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Optional

from backend.benchmark_suite.qualif.definitions import Benchmark
from backend.benchmark_suite.qualif.modele import (
    ISSUES_NOTEES, IssueItem, ModeExecution, ModeleCible, Niveau, ResultatItem,
)


@dataclass(frozen=True)
class Item:
    id: str
    categorie: str
    donnees: dict[str, Any] = field(default_factory=dict)


@dataclass
class ContexteExecution:
    benchmark: Benchmark
    niveau: Niveau
    mode: ModeExecution
    cible: ModeleCible
    executeur: Any
    dossier: Path
    annule: Callable[[], bool] = lambda: False
    #: Secondes restantes dans le budget du benchmark (et de la campagne).
    reste_s: Callable[[], float] = lambda: float("inf")
    options: dict[str, Any] = field(default_factory=dict)
    #: Ce que l'adaptateur a appris en préparant (versions, empreintes).
    runner: dict[str, Any] = field(default_factory=dict)

    @property
    def delai_item_s(self) -> float:
        return float(self.options.get("delai_item_s") or self.benchmark.budget_item_s or 600)


class AdaptateurIndisponible(RuntimeError):
    """Prérequis manquant découvert en cours de préparation."""


class Adaptateur:
    """Base. Les sous-classes surchargent au minimum `items`, `generer`
    et `evaluer_un` (ou `evaluer` pour un scorer par lot)."""

    nom = ""
    #: Capacités du modèle sans lesquelles le protocole ne s'applique pas.
    #: Vérifiées par le planificateur avant toute exécution.

    def prerequis(self, bench: Benchmark, mode: ModeExecution) -> list[str]:
        """Ce qui manque sur la machine pour jouer ce benchmark (vide = prêt).
        Ne lève jamais, ne télécharge rien."""
        return []

    async def preparer(self, ctx: ContexteExecution) -> dict[str, Any]:
        """Versions et empreintes du runner et des données réellement
        utilisés — enregistrées avec l'exécution."""
        return {}

    def items(self, ctx: ContexteExecution) -> list[Item]:
        raise NotImplementedError

    async def generer(self, item: Item, ctx: ContexteExecution) -> ResultatItem:
        raise NotImplementedError

    def par_lot(self, ctx: ContexteExecution) -> bool:
        """True quand le lot entier se joue d'un coup (classifieur natif,
        llama-bench) : le moteur appelle alors `executer_lot` au lieu de
        `generer` item par item."""
        return False

    async def executer_lot(self, items: list[Item], ctx: ContexteExecution) -> list[ResultatItem]:
        raise NotImplementedError

    def evaluer_un(self, item: Item, res: ResultatItem, ctx: ContexteExecution) -> ResultatItem:
        return res

    async def evaluer(self, items: list[Item], resultats: list[ResultatItem],
                      ctx: ContexteExecution) -> list[ResultatItem]:
        par_id = {i.id: i for i in items}
        for r in resultats:
            if r.issue != IssueItem.A_NOTER:
                continue  # déjà tranché à la génération (erreur, tronqué, substitué…)
            try:
                self.evaluer_un(par_id[r.item_id], r, ctx)
            except Exception as exc:  # noqa: BLE001 - un bug du vérificateur n'accuse pas le modèle
                erreur_evaluation(r, f"vérificateur : {type(exc).__name__}: {exc}")
        return resultats

    def agreger(self, resultats: list[ResultatItem], ctx: ContexteExecution) -> dict[str, Any]:
        return agregat_standard(resultats)


A_NOTER = IssueItem.A_NOTER


def erreur_evaluation(res: ResultatItem, message: str) -> ResultatItem:
    res.issue = IssueItem.ERREUR_EVALUATION
    res.score = None
    res.erreur = message
    return res


def resultat_genere(item: Item, *, sortie: str, mesures: Optional[dict[str, Any]] = None,
                    modele_execute: Optional[str] = None, cible: Optional[ModeleCible] = None,
                    finish_reason: Optional[str] = None, duree_s: Optional[float] = None,
                    detail: Optional[dict[str, Any]] = None) -> ResultatItem:
    """Un résultat de génération, avec les seules issues que la génération
    peut trancher : substitution de modèle, troncature. Sinon `A_NOTER`
    et `score=None` — la note vient de `evaluer`."""
    r = ResultatItem(item_id=item.id, categorie=item.categorie, issue=A_NOTER, score=None,
                     sortie_brute=sortie, mesures=dict(mesures or {}), duree_s=duree_s,
                     modele_execute=modele_execute, detail=dict(detail or {}))
    if finish_reason is not None:
        r.detail["finish_reason"] = finish_reason
    if cible is not None and modele_execute != cible.tag:
        r.issue = IssueItem.MODELE_SUBSTITUE if modele_execute else IssueItem.MODELE_NON_VERIFIE
        r.erreur = (f"modèle exécuté {modele_execute!r} ≠ candidat {cible.tag!r}"
                    if modele_execute else "modèle exécuté non vérifiable")
    elif finish_reason == "length":
        r.issue = IssueItem.TRONQUE
        r.erreur = "réponse tronquée (finish_reason=length) : fenêtre ou budget de jetons épuisé"
    return r


def noter(res: ResultatItem, score: float, detail: Optional[dict[str, Any]] = None,
          seuil_pass: float = 0.999) -> ResultatItem:
    res.score = max(0.0, min(1.0, float(score)))
    res.issue = (IssueItem.PASS if res.score >= seuil_pass
                 else IssueItem.ECHEC if res.score <= 0.0 else IssueItem.PARTIEL)
    if detail:
        res.detail.update(detail)
    return res


def _taux(n: int, total: int) -> Optional[float]:
    return round(n / total, 4) if total else None


def agregat_standard(resultats: list[ResultatItem]) -> dict[str, Any]:
    """Les comptes communs à tous les benchmarks. `score` et
    `taux_reussite` ne portent que sur les items **notés** : un timeout
    n'est pas une mauvaise réponse, c'est une tentative qui n'a pas eu
    lieu, et il est compté à part."""
    total = len(resultats)
    notes = [r for r in resultats if r.issue in ISSUES_NOTEES and r.score is not None]
    par_issue: dict[str, int] = {}
    for r in resultats:
        par_issue[r.issue.value] = par_issue.get(r.issue.value, 0) + 1
    par_cat: dict[str, dict[str, Any]] = {}
    for r in notes:
        c = par_cat.setdefault(r.categorie, {"n": 0, "somme": 0.0, "reussis": 0})
        c["n"] += 1
        c["somme"] += r.score or 0.0
        c["reussis"] += int(r.issue == IssueItem.PASS)
    categories = {k: {"n": v["n"], "score": round(v["somme"] / v["n"], 4),
                      "taux_reussite": round(v["reussis"] / v["n"], 4)}
                  for k, v in sorted(par_cat.items())}
    durees = [r.duree_s for r in resultats if r.duree_s]
    return {
        "items_total": total,
        "items_notes": len(notes),
        "par_issue": par_issue,
        "score": round(statistics.fmean([r.score for r in notes]), 4) if notes else None,
        "taux_reussite": _taux(sum(r.issue == IssueItem.PASS for r in notes), len(notes)),
        "taux_erreur_execution": _taux(par_issue.get("erreur_execution", 0), total),
        "taux_timeout": _taux(par_issue.get("timeout", 0), total),
        "taux_tronque": _taux(par_issue.get("tronque", 0), total),
        "taux_erreur_evaluation": _taux(par_issue.get("erreur_evaluation", 0), total),
        "par_categorie": categories,
        "duree_moy_s": round(statistics.fmean(durees), 2) if durees else None,
    }


def f1_constats(vrais_positifs: int, faux_positifs: int, faux_negatifs: int) -> dict[str, Optional[float]]:
    p = vrais_positifs / (vrais_positifs + faux_positifs) if (vrais_positifs + faux_positifs) else None
    r = vrais_positifs / (vrais_positifs + faux_negatifs) if (vrais_positifs + faux_negatifs) else None
    f1 = (2 * p * r / (p + r)) if (p is not None and r is not None and (p + r) > 0) else (
        0.0 if (p is not None and r is not None) else None)
    return {"precision": None if p is None else round(p, 4),
            "rappel": None if r is None else round(r, 4),
            "f1": None if f1 is None else round(f1, 4)}


def resultat_tour(item: Item, tour: Any, ctx: ContexteExecution,
                  workspace: Optional[Path] = None) -> ResultatItem:
    """Un tour du vrai Hermes Agent devenu résultat : modèle vérifié par le
    relais, trace d'outils conservée, échec du tour ≠ mauvaise réponse."""
    vus = list(getattr(tour, "modeles_vus", []) or [])
    if vus:
        autres = [m for m in vus if m != ctx.cible.tag]
        modele = autres[0] if autres else ctx.cible.tag
    else:
        servi = getattr(ctx.executeur, "modele_servi", None)
        modele = servi() if callable(servi) else None
    detail = {"chemin_agent": tour.chemin, "abouti": tour.abouti, "stop": tour.stop,
              "jetons_entree": tour.jetons_entree, "jetons_sortie": tour.jetons_sortie}
    if workspace is not None:
        detail["workspace"] = str(workspace)
    res = resultat_genere(item, sortie=tour.texte, modele_execute=modele, cible=ctx.cible,
                          duree_s=tour.duree_s, detail=detail)
    res.trace = list(tour.outils or [])
    if workspace is not None:
        res.artefacts = [str(workspace)]
    if tour.erreur and res.issue == IssueItem.A_NOTER:
        res.issue = IssueItem.ERREUR_EXECUTION
        res.erreur = f"tour de l'agent en échec : {tour.erreur}"
    return res


def racine_vue_par_agent(ws: Path) -> str:
    """Le chemin du workspace **tel que l'agent le voit**. Sous terminal
    isolé, ses outils de fichiers passent par le conteneur où le projet est
    monté en `MONTAGE` : un chemin hôte y écrit dans le vide en répondant
    « completed » (smoke test du 2026-10-07, task_executor)."""
    try:
        from backend.ral.adapters.lanceur_agent import fichiers_dans_le_conteneur

        if fichiers_dans_le_conteneur():
            from config.hooks.terminal_isole import MONTAGE

            return MONTAGE
    except Exception:  # noqa: BLE001 - sans profil lisible, l'hôte
        pass
    return str(ws)


def presentation_workspace(ws: Path) -> str:
    """La phrase de consigne des missions réelles, pour le même terrain."""
    vu = racine_vue_par_agent(ws)
    if vu != str(ws):
        return (f"Your tools (terminal and file tools alike) run in a sandbox where the project "
                f"is mounted at {vu} — your working directory. Use relative paths or paths "
                f"under {vu}/; the host path {str(ws)!r} does not exist there. Inspect before "
                "you write: do not guess paths.")
    return (f"Your working directory is {str(ws)!r} and you have real filesystem access to it. "
            "Inspect before you write: do not guess paths.")
