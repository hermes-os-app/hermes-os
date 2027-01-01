"""La conversation éphémère (2026-12-26) : rien n'en reste.

Elle vit en mémoire et n'est jamais écrite dans `hermes.db`. Le préfixe de son identifiant suffit donc à la reconnaître
partout, sans état à consulter : liste, recherche, graphe et galaxie lisent la base et ne la voient pas.

Une trace échappe à Hermes OS : l'agent enregistre lui-même ses échanges dans `~/.hermes/state.db`. Ses identifiants de
session (jamais un texte) sont notés dans un petit fichier, pour être effacés à la fermeture, après deux heures sans
échange, ou au démarrage suivant si le backend s'est arrêté entre-temps.
"""
from __future__ import annotations

import asyncio
import json
import logging
import subprocess
import threading
from pathlib import Path
from typing import Any

from backend.core.ecriture_atomique import ecrire_texte

logger = logging.getLogger(__name__)

PREFIXE = "conv_eph_"
#: Ce que le journal d'audit garde à la place de la question.
DEMANDE_TUE = "(conversation éphémère)"
OUBLI_S = 7200.0

_verrou = threading.Lock()
_minuteries: dict[str, asyncio.TimerHandle] = {}
_taches: set[asyncio.Future[Any]] = set()


def est_ephemere(session_id: str | None) -> bool:
    return bool(session_id) and str(session_id).startswith(PREFIXE)


#: Les blocs de consigne qu'un essai retire (`experiments/harnais-30`). Seulement pour une conversation dont rien ne reste.
_retirees: dict[str, frozenset[str]] = {}


def retirer_des_consignes(session_id: str, blocs: list[str]) -> None:
    if est_ephemere(session_id) and blocs:
        _retirees[session_id] = frozenset(blocs)


def consignes_retirees(session_id: str) -> frozenset[str]:
    return _retirees.get(session_id, frozenset())


def _fichier() -> Path:
    from backend.core.config import get_settings

    return Path(get_settings().sqlite_path).with_name("ephemeres.json")


def _lire() -> dict[str, list[str]]:
    try:
        d = json.loads(_fichier().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return d if isinstance(d, dict) else {}


def _ecrire(d: dict[str, list[str]]) -> None:
    f = _fichier()
    if d:
        ecrire_texte(f, json.dumps(d))
    else:
        f.unlink(missing_ok=True)


def noter_session_agent(session_id: str, identifiant: str) -> None:
    if not est_ephemere(session_id) or not identifiant:
        return
    with _verrou:
        d = _lire()
        if identifiant not in d.setdefault(session_id, []):
            d[session_id].append(identifiant)
            _ecrire(d)


def _effacer_chez_l_agent(identifiant: str) -> bool:
    """Par la commande de l'agent : sa base est à lui, Hermes OS n'y écrit pas."""
    from backend.core.venvs import python_de_l_agent

    racine = Path.home() / ".hermes" / "hermes-agent"
    try:
        r = subprocess.run([str(python_de_l_agent(racine)), "-m", "hermes_cli.main", "sessions", "delete", identifiant, "--yes"],
                           cwd=racine, capture_output=True, text=True, timeout=60, encoding="utf-8", errors="replace")
    except (OSError, subprocess.SubprocessError):
        logger.warning("session d'agent %s non effacée", identifiant, exc_info=True)
        return False
    # Déjà absente vaut effacée : sinon elle serait redemandée à chaque démarrage.
    if r.returncode == 0 or "not found" in (r.stdout + r.stderr).lower():
        return True
    logger.warning("session d'agent %s non effacée : %s", identifiant, (r.stderr or r.stdout)[-300:])
    return False


def effacer_traces(session_id: str) -> int:
    """Efface chez l'agent les échanges de `session_id`. Ce qui échoue reste noté et sera repris."""
    with _verrou:
        ids = list(_lire().get(session_id, []))
    faits = [i for i in ids if _effacer_chez_l_agent(i)]
    with _verrou:
        d = _lire()
        reste = [i for i in d.get(session_id, []) if i not in faits]
        if reste:
            d[session_id] = reste
        else:
            d.pop(session_id, None)
        _ecrire(d)
    return len(faits)


def reprendre_les_oublis() -> int:
    """Au démarrage : aucune conversation éphémère ne survit à un arrêt, leurs traces non plus."""
    return sum(effacer_traces(s) for s in list(_lire()))


async def _fermer_puis_effacer(session_id: str) -> None:
    from backend.ral.adapters.sessions_de_mission import registre

    try:
        # D'abord le processus : encore ouvert, il réécrirait la session effacée.
        await registre().fermer_prefixe(f"conversation:{session_id}")
    except Exception:  # noqa: BLE001 - l'effacement a lieu quand même
        logger.warning("session d'agent de %s non fermée", session_id, exc_info=True)
    await asyncio.to_thread(effacer_traces, session_id)


def clore(session_id: str) -> None:
    """Oublie la conversation chez l'agent, sans faire attendre l'écran."""
    desarmer(session_id)
    _retirees.pop(session_id, None)
    try:
        boucle = asyncio.get_running_loop()
    except RuntimeError:
        effacer_traces(session_id)
        return
    t = boucle.create_task(_fermer_puis_effacer(session_id))
    _taches.add(t)
    t.add_done_callback(_taches.discard)


def armer_oubli(session_id: str, oublier: Any) -> None:
    """(Re)lance le compte à rebours de deux heures ; `oublier(session_id)` à la fin."""
    if not est_ephemere(session_id):
        return
    desarmer(session_id)
    try:
        boucle = asyncio.get_running_loop()
    except RuntimeError:
        return
    _minuteries[session_id] = boucle.call_later(OUBLI_S, oublier, session_id)


def desarmer(session_id: str) -> None:
    m = _minuteries.pop(session_id, None)
    if m is not None:
        m.cancel()


