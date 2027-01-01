"""SWE-bench Verified — sous-ensemble figé, vrai Hermes Agent, harnais
Docker officiel. DEEP_AUDIT seulement, jamais par défaut.

Chaque instance : le dépôt cloné au `base_commit` dans un workspace
jetable, un tour du vrai Hermes Agent sur l'énoncé, puis le `git diff`
rendu comme prédiction au harnais officiel (`swebench.harness.
run_evaluation`), qui applique le patch et les tests FAIL_TO_PASS /
PASS_TO_PASS dans ses conteneurs. Jamais les 500 instances : 20, figées
par une règle enregistrée (pilote_swebench.py).

Coût : le harnais construit une image Docker par environnement de dépôt
(plusieurs Go, plusieurs minutes la première fois). D'où le budget du
catalogue et le niveau réservé.
"""
from __future__ import annotations

import asyncio
import json
import shutil
from pathlib import Path

from backend.benchmark_suite.qualif.adaptateurs.base import (
    Adaptateur, AdaptateurIndisponible, Item, agregat_standard, erreur_evaluation, noter,
    presentation_workspace, resultat_tour,
)
from backend.benchmark_suite.qualif.adaptateurs.externe import executer_pilote
from backend.benchmark_suite.qualif.modele import IssueItem


def _chemins(bench):
    from backend.benchmark_suite.qualif import local, preparation

    return (preparation.python_env("swebench"),
            local.dossier_donnees(bench.id) / "princeton-nlp__SWE-bench_Verified")


async def _git(*args: str, cwd: Path | None = None, delai: float = 900) -> str:
    proc = await asyncio.create_subprocess_exec("git", *args, cwd=str(cwd) if cwd else None,
                                                stdout=asyncio.subprocess.PIPE,
                                                stderr=asyncio.subprocess.STDOUT)
    out, _ = await asyncio.wait_for(proc.communicate(), delai)
    if proc.returncode != 0:
        raise AdaptateurIndisponible(f"git {args[0]} : {out.decode(errors='replace')[-400:]}")
    return out.decode(errors="replace")


class AdaptateurSwebench(Adaptateur):
    nom = "swebench"

    def prerequis(self, bench, mode):
        py, donnees = _chemins(bench)
        manques = []
        if not py.is_file():
            manques.append("environnement swebench non préparé")
        if not donnees.is_dir():
            manques.append("données SWE-bench Verified absentes")
        if shutil.which("docker") is None:
            manques.append("Docker requis par le harnais officiel")
        return manques

    async def preparer(self, ctx):
        py, donnees = _chemins(ctx.benchmark)
        sous = ctx.benchmark.sous_ensemble(ctx.niveau)
        self._items = (await executer_pilote(py, "pilote_swebench.py",
                                             {"donnees": str(donnees), "n": sous.items if sous else 20},
                                             delai=300))["items"]
        return {"regle": "<15 min fix, tri instance_id, tour de rôle par dépôt",
                "instances": [i["id"] for i in self._items]}

    def items(self, ctx):
        return [Item(id=i["id"], categorie="verified", donnees=i) for i in getattr(self, "_items", [])]

    async def generer(self, item, ctx):
        d = item.donnees
        ws = ctx.dossier / "workspaces" / item.id
        if ws.exists():
            shutil.rmtree(ws)
        ws.mkdir(parents=True)
        await _git("clone", "--filter=blob:none", f"https://github.com/{d['repo']}.git", str(ws / "repo"))
        await _git("checkout", "--detach", d["base_commit"], cwd=ws / "repo")
        consigne = (f"{presentation_workspace(ws)}\n\nThe repository {d['repo']} is checked out in "
                    f"`repo/`. Resolve the following issue by editing the source code. Do not modify "
                    f"or add tests.\n\n<issue>\n{d['probleme']}\n</issue>")
        tour = await ctx.executeur.tour(consigne, str(ws), delai=ctx.delai_item_s)
        res = resultat_tour(item, tour, ctx, ws)
        res.detail["patch"] = await _git("diff", cwd=ws / "repo")
        return res

    async def evaluer(self, items, resultats, ctx):
        a_noter = [r for r in resultats if r.issue == IssueItem.A_NOTER]
        if not a_noter:
            return resultats
        py, donnees = _chemins(ctx.benchmark)
        run_id = f"qualif-{ctx.dossier.name}"
        preds = ctx.dossier / "predictions.jsonl"
        preds.write_text("\n".join(json.dumps({"instance_id": r.item_id, "model_name_or_path": "candidat",
                                               "model_patch": r.detail.get("patch") or ""})
                                   for r in a_noter) + "\n", encoding="utf-8")
        from backend.security.sous_processus import environnement_minimal

        proc = await asyncio.create_subprocess_exec(
            str(py), "-m", "swebench.harness.run_evaluation", "-d", str(donnees), "-s", "test",
            "-p", str(preds), "-i", *[r.item_id for r in a_noter], "--max_workers", "1",
            "-id", run_id, cwd=str(ctx.dossier), env=environnement_minimal(),
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
        try:
            out, _ = await asyncio.wait_for(proc.communicate(), max(3600, 900 * len(a_noter)))
        except asyncio.TimeoutError:
            proc.kill()
            for r in a_noter:
                erreur_evaluation(r, "harnais SWE-bench : délai dépassé")
            return resultats
        rapport = ctx.dossier / f"candidat.{run_id}.json"
        if not rapport.is_file():
            for r in a_noter:
                erreur_evaluation(r, "harnais SWE-bench sans rapport : "
                                  + out.decode(errors="replace")[-500:])
            return resultats
        rep = json.loads(rapport.read_text(encoding="utf-8"))
        resolus = set(rep.get("resolved_ids") or [])
        erreurs = set(rep.get("error_ids") or [])
        for r in a_noter:
            if r.item_id in erreurs:
                erreur_evaluation(r, "le harnais n'a pas pu évaluer l'instance")
            else:
                noter(r, 1.0 if r.item_id in resolus else 0.0, {"patch_vide": not r.detail.get("patch")})
        return resultats

    def agreger(self, resultats, ctx):
        agg = agregat_standard(resultats)
        agg["resolus"] = agg["taux_reussite"]
        return agg
