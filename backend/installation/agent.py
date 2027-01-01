"""Hermes Agent installé depuis l'interface, à la version essayée avec Hermes OS (2026-12-31).

Sans lui, le serveur refusait de démarrer : quelqu'un qui clonait le dépôt ouvrait une page morte, sans savoir quoi faire. Il
démarre maintenant, dit ce qui manque et propose de l'installer. C'est le script officiel, au commit épinglé, vérifié avant
d'être lancé : l'adresse courte du site rend le script du jour, que personne n'a essayé ici."""
from __future__ import annotations

import asyncio
import hashlib
import logging
import os
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Callable

from backend.core import etat
from backend.core.ecriture_atomique import ecrire_octets
from backend.installation.commandes import InstallationEchouee, executer

logger = logging.getLogger("hermes_os.installation")
SCRIPT = "https://raw.githubusercontent.com/NousResearch/hermes-agent/{commit}/scripts/install.sh"
#: Relevée au commit `installer.paquet.AGENT_COMMIT` : `test_installation_de_l_agent.py` refuse que l'un change sans l'autre.
EMPREINTE_POUR = "d8778557d325ba4ad5c7da02ec9717c7e7b72e66"
EMPREINTE = "3ed57075cda8a8301b3f39347852db0dbaad6fdd9c2f3c92c8719fd7b93cb084"
#: Le dossier une fois installé, mesuré ici : dépendances comprises, sans navigateur.
OCTETS = 3_400_000_000


#: Attentes avant de redemander, en secondes. GitHub a répondu 429 au premier clic, puis 200 une minute après (Linux neuf, 2026-12-31).
ATTENTES = (5, 15, 40)


def _lire(adresse: str, noter: Callable[[str], None]) -> bytes:
    for attente in (*ATTENTES, None):
        try:
            with urllib.request.urlopen(adresse, timeout=60) as r:  # noqa: S310 - adresse fixe, https
                return r.read(2_000_000)
        except urllib.error.URLError as exc:
            code = getattr(exc, "code", None)
            if code is not None and code != 429 and code < 500:
                raise InstallationEchouee(f"GitHub ne donne pas le script d'installation (réponse {code})") from exc
            if attente is None:
                raise InstallationEchouee("GitHub ne répond pas pour l'instant : réessaie dans quelques minutes") from exc
            noter(f"GitHub ne répond pas, nouvel essai dans {attente} s")
            time.sleep(attente)
    raise AssertionError("inatteignable")


def _recevoir(commit: str, noter: Callable[[str], None]) -> Path:
    contenu = _lire(SCRIPT.format(commit=commit), noter)
    if hashlib.sha256(contenu).hexdigest() != EMPREINTE:
        raise InstallationEchouee("le script d'installation reçu n'est pas celui qui a été essayé : rien n'a été lancé")
    f = etat.chemin("config", "installer-hermes-agent.sh")
    ecrire_octets(f, contenu)
    return f


def installer(noter: Callable[[str], None], avancer: Callable[[int, int], None]) -> None:
    from backend.maj.composants import racine_agent
    from installer.paquet import AGENT_COMMIT, AGENT_VERSION, GIT_D_UN_BLOC, TAMPON_GIT

    dossier = racine_agent()
    noter(f"Hermes Agent {AGENT_VERSION}, script officiel de NousResearch")
    executer(["bash", str(_recevoir(AGENT_COMMIT, noter)), "--non-interactive", "--commit", AGENT_COMMIT, "--dir", str(dossier),
              "--hermes-home", str(dossier.parent), "--skip-browser", "--skip-computer-use", "--no-gateway-service"],
             noter, dossier=dossier, total=OCTETS, avancer=avancer, env={"HERMES_HOME": str(dossier.parent), **GIT_D_UN_BLOC})
    # Gardé dans le dépôt : ses mises à jour demandent les fichiers manquants de la même façon.
    executer(["git", "-C", str(dossier), "config", "http.postBuffer", TAMPON_GIT], noter)
    if os.name != "nt":
        # L'agent refuse de démarrer si un autre compte peut écrire chez lui, et ce dossier garde ses clés (vu dans un Linux neuf, 2026-12-31).
        dossier.parent.chmod(dossier.parent.stat().st_mode & 0o700)
    from backend.security.jeton_api import jeton
    from installer.liaison_windows import relier_l_agent

    for fait in relier_l_agent(dossier.parent, jeton()):
        noter(f"Relié à Hermes OS : {fait}")
    if not reveiller():
        raise InstallationEchouee("Hermes Agent s'est installé mais ne répond pas : redémarre Hermes OS, puis réessaie")


def reveiller() -> bool:
    """Le moteur des missions, démarré sans relancer Hermes OS. Vrai s'il tourne."""
    from backend.ral.adapters.hermes_agent_cli import HermesAgentCliError
    from backend.ral.runtime import RuntimeStatus
    from backend.sds.runtime import get_runtime_holder

    try:
        moteur = get_runtime_holder().runtime
        if moteur.status != RuntimeStatus.STARTED:
            asyncio.run(moteur.start())
        return moteur.status == RuntimeStatus.STARTED
    except (RuntimeError, HermesAgentCliError):
        logger.warning("Hermes Agent ne démarre pas", exc_info=True)
        return False
