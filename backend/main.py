"""FastAPI entry point for the Hermes Ollama backend.

Run with: uvicorn backend.main:app --reload --host 127.0.0.1 --port 8000
(use --host 0.0.0.0 only for a deployment that explicitly needs LAN/network exposure)

Assembly (HOS-066B). This module used to hand-list the routers it mounted, and
that list had fallen 19 routers behind the code: every Hermes OS endpoint
answered 404 while its router sat complete and tested in the tree. It now asks
:class:`~backend.core.bootstrap.HermesBootstrap` for the subsystems and mounts
whatever they own, so a new subsystem reaches the API by appearing in the
service catalogue rather than by someone remembering to edit this file.

Two router families remain distinct on purpose:

* the **legacy Hermes API** (``/memory``, ``/tasks``, ``/research``, ...) keeps its
  unprefixed paths, because the existing frontend and the MCP tools call them
  there and nothing is gained by moving them;
* the **Hermes OS API** is mounted under the single canonical ``/api/v1``
  namespace, with ``/api/hermes-os/*`` kept as a redirect for clients written
  against HOS-003.
"""
from __future__ import annotations

import asyncio
import logging
import os
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack, asynccontextmanager
from typing import Any

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

if os.name == "nt":  # avant tout appel à un autre programme
    from backend.core.bureau_windows import lire_en_utf8

    lire_en_utf8()

from backend.api.routes import (
    bridge,
    checkpoints,
    compatible_openai,
    documents,
    evolution,
    git,
    logs,
    memory,
    messages,
    projects,
    research,
    security,
    snapshots,
    system,
    tasks,
    verification,
    workflows,
    workspace_browse,
    ws,
    operations,
    verification_generale,
)
from backend.core.bootstrap import HermesBootstrap
from backend.core.bootstrap.router_registry import (
    API_V1,
    LEGACY_SDS_PREFIX,
    add_legacy_redirects,
    mount_all,
    rebase_router,
    mount_legacy_under_api,
)
from backend.core.config import get_settings
from backend.core.event_hub import get_event_hub
from backend.core.message_bus import get_message_bus
from backend.mcp_server.server import create_mcp_server
from backend.sds.routes import SDS_ROUTER

logger = logging.getLogger("hermes_os.main")

#: The legacy Hermes routers, which keep their own unprefixed paths.
_LEGACY_ROUTERS = (
    system, security, memory, tasks, research,
    messages, workflows, projects, documents, git,
    snapshots, logs, ws, verification, evolution, workspace_browse,
    # HOS-235 : les huit routes d'operations. Elles vivaient sur
    # `MissionControlAPI`, qui n'est montee nulle part — verifie sur le
    # processus en marche, `/api/v1/operations` rendait 404. Un routeur
    # correct pose sur une surface non servie est un orphelin de plus, et
    # le plus couteux : ses tests passaient parce qu'ils le montaient
    # eux-memes.
    operations,
    # HOS-265 : le pont. Monte ici et nulle part ailleurs — un routeur pose
    # sur une surface non servie est l'orphelin le plus couteux, et c'est
    # exactement ce que la ligne au-dessus raconte.
    bridge,
    # « Vérifier Hermes OS » (2026-12-23) : le diagnostic de l'installation, en lecture seule.
    verification_generale,
    # HOS-291 : la moitie restauration des points de reprise (A-3). La
    # lecture reste sur `operations`, qui est en lecture seule par
    # contrat ; la mutation vit a part, comme `snapshots` pour la moitie
    # etat de la meme capacite.
    checkpoints,
    # §9.3 Lot E, item 29 : la conversation simple au format OpenAI, sous
    # `/api/v1/openai` (`/api/v1/models` est déjà le catalogue de Hermes OS).
    compatible_openai,
)


def _chemin_du_bus() -> str:
    """Où vit le journal d'événements durable (HOS-237).

    Il vivait sur `"./data/eventbus/eventbus.sqlite"` — **relatif au
    répertoire courant**, donc dans le dépôt. Constaté sur
    l'installation réelle : deux fichiers coexistaient, le vivant dans
    `data/eventbus/` (3,2 Mo) et un mort sous la racine d'état (8,2 Mo,
    résidu de la migration HOS-215).

    C'était une régression contre HOS-215/HOS-220, et elle était
    exploitable : HOS-233 remplace l'arbre de code, et `preserve_set()`
    ne protège que la racine d'état. Une mise à jour aurait donc effacé
    le journal **vivant** en laissant intacte la copie morte — la pire
    des deux issues, parce que le système aurait paru intact.

    Une fonction plutôt qu'une constante : elle se teste, et la garde
    d'AST peut vérifier que `main` demande son chemin à `core.etat`
    plutôt que de l'écrire.
    """
    from backend.core.etat import chemin

    return str(chemin("eventbus", "eventbus.sqlite"))


