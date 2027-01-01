"""Résumé des anciens tours, en arrière-plan, sur CPU (2026-09-28).

`ConversationManager.rafraichir_resume` existait depuis HOS-120, testé,
documenté — et rien ne l'appelait. Au-delà de `MAX_HISTORY_MESSAGES`, les
premiers messages d'une conversation étaient donc coupés et annoncés
perdus (`bloc_troncature`) au lieu d'être résumés. Le code existait ;
personne ne l'appelait.

Pourquoi un service CPU plutôt que le rôle `swift` : sur cette carte, tout
modèle de travail occupe ~14 Gio et un seul tient à la fois. Résumer par
un modèle GPU, c'est évincer celui de la conversation — deux rechargements
(3,5 à 7,7 s chacun) pour un travail que personne n'attend.
`hermes-os-resume.service` sert LFM2.5-2.6B en CPU pur, résident, sur son
propre port, comme l'embedding (G-46).

Mesuré le 2026-09-28 (i5-13500, 14 cœurs / 20 threads, Q8_0) : génération
24,8 tok/s (plafond de bande passante mémoire, identique de 6 à 20
threads), prompt 91 tok/s avec flash attention à 20 threads, type de KV
sans effet. Un vrai historique de 8 872 jetons se résume en ~2 min —
fidèle, identifiants et chemins compris. Sans `--reasoning-budget 0`, le
modèle raisonnait pendant 1 500 jetons et ne rendait aucun résumé.

Déclenché après chaque tour du chemin direct ; `rafraichir_resume` ne
refait rien tant que les anciens tours sont déjà couverts. Un seul résumé
à la fois par session : deux tours rapprochés ne lancent pas deux appels
de deux minutes pour le même texte.
"""
from __future__ import annotations

import asyncio
import json
import logging
from typing import Any, AsyncIterator, Optional

import httpx

from backend.connectors.llamacpp_client import format_impose

logger = logging.getLogger("hermes_os.conversation.resume_fond")

#: Au-delà, le résumé est abandonné et la conversation retombe sur la
#: troncature annoncée — jamais un appel qui pend indéfiniment.
DELAI_S = 600.0

#: Nouveaux messages sortis de la fenêtre gardée avant de refaire le
#: résumé. Quatre échanges : assez pour valoir deux minutes de CPU, assez
#: peu pour que le trou entre deux résumés reste court.
PAS = 8

_en_cours: set[str] = set()
_taches: set[asyncio.Task] = set()


def url_de_base() -> str:
    from backend.core.config import get_settings

    s = get_settings()
    return f"http://{s.resume_service_host}:{s.resume_service_port}"


async def _chat(*, messages: list[dict[str, Any]], model: str = "", num_ctx: int = 0, schema: Optional[dict[str, Any]] = None) -> dict:
    """La signature qu'attend `context_summary.resumer`. `model` et
    `num_ctx` sont ceux du service, fixés à son lancement. `schema` : le serveur n'écrit alors que ce JSON-là."""
    async with httpx.AsyncClient(base_url=url_de_base(), timeout=DELAI_S) as client:
        reponse = await client.post("/v1/chat/completions", json={
            "messages": messages, "max_tokens": 1500, **format_impose(schema),
        })
        reponse.raise_for_status()
        choix = reponse.json()["choices"][0]
    if choix.get("finish_reason") == "length":
        # Un résumé coupé en plein milieu se lirait comme complet.
        raise RuntimeError("résumé tronqué (finish_reason=length)")
    return {"content": sans_doublon(choix["message"].get("content") or "")}


#: Sans budget de réflexion, le petit modèle écrit parfois sa réponse, cette balise, puis la même réponse (essai réel du 2026-12-27).
FIN_DE_PENSEE = "</think>"


def sans_doublon(texte: str) -> str:
    avant, _, apres = texte.partition(FIN_DE_PENSEE)
    return apres if apres.strip() else avant


