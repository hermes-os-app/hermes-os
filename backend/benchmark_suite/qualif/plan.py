"""Le plan d'une campagne : quels benchmarks, dans quel mode, et pourquoi
chacun des autres est exclu.

Entrée : un modèle, des rôles (tous ceux qui s'appliquent par défaut),
un niveau, éventuellement des modes. Sortie : les exécutions retenues —
chacune avec les exigences de rôle qu'elle sert, son budget et sa durée
estimée **si** des exécutions comparables ont déjà eu lieu — et les
exclusions, chacune avec sa raison (rôle non applicable, mode non
demandé, benchmark bloqué ou indisponible).

Le niveau décide de ce qui entre :
- QUICK — les seuls benchmarks de tri déclarés par chaque rôle (`quick`),
  sur leur sous-ensemble court. Un Quick **trie**, il ne qualifie pas.
- ROLE_QUALIFICATION — toutes les exigences du rôle, sauf celles réservées
  à l'audit approfondi.
- DEEP_AUDIT — tout, épreuves lourdes comprises. Jamais implicite.
"""
from __future__ import annotations

import statistics
from dataclasses import dataclass, field
from typing import Any, Optional

from backend.benchmark_suite.qualif import disponibilite as dispo
from backend.benchmark_suite.qualif import local
from backend.benchmark_suite.qualif.definitions import Catalogue, Exigence
from backend.benchmark_suite.qualif.modele import ModeExecution, ModeleCible, Niveau, TypeModele

#: Ordre d'exécution : le moteur d'abord (llama_perf arrête puis relance
#: le serveur), puis le direct, l'agent, le harnais tiers ; le classifieur
#: natif (CPU) n'importe où.
_ORDRE_MODES = {ModeExecution.CLASSIFIEUR_NATIF: 0, ModeExecution.DIRECT_LLAMA_CPP: 1,
                ModeExecution.HERMES_AGENT: 2, ModeExecution.HARNAIS_TIERS: 3}


#: Plafond d'une exécution mise à l'échelle. Sans lui, un harnais comme
#: agentdojo (40 items × 600 s) pourrait retenir la carte vingt heures sur
#: un modèle qui cale ; un budget plus grand que ce plafond dans le
#: catalogue (swebench) est conservé tel quel.
PLAFOND_BUDGET_EXECUTION_S = 6 * 3600.0


def budget_total_pour(bench: Any, niveau: Niveau) -> float:
    """Budget total d'une exécution, proportionnel aux items réellement joués.

    Le `total_s` du catalogue a été écrit pour le plus petit sous-ensemble
    (ifbench : 20 items × 180 s = 3 600 s). La qualification des rôles en
    joue 100 : à budget fixe, le temps s'épuisait au quarantième item et
    les soixante autres restaient « non joués ». L'exécution était déclarée
    `incomplete` et la note ne portait que sur un tiers de l'épreuve, sans
    que le modèle y soit pour rien (2026-10-17 : 60/100 ifbench et 72/260
    fast_decisions non joués). Le budget suit donc le nombre d'items ; le
    délai par item, lui, ne bouge pas : c'est lui qui borne un modèle bloqué.
    """
    total = float(bench.budget_total_s)
    sous = bench.sous_ensemble(niveau)
    reference = min((s.items for s in bench.sous_ensembles.values() if s.items), default=0)
    if not total or sous is None or not reference or sous.items <= reference:
        return total
    return min(total * sous.items / reference, max(total, PLAFOND_BUDGET_EXECUTION_S))


@dataclass
class ExecutionPrevue:
    benchmark: str
    mode: ModeExecution
    niveau: Niveau
    exigences: list[dict[str, Any]] = field(default_factory=list)
    disponibilite: Optional[dict[str, Any]] = None
    budget_s: float = 0.0
    budget_item_s: float = 0.0
    duree_estimee_s: Optional[float] = None
    estimation_base: int = 0
    items: int = 0
    officiel: bool = False

    @property
    def cle(self) -> str:
        return f"{self.benchmark}@{self.mode.value}"

    @property
    def jouable(self) -> bool:
        return bool(self.disponibilite and self.disponibilite["statut"] == dispo.DISPONIBLE)

    def as_dict(self) -> dict[str, Any]:
        return {"cle": self.cle, "benchmark": self.benchmark, "mode": self.mode.value,
                "niveau": self.niveau.value, "exigences": self.exigences,
                "disponibilite": self.disponibilite, "budget_s": self.budget_s,
                "budget_item_s": self.budget_item_s, "duree_estimee_s": self.duree_estimee_s,
                "estimation_base": self.estimation_base, "items": self.items,
                "officiel": self.officiel, "jouable": self.jouable}


