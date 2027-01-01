"""BFCL V4 — catégories AST à un tour, notées par le vérificateur officiel.

Les items, les outils compilés et la notation viennent tous du paquet
`bfcl-eval` épinglé, par le pilote `pilotes/pilote_bfcl.py` : Hermes OS ne
réinterprète ni les schémas ni les réponses attendues. La génération passe
par l'API d'outils native du llama-server de production, comme un modèle
« FC » du classement (pas de prompt système ajouté).

Le score est celui des catégories AST jouées — jamais présenté comme le
score BFCL V4 global, qui inclut multi-tours, mémoire et recherche web.
"""
from __future__ import annotations

import json
from typing import Any

from backend.benchmark_suite.qualif.adaptateurs.base import (
    Adaptateur, AdaptateurIndisponible, Item, agregat_standard, erreur_evaluation, noter,
    resultat_genere,
)
from backend.benchmark_suite.qualif.adaptateurs.externe import executer_pilote
from backend.benchmark_suite.qualif.modele import IssueItem


def _python():
    from backend.benchmark_suite.qualif.preparation import python_env

    return python_env("bfcl")


class AdaptateurBfcl(Adaptateur):
    nom = "bfcl"

    def prerequis(self, bench, mode):
        return [] if _python().is_file() else ["environnement bfcl non préparé"]

    async def preparer(self, ctx):
        sous = ctx.benchmark.sous_ensemble(ctx.niveau)
        par_cat = max(1, (sous.items if sous else 10) // max(1, len(ctx.benchmark.categories)))
        sortie = await executer_pilote(_python(), "pilote_bfcl.py", {
            "action": "items", "categories": list(ctx.benchmark.categories),
            "par_categorie": par_cat}, delai=300)
        self._items = sortie["items"]
        if not self._items:
            raise AdaptateurIndisponible("bfcl-eval n'a rendu aucun item")
        return {"bfcl_eval": sortie.get("version"), "par_categorie": par_cat,
                "modele_reference_checker": "gpt-4.1-2025-04-14-FC (conversion « . » → « _ »)"}

    def items(self, ctx):
        return [Item(id=i["id"], categorie=i["categorie"],
                     donnees={"messages": i["messages"], "tools": i["tools"]})
                for i in getattr(self, "_items", [])]

    async def generer(self, item, ctx):
        rep = await ctx.executeur.completer(item.donnees["messages"], tools=item.donnees["tools"],
                                            max_tokens=ctx.options.get("max_tokens"))
        res = resultat_genere(item, sortie=rep.texte, mesures=rep.mesures,
                              modele_execute=rep.modele_execute, cible=ctx.cible,
                              finish_reason=rep.finish_reason, duree_s=rep.duree_s)
        appels = []
        for a in rep.tool_calls or []:
            fn = a.get("function") or {}
            args = fn.get("arguments")
            appels.append({str(fn.get("name")): args if isinstance(args, str)
                           else json.dumps(args, ensure_ascii=False)})
        res.detail["appels"] = appels
        res.trace = list(rep.tool_calls or [])
        return res

    async def evaluer(self, items, resultats, ctx):
        a_noter = [r for r in resultats if r.issue == IssueItem.A_NOTER]
        if not a_noter:
            return resultats
        try:
            sortie = await executer_pilote(_python(), "pilote_bfcl.py", {
                "action": "noter",
                "resultats": [{"id": r.item_id, "categorie": r.categorie,
                               "appels": r.detail.get("appels") or []} for r in a_noter]},
                delai=300)
        except Exception as exc:  # noqa: BLE001 - panne du checker ≠ échec du modèle
            for r in a_noter:
                erreur_evaluation(r, f"checker BFCL : {exc}")
            return resultats
        notes: dict[str, Any] = sortie.get("notes") or {}
        for r in a_noter:
            n = notes.get(r.item_id)
            if n is None:
                erreur_evaluation(r, "item absent de la sortie du checker")
                continue
            noter(r, 1.0 if n["valide"] else 0.0, {"type_erreur": n.get("type_erreur"),
                                                   "erreur_checker": n.get("erreur")})
        return resultats

    def agreger(self, resultats, ctx):
        agg = agregat_standard(resultats)
        agg["exactitude"] = agg["taux_reussite"]
        return agg
