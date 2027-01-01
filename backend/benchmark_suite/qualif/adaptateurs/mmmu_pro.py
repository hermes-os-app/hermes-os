"""MMMU-Pro (standard, 10 options) — sous-ensemble stratifié par discipline.

Prompt chaîne-de-pensée et analyse de la lettre viennent du dépôt
officiel, par le pilote `pilotes/pilote_mmmu_pro.py`. Le texte et les images
partent comme le fait `infer_gpt.py` : le texte d'abord, puis les images
dans l'ordre de leurs balises `<image n>`.

Écart assumé, et compté : une réponse dont aucune lettre n'est lisible
vaut 0 (le parseur officiel tirerait une lettre au hasard).
"""
from __future__ import annotations

import base64
from pathlib import Path

from backend.benchmark_suite.qualif.adaptateurs.base import (
    Adaptateur, AdaptateurIndisponible, Item, agregat_standard, erreur_evaluation, noter,
    resultat_genere,
)
from backend.benchmark_suite.qualif.adaptateurs.externe import executer_pilote
from backend.benchmark_suite.qualif.modele import IssueItem


def _chemins(bench):
    from backend.benchmark_suite.qualif import local, preparation

    donnees = local.dossier_donnees(bench.id) / "MMMU__MMMU_Pro" / "standard (10 options)"
    return preparation.python_env("mmmu_pro"), preparation.dossier_depot(bench), donnees


class AdaptateurMmmuPro(Adaptateur):
    nom = "mmmu_pro"

    def prerequis(self, bench, mode):
        py, depot, donnees = _chemins(bench)
        manques = []
        if not py.is_file():
            manques.append("environnement mmmu_pro non préparé")
        if not (depot / "mmmu-pro" / "evaluate.py").is_file():
            manques.append("dépôt MMMU absent")
        if not donnees.is_dir() or not any(donnees.glob("*.parquet")):
            manques.append("données MMMU-Pro absentes")
        return manques

    async def _pilote(self, ctx, entree, delai):
        py, depot, donnees = _chemins(ctx.benchmark)
        return await executer_pilote(py, "pilote_mmmu_pro.py",
                                     {"depot": str(depot), "donnees": str(donnees), **entree},
                                     delai=delai)

    async def preparer(self, ctx):
        from backend.benchmark_suite.qualif import preparation

        sous = ctx.benchmark.sous_ensemble(ctx.niveau)
        self._items = (await self._pilote(ctx, {"action": "items", "n": sous.items if sous else 60,
                                                "images_dir": str(ctx.dossier / "images")},
                                          delai=900))["items"]
        if not self._items:
            raise AdaptateurIndisponible("aucune question rendue")
        m = preparation.manifeste_env("mmmu_pro") or {}
        return {"depot_commit": (m.get("depot") or {}).get("commit"), "prompt": "cot/standard",
                "sujets": sorted({i["sujet"] for i in self._items})}

    def items(self, ctx):
        return [Item(id=i["id"], categorie=i["sujet"],
                     donnees={"texte": i["texte"], "images": i["images"]})
                for i in getattr(self, "_items", [])]

    async def generer(self, item, ctx):
        images = [base64.b64encode(Path(p).read_bytes()).decode("ascii") for p in item.donnees["images"]]
        message = {"role": "user", "content": item.donnees["texte"]}
        if images:
            message["images"] = images
        rep = await ctx.executeur.completer([message], max_tokens=ctx.options.get("max_tokens"))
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
                                        delai=600)
        except Exception as exc:  # noqa: BLE001
            for r in a_noter:
                erreur_evaluation(r, f"analyse MMMU-Pro : {exc}")
            return resultats
        notes = sortie.get("notes") or {}
        for r in a_noter:
            n = notes.get(r.item_id)
            if n is None:
                erreur_evaluation(r, "question absente de la sortie de l'analyse")
                continue
            noter(r, 1.0 if n["prediction"] == n["attendu"] else 0.0,
                  {"prediction": n["prediction"], "attendu": n["attendu"],
                   "format_invalide": not n["lisible"]})
        return resultats

    def agreger(self, resultats, ctx):
        agg = agregat_standard(resultats)
        agg["exactitude"] = agg["taux_reussite"]
        notes = [r for r in resultats if r.score is not None]
        agg["taux_format_invalide"] = (round(sum(1 for r in notes if r.detail.get("format_invalide"))
                                             / len(notes), 4) if notes else None)
        return agg