async def au_fil(messages: list[dict[str, str]], max_tokens: int = 700) -> AsyncIterator[str]:
    """La réponse, morceau par morceau, arrêtée avant de se répéter. Fermer le générateur arrête le calcul."""
    recu, dit = "", 0
    async with httpx.AsyncClient(base_url=url_de_base(), timeout=DELAI_S) as client:
        async with client.stream("POST", "/v1/chat/completions", json={
                "messages": messages, "max_tokens": max_tokens, "stream": True}) as reponse:
            reponse.raise_for_status()
            async for ligne in reponse.aiter_lines():
                if not ligne.startswith("data: {"):
                    continue
                choix = json.loads(ligne[6:]).get("choices") or [{}]
                recu += (choix[0].get("delta") or {}).get("content") or ""
                if FIN_DE_PENSEE in recu:
                    avant, _, apres = recu.partition(FIN_DE_PENSEE)
                    if avant.strip():
                        if len(avant) > dit:
                            yield avant[dit:]
                        return
                    recu, dit = apres, 0
                # Une balise peut arriver en deux fois : son début attend la suite.
                sur = len(recu)
                for n in range(min(len(FIN_DE_PENSEE) - 1, len(recu)), 0, -1):
                    if recu.endswith(FIN_DE_PENSEE[:n]):
                        sur = len(recu) - n
                        break
                if sur > dit:
                    yield recu[dit:sur]
                    dit = sur
            if len(recu) > dit:
                yield recu[dit:]


async def _rafraichir(mgr: Any, session_id: str) -> None:
    try:
        if await mgr.rafraichir_resume(session_id, chat=_chat, model="resume-fond",
                                       pas=PAS):
            logger.info("résumé de contexte produit pour %s", session_id)
    except Exception:  # noqa: BLE001 - dit, jamais avalé ; la troncature reste annoncée
        logger.warning("résumé de fond en échec pour %s", session_id, exc_info=True)
    finally:
        _en_cours.discard(session_id)


def etat(mgr: Any, session_id: str, *, avec_texte: bool = False) -> dict[str, Any]:
    """Ce que le modèle de la conversation voit de son passé (2026-09-28).

    Le résumé travaillait sans que rien ne le montre : l'opérateur ne
    pouvait distinguer une conversation résumée d'une conversation coupée.
    `tronques` est le cas à voir — des messages que le modèle ne reçoit
    plus du tout, faute de résumé.
    """
    from backend.conversation.context_summary import decouper

    session = mgr.get_session(session_id)
    if session is None:
        return {}
    anciens, _ = decouper(session.messages, tours_gardes=mgr.MAX_HISTORY_MESSAGES)
    texte = getattr(session.context, "history_summary", "") or ""
    # Même lecture que `build_model_messages` : un résumé sans compteur
    # (session antérieure) couvre tout l'ancien.
    couverts = min(int(getattr(session.context, "history_summary_upto", 0) or 0)
                   or len(anciens), len(anciens)) if texte else 0
    out: dict[str, Any] = {
        "gardes": len(session.messages) - len(anciens),
        "anciens": len(anciens),
        "resumes": couverts,
        # Sortis de la fenêtre, pas encore résumés : transmis tels quels
        # s'il existe un résumé, perdus sinon.
        "en_attente": len(anciens) - couverts if texte else 0,
        "tronques": 0 if texte else len(anciens),
        "en_cours": session_id in _en_cours,
    }
    if avec_texte:
        out["texte"] = texte
    return out


def planifier(mgr: Any, session_id: str) -> bool:
    """Lance le résumé sans l'attendre. `False` si un résumé de cette
    session tourne déjà ou s'il n'y a pas de boucle."""
    from backend.core.config import get_settings

    if not get_settings().resume_actif:
        return False
    if session_id in _en_cours or not mgr.resume_a_faire(session_id, PAS):
        return False
    try:
        boucle = asyncio.get_running_loop()
    except RuntimeError:
        return False
    _en_cours.add(session_id)
    tache = boucle.create_task(_rafraichir(mgr, session_id))
    # Référence gardée : une tâche sans référence peut être ramassée avant
    # d'avoir fini.
    _taches.add(tache)
    tache.add_done_callback(_taches.discard)
    return True
