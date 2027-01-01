"""Chaque appel de modèle d'un travail de la Factory, gardé sur le disque.

Jusqu'au 2026-11-12, la mesure d'un appel (jetons, préremplissage, débit) vivait dans le relais, en mémoire : 256 appels
par session, perdus au redémarrage du backend. Pour expliquer le banc du 2026-11-07, il a fallu croiser `state.db` de
l'agent et le registre de la Factory par horodatage. Ici, une ligne par appel, écrite par le relais à la fin du flux :
qui parlait (travail, rôle), quel modèle, ce que llama-server a mesuré, et **comment l'appel s'est terminé** — un appel
arrêté par son plafond (`fin = "length"`) pendant la réflexion n'est pas le même défaut qu'un appel arrêté en écrivant.

C'est la matière de l'auto-réglage (`autoreglage.py`) et du débit des délais (`conduite.debit`) après un redémarrage.
Une écriture qui échoue ne coûte que la ligne : jamais un appel du modèle.
"""
from __future__ import annotations

import logging
import re
import sqlite3
import statistics
import threading
import time
from pathlib import Path
from typing import Any

logger = logging.getLogger("hermes_os.factory.telemetrie")

#: Au-delà, une ligne ne dit plus rien des réglages en place (le banc de la Factory change en quelques jours).
RETENTION_S = 120 * 86_400

_verrou = threading.Lock()
_fichier: Path | None = None
_pret: set[str] = set()

_SCHEMA = """
create table if not exists appels (
    t real not null,
    travail text not null,
    role text not null,
    cle text not null,
    modele text not null default '',
    nature text not null default '',
    entree integer not null default 0,
    sortie integer not null default 0,
    cache integer not null default 0,
    prefill_ms real,
    generation_ms real,
    tok_s real,
    duree_s real,
    fin text not null default '',
    derniere_sortie text not null default '',
    plafond_raisonnement integer,
    plafond_sortie integer,
    brouillon_propose integer,
    brouillon_accepte integer,
    relances integer not null default 0
);
create index if not exists appels_t on appels (t);
create index if not exists appels_travail on appels (travail);
"""

_COLONNES = ("t", "travail", "role", "cle", "modele", "nature", "entree", "sortie", "cache", "prefill_ms",
             "generation_ms", "tok_s", "duree_s", "fin", "derniere_sortie", "plafond_raisonnement", "plafond_sortie",
             "brouillon_propose", "brouillon_accepte", "relances")


def fichier() -> Path:
    if _fichier is not None:
        return _fichier
    from backend.core import etat

    return etat.chemin("factory", "telemetrie.sqlite3")


def _connexion() -> sqlite3.Connection:
    f = fichier()
    f.parent.mkdir(parents=True, exist_ok=True)
    base = sqlite3.connect(str(f), timeout=2)
    if str(f) not in _pret:
        base.executescript(_SCHEMA)
        base.execute("delete from appels where t < ?", (time.time() - RETENTION_S,))
        base.commit()
        _pret.add(str(f))
    return base


_FIN = re.compile(r'"finish_reason"\s*:\s*"([a-z_]+)"')
_DELTAS = (("reflexion", '"reasoning_content"'), ("outil", '"tool_calls"'), ("texte", '"delta":{"content"'),
           ("texte", '"delta": {"content"'), ("texte", '"message":{'))


def lire_la_fin(queue: str) -> tuple[str, str]:
    """`(fin, dernière sortie)` d'une réponse de llama-server : `finish_reason`, et ce que le modèle écrivait en dernier
    (`reflexion`, `texte`, `outil`). Une fin `length` en pleine réflexion dit un plafond de réflexion trop court."""
    fins = _FIN.findall(queue or "")
    fin = fins[-1] if fins else ""
    position, derniere = -1, ""
    for nom, marque in _DELTAS:
        p = (queue or "").rfind(marque)
        if p > position:
            position, derniere = p, nom
    return fin, derniere


