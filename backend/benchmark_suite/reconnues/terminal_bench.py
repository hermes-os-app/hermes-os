"""Terminal-Bench (laude-institute, Apache-2.0) — `terminal-bench-core` 0.1.1.

80 tâches, chacune dans son conteneur Docker, notées par les tests de la
tâche. Harnais officiel `terminal-bench` 0.2.18 (celui d'OpenJarvis), dans
son propre environnement Python 3.12 (`tbench-venv`), et son agent de
référence **terminus-2** qui parle au `/v1` du llama-server géré.

Le terminal n'existe que dans le conteneur de la tâche : terminus-2 tape
ses commandes dans un tmux du conteneur. La politique qui désactive le
terminal pour Hermes Agent sur l'hôte ne bouge pas (décision de
l'opérateur, 2026-09-29). Docker est **rootless** (`dockerd-rootless`,
service utilisateur) : root dans un conteneur est l'utilisateur sur
l'hôte, et le socket ne donne aucun droit root — le groupe `docker`, lui,
en aurait donné.

Une tâche par invocation, comme τ² : progression, annulation, et
l'enregistrement asciinema de chaque essai conservé sous
`bench-runs/terminal-bench/`.
"""
from __future__ import annotations

import asyncio
import json
import os
import time
from pathlib import Path
from typing import Any, Callable, Optional

RACINE = Path.home() / ".local/share/hermes-os"
TB = RACINE / "tbench-venv/bin/tb"
JEU = "terminal-bench-core==0.1.1"
CACHE_JEU = Path.home() / ".cache/terminal-bench/terminal-bench-core/0.1.1"
SORTIES = RACINE / "bench-runs/terminal-bench"
DOCKER_HOST = f"unix:///run/user/{os.getuid()}/docker.sock" if hasattr(os, "getuid") else "npipe:////./pipe/docker_engine"
# Borne haute de l'invocation, construction d'image comprise ; la tâche
# garde son propre délai d'agent (valeur de la référence).
TACHE_MAX_S = 3600.0

#: Modes d'échec du harnais qui disent que l'infrastructure a cédé avant
#: ou pendant l'agent — jamais un jugement sur le modèle (repris
#: d'OpenJarvis, `backends/terminalbench_native.py`).
ECHECS_INFRA = {"agent_installation_failed", "unknown_agent_error"}


def taches() -> list[str]:
    if not CACHE_JEU.is_dir():
        return []
    return sorted(p.name for p in CACHE_JEU.iterdir() if p.is_dir())


def commande(tache: str, model: str, base: str, sortie: Path) -> list[str]:
    return [str(TB), "run", "--dataset", JEU, "--agent", "terminus-2",
            "--model", f"openai/{model}", "-k", f"api_base={base}",
            "--task-id", tache, "--output-path", str(sortie), "--n-concurrent", "1"]


def lire_essai(sortie: Path) -> dict[str, Any]:
    fichiers = sorted(sortie.glob("*/results.json"))
    if not fichiers:
        raise ValueError("aucun results.json")
    d = json.loads(fichiers[-1].read_text(encoding="utf-8"))
    r = (d.get("results") or [{}])[0]
    jetons = int(r.get("total_input_tokens") or 0) + int(r.get("total_output_tokens") or 0)
    mode = str(r.get("failure_mode") or "unset")
    return {
        "resolu": bool(r.get("is_resolved")),
        "mode_echec": mode,
        "jetons": jetons,
        # Pas résolu et aucun jeton : le modèle n'a jamais été joint — la
        # même règle qu'OpenJarvis, le mode d'échec restant « unset » sur
        # un vrai raté comme sur une panne.
        "infra": (mode in ECHECS_INFRA) or (not r.get("is_resolved") and jetons == 0),
        "enregistrement": r.get("recording_path"),
    }


def noter(resultats: list[dict[str, Any]]) -> dict[str, Any]:
    notes = [r for r in resultats if not r.get("erreur_transport")]
    resolues = sum(1 for r in notes if r.get("resolu"))
    exactitude = round(100 * resolues / len(notes), 1) if notes else 0
    return {
        "score": exactitude, "suffixe": " %",
        "resolues": resolues, "notees": len(notes),
        "echecs_transport": len(resultats) - len(notes),
        "indicateurs": [
            {"libelle": "résolues", "valeur": f"{resolues}/{len(notes)}"},
            {"libelle": "infra exclue", "valeur": str(len(resultats) - len(notes))},
        ],
    }


async def jouer(tache: str, model: str, base: str, dossier: Path) -> dict[str, Any]:
    sortie = dossier / tache
    from backend.benchmark_suite.reconnues.second_llm import environnement_minimal

    env = environnement_minimal(DOCKER_HOST=DOCKER_HOST, OPENAI_API_KEY="local")
    t0 = time.monotonic()
    proc = await asyncio.create_subprocess_exec(
        *commande(tache, model, base, sortie), env=env,
        stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE)
    try:
        _, err = await asyncio.wait_for(proc.communicate(), TACHE_MAX_S)
    except asyncio.TimeoutError:
        proc.kill()
        await proc.wait()
        return {"scenario": tache, "statut": "fail", "erreur_transport": True,
                "resume": f"délai de {TACHE_MAX_S:.0f} s dépassé"}
    duree = round(time.monotonic() - t0, 1)
    try:
        e = lire_essai(sortie)
    except (ValueError, json.JSONDecodeError) as exc:
        queue = (err or b"").decode(errors="replace").strip().splitlines()[-3:]
        return {"scenario": tache, "statut": "fail", "erreur_transport": True,
                "duree_s": duree, "resume": f"{exc} — {' | '.join(queue)[:300]}"}
    return {"scenario": tache, **e, "duree_s": duree,
            "statut": "pass" if e["resolu"] else "fail", "erreur_transport": e["infra"],
            "resume": ("résolue" if e["resolu"] else
                       f"non résolue ({e['mode_echec']})" + (" — infra, exclue" if e["infra"] else ""))
                      + f" · {e['jetons']} jetons"}


async def executer(client: Any, model: str, *, num_ctx: int,
                   max_tokens: Optional[int] = None, think: Optional[bool] = None,
                   annule: Optional[Callable[[], bool]] = None,
                   progression: Optional[Callable[[int, dict[str, Any]], None]] = None,
                   selection: Optional[list[str]] = None) -> dict[str, Any]:
    if not TB.is_file():
        raise RuntimeError(f"terminal-bench absent ({TB}) — environnement dédié requis")
    servir = getattr(client, "servir", None)
    if servir is None:
        raise RuntimeError("Terminal-Bench exige le llama-server géré : ce client n'expose pas `servir`")
    base = await servir(model, num_ctx)
    liste = selection or taches()
    if not liste:
        raise RuntimeError(f"jeu {JEU} absent du cache ({CACHE_JEU}) — `tb datasets download`")
    dossier = SORTIES / time.strftime("%Y%m%d-%H%M%S")
    dossier.mkdir(parents=True, exist_ok=True)
    resultats: list[dict[str, Any]] = []
    for i, tache in enumerate(liste):
        if annule and annule():
            break
        r = await jouer(tache, model, base, dossier)
        resultats.append(r)
        if progression:
            progression(i + 1, r)
    return {"suite": "terminal_bench", "jeu": JEU, "agent": "terminus-2",
            "traces": str(dossier), "resultats": resultats,
            "complet": len(resultats) == len(liste) and selection is None, **noter(resultats)}