@dataclass
class Plan:
    modele: str
    type_modele: str
    niveau: Niveau
    executions: list[ExecutionPrevue]
    exclusions: list[dict[str, Any]]
    roles: list[str]
    roles_non_applicables: list[dict[str, Any]]
    budget_campagne_s: float

    @property
    def jouables(self) -> list[ExecutionPrevue]:
        return [e for e in self.executions if e.jouable]

    def as_dict(self) -> dict[str, Any]:
        jouables = self.jouables
        estimees = [e.duree_estimee_s for e in jouables]
        return {"modele": self.modele, "type_modele": self.type_modele, "niveau": self.niveau.value,
                "roles": self.roles, "roles_non_applicables": self.roles_non_applicables,
                "executions": [e.as_dict() for e in self.executions],
                "exclusions": self.exclusions, "budget_campagne_s": self.budget_campagne_s,
                "duree_estimee_s": (round(sum(estimees), 1) if estimees and all(
                    d is not None for d in estimees) else None),
                "jouables": len(jouables)}


def _exigence_retenue(e: Exigence, niveau: Niveau, quick: tuple[str, ...]) -> bool:
    if niveau == Niveau.QUICK:
        return e.preuve in quick and e.niveau != Niveau.DEEP_AUDIT
    if niveau == Niveau.ROLE_QUALIFICATION:
        return e.niveau != Niveau.DEEP_AUDIT
    return True


def _mode_par_defaut(bench_modes: list[ModeExecution], cible: ModeleCible) -> list[ModeExecution]:
    if cible.type == TypeModele.CLASSIFIEUR:
        return [m for m in bench_modes if m == ModeExecution.CLASSIFIEUR_NATIF]
    prefs = [ModeExecution.DIRECT_LLAMA_CPP, ModeExecution.HERMES_AGENT, ModeExecution.HARNAIS_TIERS]
    return [m for m in prefs if m in bench_modes][:1]


def planifier(cat: Catalogue, cible: ModeleCible, niveau: Niveau, *,
              roles: Optional[list[str]] = None, modes: Optional[list[ModeExecution]] = None,
              store: Any = None, harnais_pret: Optional[bool] = None,
              budget_campagne_s: Optional[float] = None,
              tags_llamacpp: Optional[set[str]] = None,
              benchmarks: Optional[list[str]] = None) -> Plan:
    """`benchmarks` : une liste explicite de benchmarks du catalogue, joués **sans passer par un rôle**
    (demande du 2026-10-28 : lancer n'importe quel benchmark seul, pas forcément par rôle, fonction ou
    campagne). Les rôles sont alors ignorés ; chaque benchmark garde sa disponibilité, son mode par défaut et
    son budget, et le niveau choisit le sous-ensemble comme pour une campagne."""
    if benchmarks:
        return _planifier_benchmarks(cat, cible, niveau, benchmarks, modes=modes, store=store,
                                     harnais_pret=harnais_pret, budget_campagne_s=budget_campagne_s,
                                     tags_llamacpp=tags_llamacpp)
    demandes = list(roles or cat.roles)
    budgets = local.budgets_surcharges()
    prevues: dict[str, ExecutionPrevue] = {}
    exclusions: list[dict[str, Any]] = []
    non_app: list[dict[str, Any]] = []
    retenus: list[str] = []
    for rid in demandes:
        role = cat.role(rid)
        if cible.type not in role.types_modele:
            non_app.append({"role": rid, "raison": f"rôle réservé aux modèles "
                            + ", ".join(t.value for t in role.types_modele)
                            + f" ; {cible.tag} est {cible.type.value}"})
            continue
        retenus.append(rid)
        for e in role.exigences:
            if not _exigence_retenue(e, niveau, role.quick):
                continue
            bench = cat.benchmark(e.preuve)
            candidats = [e.mode] if e.mode else _mode_par_defaut(bench.modes_supportes(), cible)
            if modes:
                hors = [m for m in candidats if m not in modes]
                candidats = [m for m in candidats if m in modes]
                if hors and not candidats:
                    exclusions.append({"role": rid, "exigence": e.cle, "benchmark": bench.id,
                                       "statut": "mode_non_demande",
                                       "raisons": [f"exige le mode {hors[0].value}, non demandé"]})
                    continue
            if not candidats:
                exclusions.append({"role": rid, "exigence": e.cle, "benchmark": bench.id,
                                   "statut": dispo.NON_APPLICABLE,
                                   "raisons": ["aucun mode de ce benchmark ne s'applique à ce modèle"]})
                continue
            for mode in candidats:
                cle = f"{bench.id}@{mode.value}"
                if cle not in prevues:
                    d = dispo.evaluer(bench, mode, cible, niveau, harnais_pret=harnais_pret,
                                      tags_llamacpp=tags_llamacpp)
                    surcharge = (budgets.get("benchmarks") or {}).get(bench.id) or {}
                    sous = bench.sous_ensemble(niveau)
                    p = ExecutionPrevue(
                        benchmark=bench.id, mode=mode, niveau=niveau, disponibilite=d.as_dict(),
                        budget_s=float(surcharge.get("total_s") or budget_total_pour(bench, niveau)),
                        budget_item_s=float(surcharge.get("par_item_s") or bench.budget_item_s),
                        items=sous.items if sous else 0, officiel=bool(sous and sous.officiel))
                    if store is not None and d.jouable:
                        durees = store.durees_observees(bench.id, mode.value, niveau.value, cible.tag)
                        if durees:
                            p.duree_estimee_s = round(statistics.median(durees), 1)
                            p.estimation_base = len(durees)
                    prevues[cle] = p
                prevues[cle].exigences.append({"role": rid, "cle": e.cle,
                                               "optionnelle": e.optionnelle})
    executions = sorted(prevues.values(), key=lambda p: (
        p.benchmark != "llama_perf", _ORDRE_MODES.get(p.mode, 9), p.benchmark))
    for p in executions:
        if not p.jouable:
            exclusions.append({"benchmark": p.benchmark, "mode": p.mode.value,
                               "statut": p.disponibilite["statut"],
                               "raisons": p.disponibilite["raisons"],
                               "roles": sorted({x["role"] for x in p.exigences})})
    budget = budget_campagne_s or float(budgets.get("campagne_s") or 0) or sum(
        p.budget_s for p in executions if p.jouable)
    return Plan(modele=cible.tag, type_modele=cible.type.value, niveau=niveau,
                executions=executions, exclusions=exclusions, roles=retenus,
                roles_non_applicables=non_app, budget_campagne_s=budget)


