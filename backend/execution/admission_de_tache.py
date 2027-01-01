"""La place d'une tâche sur la machine : bail, réservation, contrôle de la RAM et de la carte
(méthodes de `RealTaskExecutor`, sorties de `task_executor.py` le 2026-12-28).
"""
from __future__ import annotations

import logging
import time
from typing import Any, Optional

from .reglages_executeur import PartieDeLExecuteur
from .resultat_de_tache import PlaceRefuseeError, RuntimeUnavailableError

logger = logging.getLogger("hermes_os.execution.admission_de_tache")


class AdmissionDeTache(PartieDeLExecuteur):
    """Se lit avec `RealTaskExecutor`, qui en hérite et porte l'état (`__init__`)."""

    async def _default_list_running(self) -> list[dict[str, Any]]:
        """Real resident models from the configured local backend (HOS-072) —
        used by ``_try_free_vram_actively`` to pick which model to unload.
        Same client-construction pattern as ``_default_chat``."""
        from backend.connectors.inference_client import build_inference_client
        from backend.core.config import get_settings

        settings = get_settings()
        client = build_inference_client(settings, timeout=10.0)
        try:
            return await client.list_running_models()
        finally:
            try:
                await client.aclose()
            except Exception:  # pragma: no cover - best-effort cleanup
                logger.debug("closing local inference client failed", exc_info=True)

    async def _default_unload(self, model: str) -> None:
        """Actively free ``model``'s VRAM now (HOS-072) — see
        ``build_inference_client``'s chosen backend's own ``unload_model``."""
        from backend.connectors.inference_client import build_inference_client
        from backend.core.config import get_settings

        settings = get_settings()
        client = build_inference_client(settings, timeout=15.0)
        try:
            await client.unload_model(model)
        finally:
            try:
                await client.aclose()
            except Exception:  # pragma: no cover - best-effort cleanup
                logger.debug("closing local inference client failed", exc_info=True)

    def _backend_id_for(self, model: str) -> str:
        """The VRAM allocation's `runtime_id` label — must be the engine
        that will actually load `model` (llama.cpp primary, Ollama
        fallback per tag), not a hardcoded "ollama" left over from before
        the llama.cpp migration. `ResourceManager` only stores this label
        for bookkeeping/eventing (it does not branch capacity decisions on
        it — a single physical VRAM ceiling covers both engines), but a
        wrong label still makes every llama.cpp reservation's telemetry
        (Runtime Center, allocation events) lie about which engine holds
        the card."""
        from backend.connectors.inference_client import resolved_backend_for
        from backend.core.config import get_settings

        return resolved_backend_for(get_settings(), model)

    def _lease_broker(self):
        """Le `ModelRuntimeBroker` partagé de cet exécuteur (2026-09-26,
        chantier llama.cpp §2/§3), construit une fois sur le même
        `ResourceManager` que l'exécuteur reçoit déjà — jamais un second
        gestionnaire de capacité. `None` sans `ResourceManager` injecté,
        pour que l'admission reste le no-op qu'elle a toujours été pour un
        appelant qui n'en fournit pas (voir
        `test_sans_gestionnaire_le_comportement_est_celui_d_avant`).
        """
        if self._resource_manager is None:
            return None
        if self._broker is None:
            from backend.runtime.model_runtime_broker import ModelRuntimeBroker

            self._broker = ModelRuntimeBroker(resource_manager=self._resource_manager)
        return self._broker

    def _construire_le_lease(
        self, model: str, task_type: str, num_ctx: Optional[int], *,
        reasoning_effort: Optional[str] = None,
        reasoning_budget_tokens: Optional[int] = None,
    ):
        """Le seul endroit qui fabrique le `ModelLease` d'une tentative
        locale (2026-09-26, chantier llama.cpp §2/§3) : le modèle, le
        num_ctx et le réglage de raisonnement que cette exécution a déjà
        résolus, emballés dans le contrat que `ModelRuntimeBroker`/
        `ResourceManager` consomment — jamais une seconde estimation de
        ces mêmes paramètres.

        La sélection elle-même n'est pas rejouée : le lease enveloppe ce
        qu'`AdaptiveRouter`/`arbitrer()` ont déjà tranché — cette méthode
        ne réimporte jamais `core.router`/`ModelRouter` : ce module en est
        structurellement banni (`test_aucun_routeur_de_role_n_est_appele_
        depuis_l_executeur`, `test_l_executeur_ne_consulte_aucun_
        routeur` — deux autorités ne doivent jamais pouvoir répondre à la
        même question). `ModelRuntimeBroker.lease_for_task` construit la
        `RoutingDecision` que `ModelLease` requiert pour le compte de cet
        appelant. `runtime_id` n'est jamais fixé ici : le courtier le
        résout via `resolved_backend_for`, la même autorité que
        `_backend_id_for` appelle directement pour la boucle d'attente
        ci-dessous — une seule fonction décide, l'autre la lit.

        Rend `None` sans `ResourceManager` injecté ou sans modèle — il n'y
        a alors rien à admettre.
        """
        if not model:
            return None
        broker = self._lease_broker()
        if broker is None:
            return None
        return broker.lease_for_task(
            model=model, task_type=task_type or "", num_ctx=num_ctx,
            request_source="task_executor",
            reasoning_effort=reasoning_effort,
            reasoning_budget_tokens=reasoning_budget_tokens,
        )

    def _admettre_et_reserver(self, model_or_lease, observation=None, *,
                              source: str = "mission"):
        """Attendre la place, puis **la retenir** avant de lancer (§6.2).

        ## Pourquoi vérifier ne suffisait pas

        `_check_vram_admission` demandait « y a-t-il la place ? » et
        lançait. Entre les deux, rien ne retenait quoi que ce soit : deux
        nœuds parallèles obtenaient la même réponse sur le même compteur
        physique, puis chargeaient tous les deux.

        `reserve_resources` existait et n'avait aucun appelant hors d'une
        route HTTP. Le brancher tel quel n'aurait rien réglé : la décision
        ignorait `_allocations` — mesuré, deux réservations de 8 Gio
        passaient sur une carte de 16 dont 2 déjà pris. Le compte des
        réservations a été ajouté au même endroit que la décision.

        ## La séquence, sans fenêtre

            admission (attente + éviction si besoin)
              └─ réservation, sous le verrou du gestionnaire
                   └─ lancement

        La réservation refait le contrôle **sous verrou** : entre la fin de
        l'attente et l'enregistrement, personne ne peut s'intercaler. Si
        elle échoue malgré l'attente, on refuse — aucun lancement.

        ## 2026-09-26, chantier llama.cpp §2/§3

        La réservation elle-même est déléguée à
        `ModelRuntimeBroker.acquire()` — désormais la seule fonction de ce
        dépôt qui appelle encore `ResourceManager.reserve_resources` sur le
        chemin d'exécution réel. Ce module ne recalcule plus le libellé
        `runtime_id` ni les octets une seconde fois de son côté : les deux
        viennent du `ModelLease` que `_construire_le_lease` a déjà bâti — ou,
        pour un appelant qui passe encore un modèle nu (les tests
        d'admission directs, antérieurs au lease), construit ici à la volée.

        Rend le lease **admis** (portant son `allocation_id`), ou `None`
        quand il n'y a rien à réserver (pas de gestionnaire, pas
        d'estimation, GPU absent).
        """
        if model_or_lease is None:
            return None
        if self._resource_manager is None or self._vram_gb_for is None:
            return None

        from backend.runtime.execution_lease import BailOccupe, BailRefuse
        from backend.runtime.model_runtime_broker import ModelAdmissionError, ModelLease

        lease = (model_or_lease if isinstance(model_or_lease, ModelLease)
                 else self._construire_le_lease(model_or_lease, "", None))
        if lease is None:
            return None
        broker = self._lease_broker()
        if broker is None:  # pragma: no cover - resource_manager vérifié plus haut
            return None

        def _reserver(a_reserver):
            """La réservation propre à ce chemin — attente d'admission,
            éviction HOS-072, empreinte injectée. L'ordonnanceur ne
            l'appelle que si le profil n'est ni résident ni déjà tenu."""
            self._check_vram_admission(a_reserver.decision.model)
            try:
                vram_gb = self._vram_gb_for(a_reserver.decision.model)
            except Exception:
                return None
            if not vram_gb or vram_gb <= 0:
                return None

            octets = int(vram_gb * 1024 ** 3)
            try:
                admis = broker.acquire(a_reserver, resource_bytes=octets)
            except ModelAdmissionError as exc:
                raise RuntimeUnavailableError(
                    f"réservation refusée pour {a_reserver.decision.model!r} "
                    f"({vram_gb:.1f} Gio) : {exc}") from exc
            # R-6 : la seule des grandeurs physiques qui soit exacte **et**
            # propre à ce run. Notée ici parce que c'est ici qu'elle existe ;
            # une promesse, pas une mesure — le modèle n'occupe la carte
            # qu'une fois chargé.
            if observation is not None:
                observation.noter_la_reservation(octets)
            return admis

        # §9.1 : le bail, porté par l'ordonnanceur canonique. Il ne choisit
        # rien — le modèle vient d'`AdaptiveRouter`/`arbitrer()`, la
        # réservation de `_reserver` ci-dessus — mais il sait ce que ce
        # chemin ignorait : qu'un modèle déjà résident n'a rien à réserver
        # de plus, et que llama-server ne doit pas basculer sous un autre
        # bail vivant.
        # Un llama-server **occupé** par un autre bail vivant (routine de
        # l'agent, tour de chat, tâche sœur sur un autre modèle) se libère
        # tout seul. Le 2026-10-07, ce refus — 20 s d'attente pour une
        # routine qui en dure plusieurs minutes — devenait une reprise, et
        # la reprise un **autre modèle** (`_local_fallback_for`) : une
        # tâche recommandée sur le 27B est partie sur lfm2.5-8b. Attendre
        # son tour, borné ; seul un refus de réservation (la carte ne le
        # porterait pas) justifie de changer de modèle.
        fin_occupation = time.monotonic() + self._attente_occupation_s
        while True:
            try:
                return self._ordonnanceur().accorder(
                    model_lease=lease, source=source, task_type=lease.decision.task_type,
                    decideur="AdaptiveRouter + arbitrer (HOS-243)",
                    raison=lease.decision.reason, reserver=_reserver,
                    attente_s=self._vram_wait_s)
            except BailOccupe as exc:
                if time.monotonic() >= fin_occupation:
                    raise RuntimeUnavailableError(str(exc)) from exc
                logger.info("bail occupé (%s) — la tâche attend son tour sur %s",
                            exc.tenant_source, lease.decision.model)
            except BailRefuse as exc:
                raise RuntimeUnavailableError(str(exc)) from exc

    def _liberer(self, lease) -> None:
        """Rendre la capacité, quoi qu'il soit arrivé.

        Ne lève jamais : une libération qui échoue ne doit pas masquer
        l'erreur qui a mené jusqu'ici, ni transformer un succès en échec.
        """
        if lease is None:
            return
        # Un bail résident, partagé ou non estimé n'a pas d'allocation mais
        # tient llama-server : il se rend lui aussi.
        try:
            self._ordonnanceur().liberer(lease)
        except Exception:  # pragma: no cover - le gestionnaire a disparu
            logger.debug("libération du lease %s impossible",
                         getattr(lease, "allocation_id", None), exc_info=True)

    def _ordonnanceur(self):
        """L'ordonnanceur de baux du processus quand il porte le même
        `ResourceManager` que cet exécuteur — le cas de production, une
        seule vérité. Un exécuteur construit avec son propre gestionnaire
        (tests) reçoit le sien, sans quoi ses réservations iraient sur un
        compteur qu'il ne connaît pas."""
        if self._ordo is None:
            from backend.runtime.execution_lease import (
                CanonicalExecutionScheduler,
                get_execution_scheduler,
            )

            partage = get_execution_scheduler()
            self._ordo = (partage if partage.resource_manager is self._resource_manager
                          else CanonicalExecutionScheduler(
                              self._resource_manager, empreinte_gb=self._vram_gb_for))
        return self._ordo

    def _check_ram_admission(self, model: str) -> None:
        """Un MoE à experts en RAM (`ram_gb` au catalogue) n'est admis que s'il reste `Settings.reserve_ram_gio` pour le PC.

        Lu sur `MemAvailable` (page cache libérable comprise) : c'est ce que le noyau peut rendre sans swap. Refus
        immédiat et dit — attendre ne libérerait pas de RAM — plutôt qu'un PC qui swappe pendant la génération."""
        try:
            from backend.core.config import get_settings, load_models_config

            reserve = get_settings().reserve_ram_gio
            entree = ((load_models_config() or {}).get("llamacpp") or {}).get(model) or {}
            # `ram_gb_min` : son lanceur sait servir avec moins (Swift-Heretic, 2026-12-30). C'est ce minimum qui se refuse.
            ram_gb = float(entree.get("ram_gb_min") or entree.get("ram_gb") or 0)
            cache_gb = float(entree.get("cache_gb") or 0)
        except Exception:  # noqa: BLE001
            return
        if ram_gb <= 0 and cache_gb <= 0:
            return
        charge = False
        try:
            from backend.runtime.llamacpp_server import get_llamacpp_server_manager

            profil = get_llamacpp_server_manager().current_profile
            # Déjà chargé : ses experts sont hors de `MemAvailable`, les redemander les compterait deux fois.
            charge = profil is not None and profil.tag == model
        except Exception:  # noqa: BLE001 — sans réponse, la règle ordinaire s'applique
            logger.debug("profil llama-server illisible", exc_info=True)
        if charge and cache_gb <= 0:
            return
        disponible = 0.0
        try:
            for ligne in open("/proc/meminfo", encoding="utf-8"):
                if ligne.startswith("MemAvailable:"):
                    disponible = int(ligne.split()[1]) / 1024 ** 2
                    break
        except OSError:
            return
        if not charge and disponible - ram_gb < reserve:
            raise PlaceRefuseeError(
                f"RAM insuffisante pour {model!r} : {ram_gb:.1f} Gio d'experts demandés, {disponible:.1f} Gio disponibles, "
                f"il en faut {reserve:g} de marge pour le PC")
        # Un modèle dont les experts vivent dans le cache de fichiers (`cache_gb`, Gyro servi par Strata) répond toujours
        # quand ce cache manque, mais en relisant le SSD : 7 tok/s au lieu de 33 le 2026-11-12, sans une erreur. Vérifié à
        # chaque rôle, chargé ou non : la RAM se perd en cours de travail. Chargé, son cache fait partie de `MemAvailable`.
        besoin = cache_gb + (0.0 if charge else ram_gb)
        if cache_gb > 0 and disponible < besoin:
            raise PlaceRefuseeError(
                f"RAM insuffisante pour le cache d'experts de {model!r} : {besoin:.1f} Gio nécessaires, "
                f"{disponible:.1f} disponibles ; servi ainsi, il relirait ses experts sur le SSD")

    def _check_vram_admission(self, model: str) -> None:
        """Wait for real VRAM headroom before starting local inference
        (HOS-069) — the check GraphExecutor's bounded parallelism (HOS-068)
        reduced the *odds* of needing but never actually performed.

        Conservative by construction: it does not know whether ``model`` is
        already resident in Ollama (that isn't introspected here), so it
        always asks for its full footprint — occasionally waiting when the
        model was already loaded and would have needed no more VRAM, never
        the other way around. A no-op unless both ``resource_manager`` and
        ``vram_gb_for`` are wired (opt-in; prior behaviour otherwise).
        """
        self._check_ram_admission(model)
        if self._resource_manager is None or self._vram_gb_for is None:
            return
        try:
            vram_gb = self._vram_gb_for(model)
        except Exception:
            logger.debug("vram_gb_for callback failed for %s", model, exc_info=True)
            return
        if not vram_gb or vram_gb <= 0:
            return
        bytes_requested = int(vram_gb * 1024 ** 3)

        deadline = time.monotonic() + self._vram_wait_s
        reason = "insufficient VRAM"
        tried_unload = False
        while True:
            result = self._resource_manager.can_allocate(
                bytes_requested, self._backend_id_for(model), model_name=model,
            )
            if result.success:
                return
            reason = result.reason or reason
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise PlaceRefuseeError(
                    f"no VRAM admission for {model!r} ({vram_gb:.1f}GB "
                    f"requested) after {self._vram_wait_s:.0f}s: {reason}"
                )
            # HOS-072: past the halfway point with still no admission,
            # actively free VRAM instead of only ever waiting for another
            # resident model's own keep_alive timer to expire (up to 10
            # minutes by default — far longer than this admission wait).
            # Once per call: a second, different resident model failing to
            # help isn't worth repeating.
            if not tried_unload and remaining <= self._vram_wait_s / 2:
                tried_unload = True
                self._try_free_vram_actively(exclude_model=model)
            time.sleep(self._vram_poll_interval_s)

    def _try_free_vram_actively(self, *, exclude_model: str) -> None:
        """Unload the largest *other* resident Ollama model to free real
        VRAM now (HOS-072), instead of passively waiting for its own
        keep_alive timer. Best-effort and silent on any failure — a task
        that could not free extra VRAM this way still gets the rest of its
        normal admission wait, unaffected."""
        list_running = self._list_running_for or self._default_list_running
        unload = self._unload_for or self._default_unload
        try:
            resident = self._run_coro(list_running(), 10.0)
            victims = [
                m for m in resident
                if str(m.get("name") or m.get("model") or "") != exclude_model
            ]
            if not victims:
                return
            victim = max(victims, key=lambda m: int(m.get("size_vram", 0) or 0))
            victim_name = str(victim.get("name") or victim.get("model") or "")
            if not victim_name:
                return
            self._run_coro(unload(victim_name), 15.0)
            logger.info(
                "proactively unloaded %r to free VRAM for %r", victim_name, exclude_model,
            )
        except Exception:
            logger.debug("proactive VRAM unload failed", exc_info=True)
