"""Exécuter les règles : un observateur du concentrateur, et une horloge à la minute.

Jamais sur le fil qui publie : un envoi Telegram peut prendre des minutes et l'événement vient parfois de la file du
Studio ou de l'orchestrateur, que rien ici ne doit retenir."""
from __future__ import annotations

import asyncio
import hashlib
import logging
import os
import time
from collections import defaultdict, deque
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Optional

from backend.automatismes import regles as R

logger = logging.getLogger("hermes_os.automatismes")

#: Au-delà, la règle s'arrête et le dit : une file de quarante plans ne doit pas envoyer quarante messages en rafale.
PAR_HEURE = 20

#: Remis au moteur par leur source, sans passer par le concentrateur : il range ses événements, et l'objet d'un mail n'a pas à y rester.
DIRECTS = frozenset({"courriels.recu", "automatismes.signal"})

_ecoutes = frozenset(e for _, sujets, _, _ in R.DECLENCHEURS.values() for e in sujets)
_bassin: Optional[ThreadPoolExecutor] = None
_recents: dict[str, deque[float]] = defaultdict(deque)


def _permis(description: str) -> Optional[str]:
    """`None` si Aegis laisse sortir le message, sinon sa raison. Même verrou que tout autre envoi réseau."""
    from backend.core.agent_registry import get_agent_registry
    from backend.security.aegis_engine import ActionRequest, Verdict

    d = get_agent_registry().get("aegis").evaluate(ActionRequest(
        action_type="network_call", description=description, requesting_agent="hermes-os.automatismes"))
    return None if d.verdict is Verdict.ALLOW else d.reason


def _telephone(r: dict[str, Any], texte: str) -> tuple[bool, str]:
    from backend.mobile import notifications

    if notifications._notificateur is None:
        return False, "les notifications du téléphone ne sont pas démarrées"
    if os.name == "nt" and not notifications._notificateur._registre.abonnes_push():
        # Sans téléphone relié, la règle se disait passée et personne ne voyait rien : le PC le montre (2026-12-28).
        from backend.core import bureau_windows

        montre = bureau_windows.avis("Automatisme", texte[:200], reste=True)
        return montre, "aucun téléphone relié : montré sur ce PC" if montre else "aucun téléphone relié"
    notifications._notificateur.diffuser("missions", "Automatisme", texte[:200], "accueil")
    return True, "téléphone prévenu"


def _telegram(r: dict[str, Any], texte: str) -> tuple[bool, str]:
    from backend.services import telegram

    if (refus := _permis("Message Telegram d'un automatisme")) is not None:
        return False, f"Aegis : {refus}"
    # Redémarré dans la même minute, l'horloge rejoue la règle : la clé, elle, est déjà prise.
    d = telegram.envoyer(texte, None, cle=f"regle:{r['id']}:{time.strftime('%Y-%m-%d %H:%M')}:{hashlib.sha256(texte.encode()).hexdigest()[:12]}")
    return bool(d.get("envoye")), "message envoyé" if d.get("envoye") else str(d.get("raison") or "envoi refusé")


def _jarvis(r: dict[str, Any], texte: str) -> tuple[bool, str]:
    """Le chemin d'un rappel : dit à voix haute si Jarvis est ouvert (jamais pendant le silence), montré sur le téléphone sinon."""
    from backend.core.event_hub import get_event_hub
    from backend.jarvis.carnet import JARVIS_EVENTS

    get_event_hub().publish(JARVIS_EVENTS["rappel_echu"], {"id": "", "texte": texte[:200], "genre": "annonce"})
    return True, "Hermes prévenu"


