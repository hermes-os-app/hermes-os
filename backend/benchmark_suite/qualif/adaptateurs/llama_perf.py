"""Performances llama.cpp — `llama-bench` du binaire de production, puis
le serveur réel.

Deux mesures, parce qu'elles répondent à deux questions. `llama-bench`
donne le débit brut du moteur (pp/tg à profondeur choisie, répétitions,
écart-type) ; les appels au llama-server donnent ce que l'utilisateur
attend vraiment : premier jeton, latence, énergie, VRAM physique.

`llama-bench` est pris **à côté du `llama-server` de production**
(même build). Celui du paquet système est compilé sans
`GGML_CUDA_FA_ALL_QUANTS` : sur une paire KV mixte il mesure l'attention
retombée sur le CPU (4,9 tok/s au lieu de 23,5 sur le 27B, CLAUDE.md).
L'empreinte des deux binaires est enregistrée.

`llama-bench` charge lui-même le modèle : le serveur est arrêté avant,
sous le bail exclusif de la campagne — jamais hors bail. Les arguments
du profil que `llama-bench` ne sait pas reproduire (tête MTP, options de
service) sont relevés : sa mesure ne les inclut pas, et le dit.
"""
from __future__ import annotations

import asyncio
import json
import statistics
import time
from pathlib import Path
from typing import Any, Optional

from backend.benchmark_suite.qualif.adaptateurs.base import (
    Adaptateur, AdaptateurIndisponible, Item, agregat_standard, erreur_evaluation, noter,
)
from backend.benchmark_suite.qualif.executeurs import _binaire_serveur, sha256_fichier
from backend.benchmark_suite.qualif.modele import IssueItem, Niveau, ResultatItem

#: Texte fixe du prompt serveur (≈ 500 jetons) — la mesure doit porter
#: sur la même entrée d'une campagne à l'autre.
PROMPT_SERVEUR = ("Résume en trois phrases le texte suivant.\n\n" + (
    "Le système d'exploitation orchestre le matériel, la mémoire et les processus ; "
    "il répartit le temps de calcul, isole les programmes les uns des autres et "
    "expose des interfaces stables aux applications. ") * 14)

PLAN = {
    Niveau.QUICK: {"profondeurs": [0], "repetitions": 3, "appels": 2},
    Niveau.ROLE_QUALIFICATION: {"profondeurs": [0, 8192], "repetitions": 5, "appels": 5},
    Niveau.DEEP_AUDIT: {"profondeurs": [0, 8192, 32768, "servie"], "repetitions": 5, "appels": 5},
}


def binaire_bench() -> Optional[Path]:
    serveur = _binaire_serveur()
    if not serveur:
        return None
    p = Path(serveur).parent / "llama-bench"
    return p if p.is_file() else None


def arguments_bench(profil: Any, profondeurs: list[int], repetitions: int) -> tuple[list[str], list[str]]:
    """(arguments llama-bench, arguments du profil non reproduits)."""
    args = ["-m", profil.model_path, "-p", "512", "-n", "128", "-r", str(repetitions),
            "-ctk", profil.ctk, "-ctv", profil.ctv, "-fa", str(profil.flash_attn),
            "-ngl", str(profil.gpu_layers), "-o", "json", "--no-warmup"]
    if getattr(profil, "device", None):
        args += ["-dev", str(profil.device)]
    args += ["-d", ",".join(str(d) for d in profondeurs)]
    return args, [a for a in (getattr(profil, "extra_args", ()) or ())]


def lire_bench(sortie: str) -> list[dict[str, Any]]:
    """Le JSON de llama-bench : une entrée par test (pp ou tg, à une
    profondeur)."""
    debut = sortie.find("[")
    if debut < 0:
        raise ValueError("aucun JSON dans la sortie de llama-bench")
    lignes = json.loads(sortie[debut:])
    tests = []
    for t in lignes:
        genre = "pp" if t.get("n_prompt") and not t.get("n_gen") else "tg"
        tests.append({"genre": genre, "profondeur": int(t.get("n_depth") or 0),
                      "tps": t.get("avg_ts"), "ecart_type": t.get("stddev_ts"),
                      "echantillons": t.get("samples_ts"),
                      "n": t.get("n_prompt") if genre == "pp" else t.get("n_gen")})
    return tests


