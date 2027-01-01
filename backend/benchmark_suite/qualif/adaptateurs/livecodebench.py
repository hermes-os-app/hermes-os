"""LiveCodeBench — code_generation_lite, prompts et évaluateur officiels.

Tout ce qui touche au jeu passe par le pilote `pilotes/pilote_lcb.py`, **sous
bwrap sans réseau** : charger les tests privés, c'est désérialiser un
pickle tiers ; les noter, c'est exécuter le code du modèle. Ni l'un ni
l'autre n'entre dans le processus du backend.

Les problèmes joués sont les plus récents du fichier préparé
(`test6.jsonl`, ajouts de release_v6), stratifiés par difficulté. Le
score est un pass@1 de sous-ensemble, jamais présenté comme le
classement LiveCodeBench.
"""
from __future__ import annotations

from pathlib import Path

from backend.benchmark_suite.qualif.adaptateurs.base import (
    Adaptateur, AdaptateurIndisponible, Item, agregat_standard, erreur_evaluation, noter,
    resultat_genere,
)
from backend.benchmark_suite.qualif.adaptateurs.externe import executer_pilote
from backend.benchmark_suite.qualif.modele import IssueItem


def _chemins(bench) -> tuple[Path, Path, Path]:
    from backend.benchmark_suite.qualif import local, preparation

    donnees = (local.dossier_donnees(bench.id) / "livecodebench__code_generation_lite" / "test6.jsonl")
    return preparation.python_env("livecodebench"), preparation.dossier_depot(bench), donnees


class AdaptateurLiveCodeBench(Adaptateur):
    nom = "livecodebench"

    def prerequis(self, bench, mode):
        py, depot, donnees = _chemins(bench)
        manques = []
        if not py.is_file():
            manques.append("environnement livecodebench non préparé")
        if not (depot / "lcb_runner").is_dir():
            manques.append("dépôt LiveCodeBench absent")
        if not donnees.is_file():
            manques.append("données code_generation_lite (test6.jsonl) absentes")
        import shutil

        if not shutil.which("bwrap"):
            manques.append("bwrap absent : le code des modèles ne s'exécute jamais sans confinement")
        return manques

    async def _pilote(self, ctx, entree, delai):
        py, depot, donnees = _chemins(ctx.benchmark)
        return await executer_pilote(py, "pilote_lcb.py", {"depot": str(depot), "donnees": str(donnees), **entree},
                                     delai=delai, bac_a_sable=True, cwd=depot,
                                     lecture=(donnees.parent,))

    async def preparer(self, ctx):
        from backend.benchmark_suite.qualif import preparation

        sous = ctx.benchmark.sous_ensemble(ctx.niveau)
        self._items = (await self._pilote(ctx, {"action": "items", "n": sous.items if sous else 40},
                                          delai=300))["items"]
        if not self._items:
            raise AdaptateurIndisponible("aucun problème rendu par le pilote")
        m = preparation.manifeste_env("livecodebench") or {}
        d = preparation.manifeste_donnees(ctx.benchmark.id) or {}
        return {"depot_commit": (m.get("depot") or {}).get("commit"),
                "donnees_revision": [j.get("revision") for j in d.get("jeux") or []],
                "fenetre": [min(i["date"] for i in self._items), max(i["date"] for i in self._items)]}

    def items(self, ctx):
        return [Item(id=i["id"], categorie=i["difficulte"], donnees={"messages": i["messages"]})
                for i in getattr(self, "_items", [])]

    async def generer(self, item, ctx):
        rep = await ctx.executeur.completer(item.donnees["messages"],
                                            max_tokens=ctx.options.get("max_tokens"))
        return resultat_genere(item, sortie=rep.texte, mesures=rep.mesures,
                               modele_execute=rep.modele_execute, cible=ctx.cible,
                               finish_reason=rep.finish_reason, duree_s=rep.duree_s)

    async def evaluer(self, items, resultats, ctx):
        a_noter = [r for r in resultats if r.issue == IssueItem.A_NOTER]
        if not a_noter:
            return resultats
        try:
            sortie = await self._pilote(ctx, {"action": "noter",
                                              "sorties": {r.item_id: r.sortie_brute or "" for r in a_noter}},
                                        delai=max(600, 60 * len(a_noter)))
        except Exception as exc:  # noqa: BLE001 - panne de l'évaluateur ≠ échec du modèle
            for r in a_noter:
                erreur_evaluation(r, f"évaluateur LiveCodeBench : {exc}")
            return resultats
        notes = sortie.get("notes") or {}
        for r in a_noter:
            n = notes.get(r.item_id)
            if n is None:
                erreur_evaluation(r, "problème absent de la sortie de l'évaluateur")
                continue
            noter(r, 1.0 if n["passe"] else 0.0, {"code_extrait": n["code_extrait"],
                                                  "resultats_tests": n["resultats"]})
        return resultats

    def agreger(self, resultats, ctx):
        agg = agregat_standard(resultats)
        agg["pass_at_1"] = agg["taux_reussite"]
        return agg
