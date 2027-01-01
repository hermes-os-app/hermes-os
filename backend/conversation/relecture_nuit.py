"""Relire la nuit ce que l'opérateur a corrigé dans la journée, et lui en proposer la leçon (2026-12-27).

Une correction dite dans une conversation se perdait avec elle, sauf s'il pensait à taper /corrige. La nuit, carte libre, un modèle
relit les conversations récentes et propose au plus quelques consignes. **Il propose, l'opérateur valide** : rien n'entre dans
`corrections` sans son geste, pour la raison dite dans ce module-là.

LFM3 ne sert pas ici, bien qu'il soit gratuit : au même genre de jugement il fait 30 sur 60, le hasard (`detecteur_contradictions`).
Et le modèle n'est pas cru sur parole : une leçon dont la citation ne se retrouve pas mot pour mot dans un message de l'opérateur
est jetée. La même passe cherche les souvenirs qui se contredisent, seul moyen qu'une note fausse se voie sans qu'on la cherche."""
from __future__ import annotations

import asyncio
import json
import logging
import threading
import time
import uuid
from datetime import datetime
from typing import Any, Awaitable, Callable, Optional

from backend.conversation import corrections
from backend.memory.detecteur_contradictions import MODELE
from backend.memory.extraction_faits import _mots

logger = logging.getLogger(__name__)

NUIT = (0.5, 4.0)
CONVERSATIONS_MAX = 10
MESSAGES_MAX = 40
EN_ATTENTE_MAX = 6
CITATION_MIN = 12
PROCHE = 0.6

SCHEMA = {"type": "object", "required": ["lecons"], "properties": {"lecons": {"type": "array", "maxItems": 2, "items": {
    "type": "object", "required": ["citation", "consigne"],
    "properties": {"citation": {"type": "string", "maxLength": 300}, "consigne": {"type": "string", "maxLength": 200}}}}}}
CONSIGNE = (
    "Voici une conversation entre un opérateur et son assistant. Cherche les endroits où l'opérateur REPROCHE quelque chose à l'assistant ou "
    "lui dit comment travailler à l'avenir, et qui doit valoir dans toutes les prochaines conversations.\n"
    "Ne relève pas : une demande de travail, une question, une retouche de ce travail-là, un choix qui ne vaut que pour aujourd'hui.\n"
    "Le plus souvent il n'y a rien : rends alors {\"lecons\": []}.\n"
    "Exemple : « Non, je t'ai déjà dit de ne pas me répondre en anglais » => "
    "{\"lecons\": [{\"citation\": \"je t'ai déjà dit de ne pas me répondre en anglais\", \"consigne\": \"Réponds toujours en français.\"}]}\n"
    "Exemple : « Non, mets plutôt le titre en rouge » => {\"lecons\": []}\n"
    "`citation` : ses mots exacts, recopiés. `consigne` : une phrase courte à l'impératif.\n\nCONVERSATION\n")

Chat = Callable[..., Awaitable[Any]]
_verrou = threading.RLock()


def _fichier():
    from backend.core import etat

    return etat.chemin("conversation", "relecture.json")


