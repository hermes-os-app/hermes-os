"""Second LLM des suites reconnues : LFM2.5-2.6B en CPU pur, instance dédiée.

doc_qa veut un juge, τ²-bench un simulateur d'utilisateur, **pendant** que
le modèle évalué occupe la carte. llama-server ne sert qu'un modèle GPU à
la fois (`LlamaServerManager`), donc le second tourne sur le CPU
(`-ngl 0 -dev none`), comme `hermes-os-resume` — mais sur son propre port
et seulement le temps du banc : partager le :8096 ferait attendre les
résumés de conversation derrière le banc, et fausserait les durées des
deux côtés (décision de l'opérateur, 2026-09-29).

Ce n'est pas le juge des classements publiés (GPT-4.1 pour τ²) : un score
obtenu ici compare nos modèles entre eux, pas au tableau d'origine.

Deux profils, parce qu'un modèle apte à l'un ne l'est pas à l'autre
(mesuré le 2026-09-29, domaine `mock` de τ², vrai prompt du simulateur) :
LFM2.5-2.6B **et** LFM2.5-8B-A1B répondent en agent quand on leur demande
de jouer le client — « I'm here to help you » à la place de la demande,
puis l'agent évalué finit par écrire « I'm the agent ». Un τ² mené ainsi
mesure le simulateur. Qwen3-4B-Instruct-2507 tient le rôle (3/3 tâches
`mock`, `###STOP###` à la fin, 13,6 tok/s CPU). LFM2.5-2.6B reste le juge
de doc_qa, où il est calibré (5/5 sur une bonne réponse, 0/5 sur une
hallucinée).
"""
from __future__ import annotations

import asyncio
import os
import subprocess
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, AsyncIterator, Optional

import httpx

# 8097 est Laya (`integrations/laya`) — trouvé par le refus de port occupé.
PORT = int(os.environ.get("HERMES_SECOND_LLM_PORT", "8098"))
# 8 threads : le résumé en tient 8 aussi, et la bande passante mémoire
# plafonne dès 6 (mesure de `hermes-os-resume`) — rien à gagner au-delà.
THREADS = 8
CONTEXTE = 32768
DEMARRAGE_MAX_S = 120.0


@dataclass(frozen=True)
class Profil:
    alias: str
    gguf: Path


_FLOTTE = Path(os.environ.get("HERMES_LLAMACPP_GGUF_DIR", str(Path.home() / "AI/Models/GGUF")))

JUGE = Profil("lfm2.5-2.6b-cpu", _FLOTTE / "LiquidAI_LFM2.5-2.6B-Q8_0.gguf")
# 2026-11-27 : Qwen3-4B-Instruct retiré du disque (décision de l'opérateur). WeVisOne-VL-4B (Qwen3-VL 4B affiné, déjà dans
# la flotte) le remplace, même taille et même famille, sans LFM ; pas encore mesuré comme simulateur d'utilisateur.
SIMULATEUR = Profil("wevisone-vl-4b-cpu", _FLOTTE / "WeVisOne-VL-4B.Q8_0.gguf")
MODELE = JUGE.alias


def environnement_minimal(**ajouts: str) -> dict[str, str]:
    """Ce que les harnais de banc reçoivent de l'environnement du backend :
    rien d'autre que de quoi trouver leurs binaires et leur maison.

    `{**os.environ}` leur passait le `.env` entier — clé OpenRouter
    comprise — alors que τ² et Terminal-Bench font tourner de vrais agents
    LLM. Sans secret à portée, il n'y a rien qu'un témoin de fuite
    (`SurveillanceFlux`) aurait à surveiller (`test_surveillance_branchee`)."""
    base = {k: os.environ[k] for k in ("PATH", "HOME", "LANG", "TMPDIR", "XDG_RUNTIME_DIR")
            if k in os.environ}
    return {**base, **ajouts}


def commande(port: int = PORT, profil: Profil = JUGE) -> list[str]:
    binaire = os.environ.get("HERMES_LLAMACPP_BINARY", "/usr/bin/llama-server")
    # `--reasoning-budget 0` : sans lui LFM2.5 raisonne ~1 500 jetons et ne
    # rend rien d'exploitable (mesuré pour le résumé, même modèle).
    return [binaire, "-m", str(profil.gguf), "-ngl", "0", "-dev", "none",
            "-t", str(THREADS), "-tb", "20", "-fa", "on", "-np", "1",
            "-c", str(CONTEXTE), "--reasoning-budget", "0", "--jinja",
            "--alias", profil.alias, "--host", "127.0.0.1", "--port", str(port)]


@asynccontextmanager
async def second_llm(port: int = PORT, profil: Profil = JUGE) -> AsyncIterator[str]:
    """Démarre l'instance, rend son URL `/v1`, l'arrête toujours en sortie.

    Un port déjà occupé est une erreur, pas une réutilisation : on ne sait
    pas quel modèle y répond, et un juge inconnu rend le score illisible."""
    base = f"http://127.0.0.1:{port}"
    async with httpx.AsyncClient(timeout=2.0) as c:
        try:
            await c.get(f"{base}/health")
        except httpx.HTTPError:
            pass
        else:
            raise RuntimeError(f"port {port} déjà occupé : second LLM d'origine inconnue")
    if not profil.gguf.is_file():
        raise RuntimeError(f"GGUF du second LLM absent : {profil.gguf}")
    proc = subprocess.Popen(commande(port, profil), env=environnement_minimal(),
                            stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL, start_new_session=True)
    try:
        await _attendre(base, proc)
        yield f"{base}/v1"
    finally:
        proc.terminate()
        try:
            await asyncio.to_thread(proc.wait, 10)
        except subprocess.TimeoutExpired:
            proc.kill()
            await asyncio.to_thread(proc.wait)


async def _attendre(base: str, proc: subprocess.Popen) -> None:
    fin = asyncio.get_running_loop().time() + DEMARRAGE_MAX_S
    async with httpx.AsyncClient(timeout=2.0) as c:
        while asyncio.get_running_loop().time() < fin:
            if proc.poll() is not None:
                raise RuntimeError(f"second LLM sorti au démarrage (code {proc.returncode})")
            try:
                if (await c.get(f"{base}/health")).status_code == 200:
                    return
            except httpx.HTTPError:
                pass
            await asyncio.sleep(0.5)
    raise RuntimeError("second LLM : /health muet après 120 s")


async def generer(base_v1: str, prompt: str, *, system: str = "", modele: str = MODELE,
                  max_tokens: int = 1024, temperature: float = 0.0,
                  timeout: float = 300.0) -> str:
    """Un appel sans outils, texte brut rendu tel quel (à conserver)."""
    messages: list[dict[str, Any]] = []
    if system:
        messages.append({"role": "system", "content": system})
    messages.append({"role": "user", "content": prompt})
    async with httpx.AsyncClient(timeout=timeout) as c:
        r = await c.post(f"{base_v1}/chat/completions", json={
            "model": modele, "messages": messages, "temperature": temperature,
            "max_tokens": max_tokens})
        r.raise_for_status()
        corps: Optional[dict[str, Any]] = r.json()
    return str(((corps or {}).get("choices") or [{}])[0].get("message", {}).get("content") or "")
