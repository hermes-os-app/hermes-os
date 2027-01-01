"""Reprendre ses conversations de ChatGPT ou de Claude (2026-12-26).

Les deux services rendent une archive avec `conversations*.json`. Le fichier ne sort pas de la machine. Chaque conversation
garde sa date et son titre d'origine ; son identifiant vient de celui d'origine, donc réimporter la même archive complète
au lieu de doubler. Ce texte n'est jamais injecté comme connaissance : c'est une archive à relire et à poursuivre.
"""
from __future__ import annotations

import hashlib
import io
import json
import zipfile
from datetime import datetime, timezone
from typing import Any, BinaryIO, Iterator

from backend.conversation.conversation_models import ConversationSession, Message, MessageRole

TAILLE_MAX = 600 * 1024 * 1024
_ROLES = {"user": MessageRole.USER, "human": MessageRole.USER, "assistant": MessageRole.HERMES}


class ImportRefuse(ValueError):
    """Dit à l'opérateur tel quel."""


def _date(brut: Any) -> str:
    try:
        d = datetime.fromtimestamp(float(brut), timezone.utc) if isinstance(brut, (int, float)) else datetime.fromisoformat(str(brut).replace("Z", "+00:00"))
    except (ValueError, OverflowError, OSError):
        return ""
    return (d if d.tzinfo else d.replace(tzinfo=timezone.utc)).isoformat()


def _documents(flux: BinaryIO) -> Iterator[Any]:
    tete = flux.read(4)
    flux.seek(0)
    if tete != b"PK\x03\x04":
        brut = flux.read(TAILLE_MAX + 1)
        if len(brut) > TAILLE_MAX:
            raise ImportRefuse("fichier trop gros")
        yield json.loads(brut)
        return
    try:
        with zipfile.ZipFile(flux) as z:
            voulus = [i for i in z.infolist() if (n := i.filename.rsplit("/", 1)[-1]).startswith("conversations") and n.endswith(".json")]
            if not voulus:
                raise ImportRefuse("cette archive ne contient pas de conversations.json : demande l'export de tes données à ChatGPT ou à Claude")
            if sum(i.file_size for i in voulus) > TAILLE_MAX:
                raise ImportRefuse("archive trop grosse une fois ouverte")
            for i in voulus:
                yield json.load(io.TextIOWrapper(z.open(i), encoding="utf-8"))
    except zipfile.BadZipFile as exc:
        raise ImportRefuse("archive illisible") from exc


def _chatgpt(c: dict[str, Any]) -> list[Message]:
    """La branche affichée : on remonte du dernier message à la racine. Les autres essais ne sont pas repris."""
    noeuds, cle, vus, sortie = c.get("mapping") or {}, c.get("current_node"), set(), []
    while cle in noeuds and cle not in vus:
        vus.add(cle)
        n = noeuds[cle]
        m = n.get("message") or {}
        role = _ROLES.get((m.get("author") or {}).get("role"))
        contenu = m.get("content") or {}
        texte = "\n".join(p for p in contenu.get("parts") or [] if isinstance(p, str)).strip()
        cache = (m.get("metadata") or {}).get("is_visually_hidden_from_conversation")
        # Un message adressé à un outil est la mécanique de l'autre service, pas la conversation.
        if role and texte and not cache and contenu.get("content_type") in (None, "text", "multimodal_text") and m.get("recipient") in (None, "all"):
            sortie.append(Message(role=role, content=texte, timestamp=_date(m.get("create_time")), metadata={"importe": "ChatGPT"}))
        cle = n.get("parent")
    return sortie[::-1]


def _claude(c: dict[str, Any]) -> list[Message]:
    sortie = []
    for m in c.get("chat_messages") or []:
        role = _ROLES.get(m.get("sender"))
        texte = "\n\n".join(b["text"] for b in m.get("content") or [] if b.get("type") == "text" and b.get("text")).strip() or str(m.get("text") or "").strip()
        if role and texte:
            sortie.append(Message(role=role, content=texte, timestamp=_date(m.get("created_at")), metadata={"importe": "Claude"}))
    return sortie


def lire(flux: BinaryIO) -> Iterator[tuple[ConversationSession, str]]:
    """`(conversation, titre d'origine)`, une par une."""
    try:
        for doc in _documents(flux):
            if not isinstance(doc, list):
                raise ImportRefuse("ce fichier n'est pas un export de ChatGPT ni de Claude")
            for c in doc:
                if not isinstance(c, dict):
                    continue
                genre = "chatgpt" if "mapping" in c else "claude" if "chat_messages" in c else ""
                if not genre:
                    continue
                messages = _chatgpt(c) if genre == "chatgpt" else _claude(c)
                if not messages:
                    continue
                origine = str(c.get("conversation_id") or c.get("id") or c.get("uuid") or messages[0].content)
                debut = _date(c.get("create_time") or c.get("created_at")) or messages[0].timestamp
                fin = _date(c.get("update_time") or c.get("updated_at")) or messages[-1].timestamp
                s = ConversationSession(session_id=f"conv_imp_{hashlib.sha256(f'{genre}:{origine}'.encode()).hexdigest()[:12]}", user_id="anonymous")
                s.messages, s.created_at, s.updated_at = messages, debut, fin
                s.metadata["importe"] = "ChatGPT" if genre == "chatgpt" else "Claude"
                yield s, str(c.get("title") or c.get("name") or "").strip()
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise ImportRefuse("fichier illisible : ce n'est pas du JSON") from exc


def importer(flux: BinaryIO, store: Any) -> dict[str, int]:
    r = {"ajoutees": 0, "completees": 0, "deja_la": 0, "messages": 0}
    trouve = False
    for s, titre in lire(flux):
        trouve = True
        avant = store.load(s.session_id)
        if avant is not None and len(avant.messages) >= len(s.messages):
            r["deja_la"] += 1  # déjà importée, ou poursuivie ici depuis : on n'y touche pas
            continue
        if avant is not None and [m.content for m in avant.messages] != [m.content for m in s.messages[:len(avant.messages)]]:
            r["deja_la"] += 1
            continue
        r["messages"] += store.sync(s)
        r["completees" if avant is not None else "ajoutees"] += 1
        if titre and avant is None:
            store.annoter(s.session_id, titre=titre)
    if not trouve:
        raise ImportRefuse("aucune conversation trouvée dans ce fichier")
    return r