def _lire() -> dict[str, Any]:
    try:
        d = json.loads(_fichier().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        d = {}
    return {"le": None, "lues": {}, "propositions": [], "ecartees": [], **(d if isinstance(d, dict) else {})}


def _ecrire(d: dict[str, Any]) -> None:
    f = _fichier()
    provisoire = f.with_suffix(".tmp")
    provisoire.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    provisoire.replace(f)


def propositions() -> list[dict[str, Any]]:
    return _lire()["propositions"]


def repondre(ident: str, accepter: bool, texte: str = "") -> bool:
    """Le geste de l'opérateur. Une proposition écartée ne revient pas."""
    with _verrou:
        d = _lire()
        p = next((x for x in d["propositions"] if x["id"] == ident), None)
        if p is None:
            return False
        if accepter:
            corrections.retenir(texte or p["texte"])
        else:
            d["ecartees"] = [*d["ecartees"], p["texte"]][-200:]
        d["propositions"] = [x for x in d["propositions"] if x["id"] != ident]
        _ecrire(d)
        return True


def _plat(t: str) -> str:
    return " ".join(t.lower().replace("’", "'").split())


def _dit_deja(texte: str, connus: list[str]) -> bool:
    a = set(_mots(texte))
    return any(a and (b := set(_mots(c))) and len(a & b) / len(a | b) >= PROCHE for c in connus)


def lecons(reponse: str, paroles: list[str]) -> list[tuple[str, str]]:
    """`(consigne, citation)` : seulement celles dont la citation est dans ce qu'il a écrit."""
    try:
        trouvees = json.loads(reponse[reponse.index("{"):reponse.rindex("}") + 1])["lecons"]
    except (ValueError, KeyError, TypeError):
        return []
    dites = _plat("\n".join(paroles))
    sortie = []
    for x in trouvees if isinstance(trouvees, list) else []:
        if not isinstance(x, dict):
            continue
        citation, consigne = str(x.get("citation") or "").strip(" «»\"."), " ".join(str(x.get("consigne") or "").split())
        if len(citation) >= CITATION_MIN and _plat(citation) in dites and 5 < len(consigne) <= 200:
            sortie.append((consigne, citation))
    return sortie[:2]


def transcrire(messages: list[Any]) -> tuple[str, list[str]]:
    lignes, paroles = [], []
    for m in messages[-MESSAGES_MAX:]:
        role, texte = str(getattr(m.role, "value", m.role)), str(m.content or "").strip()
        if not texte or role not in ("user", "assistant"):
            continue
        if role == "user":
            paroles.append(texte)
        lignes.append(f"{'OPÉRATEUR' if role == 'user' else 'ASSISTANT'} : {' '.join(texte.split())[:700 if role == 'user' else 350]}")
    return "\n".join(lignes), paroles


async def passe(store: Any, chat: Chat) -> dict[str, Any]:
    """Les conversations changées depuis la dernière relecture. Bornée, et arrêtée à la première panne du modèle."""
    d = await asyncio.to_thread(_lire)
    recentes = [c for c in await asyncio.to_thread(store.list_recent, 60)
                if c["message_count"] >= 3 and d["lues"].get(c["session_id"]) != c["updated_at"]][:CONVERSATIONS_MAX]
    lues = proposees = 0
    panne = ""
    for c in recentes:
        if len(d["propositions"]) >= EN_ATTENTE_MAX:
            break
        session = await asyncio.to_thread(store.load, c["session_id"])
        texte, paroles = transcrire(session.messages if session else [])
        if len(paroles) >= 2:
            try:
                rep = await chat([{"role": "user", "content": CONSIGNE + texte}], model=MODELE, num_ctx=16384, think=False, schema=SCHEMA)
            except Exception as e:  # noqa: BLE001 - une carte prise ou un modèle absent : la suite sera pour la nuit prochaine
                logger.warning("relecture de nuit : appel modèle impossible", exc_info=True)
                panne = f"{type(e).__name__} : {e}"[:300]
                break
            brut = str(getattr(rep, "content", "") or "")
            connus = [x["texte"] for x in corrections.lister()] + [x["texte"] for x in d["propositions"]] + d["ecartees"]
            for consigne, citation in lecons(brut, paroles):
                if not _dit_deja(consigne, connus):
                    connus.append(consigne)
                    d["propositions"].append({"id": f"prop_{uuid.uuid4().hex[:10]}", "texte": consigne, "citation": citation[:300],
                                              "session_id": c["session_id"], "titre": c["title"][:80], "cree": time.time()})
                    proposees += 1
        lues += 1
        d["lues"][c["session_id"]] = c["updated_at"]
    with _verrou:
        # Il a pu répondre à une proposition pendant la passe : sa réponse l'emporte.
        frais = _lire()
        parties = set(frais["ecartees"]) | {x["texte"] for x in corrections.lister()}
        d["ecartees"] = frais["ecartees"]
        d["propositions"] = [p for p in d["propositions"] if p["texte"] not in parties]
        d["lues"] = dict(list(d["lues"].items())[-500:])
        d["le"] = time.time()
        _ecrire(d)
    return {"lues": lues, "proposees": proposees, "panne": panne}


async def _tout_relire() -> dict[str, Any]:
    from backend.core.agent_registry import get_agent_registry
    from backend.conversation.routes import _get_manager
    from backend.memory import detecteur_contradictions
    from backend.progres import battements

    registre = get_agent_registry()

    async def chat(messages, **kw):
        return await registre.ollama_client.chat(messages, **kw)

    r = await passe(_get_manager()._store_or_none(), chat)
    battements.battre("relecture", erreur=r["panne"], produit=r["lues"])
    with registre.get("echo")._session_factory() as session:
        c = await detecteur_contradictions.passe(session, chat)
    battements.battre("contradictions", erreur=c["panne"], produit=c["juges"])
    r["contradictions"] = c["signales"]
    logger.info("relecture de nuit : %s", r)
    return r


def _deja_cette_nuit(le: Optional[float], maintenant: datetime) -> bool:
    return bool(le) and maintenant.timestamp() - float(le or 0) < 12 * 3600


async def boucle() -> None:
    from backend.candidats.suivi import carte_libre

    while True:
        await asyncio.sleep(600)
        t = datetime.now()
        try:
            if NUIT[0] <= t.hour + t.minute / 60 < NUIT[1] and not _deja_cette_nuit(_lire()["le"], t) and carte_libre():
                await _tout_relire()
        except Exception:  # noqa: BLE001
            logger.exception("relecture de nuit")