def _planifier_benchmarks(cat: Catalogue, cible: ModeleCible, niveau: Niveau, ids: list[str], *,
                          modes: Optional[list[ModeExecution]], store: Any, harnais_pret: Optional[bool],
                          budget_campagne_s: Optional[float], tags_llamacpp: Optional[set[str]]) -> Plan:
    budgets = local.budgets_surcharges()
    prevues: dict[str, ExecutionPrevue] = {}
    exclusions: list[dict[str, Any]] = []
    for bid in dict.fromkeys(ids):
        bench = cat.benchmark(bid)  # KeyError : « benchmark inconnu » (404 côté route)
        candidats = _mode_par_defaut(bench.modes_supportes(), cible)
        if modes:
            candidats = [m for m in bench.modes_supportes() if m in modes]
        if not candidats:
            exclusions.append({"benchmark": bench.id, "statut": dispo.NON_APPLICABLE,
                               "raisons": ["aucun mode de ce benchmark ne s'applique à ce modèle"
                                           + (" dans les modes demandés" if modes else "")]})
            continue
        for mode in candidats:
            cle = f"{bench.id}@{mode.value}"
            d = dispo.evaluer(bench, mode, cible, niveau, harnais_pret=harnais_pret,
                              tags_llamacpp=tags_llamacpp)
            surcharge = (budgets.get("benchmarks") or {}).get(bench.id) or {}
            sous = bench.sous_ensemble(niveau)
            p = ExecutionPrevue(
                benchmark=bench.id, mode=mode, niveau=niveau, disponibilite=d.as_dict(),
                budget_s=float(surcharge.get("total_s") or budget_total_pour(bench, niveau)),
                budget_item_s=float(surcharge.get("par_item_s") or bench.budget_item_s),
                items=sous.items if sous else 0, officiel=bool(sous and sous.officiel))
            if store is not None and d.jouable:
                durees = store.durees_observees(bench.id, mode.value, niveau.value, cible.tag)
                if durees:
                    p.duree_estimee_s = round(statistics.median(durees), 1)
                    p.estimation_base = len(durees)
            p.exigences.append({"role": "individuel", "cle": bench.id, "optionnelle": False})
            prevues[cle] = p
    executions = sorted(prevues.values(), key=lambda p: (
        p.benchmark != "llama_perf", _ORDRE_MODES.get(p.mode, 9), p.benchmark))
    for p in executions:
        if not p.jouable:
            exclusions.append({"benchmark": p.benchmark, "mode": p.mode.value,
                               "statut": p.disponibilite["statut"],
                               "raisons": p.disponibilite["raisons"], "roles": []})
    budget = budget_campagne_s or sum(p.budget_s for p in executions if p.jouable)
    return Plan(modele=cible.tag, type_modele=cible.type.value, niveau=niveau, executions=executions,
                exclusions=exclusions, roles=[], roles_non_applicables=[], budget_campagne_s=budget)
