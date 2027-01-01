"""Le serveur voix de Jarvis mobile : le bail et la vie du processus Omni.

Omni tourne à côté du llama-server des missions, sur son propre port : `runtime_id` distinct, donc jamais en conflit de
profil avec lui. Il n'est pas pour autant hors comptabilité : son empreinte est réservée au `ResourceManager` comme
celle de n'importe quel modèle, et sa présence peut faire refuser un modèle lourd. C'est voulu (D4) : l'opérateur parle,
le modèle lourd attend. La voix ne préempte jamais un bail actif ; l'inverse non plus, sauf quand plus personne n'écoute, ou quand
l'opérateur écrit et que Jarvis se tait (`jarvis_direct._raccrocheur`, 2026-12-30).
"""
from __future__ import annotations

import asyncio
import logging
import time
from collections import deque
from typing import Any, Callable, Optional

from backend.jarvis.reglages import reglages

logger = logging.getLogger("hermes_os.voice")

RUNTIME_VOIX = "llamacpp-voix"
SOURCE = "jarvis_voix"
#: Trois mesures de suite : un seul tour lent n'est pas une tendance, et la baisse coûte des sous-agents.
FENETRE_LATENCE = 3


class OmniIndisponible(RuntimeError):
    """La raison dite à l'opérateur quand la conversation retombe sur le mode dégradé."""