def _warn_if_context_degraded() -> None:
    """Compare what the active local backend(s) actually serve against what
    agents need (llama.cpp primary, Ollama fallback — build_inference_client).

    Uses whichever model is currently resident: that is the one a mission
    would run on right now, and its served value reflects the live runtime
    configuration rather than any repo-side one. When nothing is loaded
    there is genuinely nothing to measure, and the check stays silent
    rather than guessing (see ContextCheck.degraded).
    """
    from backend.runtime.llamacpp_server import get_llamacpp_server_manager

    running: list[dict] = []
    llamacpp_profile = get_llamacpp_server_manager().current_profile
    if llamacpp_profile is not None:
        running.append({"name": llamacpp_profile.tag, "context_length": llamacpp_profile.context})

    import httpx

    from backend.core.config import get_settings

    base = get_settings().ollama_api_url.rstrip("/")
    try:
        with httpx.Client(timeout=5.0) as client:
            running += client.get(f"{base}/api/ps").json().get("models") or []
    except httpx.HTTPError:
        # Ollama absent/unreachable on this deployment is expected (the
        # llama.cpp-primary default) — not a reason to skip the check for
        # whatever llama.cpp already reported above.
        pass

    from backend.core.event_hub import get_event_hub
    from backend.runtime.context_guard import check_served_context, report

    if not running:
        logger.debug("served-context check: no resident model to measure")
        return

    hub = get_event_hub()
    for entry in running:
        served = entry.get("context_length")
        check = check_served_context(
            str(entry.get("name") or "?"),
            int(served) if isinstance(served, int) and served > 0 else None,
        )
        report(check, publish=hub.publish)


def _warn_if_roles_point_nowhere() -> None:
    """Check every configured role against what's actually installed on
    the active local backend(s) — llama.cpp's catalog primarily, Ollama's
    `/api/tags` too when it answers (build_inference_client).

    Unlike the context check above, this one does not need a resident model
    — it compares configuration to inventory, so it can speak before the
    first request rather than after a user has watched an empty answer
    scroll by (HOS-108).
    """
    from backend.core.config import load_models_config, get_settings
    from backend.core.event_hub import get_event_hub
    from backend.runtime.llamacpp_catalog import list_catalog_tags
    from backend.runtime.model_guard import (
        OLLAMA_MAX_LOADED_ENV, check_residency, check_roles,
        report as report_missing, report_residency,
    )

    # `resident_service: true` (embedding, config/models.yaml, G-46) opts a
    # role out entirely: it is served by its own always-up process outside
    # both the llama.cpp catalog and Ollama, on purpose — comparing it
    # against either inventory would report it "missing" forever, a false
    # alarm rather than the real gap this check exists to catch.
    roles = {name: spec for name, spec in (load_models_config().get("roles") or {}).items()
             if not (spec or {}).get("resident_service")}
    hub = get_event_hub()

    installed = list(list_catalog_tags())
    import httpx

    base = get_settings().ollama_api_url.rstrip("/")
    try:
        with httpx.Client(timeout=5.0) as client:
            installed += [m.get("name", "") for m in
                         (client.get(f"{base}/api/tags").json().get("models") or [])]
    except httpx.HTTPError:
        # Ollama absent/unreachable is expected on the llama.cpp-primary
        # default — the llama.cpp catalog above still gives a real
        # inventory to compare against, not nothing.
        logger.debug("role check: Ollama unreachable, comparing against llama.cpp catalog only")

    if installed:
        report_missing(check_roles(roles, installed), publish=hub.publish)
    else:
        # No inventory means no comparison, not "everything is missing".
        logger.debug("role check: no model inventory from any backend")

    # A second contradiction, invisible in the same way: roles asking to
    # stay resident on a runtime that keeps only one model loaded.
    brut = os.environ.get(OLLAMA_MAX_LOADED_ENV)
    try:
        max_loaded = int(brut) if brut else None
    except ValueError:
        max_loaded = None
    if max_loaded:
        report_residency(check_residency(roles, max_loaded), max_loaded,
                         publish=hub.publish)


