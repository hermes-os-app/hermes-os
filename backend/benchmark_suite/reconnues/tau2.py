"""τ²-bench (sierra-research, MIT) — domaine airline, 50 tâches.

Lancé tel quel, sans réimplémentation : le paquet `tau2` épinglé sur la
révision qu'utilise OpenJarvis (`fc0055dc`, v1.0.1), dans son propre
environnement (`~/.local/share/hermes-os/tau2-venv`, Python 3.12 — le
paquet refuse 3.14 et importe `audioop`, retiré en 3.13). Son agent de
référence (`llm_agent`) parle au `/v1` du llama-server géré ; son
simulateur d'utilisateur, à Qwen3-4B-Instruct-2507 en CPU
(`second_llm.SIMULATEUR` — les deux LFM confondent les rôles).

Une tâche par invocation : progression, annulation et trace brute par
tâche, conservée sous `bench-runs/tau2/` (« conserver la réponse brute »).

Score dans l'unité de la référence : pass^1, la récompense moyenne en %.
Le classement publié utilise GPT-4.1 comme utilisateur : nos chiffres
comparent nos modèles entre eux, pas au tableau.
"""
from __future__ import annotations

import asyncio
import json
import os
import time
from pathlib import Path
from typing import Any, Callable, Optional

RACINE = Path.home() / ".local/share/hermes-os"
TAU2 = RACINE / "tau2-venv/bin/tau2"
DONNEES = RACINE / "tau2-bench/data"
SORTIES = RACINE / "bench-runs/tau2"
REVISION = "fc0055dc4e0a316c3f83133267fbd6faaa770992"
DOMAINE = "airline"
# La borne de la référence est `--max-steps 200`, pas une durée. Mesuré le
# 2026-09-29 : une tâche d'airline monte à 57 000 jetons de contexte, et
# quatre des vingt premières ont dépassé 30 min. Tuées de l'extérieur,
# elles ne laissaient aucune trace et sortaient du score comme « transport »
# — ce qui gonflait le pass^1 sur des tâches probablement ratées. tau2 se
# borne désormais lui-même (`--timeout`) : fin `timeout`, récompense 0,
# trace conservée. La borne externe ne reste que pour un vrai blocage.
TAU2_TIMEOUT_S = 3600
TACHE_MAX_S = TAU2_TIMEOUT_S + 600.0

#: Fins où tau2 lui-même attribue l'arrêt à l'instrument, pas au modèle
#: évalué : simulateur en erreur, panne d'infrastructure, fenêtre servie
#: trop courte (un réglage, pas une compétence — CLAUDE.md). Comptées à
#: part, hors pass^1. `timeout` et `max_steps` restent des échecs.
FINS_INSTRUMENT = {"user_error", "infrastructure_error", "context_window_exceeded"}


def taches(domaine: str = DOMAINE) -> list[str]:
    chemin = DONNEES / "tau2/domains" / domaine / "tasks.json"
    return [str(t["id"]) for t in json.loads(chemin.read_text(encoding="utf-8"))]


def commande(domaine: str, tache: str, agent_llm: str, agent_base: str,
             user_llm: str, user_base: str, sortie: Path) -> list[str]:
    def args(base: str) -> str:
        # temperature 0 : la valeur par défaut de tau2 pour les deux rôles.
        return json.dumps({"temperature": 0.0, "api_base": base, "api_key": "local"})

    return [str(TAU2), "run", "--domain", domaine, "--task-ids", tache,
            "--agent-llm", f"openai/{agent_llm}", "--agent-llm-args", args(agent_base),
            "--user-llm", f"openai/{user_llm}", "--user-llm-args", args(user_base),
            "--num-trials", "1", "--max-concurrency", "1", "--timeout", str(TAU2_TIMEOUT_S),
            "--save-to", str(sortie), "--log-level", "ERROR"]


def lire_simulation(fichier: Path) -> dict[str, Any]:
    d = json.loads(fichier.read_text(encoding="utf-8"))
    sims = d.get("simulations") or []
    if not sims:
        raise ValueError("aucune simulation dans results.json")
    s = sims[0]
    info = s.get("reward_info") or {}
    messages = s.get("messages") or []
    return {
        "recompense": float(info.get("reward") or 0.0),
        "fin": s.get("termination_reason"),
        "duree_s": round(float(s.get("duration") or 0.0), 1),
        "messages": len(messages),
        "appels_outils": sum(len(m.get("tool_calls") or []) for m in messages
                             if m.get("role") == "assistant"),
        "detail_recompense": info.get("reward_breakdown"),
    }