def noter(cle: str, modele: str, appel: dict[str, Any], *, queue: str = "",
          plafonds: tuple[int, int] | None = None, timings: dict | None = None,
          cache: int = 0, relances: int = 0) -> None:
    """Une ligne pour l'appel `appel` (le dictionnaire de `relais_agent._compter`) de la session `cle`."""
    if not cle.startswith("travail:fact_"):
        return
    try:
        from backend.factory import conduite

        role = conduite.role_de_la_session(cle) or ""
        travail = cle.split(":")[1]
        fin, derniere = lire_la_fin(queue)
        timings = timings or {}
        ligne = {
            "t": time.time(), "travail": travail, "role": role, "cle": cle, "modele": modele or "",
            "nature": appel.get("nature") or "", "entree": int(appel.get("entree") or 0),
            "sortie": int(appel.get("sortie") or 0), "cache": int(cache or timings.get("cache_n") or 0),
            "prefill_ms": appel.get("prefill_ms"), "generation_ms": appel.get("generation_ms"),
            "tok_s": appel.get("generation_tok_s"), "duree_s": appel.get("duree_s"), "fin": fin,
            "derniere_sortie": derniere,
            "plafond_raisonnement": plafonds[0] if plafonds else None,
            "plafond_sortie": plafonds[1] if plafonds else None,
            "brouillon_propose": timings.get("draft_n"), "brouillon_accepte": timings.get("draft_n_accepted"),
            "relances": int(relances or 0),
        }
        with _verrou:
            base = _connexion()
            try:
                base.execute(f"insert into appels ({','.join(_COLONNES)}) values ({','.join('?' * len(_COLONNES))})",
                             [ligne[c] for c in _COLONNES])
                base.commit()
            finally:
                base.close()
    except Exception:
        logger.warning("appel de %s non consigné", cle, exc_info=True)


def appels(*, depuis: float = 0.0, travail: str = "", limite: int = 5000) -> list[dict[str, Any]]:
    """Les appels consignés, du plus ancien au plus récent."""
    try:
        with _verrou:
            base = _connexion()
            try:
                base.row_factory = sqlite3.Row
                sql, args = "select * from appels where t >= ?", [depuis]
                if travail:
                    sql, args = sql + " and travail = ?", [*args, travail]
                lignes = base.execute(sql + " order by t desc limit ?", [*args, limite]).fetchall()
            finally:
                base.close()
    except Exception:
        logger.warning("télémétrie illisible", exc_info=True)
        return []
    return [dict(x) for x in reversed(lignes)]


def debit_median(modele: str, *, minimum: int = 5, jetons_min: int = 200, derniers: int = 40) -> float | None:
    """La médiane du débit de décodage des derniers appels de `modele` qui ont vraiment décodé, `None` sous `minimum`."""
    try:
        with _verrou:
            base = _connexion()
            try:
                valeurs = [v for (v,) in base.execute(
                    "select tok_s from appels where modele = ? and nature = '' and sortie >= ? and tok_s > 0 "
                    "order by t desc limit ?", (modele, jetons_min, derniers))]
            finally:
                base.close()
    except Exception:  # noqa: BLE001
        return None
    return statistics.median(valeurs) if len(valeurs) >= minimum else None


def synthese(*, depuis: float = 0.0) -> list[dict[str, Any]]:
    """Par rôle et modèle : appels, saturations (fin `length`, dans la réflexion ou en écrivant), débit, cache."""
    groupes: dict[tuple[str, str], list[dict]] = {}
    for a in appels(depuis=depuis, limite=100_000):
        if a["nature"]:
            continue
        groupes.setdefault((a["role"], a["modele"]), []).append(a)
    sortie = []
    for (role, modele), lignes in sorted(groupes.items()):
        debits = [a["tok_s"] for a in lignes if a["tok_s"] and a["sortie"] >= 200]
        entree = sum(a["entree"] for a in lignes)
        sortie.append({
            "role": role, "modele": modele, "appels": len(lignes),
            "satures_reflexion": sum(1 for a in lignes if a["fin"] == "length" and a["derniere_sortie"] == "reflexion"),
            "satures_ecriture": sum(1 for a in lignes if a["fin"] == "length" and a["derniere_sortie"] != "reflexion"),
            "debit_median": round(statistics.median(debits), 1) if debits else None,
            "part_cache": round(sum(a["cache"] for a in lignes) / entree, 3) if entree else None,
            "prefill_s": round(sum((a["prefill_ms"] or 0) for a in lignes) / 1000, 1),
            "generation_s": round(sum((a["generation_ms"] or 0) for a in lignes) / 1000, 1),
            "plafond_raisonnement": lignes[-1]["plafond_raisonnement"],
            "plafond_sortie": lignes[-1]["plafond_sortie"],
        })
    return sortie


def _pour_tests(chemin: Path | None) -> None:
    global _fichier
    _fichier = chemin
    _pret.clear()