def create_app() -> FastAPI:
    """Builds a fresh app, a fresh bootstrap, and a fresh MCP server.

    Everything is per-app rather than process-global because the test suite
    calls this repeatedly in one interpreter: a shared MCP session manager can
    only be ``run()`` once (see ``create_mcp_server()``), and a shared container
    would leak one test's subsystem state into the next.
    """
    mcp_server = create_mcp_server()
    mcp_asgi_app = mcp_server.streamable_http_app()

    # ── STEP 1: composition root ──
    # Built before the lifespan so the routers exist at mount time; the
    # subsystems themselves are pure objects and need no running loop.
    bootstrap = HermesBootstrap()
    report = bootstrap.build()

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        """STEP 2 — unified startup and shutdown.

        Startup: configuration, event bus, event forwarding, legacy proxy,
        runtime registry, subsystem health verification, MCP session manager.
        Shutdown runs the inverse, and every step is independent so one failure
        cannot strand the others.
        """
        from backend.ral.event_bus import TopicPattern
        from backend.sds.runtime import (
            get_holder,
            get_runtime_registry,
            init_eventbus_in_holder,
            init_runtime_registry_in_holder,
            shutdown_runtime_registry,
        )

        # --- Configuration (fail fast) ---
        get_settings()
        from backend.logging import bruit, pannes
        bruit.taire()
        pannes.guetter()

        # --- EventBusImpl (D-003) ---
        holder = await init_eventbus_in_holder(_chemin_du_bus())
        _app.state.eventbus_holder = holder

        # --- Forward EventBusImpl -> EventHub (D-002) ---
        ehub = get_event_hub()
        forward_sub = get_holder().bus.subscribe(
            TopicPattern("*"),
            lambda e: ehub.publish(e.topic.value, e.payload),
        )

        # --- Legacy proxy (D-001): MessageBus -> agent.message -> EventHub ---
        legacy_unsub = get_message_bus().subscribe(
            lambda message: ehub.publish("agent.message", message.to_dict())
        )

        # --- Runtime registry and factory (HOS-008) ---
        # "stub" until now: /api/v1/runtimes reported a fake echo runtime as
        # active while 100% of real inference (chat, agents, missions) went
        # through Ollama directly via a separate code path that never
        # touched this registry. This makes the reported status match
        # reality; it does not yet route real inference through this
        # registry/RuntimeOrchestrator — that remains a separate, larger
        # rewiring (see the item flagged as such in CHANGELOG.md).
        runtime_holder = await init_runtime_registry_in_holder(default_runtime="hermes-agent")
        _app.state.runtime_holder = runtime_holder
        _app.state.runtime_registry = get_runtime_registry()

        # --- Runtime catalogues (R-002 P2) ---
        # The composition root seeds the agent, tool and MCP registries while it
        # builds, but the runtime registry is only populated here, so it was
        # still empty when the assignment coordinator was told about it.
        bootstrap.seed_runtime_registries()

        # --- Journal d'exécution (2026-10-07) ---
        # La projection durable des événements rattachés à une mission ou à
        # un objectif : sans elle, une exécution quittée puis rouverte — ou
        # relue après ce redémarrage — n'avait plus d'histoire.
        try:
            from backend.runs.journal_execution import brancher as brancher_journal

            brancher_journal()
        except Exception as erreur:  # pragma: no cover
            logger.warning("journal d'exécution non branché : %s", erreur)

        # --- Réconciliation du journal des runs (HOS-240) ---
        # Un processus qui meurt sans passer par `finalize()` laisse ses
        # runs `en_cours` pour toujours : la console affichait alors des
        # runs actifs qui ne tournaient nulle part. Au démarrage, tout run
        # dont le processus porteur n'existe plus est posé `perdu` — sur la
        # preuve que ce processus a disparu, jamais sur un délai.
        try:
            from backend.runs.reconciliation import reconcilier

            bilan = await asyncio.to_thread(reconcilier)
            _app.state.reconciliation = bilan.to_dict()
            if bilan.perdus:
                logger.warning(
                    "%d run(s) perdus au démarrage : leur processus porteur "
                    "avait disparu", len(bilan.perdus))
        except Exception as erreur:  # pragma: no cover
            logger.warning("réconciliation des runs impossible : %s", erreur)

        # --- Mots de passe des comptes reliés, chiffrés (2026-12-31) ---
        try:
            from backend.quotidien.connexions import chiffrer_l_ancien

            await asyncio.to_thread(chiffrer_l_ancien)
        except Exception as erreur:  # pragma: no cover - le fichier d'avant reste alors tel quel
            logger.warning("connexions non chiffrées : %s", erreur)

        # --- Missions abandonnées et constats en double (2026-12-26) ---
        # Avant toute marche : une mission `running` d'il y a plus d'une semaine n'a plus personne pour la finir.
        try:
            from backend.mission.persistance import MagasinMissions
            from backend.model_intelligence.intelligence_store import get_store

            closes = await asyncio.to_thread(MagasinMissions().clore_abandonnees)
            replies = await asyncio.to_thread(get_store().regrouper_detections)
            if closes or replies:
                logger.info("%d mission(s) abandonnée(s) close(s), %d constat(s) en double replié(s)", len(closes), replies)
        except Exception as erreur:  # pragma: no cover
            logger.warning("clôture des missions abandonnées impossible : %s", erreur)

        # --- Conversations éphémères d'avant l'arrêt : leurs traces chez l'agent (2026-12-26) ---
        try:
            from backend.conversation.ephemere import reprendre_les_oublis

            await asyncio.to_thread(reprendre_les_oublis)
        except Exception as erreur:  # pragma: no cover
            logger.warning("oubli des conversations éphémères impossible : %s", erreur)

        # --- Réconciliation des travaux de la Software Factory ---
        # Même règle que les runs : un travail actif n'est bloqué
        # (`interrompu`) que si son processus orchestrateur est prouvé mort ;
        # il reprend ensuite sur « Débloquer », jamais tout seul.
        try:
            from backend.factory import service as _factory

            # Mémoire d'apprentissage avant tout : la reprise d'un jalon la lit.
            _factory.poser_memoire(_app.state.container.get("memory_manager"))
            bloques = await asyncio.to_thread(_factory.reconcilier)
            if bloques:
                logger.warning("%d travail(aux) factory interrompu(s) par l'arrêt du backend",
                               len(bloques))
                relances = _factory.reprendre_apres_redemarrage(bloques)
                if relances:
                    logger.warning("%d travail(aux) factory repris seul(s) : %s", len(relances), ", ".join(relances))
        except Exception as erreur:  # pragma: no cover
            logger.warning("réconciliation des travaux factory impossible : %s", erreur)

        # --- Réconciliation des tours de conversation (2026-10-14) ---
        # Un tour `en_cours` en base au démarrage a perdu son processus : sa
        # réponse partielle entre dans l'historique, marquée interrompue,
        # au lieu de disparaître en laissant la session « en traitement ».
        try:
            from backend.conversation import routes as _routes_conv
            from backend.conversation import tours as _tours

            _gest = _routes_conv._get_manager()
            interrompus = await asyncio.to_thread(
                _tours.registre().reconcilier,
                lambda sid, texte, meta: _gest.finish_stream(sid, texte, metadata=meta))
            if interrompus:
                logger.warning("%d tour(s) de conversation interrompu(s) par l'arrêt "
                               "du backend", len(interrompus))
        except Exception as erreur:  # pragma: no cover
            logger.warning("réconciliation des tours impossible : %s", erreur)

        # --- Route ownership ---
        # Route modules bind through a module-level global, so the app that is
        # running must reassert its bindings: in a process that built more than
        # one app (every test run) the last one built would otherwise be the one
        # answering HTTP calls.
        bootstrap.rebind_routes()

        # --- Graphe de connaissances (G-47, 2026-09-27) ---
        # Reconstruit depuis les sources de vérité puis tenu à jour par le
        # bus : sans lui, le Neural Core projetait un graphe toujours vide.
        try:
            from backend.memory.alimentation_graphe import demarrer as demarrer_graphe

            _app.state.alimentation_graphe = await asyncio.to_thread(
                demarrer_graphe, _app.state.container)
        except Exception as erreur:  # pragma: no cover
            logger.warning("alimentation du graphe impossible : %s", erreur)

        # --- Knowledge (2026-10-16) ---
        # L'activité réelle exportée dans le vault Hermes OS, puis indexée :
        # un observateur du concentrateur marque les familles à réexporter,
        # une boucle de fond regroupe, un rattrapage périodique couvre les
        # sources sans événement. `HERMES_KNOWLEDGE_EXPORT_S=0` coupe la
        # boucle (les routes restent servies).
        _app.state.knowledge = None
        try:
            from backend.knowledge import instance as knowledge_instance
            from backend.knowledge.service import KnowledgeService, machine_au_repos

            knowledge = KnowledgeService()
            knowledge.graphe = _app.state.container.get("memory_manager").graph
            # Tous les coffres actifs : limité à celui de Hermes OS, celui de l'opérateur n'était jamais indexé (2026-12-24).
            knowledge.apres_export = lambda _bilan: knowledge.ingerer()
            knowledge.repos = machine_au_repos
            knowledge_instance.poser(knowledge)
            get_event_hub().ajouter_observateur(knowledge.observer)
            knowledge.demarrer(
                intervalle_s=float(os.environ.get("HERMES_KNOWLEDGE_EXPORT_S", "300")))
            _app.state.knowledge = knowledge
        except Exception as erreur:  # pragma: no cover
            logger.warning("service Knowledge non démarré : %s", erreur)

        # --- Served-context verification (HOS-091) ---
        # Checked at boot because the failure it catches has no error in it:
        # an under-served context truncates tool schemas, and the only
        # symptom is an agent that later claims it has no tools. Ollama's
        # default is process-wide and set outside this app, so it can drift
        # back silently on any restart of Ollama.
        try:
            _warn_if_context_degraded()
        except Exception:  # never let a diagnostic stop startup
            logger.debug("served-context check failed", exc_info=True)

        # A role pointing at an uninstalled tag breaks every request routed
        # to it, and a streaming response hides the 404 behind an empty
        # answer. Checked here, before the first request, rather than
        # discovered by a user watching nothing arrive.
        try:
            _warn_if_roles_point_nowhere()
        except Exception:  # never let a diagnostic stop startup
            logger.debug("role/model check failed", exc_info=True)

        # --- OTLP tracing export (opt-in, PR #8) ---
        # OtlpSystemEventExporter shipped with an attach()/detach() API and
        # no caller: without this, "opt-in" had no "in" to opt into. Gated
        # on HERMES_OTLP_ENDPOINT so no collector is ever contacted unless
        # an operator names one; any failure (missing deps, bad endpoint)
        # is logged, never fatal to startup.
        otlp_endpoint = os.environ.get("HERMES_OTLP_ENDPOINT", "").strip()
        _app.state.otlp_exporter = None
        if otlp_endpoint:
            try:
                from backend.observability.otlp import OtlpSystemEventExporter

                otlp_exporter = OtlpSystemEventExporter(endpoint=otlp_endpoint)
                otlp_exporter.attach(bootstrap.container.get("system_event_bus"))
                _app.state.otlp_exporter = otlp_exporter
                logger.info("OTLP tracing export enabled: %s", otlp_endpoint)
            except Exception:
                logger.warning("OTLP exporter startup failed", exc_info=True)

        # --- Subsystem health verification (STEP 9 / STEP 10) ---
        health = bootstrap.health()
        if health["status"] != "healthy":
            logger.warning(
                "startup health check: %s (unhealthy: %s)",
                health["status"],
                ", ".join(health["unhealthy"]),
            )
        logger.info(
            "Hermes OS ready: %d/%d subsystems, %d routers, %d endpoints",
            len(report.built),
            report.total_expected,
            report.routers_mounted,
            len(_app.routes),
        )

        # --- Ticker des routines de l'agent (§9.3 Lot E, item 25) ---
        # Le ticker propre de l'agent vit dans `hermes gateway`, qui ne
        # tourne pas ici : sans celui-ci, une routine attendrait pour
        # toujours. Il passe sous bail, et seulement des routines approuvées.
        from backend.runtime import ticker_routines

        ticker_routines.demarrer()

        # Les travaux programmés de l'Atelier, et ceux qui attendaient la carte (2026-12-24).
        try:
            from backend.factory import service as _atelier

            _atelier.demarrer_l_horloge()
        except Exception as erreur:  # pragma: no cover
            logger.warning("travaux programmés de l'Atelier non surveillés : %s", erreur)
        try:
            from backend.conversation import travaux as _travaux_du_chat

            _travaux_du_chat.demarrer()
        except Exception as erreur:  # pragma: no cover
            logger.warning("travaux de fond du chat non repris : %s", erreur)

        # Un départ de nuit du Studio programmé avant ce redémarrage part quand même à l'heure dite (2026-12-16).
        from backend.studio import programme as _programme_studio

        _programme_studio.demarrer()

        # --- Conteneurs du terminal isolé sans maître (2026-10-21) ---
        # Un agent tué par signal ne retire pas son conteneur : il restait
        # vivant des heures, avec ses 8 Go de mémoire promis.
        from backend.runtime import terminaux_docker

        _ramasse_conteneurs = asyncio.create_task(terminaux_docker.boucle(),
                                                  name="ramasse-conteneurs")
        # Le proxy de sortie du terminal (2026-10-21) : sans lui le terminal
        # reste sans réseau, jamais sur un réseau ouvert.
        from backend.runtime import proxy_sortie

        _garde_proxy = asyncio.create_task(proxy_sortie.boucle(), name="garde-proxy-sortie")

        # --- llama-server déchargé après inactivité (2026-10-09) ---
        # Ollama rend la VRAM seul (keep_alive) ; llama-server non. Voir
        # dechargement_inactif.py.
        from backend.runtime import dechargement_inactif

        dechargement_inactif.demarrer()

        # Modèles de voix, sessions d'agent quittées et pages libérées : rendus quand ils ne servent plus.
        from backend.runtime import menage_memoire

        menage_memoire.demarrer()

        # --- Mises à jour : vérification au démarrage puis toutes les 24 h ---
        # Le premier passage attend 60 s ; HERMES_MAJ_INTERVALLE_S=0 coupe.
        from backend.maj import centre as centre_maj

        try:
            centre_maj.demarrer()
        except Exception as erreur:  # pragma: no cover
            logger.warning("vérification des mises à jour non démarrée : %s", erreur)

        # --- Installation : la file choisie dans le `.exe` reprend là où elle en était ---
        from backend.installation import service as service_installation

        try:
            service_installation.demarrer()
        except Exception as erreur:  # pragma: no cover
            logger.warning("file d'installation non reprise : %s", erreur)

        # --- Porte de Hermes Mobile (§9.3b) ---
        # Un second écouteur, boucle locale ou Tailscale seulement, que
        # `tailscale serve` expose — jamais le port de l'API. Voir porte.py.
        from backend.mobile import porte as porte_mobile

        _app.state.porte_mobile = await porte_mobile.demarrer(_app)
        from backend.mobile import porte_complete
        _app.state.porte_complete = await porte_complete.demarrer()
        from backend.mobile import liaison as liaison_mobile
        await liaison_mobile.demarrer()

        # Accords, mission terminée, erreur → Web Push vers les appareils
        # appariés qui en ont la portée. Observateur du concentrateur
        # d'événements existant, rien de plus — voir notifications.py.
        from backend.jarvis.carnet import boucle_rappels
        from backend.mobile import notifications as push_mobile
        from backend.mobile.appareils import registre as registre_appareils

        _avis_expiration: asyncio.Task | None = None
        _rappels_jarvis = asyncio.create_task(boucle_rappels(), name="rappels-jarvis")
        from backend.core.message_bus import boucle_purge

        _purge_messages = asyncio.create_task(boucle_purge(), name="purge-messages")
        from backend import essai_de_nuit

        _essai_de_nuit = asyncio.create_task(essai_de_nuit.boucle(), name="essai-de-nuit")
        from backend.quotidien import agendas as agendas_exterieurs

        from backend.quotidien import dossiers as dossiers_surveilles

        _agendas_exterieurs = asyncio.create_task(agendas_exterieurs.boucle(), name="agendas-exterieurs")
        from backend.quotidien import courriels_gestes

        _mails_surveilles = asyncio.create_task(courriels_gestes.boucle(), name="mails-surveilles")
        _dossiers_surveilles = asyncio.create_task(dossiers_surveilles.boucle(), name="dossiers-surveilles")
        from backend.api.routes.security import surveiller_l_echeance

        _echeance_autonomie = asyncio.create_task(surveiller_l_echeance(), name="echeance-autonomie")
        from backend.bilan.semaine import boucle_bilan
        from backend.candidats.suivi import boucle_de_nuit as boucle_candidats
        from backend.conversation.relecture_nuit import boucle as boucle_relecture
        from backend.ecrans.audit import boucle_audit
        from backend.progres.cycle import boucle as boucle_progres

        _hebdomadaires = [asyncio.create_task(boucle_audit(), name="audit-ecrans"),
                          asyncio.create_task(boucle_bilan(), name="bilan-semaine"),
                          asyncio.create_task(boucle_relecture(), name="relecture-de-nuit"),
                          asyncio.create_task(boucle_candidats(), name="essais-de-nuit"),
                          asyncio.create_task(boucle_progres(), name="amelioration-de-nuit")]
        from backend.automatismes import moteur as automatismes

        _automatismes: asyncio.Task | None = None
        try:
            _automatismes = automatismes.demarrer()
        except Exception as erreur:  # une fonction d'appoint n'empêche jamais Hermes OS de démarrer
            logger.warning("automatismes non démarrés : %s", erreur)

        try:
            push_mobile.demarrer(registre_appareils())
            _avis_expiration = asyncio.create_task(
                push_mobile.boucle_expirations(registre_appareils()), name="avis-expiration")
        except Exception as erreur:  # pragma: no cover
            logger.warning("notifications mobiles non branchées : %s", erreur)

        async with AsyncExitStack() as stack:
            await stack.enter_async_context(mcp_server.session_manager.run())
            try:
                yield
            finally:
                try:
                    push_mobile.arreter()
                except Exception:
                    logger.warning("arrêt des notifications mobiles en échec", exc_info=True)
                await liaison_mobile.arreter()
                from backend.mobile import envoi as envoi_mobile
                await envoi_mobile.fermer()
                await porte_mobile.arreter()
                await porte_complete.arreter()
                await ticker_routines.arreter()
                from backend.factory import service as _atelier

                _atelier.arreter_l_horloge()
                from backend.conversation import travaux as _travaux_du_chat

                _travaux_du_chat.arreter_l_horloge()
                _rappels_jarvis.cancel()
                _purge_messages.cancel()
                _echeance_autonomie.cancel()
                automatismes.arreter()
                if _automatismes is not None:
                    _automatismes.cancel()
                for tache in _hebdomadaires:
                    tache.cancel()
                if _avis_expiration is not None:
                    _avis_expiration.cancel()
                _ramasse_conteneurs.cancel()
                _garde_proxy.cancel()
                await dechargement_inactif.arreter()
                await menage_memoire.arreter()
                await centre_maj.arreter()
                if _app.state.knowledge is not None:
                    get_event_hub().retirer_observateur(_app.state.knowledge.observer)
                    await _app.state.knowledge.arreter()
                # Inverse order of startup.
                # 0. OTLP exporter: flush pending spans before the bus it
                #    reads from goes away.
                if _app.state.otlp_exporter is not None:
                    try:
                        _app.state.otlp_exporter.shutdown()
                    except Exception:
                        logger.warning("OTLP exporter shutdown failed", exc_info=True)
                # 1. Subsystems: flush pending state, stop schedulers.
                try:
                    bootstrap.shutdown()
                except Exception:
                    logger.warning("subsystem shutdown failed", exc_info=True)
                # 2. Runtimes (HOS-008).
                try:
                    await shutdown_runtime_registry()
                except Exception:
                    logger.warning("Runtime registry shutdown failed", exc_info=True)
                try:
                    await runtime_holder.stop()
                except Exception:
                    logger.warning("Runtime stop failed", exc_info=True)
                try:
                    from backend.voice.omni import serveur_cerveau, serveur_voix

                    await serveur_voix().arreter()
                    await serveur_cerveau().arreter()
                except Exception:
                    logger.warning("Omni stop failed", exc_info=True)
                # Le modèle du 8090 : rien ne l'arrêtait. Sous Strata il survivait au redémarrage, sans que le backend suivant
                # le connaisse (2026-12-28). L'arrêter ici sauve aussi son contexte, que le prochain chargement reprend.
                try:
                    from backend.runtime.llamacpp_server import get_llamacpp_server_manager

                    await asyncio.wait_for(get_llamacpp_server_manager().stop(), timeout=8)
                except Exception:
                    logger.warning("llama-server stop failed", exc_info=True)
                # 3. Legacy proxy.
                legacy_unsub()
                # 4. Wildcard forwarder.
                try:
                    get_holder().bus.unsubscribe(forward_sub)
                except Exception:
                    logger.warning("forward wildcard unsub failed", exc_info=True)
                # 5. EventBus last: everything above may still publish.
                try:
                    await holder.stop()
                except Exception:
                    logger.warning("EventBus stop failed", exc_info=True)

    # HOS-239 : la version d'OpenAPI est **celle du produit**.
    #
    # Elle valait `"1.0.0-rc1"`, écrite en dur — une troisième valeur, à
    # côté de `frontend/package.json` (`0.1.0`) et de la version produit
    # de HOS-232 (`1.0.0`). C'est celle que tout client lit dans
    # `/openapi.json`, et elle contredisait les deux autres.
    #
    # `package.json` garde la sienne, et c'est légitime : elle versionne
    # le **paquet npm**, pas le produit. Les rôles sont distincts et
    # documentés ; les valeurs, elles, ne doivent pas se contredire sur
    # ce qu'est Hermes OS.
    from backend.maj.version import VERSION as _VERSION_PRODUIT

    app = FastAPI(title="Hermes OS", version=_VERSION_PRODUIT,
                  lifespan=lifespan)
    app.state.bootstrap = bootstrap
    app.state.container = bootstrap.container

    # Cockpit origins. This was hard-coded to http://localhost:3000, so a
    # Cockpit served from any other port — which happens the moment 3000 is
    # taken — got `OPTIONS ... 400 Bad Request` on every preflight and could not
    # reach the backend at all. HERMES_CORS_ORIGINS (comma-separated) overrides
    # the defaults; "*" allows any origin, which is for local development only.
    _origins_env = os.environ.get("HERMES_CORS_ORIGINS", "").strip()
    _origins: list[str] = []
    if _origins_env == "*":
        _cors_kwargs: dict[str, Any] = {"allow_origin_regex": ".*"}
    else:
        _origins = ([o.strip() for o in _origins_env.split(",") if o.strip()]
                    or ["http://localhost:3000", "http://127.0.0.1:3000",
                        "http://localhost:3010", "http://127.0.0.1:3010"])
        _cors_kwargs = {"allow_origins": _origins}

    # §9.3 Lot C, item 11 — ajouté *avant* CORS, donc à l'intérieur : un
    # 401 porte encore ses en-têtes CORS (le Cockpit lit le refus au lieu
    # d'une « erreur réseau »), et le prévol reste servi par CORS seul.
    # Les origines du Cockpit sont les mêmes que celles de CORS : elles
    # ouvrent les WebSocket, qui ne peuvent pas porter le jeton.
    from backend.security.jeton_api import GardeJeton
    app.add_middleware(GardeJeton, origines=_origins,
                       toute_origine=_origins_env == "*")

    app.add_middleware(
        CORSMiddleware,
        allow_methods=["*"],
        allow_headers=["*"],
        # Les 4 manquants laissaient le detail du RoutingBadge (raison,
        # puce "reflexion", session, intention) vide sur toute requete
        # cross-origin — le cas normal du Cockpit en dev (front et
        # back sur des ports differents) — meme quand le nom du modele
        # s'affichait.
        # 2026-09-27 : la liste s'était arrêtée à sept. Les en-têtes ajoutés
        # le 2026-09-26 (type de tâche, sa source et son explication, effort
        # et budget retenus, réglages ignorés par le harnais) étaient donc
        # illisibles pour le Cockpit, servi sur un autre port : l'Assistant
        # n'a jamais pu les afficher. Même liste que conversation/routes.py.
        expose_headers=["X-Hermes-Model", "X-Hermes-Tier", "X-Hermes-Role",
                        "X-Hermes-Session", "X-Hermes-Reason",
                        "X-Hermes-Thinking", "X-Hermes-Intent",
                        "X-Hermes-Runtime", "X-Hermes-Task-Type",
                        "X-Hermes-Task-Source", "X-Hermes-Task-Explanation",
                        "X-Hermes-Reasoning-Effort", "X-Hermes-Reasoning-Budget",
                        "X-Hermes-Reasoning-Ignored", "X-Hermes-Decision-Id", "X-Hermes-Tour"],
        **_cors_kwargs,
    )

    # ── Legacy Hermes API (unprefixed) ──
    # deprecated=True marks every route from these 21 modules in the OpenAPI
    # schema (Swagger UI shows them struck through) without changing behavior
    # at all — the first, purely-informational step of the deprecation cycle
    # ARCHITECTURE.md calls for. The same
    # routers republished under /api/v1 below (mount_legacy_under_api) are
    # the current, canonical way to reach these handlers and are deliberately
    # left undeprecated.
    for module in _LEGACY_ROUTERS:
        app.include_router(module.router, deprecated=True)

    # ── STEP 3 + 4: every subsystem router, one canonical namespace ──
    # SDS is rebased off its baked-in /api/hermes-os prefix rather than
    # duplicated, so there is still one implementation of each handler.
    # HOS-173 : la voix n'a ni service ni etat en memoire — deux verbes sur
    # un fichier de preferences. Lui fabriquer un `ServiceSpec` pour le
    # plaisir de la symetrie ajouterait une dependance a construire au
    # demarrage pour rien ; elle se monte donc directement.
    from backend.voice import routes as voice_routes
    # HOS-190 : meme raison que la voix ci-dessus — le Studio n'a ni
    # service ni etat en memoire. Il arbitre la carte et parle a
    # ComfyUI par HTTP ; lui fabriquer un `ServiceSpec` ajouterait une
    # dependance a construire au demarrage pour rien.
    from backend.studio import routes as studio_routes
    # 2026-10-07 : la vue d'exécution commune à Mission et Objectif. Pas de
    # service à construire non plus : elle ne fait qu'assembler et déléguer.
    from backend.runs import routes_executions
    # 2026-10-08 : la situation du Cockpit — une projection en lecture de la
    # précédente, sans service ni état propre.
    from backend.runs import routes_cockpit
    # §9.3b : Hermes Mobile — appariement, appareils, commandes. Pas de
    # service : un registre SQLite et des appels aux routes existantes.
    from backend.mobile import routes as mobile_routes
    # §9.4 : clés d'API (écriture seule) et modèles cloud par Hermes Agent.
    # Ni service ni état en mémoire : un fichier, celui de l'agent.
    from backend.security import routes_cles, routes_sortie_reseau
    # Software Factory : l'orchestrateur se construit au premier appel ; il
    # n'exécute rien lui-même, chaque rôle est une mission du moteur partagé.
    from backend.conversation import routes_travaux
    from backend.factory import routes as factory_routes
    # 2026-10-16 : le centre de mises à jour. Pas de service : un fichier
    # d'état partagé avec l'unité qui met Hermes OS à jour.
    from backend.maj import routes as maj_routes
    from backend.installation import routes as installation_routes
    # 2026-10-16 : Knowledge — état, vaults, jobs d'export et d'ingestion,
    # activité, conflits, chemin et provenance dans le graphe.
    from backend.knowledge import routes as knowledge_routes
    # 2026-12-23 : l'agenda, les menus et les courses du foyer. Le carnet de Jarvis, sans service.
    from backend.quotidien import routes as quotidien_routes
    # 2026-12-24 : ce que `Ctrl+K` trouve dans les contenus.
    from backend.recherche import routes as recherche_routes
    # 2026-12-23 : « Explique-moi », les captures et l'audit des écrans, le bilan de la semaine. Sans service.
    from backend.aide import routes as aide_routes
    from backend.amelioration import routes as amelioration_routes
    from backend.applications import routes as applications_routes
    from backend.automatismes import routes as automatismes_routes
    from backend.bilan import routes as bilan_routes
    from backend.candidats import routes as candidats_routes
    from backend.ecrans import routes as ecrans_routes
    from backend.progres import routes as progres_routes
    from backend.sites import routes as sites_routes
    from backend import activites, envois, essais_lents, historique
    from backend.services import envois_coupes
    from backend.runtime import planning_carte
    from backend.sauvegardes import routes as sauvegardes_routes
    from backend.stockage import routes as stockage_routes

    mount_report = mount_all(
        app,
        [rebase_router(SDS_ROUTER, LEGACY_SDS_PREFIX), *bootstrap.routers,
         voice_routes.router, studio_routes.router, routes_executions.router,
         routes_cockpit.router, mobile_routes.router, routes_cles.router,
         routes_sortie_reseau.router,
         routes_travaux.router, factory_routes.router, maj_routes.router, installation_routes.router, knowledge_routes.router,
         quotidien_routes.router, aide_routes.router, bilan_routes.router, ecrans_routes.router,
         amelioration_routes.router, applications_routes.router, automatismes_routes.router, progres_routes.router, candidats_routes.router, sites_routes.router, planning_carte.router,
         recherche_routes.router, stockage_routes.router, sauvegardes_routes.router, essais_lents.router, envois.router, envois_coupes.router, historique.router, activites.router],
        prefix=API_V1,
    )
    add_legacy_redirects(app, legacy=LEGACY_SDS_PREFIX, canonical=API_V1)
    app.state.mount_report = mount_report

    # ── P-002 : une seule base d'API pour le Cockpit ──
    # Les routeurs historiques ci-dessus sont aussi servis sous /api/v1, en
    # réutilisant les mêmes callables. Le client du Cockpit ne connaît que cette
    # base ; sans cela, la moitié Hermes-Ollama du produit lui reste inaccessible.
    app.state.legacy_migration = mount_legacy_under_api(app, _LEGACY_ROUTERS)

    app.mount("/mcp", mcp_asgi_app)

    # ── Client-input errors must not surface as 5xx ──
    #
    # 21 endpoints answered 500 to a malformed or incomplete body. The cause was
    # uniform: handlers that take a raw ``dict = Body(...)`` read required fields
    # with ``payload["field"]`` (KeyError) or coerce them into an enum
    # (ValueError). Both are the client's mistake, so 422 is the correct answer
    # and 500 is a lie that also hides a real failure behind indistinguishable
    # noise.
    #
    # Mapping the two exception types at the boundary fixes every affected
    # endpoint at once, without touching a single handler signature — which
    # matters this close to a release. The trade-off is that a ValueError or
    # KeyError raised by genuine server-side logic is now reported as 422 rather
    # than 500; the full traceback is logged at WARNING either way, so nothing is
    # actually hidden. Per-endpoint Pydantic request models remain the proper
    # fix and stay tracked as M-1 in ROADMAP Phase 9.

    @app.exception_handler(KeyError)
    async def _missing_field(request, exc: KeyError) -> JSONResponse:
        field = exc.args[0] if exc.args else "?"
        logger.warning(
            "missing field %r in request to %s %s", field,
            request.method, request.url.path, exc_info=exc,
        )
        return JSONResponse(
            status_code=422,
            content={"detail": [{
                "type": "missing",
                "loc": ["body", str(field)],
                "msg": f"Field required: {field!r}",
            }]},
        )

    @app.exception_handler(ValueError)
    async def _invalid_value(request, exc: ValueError) -> JSONResponse:
        logger.warning(
            "invalid value in request to %s %s", request.method, request.url.path,
            exc_info=exc,
        )
        return JSONResponse(
            status_code=422,
            content={"detail": [{
                "type": "value_error",
                "loc": ["body"],
                "msg": str(exc),
            }]},
        )

    # ── Assembly introspection (STEP 8 / 9 / 10) ──

    @app.get("/health")
    async def health() -> dict:
        return {"status": "ok"}

    @app.get(f"{API_V1}/system/assembly", tags=["system"])
    async def assembly_report() -> dict:
        """What the composition root built, and whether it is complete."""
        return {
            "bootstrap": report.to_dict(),
            "routers": mount_report.to_dict(),
        }

    @app.get(f"{API_V1}/system/dependencies", tags=["system"])
    async def dependency_report() -> dict:
        """Dependency graph of every subsystem (STEP 8)."""
        return bootstrap.dependency_report()

    # health() and statistics() walk every registered service and call
    # whichever zero-arg accessor each one exposes (ServiceHealthProbe,
    # health.py). One of those — the resource manager's GPU reading — makes a
    # blocking network call on a cold cache. Called directly, that blocked
    # this server's single event loop long enough to cascade into
    # httpx.ReadTimeout on unrelated, otherwise-instant routes queued behind
    # it (root-caused via backend/tests/test_smoke_live_server.py). Running
    # the whole synchronous call chain in a thread — rather than reworking
    # every service's accessor to be async — keeps the fix at the API
    # boundary, where it protects against any future accessor that blocks,
    # not just the one caught here.
    @app.get(f"{API_V1}/system/health", tags=["system"])
    async def subsystem_health() -> dict:
        return await asyncio.to_thread(bootstrap.health)

    @app.get(f"{API_V1}/system/ready", tags=["system"])
    async def subsystem_ready() -> dict:
        return bootstrap.ready()

    @app.get(f"{API_V1}/system/statistics", tags=["system"])
    async def subsystem_statistics() -> dict:
        return await asyncio.to_thread(bootstrap.statistics)

    return app


app = create_app()
