"""Revenir dans une conversation : où j'en étais, et repartir d'un résumé (2026-12-27).

« Où j'en étais » se lit d'abord dans ce qui est sûr : ce qui reste du plan de l'agent. Une phrase du petit modèle s'y ajoute ; si elle
manque ou ne se lit pas, le reste tient sans elle. Le résumé, lui, ouvre une autre conversation : l'original ne change jamais."""
from __future__ import annotations

import asyncio
import logging
import re
from collections import OrderedDict
from typing import Any

logger = logging.getLogger(__name__)

EXTRAIT = 1800
PHRASE_MAX = 220
_CONSIGNE = (
    "On te donne la fin d'une conversation entre un opérateur et son assistant. Écris UNE phrase en français, 25 mots au plus, qui lui "
    "rappelle où il en était : ce qu'il voulait, puis où cela s'est arrêté. Tutoie-le. N'ajoute rien qui ne soit pas dans le texte, ne "
    "réponds pas à sa question. Exemple : « Tu cherchais un vol pour Lisbonne ; il restait à choisir entre deux horaires. »")
_SCHEMA = {"type": "object", "properties": {"phrase": {"type": "string"}}, "required": ["phrase"], "additionalProperties": False}
_phrases: OrderedDict[tuple[str, int], str] = OrderedDict()


def _dits(session: Any) -> list[tuple[str, str]]:
    return [(m.role.value, (m.content or "").strip()) for m in session.messages if m.role.value in ("user", "hermes") and (m.content or "").strip()]


def reste_du_plan(session: Any) -> list[str]:
    """Les étapes non faites du dernier plan, s'il date de la fin de la conversation : plus haut, le sujet a changé."""
    for m in reversed(session.messages[-4:]):
        etapes = ((m.metadata or {}).get("plan") or {}).get("etapes") or []
        if etapes:
            return [str(e.get("texte") or "")[:160] for e in etapes
                    if isinstance(e, dict) and e.get("statut") not in ("completed", "cancelled")][:5]
    return []


def _nettoyer(phrase: str, source: str) -> str:
    """Une phrase, ou rien. Un nombre ou un nom de fichier absent de la conversation : le petit modèle a inventé."""
    phrase = re.sub(r"\s+", " ", phrase).strip().strip("«» ")
    if not 12 <= len(phrase) <= PHRASE_MAX:
        return ""
    bas = source.lower()
    for mot in re.findall(r"\d+(?:[.,]\d+)?|[\w-]+\.[a-z]{2,4}\b", phrase.lower()):
        if mot not in bas:
            return ""
    return phrase


async def ou_j_en_etais(session: Any) -> dict[str, Any]:
    from backend.conversation import resume_fond

    dits = _dits(session)
    demande = next((t for r, t in reversed(dits) if r == "user"), "")
    if not demande:
        return {"phrase": "", "reste": []}
    cle = (session.session_id, len(session.messages))
    if cle not in _phrases:
        fil = "\n\n".join(f"{'Opérateur' if r == 'user' else 'Assistant'} : {t[:EXTRAIT // 2]}…{t[-EXTRAIT // 2:]}" if len(t) > EXTRAIT
                          else f"{'Opérateur' if r == 'user' else 'Assistant'} : {t}" for r, t in dits[-4:])
        phrase = ""
        try:
            r = await asyncio.wait_for(resume_fond._chat(messages=[
                {"role": "system", "content": _CONSIGNE}, {"role": "user", "content": f"<conversation>\n{fil}\n</conversation>\n\nLa phrase, en JSON."}],
                schema=_SCHEMA), 40)
            from backend.runtime.question_locale import premier_objet

            phrase = _nettoyer(str((premier_objet(r["content"]) or {}).get("phrase") or ""), fil)
        except Exception:  # noqa: BLE001 - le petit modèle est un confort, le reste s'affiche sans lui
            logger.info("rappel de conversation sans phrase", exc_info=True)
        _phrases[cle] = phrase
        while len(_phrases) > 200:
            _phrases.popitem(last=False)
    return {"phrase": _phrases[cle], "reste": reste_du_plan(session)}


async def _chat_du_moment(*, messages: list[dict[str, Any]], model: str = "", num_ctx: int = 0) -> dict:
    """Le modèle déjà chargé résume mieux que le petit ; carte prise ou vide, le petit s'en charge."""
    from backend.conversation import resume_fond
    from backend.runtime import question_locale

    try:
        nom, fenetre = await asyncio.to_thread(question_locale.modele_disponible)
        texte = await asyncio.to_thread(question_locale.demander, nom, fenetre, messages, 180.0)
        if texte.strip():
            return {"content": texte}
    except Exception:  # noqa: BLE001 - carte occupée, modèle illisible
        logger.info("résumé demandé : le modèle chargé n'est pas libre, le petit prend la suite")
    return await resume_fond._chat(messages=messages)


async def resumer_dans_une_autre(mgr: Any, session_id: str, garder: int, sens: str) -> str:
    """L'identifiant d'une nouvelle conversation. `avant` : ce qui précède `garder` devient un résumé, la suite reste mot pour mot.
    `apres` : l'inverse. Lève `ValueError` si c'est impossible, `RuntimeError` si aucun modèle n'a su résumer."""
    from backend.conversation.context_summary import resumer
    from backend.conversation.conversation_models import Message, MessageRole

    session = mgr.get_session(session_id)
    if session is None:
        raise KeyError(session_id)
    if sens not in ("avant", "apres") or not 0 < garder < len(session.messages) + (sens == "avant"):
        raise ValueError("rien à résumer de ce côté")
    a_resumer = session.messages[:garder] if sens == "avant" else session.messages[garder:]
    if len(a_resumer) < 2:
        raise ValueError("un seul message : il n'y a rien à résumer")
    texte = await resumer(list(a_resumer), chat=_chat_du_moment, model="")
    if not texte:
        raise RuntimeError("le résumé a échoué : aucun modèle n'a répondu correctement")
    ou = "précèdent" if sens == "avant" else "suivaient"
    resume = Message(role=MessageRole.HERMES, content=f"**Résumé des {len(a_resumer)} messages qui {ou}**\n\n{texte.strip()}",
                     metadata={"resume_de": session_id})
    neuve = (mgr.brancher(session_id, len(session.messages), depuis=garder, tete=(resume,)) if sens == "avant"
             else mgr.brancher(session_id, garder, queue=(resume,)))
    return neuve.session_id
