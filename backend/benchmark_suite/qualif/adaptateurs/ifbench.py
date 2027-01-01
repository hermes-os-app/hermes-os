"""IFBench (allenai) — génération par le modèle servi, notation par les
vérificateurs officiels dans leur environnement.

Le prompt est envoyé tel quel, en un seul message utilisateur : c'est le
protocole officiel (`generate_responses.py`). La notation strict/loose
vient de `evaluation_lib` du dépôt épinglé ; une panne du pilote devient
`ERREUR_EVALUATION` sur les items, jamais un échec du modèle.

Plancher trivial (mesuré le 2026-10-14) : la réponse `{}` satisfait 96
des 299 prompts du test — des vérificateurs vrais par vacuité (compter
les mots d'une phrase qui n'existe pas). `prompt_strict` officiel est
rendu tel quel, mais les rôles se règlent sur `prompt_strict_discriminant`,
calculé sur les seuls prompts qu'une réponse dégénérée **échoue** :
ceux-là seuls disent quelque chose du modèle. Le plancher est remesuré à
chaque exécution, sur les items joués, par le même scorer.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from backend.benchmark_suite.qualif.adaptateurs.base import (
    Adaptateur, Item, agregat_standard, erreur_evaluation, noter, resultat_genere,
)
from backend.benchmark_suite.qualif.adaptateurs.externe import executer_pilote
from backend.benchmark_suite.qualif.modele import IssueItem, Niveau


def _env():
    from backend.benchmark_suite.qualif import preparation

    return preparation


class AdaptateurIfbench(Adaptateur):
    nom = "ifbench"

    def _depot(self, bench) -> Path:
        return _env().dossier_depot(bench)

    def _donnees(self, bench) -> Path:
        return self._depot(bench) / "ifbench" / "data" / "IFBench_test.jsonl"

    def prerequis(self, bench, mode):
        manques = []
        if not _env().python_env("ifbench").is_file():
            manques.append("environnement ifbench non préparé")
        if not self._donnees(bench).is_file():
            manques.append("dépôt IFBench absent (données de test embarquées)")
        return manques

    async def preparer(self, ctx):
        m = _env().manifeste_env("ifbench") or {}
        import hashlib

        donnees = self._donnees(ctx.benchmark)
        return {"depot_commit": (m.get("depot") or {}).get("commit"),
                "donnees": str(donnees.relative_to(self._depot(ctx.benchmark))),
                "donnees_sha256": hashlib.sha256(donnees.read_bytes()).hexdigest()}

    def items(self, ctx):
        lignes = [json.loads(l) for l in self._donnees(ctx.benchmark).read_text(encoding="utf-8").splitlines()
                  if l.strip()]
        tous = [Item(id=str(l["key"]), categorie=l["instruction_id_list"][0].split(":")[0],
                     donnees={"prompt": l["prompt"]}) for l in lignes]
        sous = ctx.benchmark.sous_ensemble(ctx.niveau)
        n = sous.items if sous else len(tous)
        if n >= len(tous):
            return tous
        if ctx.niveau == Niveau.QUICK:
            return tous[:n]
        # Échantillon systématique : un item sur k, du premier au dernier —
        # fixe, et couvrant toutes les familles de contraintes.
        pas = len(tous) / n
        return [tous[int(i * pas)] for i in range(n)]

    async def _noter(self, ctx, reponses: dict[str, str]) -> dict[str, Any]:
        prep = _env()
        return (await executer_pilote(
            prep.python_env("ifbench"), "ifbench_noter.py",
            {"donnees": str(self._donnees(ctx.benchmark)), "reponses": reponses},
            delai=600, cwd=self._depot(ctx.benchmark),
            env={"NLTK_DATA": str(prep.local.dossier_env("ifbench") / "nltk_data")})).get("items") or {}

    async def generer(self, item, ctx):
        rep = await ctx.executeur.completer([{"role": "user", "content": item.donnees["prompt"]}],
                                            max_tokens=ctx.options.get("max_tokens"))
        return resultat_genere(item, sortie=rep.texte, mesures=rep.mesures,
                               modele_execute=rep.modele_execute, cible=ctx.cible,
                               finish_reason=rep.finish_reason, duree_s=rep.duree_s)

    async def evaluer(self, items, resultats, ctx):
        a_noter = [r for r in resultats if r.issue == IssueItem.A_NOTER]
        if not a_noter:
            return resultats
        try:
            notes = await self._noter(ctx, {r.item_id: r.sortie_brute or "" for r in a_noter})
            triviales = await self._noter(ctx, {r.item_id: "{}" for r in a_noter})
        except Exception as exc:  # noqa: BLE001 - panne du scorer ≠ échec du modèle
            for r in a_noter:
                erreur_evaluation(r, f"scorer IFBench : {exc}")
            return resultats
        for r in a_noter:
            t = triviales.get(r.item_id)
            r.detail["vacuite"] = bool(t and all(t["strict"]))
        for r in a_noter:
            n = notes.get(r.item_id)
            if n is None:
                erreur_evaluation(r, "item absent de la sortie du scorer")
                continue
            noter(r, 1.0 if all(n["strict"]) else 0.0, {
                "strict": n["strict"], "loose": n["loose"], "instructions": n["instructions"]})
        return resultats

    def agreger(self, resultats, ctx):
        agg = agregat_standard(resultats)
        notes = [r for r in resultats if r.score is not None and "strict" in r.detail]
        if notes:
            def taux(cle, tout):
                if tout:
                    return round(sum(all(r.detail[cle]) for r in notes) / len(notes), 4)
                total = sum(len(r.detail[cle]) for r in notes)
                return round(sum(sum(r.detail[cle]) for r in notes) / total, 4) if total else None
            agg.update({"prompt_strict": taux("strict", True), "instruction_strict": taux("strict", False),
                        "prompt_loose": taux("loose", True), "instruction_loose": taux("loose", False)})
            utiles = [r for r in notes if not r.detail.get("vacuite")]
            agg["plancher_trivial"] = round(1 - len(utiles) / len(notes), 4)
            agg["items_discriminants"] = len(utiles)
            agg["n_par_metrique"] = {"prompt_strict_discriminant": len(utiles)}
            agg["prompt_strict_discriminant"] = (
                round(sum(all(r.detail["strict"]) for r in utiles) / len(utiles), 4) if utiles else None)
        return agg
