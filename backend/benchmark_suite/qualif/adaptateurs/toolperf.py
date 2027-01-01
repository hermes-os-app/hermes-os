"""Hermes ToolPerf Evals — les neuf pièges d'outils, joués par le vrai
Hermes Agent.

Tâches, bac et contrôles de réussite sont ceux de l'installation de
l'agent (`evals/toolperf_abeval/ab_eval.py`), lus par un pilote sous
l'interpréteur de l'agent — jamais importés dans le backend. Le harnais
officiel note par les traces NeMo Relay d'un `hermes chat --query` ; ici
le tour passe par le chemin des missions (ACP), et les appels d'outils se
lisent sur son flux. Les compteurs d'erreurs et de reprises appliquent les
mêmes règles que `score_run` (statut, `"error"`, `exit_code` non nul ;
reprise = même outil juste après une erreur).

`{WORK}` est remplacé par le chemin que **l'agent** voit : sous terminal
isolé, le montage du conteneur, pas le chemin hôte.
"""
from __future__ import annotations

import re
import shutil
from pathlib import Path
from typing import Any

from backend.benchmark_suite.qualif.adaptateurs.base import (
    Adaptateur, AdaptateurIndisponible, Item, agregat_standard, erreur_evaluation, noter,
    racine_vue_par_agent, resultat_tour,
)
from backend.benchmark_suite.qualif.adaptateurs.externe import executer_pilote
from backend.benchmark_suite.qualif.modele import IssueItem, Niveau
from backend.core.venvs import python_de_l_agent

RACINE_AGENT = Path.home() / ".hermes" / "hermes-agent"
AB_EVAL = RACINE_AGENT / "evals" / "toolperf_abeval"
PYTHON_AGENT = python_de_l_agent(RACINE_AGENT)
QUICK = ("err_replay_patch", "err_case_search", "err_big_output")


def compter_trace(trace: list[dict[str, Any]]) -> dict[str, int]:
    erreurs = reprises = 0
    dernier_en_erreur = None
    for appel in trace:
        nom = appel.get("name")
        if dernier_en_erreur is not None and nom == dernier_en_erreur:
            reprises += 1
        ds = str(appel.get("result") or "")
        erreur = bool(re.search(r'"error":\s*"(?!null)', ds[:1500])
                      or re.search(r'"exit_code":\s*[1-9-]', ds[:200]))
        if erreur:
            erreurs += 1
            dernier_en_erreur = nom
        else:
            dernier_en_erreur = None
    return {"appels": len(trace), "erreurs": erreurs, "reprises": reprises}


class AdaptateurToolperf(Adaptateur):
    nom = "hermes_toolperf"

    def prerequis(self, bench, mode):
        manques = []
        if not (AB_EVAL / "ab_eval.py").is_file():
            manques.append(f"ab_eval.py absent de l'installation de Hermes Agent ({AB_EVAL})")
        if not PYTHON_AGENT.is_file():
            manques.append(f"interpréteur de Hermes Agent absent ({PYTHON_AGENT})")
        return manques

    async def _pilote(self, entree: dict[str, Any], delai: float = 120) -> dict[str, Any]:
        return await executer_pilote(PYTHON_AGENT, "pilote_toolperf.py",
                                     {"racine": str(AB_EVAL), **entree}, delai=delai)

    async def preparer(self, ctx):
        self._taches = (await self._pilote({"action": "taches"}))["taches"]
        if not self._taches:
            raise AdaptateurIndisponible("ab_eval.TASKS vide")
        import hashlib

        return {"ab_eval_sha256": hashlib.sha256((AB_EVAL / "ab_eval.py").read_bytes()).hexdigest(),
                "taches": sorted(self._taches)}

    def items(self, ctx):
        noms = sorted(getattr(self, "_taches", {}) or ctx.benchmark.categories)
        if ctx.niveau == Niveau.QUICK:
            noms = [n for n in QUICK if n in noms]
        reps = 3 if ctx.niveau == Niveau.DEEP_AUDIT else 1
        return [Item(id=f"{n}-r{r}", categorie=n, donnees={"tache": n})
                for r in range(reps) for n in noms]

    async def generer(self, item, ctx):
        ws = ctx.dossier / "workspaces" / item.id
        if ws.exists():
            shutil.rmtree(ws)
        ws.mkdir(parents=True)
        await self._pilote({"action": "bac", "work": str(ws)})
        consigne = self._taches[item.donnees["tache"]].replace("{WORK}", racine_vue_par_agent(ws))
        tour = await ctx.executeur.tour(consigne, str(ws), delai=ctx.delai_item_s)
        res = resultat_tour(item, tour, ctx, ws)
        res.mesures.update(compter_trace(res.trace))
        return res

    async def evaluer(self, items, resultats, ctx):
        for r in resultats:
            if r.issue != IssueItem.A_NOTER:
                continue
            try:
                v = await self._pilote({"action": "verifier", "tache": r.categorie,
                                        "texte": r.sortie_brute or "", "work": r.detail["workspace"]})
            except Exception as exc:  # noqa: BLE001
                erreur_evaluation(r, f"contrôle ToolPerf : {exc}")
                continue
            noter(r, 1.0 if v.get("succes") else 0.0, {"controle": v})
        return resultats

    def agreger(self, resultats, ctx):
        agg = agregat_standard(resultats)
        joues = [r for r in resultats if r.score is not None]
        n = len(joues)

        def moy(cle):
            return round(sum(r.mesures.get(cle, 0) for r in joues) / n, 3) if n else None
        agg.update({"succes": agg["taux_reussite"], "appels_outils_moy": moy("appels"),
                    "erreurs_outils_moy": moy("erreurs"), "reprises_moy": moy("reprises"),
                    "duree_moy_s": agg["duree_moy_s"]})
        return agg