class ServeurVoix:
    RUNTIME = RUNTIME_VOIX
    SOURCE = SOURCE
    SECTION = "omni"
    RAISON = "conversation vocale de Hermes mobile"

    def __init__(self, *, ordonnanceur: Any = None, gestionnaire: Any = None,
                 horloge: Callable[[], float] = time.monotonic):
        self._ordonnanceur = ordonnanceur
        self._gestionnaire = gestionnaire
        self._horloge = horloge
        self._verrou = asyncio.Lock()
        self._bail: Any = None
        self.connexions = 0
        self.derniere_activite = horloge()
        self._veille: Optional[asyncio.Task] = None
        self._latences: deque[float] = deque(maxlen=FENETRE_LATENCE)
        self._retrait = 0

    @property
    def ordonnanceur(self) -> Any:
        if self._ordonnanceur is None:
            from backend.runtime.execution_lease import get_execution_scheduler

            self._ordonnanceur = get_execution_scheduler()
        return self._ordonnanceur

    @property
    def gestionnaire(self) -> Any:
        if self._gestionnaire is None:
            self._gestionnaire = self._fabriquer_gestionnaire()
        return self._gestionnaire

    def _fabriquer_gestionnaire(self) -> Any:
        from backend.runtime.llamacpp_server import get_llamacpp_voix_manager

        return get_llamacpp_voix_manager()

    @property
    def charge(self) -> bool:
        return self._bail is not None

    def url(self) -> str:
        return self.gestionnaire.base_url.replace("http://", "ws://", 1).rstrip("/") + "/v1/realtime"

    async def ouvrir(self) -> str:
        """Une connexion de plus ; charge Omni s'il le faut. Lève `OmniIndisponible` plutôt que d'attendre : une
        conversation qui patiente derrière une mission serait exactement ce que ce chantier supprime."""
        from backend.runtime.execution_lease import BailRefuse
        from backend.runtime.llamacpp_catalog import LlamaCppCatalogError, resolve_profile
        from backend.runtime.llamacpp_server import LlamaServerStartError

        tag = reglages()[self.SECTION]["modele"]
        async with self._verrou:
            self.connexions += 1
            self.derniere_activite = self._horloge()
            if self._bail is not None:
                return self.url()
            bail = None
            try:
                profil = resolve_profile(tag, None)
                bail = await self._reserver(tag, profil.context)
                await self.gestionnaire.ensure(profil)
            except (BailRefuse, LlamaCppCatalogError, LlamaServerStartError, OSError) as exc:
                self.connexions -= 1
                self.ordonnanceur.liberer(bail)
                logger.warning("Omni indisponible : %s", exc)
                # Le téléphone affiche cette raison : un modèle absent se dit, son chemin de fichier n'aide personne (2026-12-29).
                raise OmniIndisponible("la conversation directe demande un modèle absent de ce PC"
                                       if isinstance(exc, LlamaCppCatalogError) else str(exc)) from exc
            except BaseException:
                self.connexions -= 1
                self.ordonnanceur.liberer(bail)
                raise
            self._bail = bail
            self.ordonnanceur.constater_charge(bail)
            if self._ceder_si_inactif not in self.ordonnanceur.cedants:
                self.ordonnanceur.cedants.append(self._ceder_si_inactif)
            return self.url()

    async def _reserver(self, tag: str, fenetre: int) -> Any:
        from backend.runtime.execution_lease import BailRefuse

        demande = dict(source=self.SOURCE, model=tag, num_ctx=fenetre, runtime_id=self.RUNTIME, task_type="voix",
                       decideur="jarvis", raison=self.RAISON)
        try:
            return await self.ordonnanceur.accorder_async(**demande, attente_s=0.0)
        except BailRefuse:
            if self.ordonnanceur.llama_server_tenu() is not None:
                raise
        # La carte est prise par un modèle resté chargé, que plus aucun bail ne tient : le dernier tour du chat
        # suffirait sinon à priver Jarvis de sa voix pendant tout le délai d'inactivité.
        from backend.runtime.llamacpp_server import get_llamacpp_server_manager

        await get_llamacpp_server_manager().stop()
        return await self.ordonnanceur.accorder_async(**demande, attente_s=5.0)

    async def fermer(self) -> None:
        """Le téléphone part : la veille garde Omni le temps prévu, pour qu'une réouverture ne recharge rien (D17)."""
        async with self._verrou:
            self.connexions = max(0, self.connexions - 1)
            self.derniere_activite = self._horloge()
            if self.connexions == 0 and self._bail is not None and (self._veille is None or self._veille.done()):
                self._veille = asyncio.ensure_future(self._veiller())

    async def _veiller(self) -> None:
        delai = float(reglages()["omni"]["inactivite_s"])
        while True:
            reste = self.derniere_activite + delai - self._horloge()
            if reste > 0:
                await asyncio.sleep(reste)
            async with self._verrou:
                if self.connexions or self._bail is None:
                    return
                if self.derniere_activite + delai <= self._horloge():
                    await self._arreter()
                    return

    async def _arreter(self) -> None:
        bail, self._bail = self._bail, None
        try:
            await self.gestionnaire.stop()
        finally:
            self.ordonnanceur.liberer(bail)

    async def arreter(self) -> None:
        """L'arrêt du service : le processus survivrait au backend, avec ses 5,7 Gio et sans bail."""
        async with self._verrou:
            if self._bail is not None or self.gestionnaire.current_profile is not None:
                await self._arreter()

    def _ceder_si_inactif(self) -> bool:
        """Appelé par l'ordonnanceur, depuis son fil, quand une réservation vient d'être refusée. Personne n'écoute :
        Omni rend sa place. Quelqu'un écoute : le modèle lourd attend (D4)."""
        from backend.runtime.execution_lease import _executer

        if self.connexions or self._bail is None or self._verrou.locked():
            return False
        logger.info("Omni cède sa place : aucune connexion ouverte")
        bail, self._bail = self._bail, None
        try:
            _executer(self.gestionnaire.stop)
        finally:
            self.ordonnanceur.liberer(bail)
        return True

    # ── D21 : la voix gagne ──────────────────────────────────────────

    def noter_premier_son(self, secondes: float) -> None:
        """Mesuré à chaque tour réel : la marge des bancs ne dit rien de la mission qui tourne en ce moment."""
        omni = reglages()["omni"]
        seuil = float(omni["seuil_premier_son_s"])
        self._latences.append(secondes)
        if len(self._latences) < FENETRE_LATENCE:
            return
        if min(self._latences) > seuil:
            self._retrait += 1
            logger.warning("premier son au-dessus de %.1f s sur %d tours : un sous-agent de moins", seuil,
                           FENETRE_LATENCE)
            self._latences.clear()
        elif max(self._latences) < seuil / 2 and self._retrait:
            self._retrait -= 1
            self._latences.clear()

    def plafond(self, slots: int) -> int:
        return max(min(slots, int(reglages()["omni"]["plancher_sous_agents"])), slots - self._retrait)


class ServeurCerveau(ServeurVoix):
    """Saluki, tenu comme Omni : chargé tant que Jarvis est ouvert, sur son port, donc jamais arrêté par une tâche."""

    RUNTIME = "llamacpp-cerveau"
    SOURCE = "jarvis_cerveau"
    SECTION = "cerveau"
    RAISON = "rédaction de Hermes"

    def _fabriquer_gestionnaire(self) -> Any:
        from backend.runtime.llamacpp_server import get_llamacpp_cerveau_manager

        return get_llamacpp_cerveau_manager()


_serveur: Optional[ServeurVoix] = None
_serveur_cerveau: Optional[ServeurCerveau] = None


def serveur_voix() -> ServeurVoix:
    global _serveur
    if _serveur is None:
        _serveur = ServeurVoix()
    return _serveur


def serveur_cerveau() -> ServeurCerveau:
    global _serveur_cerveau
    if _serveur_cerveau is None:
        _serveur_cerveau = ServeurCerveau()
    return _serveur_cerveau


def plafond_sous_agents(slots: int) -> int:
    return serveur_voix().plafond(slots)


def reset_pour_tests() -> None:
    global _serveur, _serveur_cerveau
    _serveur, _serveur_cerveau = None, None