def _planche(r: dict[str, Any], texte: str) -> tuple[bool, str]:
    from backend.services import telegram
    from backend.studio import reveil

    resume = reveil.resumer()
    chemin = reveil.planche(resume)
    if not chemin:
        return False, "aucun rendu à montrer depuis hier 20 h"
    if (refus := _permis("Planche des rendus vers Telegram")) is not None:
        return False, f"Aegis : {refus}"
    d = telegram.envoyer_fichier(Path(chemin), reveil.texte(resume))
    return bool(d.get("envoye")), "planche envoyée" if d.get("envoye") else str(d.get("raison") or "envoi refusé")


def _routine(r: dict[str, Any], texte: str) -> tuple[bool, str]:
    """Par le ticker, jamais `cron run` : hors du ticker, le prompt part au fournisseur de la configuration personnelle."""
    from backend.services import routines_agent

    routines_agent.declencher(r["routine"])
    return True, "routine demandée, elle part dans la minute"


GESTES: dict[str, Callable[[dict[str, Any], str], tuple[bool, str]]] = {
    "telephone": _telephone, "jarvis": _jarvis, "telegram": _telegram, "planche": _planche, "routine": _routine}


def message(r: dict[str, Any], sujet: str) -> str:
    texte = r.get("texte") or R.DECLENCHEURS[r["quand"]][0][:1].upper() + R.DECLENCHEURS[r["quand"]][0][1:]
    return f"{texte} : {sujet}" if sujet else texte


def executer(r: dict[str, Any], sujet: str = "", *, essai: bool = False) -> dict[str, Any]:
    """Faire le geste d'une règle et consigner ce qui s'est passé. `essai` ne fait rien et dit ce qui partirait."""
    if essai:
        detail = {"telephone": "Le téléphone recevrait", "jarvis": "Hermes dirait", "telegram": "Telegram recevrait"}.get(r["alors"])
        return {"fait": False, "detail": f"{detail} : « {message(r, sujet or 'exemple')} »" if detail else R.phrase(r)}
    t = time.time()
    recents = _recents[r["id"]]
    while recents and recents[0] < t - 3600:
        recents.popleft()
    if len(recents) >= PAR_HEURE:
        fait, detail = False, f"déjà {PAR_HEURE} passages en une heure : la règle attend"
    else:
        recents.append(t)
        try:
            fait, detail = GESTES[r["alors"]](r, message(r, sujet))
        except Exception as exc:  # noqa: BLE001 - une règle en panne se consigne, elle n'arrête pas les autres
            logger.warning("automatisme %s en échec", r["id"], exc_info=True)
            fait, detail = False, f"{type(exc).__name__} : {exc}"
    R.consigner(r["id"], sujet, fait, detail, t)
    return {"fait": fait, "detail": detail}


def _traiter(evenement: str, charge: dict[str, Any]) -> None:
    for r, sujet in R.concernees(evenement, charge):
        executer(r, sujet)


def observer(evenement: str, charge: dict[str, Any]) -> None:
    if evenement in _ecoutes and _bassin is not None:
        _bassin.submit(_traiter, evenement, dict(charge))


async def _horloge() -> None:
    faite = ""
    while True:
        t = datetime.now()
        minute = t.strftime("%Y-%m-%d %H:%M")
        if minute != faite:
            faite = minute
            try:
                for r in await asyncio.to_thread(R.a_l_heure, t):
                    if _bassin is not None:
                        _bassin.submit(executer, r)
            except Exception:  # noqa: BLE001
                logger.exception("automatismes à l'heure")
        await asyncio.sleep(60 - datetime.now().second + 0.5)


def demarrer() -> asyncio.Task[None]:
    global _bassin
    from backend.core.event_hub import get_event_hub

    get_event_hub().ajouter_observateur(observer)
    _bassin = ThreadPoolExecutor(max_workers=1, thread_name_prefix="automatismes")
    return asyncio.create_task(_horloge(), name="automatismes")


def arreter() -> None:
    global _bassin
    from backend.core.event_hub import get_event_hub

    with suppress(Exception):
        get_event_hub().retirer_observateur(observer)
    if _bassin is not None:
        _bassin.shutdown(wait=False)
        _bassin = None