def _mediane(vs: list[Optional[float]]) -> Optional[float]:
    vs = [v for v in vs if v is not None]
    return round(statistics.median(vs), 4) if vs else None


class AdaptateurLlamaPerf(Adaptateur):
    nom = "llama_perf"

    def prerequis(self, bench, mode):
        if binaire_bench() is None:
            return [f"llama-bench absent à côté du llama-server de production "
                    f"({_binaire_serveur()}) — le binaire système ne le remplace pas"]
        return []

    async def preparer(self, ctx):
        b = binaire_bench()
        return {"llama_bench": str(b) if b else None,
                "llama_bench_sha256": sha256_fichier(str(b)) if b else None}

    def items(self, ctx):
        return [Item(id="perf", categorie="moteur")]

    def par_lot(self, ctx):
        return True

    async def executer_lot(self, items, ctx):
        item = items[0]
        plan = PLAN[ctx.niveau]
        res = ResultatItem(item_id=item.id, categorie=item.categorie, issue=IssueItem.A_NOTER,
                           modele_execute=ctx.executeur.modele_servi())
        if res.modele_execute != ctx.cible.tag:
            res.issue = IssueItem.MODELE_SUBSTITUE if res.modele_execute else IssueItem.MODELE_NON_VERIFIE
            res.erreur = f"llama-server sert {res.modele_execute!r}, pas {ctx.cible.tag!r}"
            return [res]
        debut = time.perf_counter()
        serveur = await self._mesures_serveur(ctx, plan["appels"])
        res.mesures["serveur"] = serveur
        if ctx.options.get("llama_bench", True) and not ctx.annule():
            try:
                res.mesures["llama_bench"] = await self._llama_bench(ctx, plan)
            except AdaptateurIndisponible as exc:
                res.mesures["llama_bench"] = {"erreur": str(exc)}
        res.duree_s = time.perf_counter() - debut
        return [res]

    async def _mesures_serveur(self, ctx, appels: int) -> dict[str, Any]:
        mesures = []
        for _ in range(appels):
            if ctx.annule():
                break
            rep = await ctx.executeur.completer([{"role": "user", "content": PROMPT_SERVEUR}],
                                                max_tokens=128, think=False)
            mesures.append(rep.mesures | {"modele": rep.modele_execute,
                                          "finish_reason": rep.finish_reason})
        vram = [m.get("vram_peak_mb") for m in mesures if m.get("vram_peak_mb")]
        return {
            "appels": len(mesures),
            "ttft_s": _mediane([m.get("ttft_s") for m in mesures]),
            "latence_s": _mediane([m.get("duration_s") for m in mesures]),
            "pp_tps": _mediane([m.get("prompt_tokens_per_s") for m in mesures]),
            "tg_tps": _mediane([m.get("generation_tokens_per_s") for m in mesures]),
            "joules_par_jeton": _mediane([m.get("joules_per_output_token") for m in mesures]),
            "vram_gio_observee": round(max(vram) / 1024, 2) if vram else None,
            "modeles_vus": sorted({str(m.get("modele")) for m in mesures}),
            "brut": mesures,
        }

    async def _llama_bench(self, ctx, plan) -> dict[str, Any]:
        binaire = binaire_bench()
        profil = getattr(ctx.executeur, "profil", None)
        if binaire is None or profil is None:
            raise AdaptateurIndisponible("llama-bench ou profil servi introuvable")
        servi = (ctx.executeur.runtime or {}).get("contexte_servi") or profil.context
        profondeurs = []
        for d in plan["profondeurs"]:
            d = (int(servi) - 1024) // 1024 * 1024 if d == "servie" else d
            if d + 640 <= int(servi) and d not in profondeurs:
                profondeurs.append(d)
        args, non_reproduits = arguments_bench(profil, profondeurs, plan["repetitions"])
        # Le serveur occupe la carte : l'arrêter n'est permis que si le bail
        # de la campagne est le seul à le tenir. Un tour de chat qui partage
        # le même profil serait coupé net — alors on renonce, et on le dit.
        from backend.runtime.execution_lease import bail_courant, get_execution_scheduler

        notre = bail_courant()
        autres = [b for b in get_execution_scheduler().tient(ctx.cible.tag)
                  if notre is None or b.lease_id != notre.lease_id]
        if notre is None or autres:
            raise AdaptateurIndisponible(
                "llama-bench non joué : llama-server est tenu par un autre bail "
                f"({', '.join(b.source for b in autres) or 'aucun bail de campagne'})")
        await ctx.executeur.manager().stop()
        proc = await asyncio.create_subprocess_exec(
            str(binaire), *args, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        try:
            out, err = await asyncio.wait_for(proc.communicate(), ctx.delai_item_s)
        except asyncio.TimeoutError:
            proc.kill()
            await proc.wait()
            raise AdaptateurIndisponible(f"llama-bench : délai de {ctx.delai_item_s:.0f} s dépassé")
        if proc.returncode != 0:
            raise AdaptateurIndisponible("llama-bench en échec : "
                                         + err.decode(errors="replace")[-500:])
        return {"binaire": str(binaire), "arguments": args,
                "arguments_profil_non_reproduits": non_reproduits,
                "tests": lire_bench(out.decode(errors="replace"))}

    def evaluer_un(self, item, res, ctx):
        # Une mesure n'a pas de « bonne réponse » : l'item est noté 1 quand
        # le moteur a été mesuré ; les seuils de rôle portent sur les chiffres.
        if (res.mesures.get("serveur") or {}).get("tg_tps") is None:
            # Pas de débit relevé : le serveur n'a pas rendu ses `timings`.
            # C'est l'instrument qui manque, pas le modèle qui échoue.
            return erreur_evaluation(res, "aucun débit relevé par le serveur (timings absents)")
        return noter(res, 1.0)

    def agreger(self, resultats, ctx):
        agg = agregat_standard(resultats)
        r = resultats[0] if resultats else None
        if r is None or r.issue not in (IssueItem.PASS, IssueItem.ECHEC, IssueItem.PARTIEL):
            return agg
        serveur = r.mesures.get("serveur") or {}
        bench = r.mesures.get("llama_bench") or {}
        tests = bench.get("tests") or []
        pp0 = [t for t in tests if t["genre"] == "pp" and t["profondeur"] == 0]
        tg0 = [t for t in tests if t["genre"] == "tg" and t["profondeur"] == 0]
        cv = None
        if tg0 and tg0[0].get("tps") and tg0[0].get("ecart_type") is not None:
            cv = round(tg0[0]["ecart_type"] / tg0[0]["tps"], 4)
        agg.update({
            # Le débit de génération retenu est celui du **serveur** : c'est
            # lui que servent les rôles. llama-bench est rendu à côté.
            "tg_tps": serveur.get("tg_tps"), "pp_tps": serveur.get("pp_tps"),
            "tg_tps_cv": cv, "ttft_s": serveur.get("ttft_s"),
            "latence_s": serveur.get("latence_s"),
            "chargement_s": (ctx.executeur.runtime or {}).get("chargement_s"),
            "vram_gio_observee": serveur.get("vram_gio_observee"),
            "joules_par_jeton": serveur.get("joules_par_jeton"),
            "llama_bench": {"pp_tps_0": pp0[0]["tps"] if pp0 else None,
                            "tg_tps_0": tg0[0]["tps"] if tg0 else None,
                            "par_profondeur": [{k: t[k] for k in ("genre", "profondeur", "tps", "ecart_type")}
                                               for t in tests],
                            "erreur": bench.get("erreur"),
                            "non_reproduits": bench.get("arguments_profil_non_reproduits")},
        })
        return agg
