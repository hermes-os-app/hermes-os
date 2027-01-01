"""LiveBench — questions et juges officiels, release figée.

Le pilote `pilotes/pilote_livebench.py` charge les questions avec `load_questions`
(release figée, questions retirées exclues) et note avec le juge officiel
(`play_a_match_gt`, ou le lot IFEval pour les anciennes questions IF). La
catégorie coding n'est pas jouée : elle exécute du code et chevauche
LiveCodeBench.

Le juge officiel distingue lui-même une erreur de notation d'un 0
(`eval_status = eval_error`) : on garde cette distinction.

Agrégat comme LiveBench : moyenne par catégorie, puis moyenne des
catégories — une catégorie à trois questions pèse autant qu'une à douze.
"""
from __future__ import annotations

from backend.benchmark_suite.qualif.adaptateurs.base import (
    Adaptateur, AdaptateurIndisponible, Item, agregat_standard, erreur_evaluation, noter,
    resultat_genere,
)
from backend.benchmark_suite.qualif.adaptateurs.externe import executer_pilote
from backend.benchmark_suite.qualif.modele import IssueItem


def _contexte(bench) -> dict:
    from backend.benchmark_suite.qualif import local, preparation

    racine = local.dossier_donnees(bench.id)
    donnees = {c: str(racine / f"livebench__{c}") for c in bench.categories}
    return {"python": preparation.python_env("livebench"), "depot": preparation.dossier_depot(bench),
            "donnees": donnees, "release": str(bench.preparation.get("release") or ""),
            "nltk": local.dossier_env("livebench") / "nltk_data",
            "cache": local.racine_qualif() / "cache" / "hf_datasets"}


class AdaptateurLiveBench(Adaptateur):
    nom = "livebench"

    def prerequis(self, bench, mode):
        from pathlib import Path

        c = _contexte(bench)
        manques = []
        if not c["python"].is_file():
            manques.append("environnement livebench non préparé")
        if not (c["depot"] / "livebench").is_dir():
            manques.append("dépôt LiveBench absent")
        absentes = [k for k, v in c["donnees"].items() if not Path(v).is_dir()]
        if absentes:
            manques.append(f"données absentes : {', '.join(absentes)}")
        if not c["release"]:
            manques.append("release LiveBench non figée dans le catalogue")
        return manques

    async def _pilote(self, ctx, entree, delai):
        c = _contexte(ctx.benchmark)
        c["cache"].mkdir(parents=True, exist_ok=True)
        return await executer_pilote(
            c["python"], "pilote_livebench.py",
            {"depot": str(c["depot"]), "donnees": c["donnees"], "release": c["release"], **entree},
            delai=delai, cwd=c["depot"],
            env={"NLTK_DATA": str(c["nltk"]), "HF_HUB_OFFLINE": "1", "HF_DATASETS_OFFLINE": "1",
                 "HF_DATASETS_CACHE": str(c["cache"])})

    async def preparer(self, ctx):
        from backend.benchmark_suite.qualif import preparation

        sous = ctx.benchmark.sous_ensemble(ctx.niveau)
        par_cat = max(1, (sous.items if sous else 60) // max(1, len(ctx.benchmark.categories)))
        self._items = (await self._pilote(ctx, {"action": "items", "par_categorie": par_cat},
                                          delai=600))["items"]
        if not self._items:
            raise AdaptateurIndisponible("aucune question rendue pour la release figée")
        m = preparation.manifeste_env("livebench") or {}
        d = preparation.manifeste_donnees(ctx.benchmark.id) or {}
        return {"depot_commit": (m.get("depot") or {}).get("commit"),
                "release": _contexte(ctx.benchmark)["release"],
                "donnees_revisions": {j["hf_dataset"]: j["revision"] for j in d.get("jeux") or []},
                "par_categorie": par_cat}

    def items(self, ctx):
        return [Item(id=i["id"], categorie=i["categorie"],
                     donnees={"messages": i["messages"], "tache": i["tache"]})
                for i in getattr(self, "_items", [])]

    async def generer(self, item, ctx):
        rep = await ctx.executeur.completer(item.donnees["messages"],
                                            max_tokens=ctx.options.get("max_tokens"))
        res = resultat_genere(item, sortie=rep.texte, mesures=rep.mesures,
                              modele_execute=rep.modele_execute, cible=ctx.cible,
                              finish_reason=rep.finish_reason, duree_s=rep.duree_s)
        res.detail["tache"] = item.donnees["tache"]
        return res

    async def evaluer(self, items, resultats, ctx):
        a_noter = [r for r in resultats if r.issue == IssueItem.A_NOTER]
        if not a_noter:
            return resultats
        try:
            sortie = await self._pilote(ctx, {"action": "noter",
                                              "sorties": {r.item_id: r.sortie_brute or "" for r in a_noter}},
                                        delai=max(600, 30 * len(a_noter)))
        except Exception as exc:  # noqa: BLE001
            for r in a_noter:
                erreur_evaluation(r, f"juge LiveBench : {exc}")
            return resultats
        notes = sortie.get("notes") or {}
        for r in a_noter:
            n = notes.get(r.item_id)
            if n is None:
                erreur_evaluation(r, "question absente de la sortie du juge")
            elif n.get("erreur"):
                erreur_evaluation(r, f"juge LiveBench : {n['erreur']}")
            else:
                noter(r, float(n["score"]))
        return resultats

    def agreger(self, resultats, ctx):
        agg = agregat_standard(resultats)
        cats = {k: v["score"] for k, v in agg["par_categorie"].items()}
        agg["score"] = round(sum(cats.values()) / len(cats), 4) if cats else None
        agg["score_raisonnement"] = cats.get("reasoning")
        return agg