def noter(resultats: list[dict[str, Any]]) -> dict[str, Any]:
    notes = [r for r in resultats
             if not r.get("erreur_transport") and r.get("fin") not in FINS_INSTRUMENT]
    pass1 = round(100 * sum(r["recompense"] for r in notes) / len(notes), 1) if notes else 0
    fins: dict[str, int] = {}
    for r in resultats:
        fins[str(r.get("fin"))] = fins.get(str(r.get("fin")), 0) + 1
    return {
        "score": pass1, "suffixe": " %",
        "notees": len(notes),
        "echecs_transport": sum(1 for r in resultats if r.get("erreur_transport")),
        "echecs_simulateur": sum(1 for r in resultats if r.get("fin") in FINS_INSTRUMENT),
        "fins": fins,
        "indicateurs": [
            {"libelle": "pass^1", "valeur": f"{pass1} %"},
            {"libelle": "notées", "valeur": f"{len(notes)}/{len(resultats)}"},
            *({"libelle": k, "valeur": str(v)} for k, v in sorted(fins.items())),
        ],
    }


async def jouer(tache: str, agent_llm: str, agent_base: str, user_llm: str,
                user_base: str, dossier: Path, domaine: str = DOMAINE) -> dict[str, Any]:
    sortie = dossier / f"tache_{tache}"
    base = {"scenario": f"{domaine}-{tache}"}
    from backend.benchmark_suite.reconnues.second_llm import environnement_minimal

    env = environnement_minimal(TAU2_DATA_DIR=str(DONNEES))
    t0 = time.monotonic()
    proc = await asyncio.create_subprocess_exec(
        *commande(domaine, tache, agent_llm, agent_base, user_llm, user_base, sortie),
        env=env, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE)
    try:
        _, err = await asyncio.wait_for(proc.communicate(), TACHE_MAX_S)
    except asyncio.TimeoutError:
        proc.kill()
        await proc.wait()
        return {**base, "statut": "fail", "recompense": 0.0, "erreur_transport": True,
                "resume": f"délai de {TACHE_MAX_S:.0f} s dépassé"}
    fichier = sortie / "results.json"
    if proc.returncode != 0 or not fichier.is_file():
        queue = (err or b"").decode(errors="replace").strip().splitlines()[-3:]
        return {**base, "statut": "fail", "recompense": 0.0, "erreur_transport": True,
                "resume": f"tau2 code {proc.returncode} : {' | '.join(queue)[:300]}",
                "duree_s": round(time.monotonic() - t0, 1)}
    try:
        s = lire_simulation(fichier)
    except (ValueError, json.JSONDecodeError) as exc:
        return {**base, "statut": "fail", "recompense": 0.0, "erreur_transport": True,
                "resume": f"results.json illisible : {exc}"}
    statut = "pass" if s["recompense"] >= 1.0 else "partial" if s["recompense"] > 0 else "fail"
    return {**base, **s, "statut": statut,
            "resume": f"{s['fin']} · {s['messages']} messages · {s['appels_outils']} appels d'outils"}


async def executer(client: Any, model: str, *, num_ctx: int,
                   max_tokens: Optional[int] = None, think: Optional[bool] = None,
                   annule: Optional[Callable[[], bool]] = None,
                   progression: Optional[Callable[[int, dict[str, Any]], None]] = None,
                   domaine: str = DOMAINE) -> dict[str, Any]:
    from backend.benchmark_suite.reconnues import second_llm

    if not TAU2.is_file():
        raise RuntimeError(f"tau2 absent ({TAU2}) — voir docs : environnement dédié")
    servir = getattr(client, "servir", None)
    if servir is None:
        raise RuntimeError("τ² exige le llama-server géré : ce client n'expose pas `servir`")
    # Sous le bail que le moteur tient pour toute la suite.
    agent_base = await servir(model, num_ctx)
    dossier = SORTIES / time.strftime("%Y%m%d-%H%M%S")
    dossier.mkdir(parents=True, exist_ok=True)
    resultats: list[dict[str, Any]] = []
    profil = second_llm.SIMULATEUR
    async with second_llm.second_llm(profil=profil) as user_base:
        for i, tache in enumerate(taches(domaine)):
            if annule and annule():
                break
            r = await jouer(tache, model, agent_base, profil.alias, user_base, dossier, domaine)
            resultats.append(r)
            if progression:
                progression(i + 1, r)
    return {"suite": "tau2", "domaine": domaine, "revision": REVISION,
            "simulateur": profil.alias, "traces": str(dossier), "resultats": resultats,
            "complet": len(resultats) == len(taches(domaine)), **noter(resultats)}
