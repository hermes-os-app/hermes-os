"""Détecteur de contradictions (refonte Mémoire, étape 2) : un modèle local propose, l'opérateur tranche.

Mesuré le 2026-11-14 (`experiments/contradictions/`, 20 paires étiquetées, 3 essais, température 0) :
Ornith-1.5-9B 57/60, aucun faux négatif, un seul piège signalé à tort (une mise à jour datée, que l'opérateur
écarte d'un clic) ; LFM3-1.7B 30/60, soit le hasard : la consigne seule ne suffit pas à un modèle de 1,7 Md.
D'où le rôle `standard` (Ornith), pas un petit modèle de travail.
2026-11-27 : Ornith retiré du disque (décision de l'opérateur). Bonzai 2.5 au même banc : 54/60, aucun faux négatif,
deux pièges signalés à tort à chaque essai (une précision prise pour une valeur contraire, des horaires de travail et de
développement pris pour opposés) ; l'opérateur les écarte d'un clic, comme le seul faux positif d'Ornith.

Garde-fous : le modèle n'écrit que `memory_contradictions` (`signaler`), jamais un souvenir ; chaque réponse
**brute** va au journal (une réponse illisible ou négative ne se perd pas) ; une paire déjà jugée n'est pas
rejugée ; une passe est bornée (`MAX_PAIRES`) ; l'appel passe par le client d'inférence, donc par le bail.
"""
from __future__ import annotations

import json
import logging
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Awaitable, Callable

from backend.memory import contradictions, episodic
from backend.memory.confiance import filtrer

logger = logging.getLogger(__name__)

MODELE = "bonsai2.5-27b-mtp-196k"
MAX_PAIRES = 20
SCHEMA = {"type": "object", "required": ["contradiction", "raison"], "properties": {"contradiction": {"type": "boolean"},
                                                                                "raison": {"type": "string", "maxLength": 300}}}
VOISINS = 5
CONSIGNE = (
    "Tu compares deux notes de mémoire. Dis si elles sont INCOMPATIBLES : les deux ne peuvent pas être vraies "
    "en même temps (valeurs différentes pour la même chose, ordre et interdiction opposés).\n"
    "Exemple 1 — A : « Le serveur écoute sur le port 80. » B : « Le serveur écoute sur le port 443. » "
    '=> {"contradiction": true, "raison": "deux ports différents pour le même serveur"}\n'
    "Exemple 2 — A : « Le serveur écoute sur le port 80. » B : « La base de données écoute sur le port 5432. » "
    '=> {"contradiction": false, "raison": "deux services différents"}\n'
    'Réponds par un seul objet JSON de la même forme.\n\nA : {a}\nB : {b}')

Chat = Callable[..., Awaitable[Any]]


def _journal() -> Path:
    from backend.core import etat

    return etat.chemin("memoire", "contradictions-journal.jsonl")


def lire_verdict(brut: str) -> tuple[bool | None, str]:
    """Le verdict, même dans un JSON mal fermé : le 2026-11-14, en production, Ornith a répondu
    `{"contradiction": true, "raison": "... (443 vs 80)}` (guillemet final absent) et un `json.loads` strict l'a
    jeté comme illisible alors que la réponse était juste. Le booléen se lit par son motif ; la raison est gardée
    telle quelle quand le JSON est valide, sinon recopiée jusqu'à la fin."""
    m = re.search(r"\{.*?\}", brut or "", re.S)
    try:
        d = json.loads(m.group(0)) if m else {}
        return bool(d["contradiction"]), str(d.get("raison") or "")
    except (ValueError, KeyError):
        pass
    v = re.search(r'"contradiction"\s*:\s*(true|false)', brut or "", re.I)
    if not v:
        return None, ""
    r = re.search(r'"raison"\s*:\s*"(.*?)"?\s*\}?\s*$', brut or "", re.S)
    return v.group(1).lower() == "true", (r.group(1).strip() if r else "")


def paires_a_juger(session, deja: set[frozenset[str]]) -> list[tuple[Any, Any]]:
    """Chaque souvenir en vigueur avec ses voisins les plus proches (au moins deux termes en commun, même portée),
    sans paire déjà jugée, ni les entrées en quarantaine."""
    vivants = filtrer([m for m in episodic.list_memories(session) if m.en_vigueur])
    termes = {m.id: {t.lower() for t in episodic._termes(m.content or "")} for m in vivants}
    paires, vues = [], set(deja)
    for m in vivants:
        voisins = sorted((o for o in vivants if o.id != m.id and o.project_id == m.project_id
                          and len(termes[m.id] & termes[o.id]) >= 2),
                         key=lambda o: -len(termes[m.id] & termes[o.id]))[:VOISINS]
        for o in voisins:
            cle = frozenset((m.id, o.id))
            if cle not in vues:
                vues.add(cle)
                paires.append((m, o))
    return paires[:MAX_PAIRES]


async def passe(session, chat: Chat, *, journal: Path | None = None) -> dict:
    """Une passe bornée. Rend ce qui a été jugé, signalé, illisible."""
    journal = journal or _journal()
    deja: set[frozenset[str]] = set()
    if journal.exists():
        for ligne in journal.read_text(encoding="utf-8").splitlines():
            try:
                d = json.loads(ligne)
                if d.get("verdict") is not None:  # une réponse illisible se rejuge
                    deja.add(frozenset((d["a"], d["b"])))
            except ValueError:
                continue
    juges = signales = illisibles = 0
    panne = ""
    for a, b in paires_a_juger(session, deja):
        brut = ""
        try:
            rep = await chat([{"role": "user", "content": CONSIGNE.replace("{a}", a.content).replace("{b}", b.content)}],
                             model=MODELE, num_ctx=4096, think=False, schema=SCHEMA)
            brut = getattr(rep, "content", rep) if not isinstance(rep, dict) else rep.get("content", "")
        except Exception as e:  # noqa: BLE001 - une panne s'arrête là et se dit, elle ne se transforme pas en verdict
            logger.warning("détecteur de contradictions : appel modèle impossible", exc_info=True)
            panne = f"{type(e).__name__} : {e}"[:300]
            break
        verdict, raison = lire_verdict(brut)
        with journal.open("a", encoding="utf-8") as f:
            f.write(json.dumps({"a": a.id, "b": b.id, "verdict": verdict, "raison": raison, "brut": brut,
                                "le": datetime.now(UTC).isoformat(), "modele": MODELE}, ensure_ascii=False) + "\n")
        if verdict is None:
            illisibles += 1
            continue
        juges += 1
        if verdict:
            contradictions.signaler(session, a.id, b.id, raison=raison, par=f"modele:{MODELE}")
            signales += 1
    return {"juges": juges, "signales": signales, "illisibles": illisibles, "panne": panne}
