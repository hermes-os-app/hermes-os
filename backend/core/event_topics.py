"""Baseline catalogue of Hermes OS event topics (HOS-066B).

Deliberately a leaf module: it imports nothing from the project, so
``backend.core.event_hub`` can consume it without creating a cycle
(``core`` → ``security`` → ``core`` would be one).

Why this exists. ``EventHub`` validates the topic of every publish against an
allow-list, which is a good design — it catches a producer inventing a name and
a client filtering on a typo, both of which otherwise present as a socket that
is silently forever empty. What went wrong is narrower: the allow-list held six
entries while the RAL, security and runtime layers had grown to emit 44
distinct topics, so 26 of 28 RAL topics were dropped on the floor with only a
log line. The mechanism was right; the list was stale.

Two safeguards against that happening again:

* the baseline below is grouped by owning layer, so an addition has an obvious
  home;
* :func:`backend.core.bootstrap.event_wiring.collect_known_topics` re-derives
  the set from the live enums at startup and feeds anything missing to
  :func:`backend.core.event_hub.register_event_types`, so the authoritative
  source stays the enum, not this file.
"""

from __future__ import annotations

# The five topics named in the cahier des charges §24.2, plus the one the hub
# reports about itself when a slow subscriber loses frames.
LEGACY_TOPICS: frozenset[str] = frozenset({
    "system.metrics",
    "chat.token",
    "agent.message",
    "task.update",
    "validation.request",
    "stream.dropped",
})

# backend.ral.event_bus.Topic
RAL_TOPICS: frozenset[str] = frozenset({
    "runtime.started",
    "runtime.stopped",
    "runtime.health",
    "capability.registered",
    "capability.unregistered",
    "task.created",
    "task.started",
    "task.completed",
    "task.failed",
    "task.cancelled",
    "memory.updated",
    "memory.deleted",
    "knowledge.indexed",
    "skill.generated",
    "skill.compilation.completed",
    "workflow.started",
    "workflow.completed",
    "workflow.failed",
    "evolution.triggered",
    "evolution.completed",
    "delegation.requested",
    "delegation.completed",
    "security.validation.requested",
    "security.validation.granted",
    "security.validation.denied",
    "sdsl.message",
})

# backend.runtime.events.event_types.RuntimeEventType
RUNTIME_TOPICS: frozenset[str] = frozenset({
    "runtime.failed",
    "runtime.recovered",
    "runtime.health_changed",
    "runtime.overloaded",
    "runtime.unavailable",
    "model.loaded",
    "model.unloaded",
    "model.switch_started",
    "model.switch_completed",
    "routing.decision",
    "routing.fallback",
    "routing.failed",
    "memory.warning",
    "vram.limit_reached",
    "vram.allocated",
})

# backend.security.security_models.SECURITY_EVENTS
SECURITY_TOPICS: frozenset[str] = frozenset({
    "security.permission.checked",
    "security.permission.denied",
    "security.threat.detected",
    "security.agent.trust.updated",
    "security.isolation.created",
    "security.isolation.violation",
    "security.policy.updated",
    "security.injection.suspected",
    "security.taint.applied",
    "security.taint.egress_held",
})

# Emitted through the ``on_event`` seam by the governance, mission, agent,
# memory and integration layers. These are string literals in their emitters
# rather than enum members, so they cannot be derived from an enum at runtime.
#
# Collected by walking the AST of backend/ for every string constant passed as
# the first argument to an on_event/_publish/_emit call, then grouped by prefix.
# Grounded in the emitters rather than guessed: an earlier hand-written version
# of this block named topics that no emitter used ("mission.completed") while
# missing ones that 67 emitters did use ("mission.node_completed").
SUBSYSTEM_TOPICS: frozenset[str] = frozenset({
    # agent
    "agent.created",
    "agent.started",
    "agent.ready",
    # pont Hermes Agent (G-18) : la trace que Hermes OS garde de ce qu'il a
    # **demande** a l'agent d'ecrire. Elle vit ici, dans le journal de
    # Hermes OS, et non dans `state.db` — l'agent est seul autorite sur son
    # etat, Hermes OS est seul autorite sur le recit de ses propres actes.
    # G-22 : ce que Hermes OS a repondu quand l'agent a demande a ecrire.
    # Le controle existait et n'avait aucun temoin — mesure, il refuse
    # vraiment (deux fois sur un seul tour reel), et rien ne le montrait.
    "agent.permission.accordee",
    "agent.permission.refusee",
    "bridge.mutation.demandee",
    "bridge.mutation.appliquee",
    "bridge.mutation.refusee",
    # Pose d'une Skill (G-36) : la demande, l'attente d'approbation, et le
    # resultat VERIFIE sur le disque — jamais le `installed: true` de la
    # RPC. Le recit de ce que Hermes OS a demande lui appartient ; ce qui
    # a ete ecrit appartient a l'agent et se relit chez lui.
    "skills.installation.demandee",
    "skills.installation.en_attente",
    "skills.installation.refusee",
    "skills.installation.resultat",
    # approval
    "approval.expired",
    "approval.granted",
    "approval.rejected",
    "approval.requested",
    # audit
    "audit.created",
    # collaboration
    "collaboration.started",
    # conflict
    "conflict.detected",
    "conflict.resolved",
    # consensus
    "consensus.reached",
    "consensus.started",
    # context
    "context.shared",
    # execution
    # HOS-254 : emis par `mission_executor` sur le chemin du budget
    # (`_refuser_pour_budget`) et absent d'ici jusqu'ici. Le hub le
    # delivrait en avertissant, mais un abonne qui filtre par type — le
    # Cockpit — ne voyait jamais qu'une mission s'etait arretee sur son
    # budget. Meme famille que `mission.completed` (HOS-252) : un topic
    # que la collecte AST des litteraux ne relie a aucun catalogue.
    "execution.budget_depasse",
    "execution.completed",
    "execution.failed",
    "execution.optimized",
    "execution.planning",
    # HOS-254 : emis quand la taxonomie juge une cause reprenable et que le
    # plafond de tentatives n'est pas atteint. Comme le budget ci-dessus,
    # il ne se produit que sur un chemin d'echec — c'est pourquoi le test
    # de cablage, qui n'exercait que la trace nominale, ne l'avait pas vu.
    "execution.retry",
    # Quel modèle et quel runtime ont servi une tâche, et pourquoi
    # (`mission_executor._publish`, lu par `journal_execution.classer`).
    # Publié sans être déclaré jusqu'au 2026-10-14 : un abonné filtrant par
    # type ne voyait jamais le routage d'une tâche.
    "execution.routage",
    "execution.started",
    "execution.task_completed",
    "execution.task_started",
    "execution.waiting_approval",
    # experience
    "experience.learned",
    # git
    "git.branch_created",
    "git.commit_created",
    # graph
    "graph.updated",
    # intelligence
    "intelligence.recommendation_created",
    "intelligence.score_updated",
    # memory
    "memory.created",
    "memory.indexed",
    # message
    "message.received",
    "message.sent",
    # model (ModelAutonomousAdapter, HOS-065B — added when it was wired
    # into AutonomousOrchestrator; see CHANGELOG)
    "model.decision.created",
    "model.performance.updated",
    "model.recommended",
    "model.routing.optimized",
    "model.profiled",
    "model.selection.completed",
    # mission
    "mission.cancelled",
    "mission.created",
    "mission.node_completed",
    "mission.node_failed",
    # HOS-112 : une étape dont un nœud n'a jamais rendu la main. Distinct de
    # `node_failed`, qui dit qu'un nœud a échoué — ici on ne sait même pas
    # ce qu'il est devenu, et c'est cette différence qui oriente le
    # diagnostic.
    "mission.step_timeout",
    "mission.node_ready",
    # 2026-10-29 : scores du scheduler cognitif quand plusieurs nœuds sont prêts (ordre de dispatch expliqué).
    "mission.ordre_cognitif",
    "mission.started",
    # HOS-252 : emis par `graph_executor.execute_step`, et absent d'ici
    # jusqu'ici. Le commentaire en tete de ce bloc disait « un ancien
    # jet nommait des topics qu'aucun emetteur n'utilise
    # (mission.completed) » — c'etait vrai du scan, pas du code : le topic
    # y est passe par une **variable**, `ev_type`, que la collecte AST des
    # litteraux ne peut pas voir. Exactement le mode de defaillance que
    # HOS-066B avait decrit, retrouve par le test de cablage.
    #
    # Consequence avant correction : le hub le delivrait avec un
    # avertissement, mais tout abonne qui filtre par type — le Cockpit —
    # ne voyait jamais la fin d'une mission.
    "mission.completed",
    # HOS-092: emitted when a mission reports success over a workspace that
    # did not change. Separate from mission.completed on purpose — the green
    # event stays green, and this one makes the contradiction impossible to
    # read past.
    "mission.unverified",
    # HOS-099: carries the brief that would make a second attempt differ from
    # the first — the filesystem evidence, not just "try again".
    "mission.retry_suggested",
    # 2026-10-14 (lot 1) : deux vérifications successives contredites par la
    # même cause, sans changement sur le disque — la reprise n'est pas
    # armée, une intervention humaine est demandée. Fondé sur l'absence de
    # progrès mesurée, jamais sur une durée.
    "mission.stagnation",
    # 2026-10-14 (lot 1) : un nœud orphelin (processus mort en `running`)
    # repart en `pending` ; son effet partiel éventuel est à revalider.
    "mission.noeud_a_revalider",
    # HOS-222 : un workspace etait lie et n'a pas pu etre lu. Distinct de
    # `mission.unverified`, qui dit « le disque contredit » : celui-ci dit
    # « le disque n'a rien dit ». Confondre les deux ferait passer un
    # instrument muet pour un verdict, dans un sens ou dans l'autre.
    #
    # Deliberement pas emis pour une mission sans workspace lie — le cas
    # normal et frequent. Une alarme qui sonne tout le temps se debranche.
    "mission.non_mesuree",
    # HOS-223 : un point de reprise a ete pose avant que la mission
    # touche au disque, et par quel mecanisme.
    "mission.checkpoint",
    # Et son symetrique, qui compte davantage : la mission part **sans
    # filet**. Dit plutot que taise — un point de reprise absent en
    # silence laisse partir avec le meme aplomb, et l'absence ne se
    # decouvre qu'en tombant.
    "mission.sans_filet",
    # HOS-227 : la decision du pare-feu de donnees, sur **chaque** envoi
    # vers un tiers — pas seulement sur les refus. Savoir que trois cents
    # prompts sont partis « autorises » vaut autant que savoir que deux
    # ont ete refuses : c'est ce qui dit si le pare-feu regarde vraiment
    # quelque chose.
    "cloud.pare_feu",
    # HOS-228 : un fournisseur mis a l'ecart, et son retablissement. Les
    # deux, parce qu'un ecart sans retablissement visible ressemble a une
    # panne definitive.
    "cloud.fournisseur_ecarte",
    "cloud.fournisseur_retabli",
    # HOS-230 : chaque tour de boucle, et son arret **nomme**. Six
    # raisons d'arret, parce qu'elles n'appellent pas la meme suite :
    # « budget epuise » et « cause non reprenable » se confondraient dans
    # un booleen, et on chercherait un defaut de compteur la ou il y a un
    # refus assume.
    "boucle.tour",
    "boucle.arret",
    # HOS-232 : chaque etape d'une mise a jour, son issue, et son retour
    # arriere. Le troisieme surtout : un retour arriere silencieux laisse
    # croire que la version installee est la nouvelle.
    "maj.etape",
    "maj.terminee",
    "maj.retour_arriere",
    "maj.disponible",
    "maj.composant",
    # ohmypi
    "ohmypi.ast.analyzed",
    "ohmypi.lsp.diagnostics",
    "ohmypi.lsp.symbols_indexed",
    "ohmypi.memory.recorded",
    "ohmypi.runtime.registered",
    "ohmypi.workspace.committed",
    "ohmypi.workspace.prepared",
    "ohmypi.workspace.rolled_back",
    # planning
    "planning.completed",
    "planning.complexity_estimated",
    "planning.decomposing_completed",
    "planning.dependencies_built",
    "planning.failed",
    "planning.runtimes_recommended",
    "planning.validation_failed",
    # policy
    # Selected by a conditional assigned to a variable in
    # PolicyEngine.evaluate, so the AST harvest that produced the rest of this
    # block could not see them. Found by the RC2 audit driving the engine and
    # watching which topics the hub reported as unknown.
    "policy.allowed",
    "policy.denied",
    # recovery
    "recovery.action_started",
    "recovery.started",
    # resource
    "resource.allocation_failed",
    "resource.released",
    # retrieval
    "retrieval.completed",
    # review
    "review.completed",
    "review.requested",
    # routing
    "routing.analysis_started",
    "routing.decision_created",
    "routing.decision_failed",
    "routing.runtime_selected",
    # sandbox
    "sandbox.created",
    "sandbox.destroyed",
    # task
    "task.assigned",
    "task.delegated",
    "task.dispatch_failed",
    "task.reassigned",
    # workspace (backend/workspace/* — mission-execution slots/locks, an
    # entirely different concept from the project.*/filesystem.* topics
    # below — see backend/projects/project_manager.py's module docstring)
    "workspace.archived",
    "workspace.created",
    "workspace.locked",
    "workspace.policy_denied",
    "workspace.released",

    # project — Project registration/validation (the Workspace/Filesystem
    # tool layer's "authorized workspace" concept; backend/projects/).
    # Deliberately project.* rather than reusing workspace.* above: same
    # word from a user's point of view ("register a workspace"), but two
    # different backend systems that must stay distinguishable in the
    # event stream (see project_manager.py's module docstring).
    "project.registered",
    "project.validated",
    "project.selected",

    # filesystem — every real, agent/chat-reachable file operation
    # (backend/tools/file_tools.py). One topic per operation kind plus
    # three outcome topics that apply across all of them.
    "filesystem.read",
    "filesystem.write",
    "filesystem.create",
    "filesystem.move",
    "filesystem.copy",
    "filesystem.delete",
    "filesystem.permission_denied",
    "filesystem.verification_failed",
    "filesystem.operation_failed",
})

#: benchmark — the Hermes Benchmark Suite (backend/benchmark_suite/),
#: published by BenchmarkEngine as a run progresses so Models → Benchmark
#: can show live progress over the same /ws channel every other Center
#: uses, rather than a dedicated polling endpoint.
BENCHMARK_TOPICS: frozenset[str] = frozenset({
    "benchmark.started",
    "benchmark.task_completed",
    "benchmark.completed",
    # Le banc de l'Arsenal (backend/benchmark_suite/echelle/moteur.py).
    "banc.epreuve",
    "banc.mesure.completed",
    "banc.mesure.started",
    "benchmark.cancelled",
    "benchmark.failed",
})

#: mobile — Hermes Mobile (§9.3b, backend/mobile/). Un appareil apparié
#: ou révoqué, et chaque commande de contrôle exécutée depuis le
#: téléphone : ce que le Cockpit doit pouvoir relire après coup.
MOBILE_TOPICS: frozenset[str] = frozenset({
    "mobile.device.paired",
    "mobile.device.revoked",
    "mobile.command.executed",
    # Les tâches de fond de Jarvis mobile : la seule matière de ses commentaires.
    "jarvis.rappel.echu",
    "jarvis.tache.en_attente",
    "jarvis.tache.demarree",
    "jarvis.tache.etape",
    "jarvis.tache.terminee",
    "jarvis.tache.partielle",
    "jarvis.tache.echouee",
    "jarvis.tache.annulee",
})

#: studio — la fin de chaque rendu de la file (backend/studio/rendus.py, `prevenir`).
STUDIO_TOPICS: frozenset[str] = frozenset({
    "studio.rendu.termine",
    "studio.rendu.echoue",
})

#: suivi — ce que Hermes OS vérifie et résume seul (backend/ecrans/audit.py, backend/bilan/semaine.py, backend/candidats/suivi.py,
#: backend/conversation/tours.py, backend/amelioration/service.py).
SUIVI_TOPICS: frozenset[str] = frozenset({
    "ecrans.audit.pire",
    "bilan.semaine.pret",
    "candidats.essai.fini",
    "chat.reponse.prete",
    "chat.travail.fini",
    "amelioration.finie",
})

#: factory — Software Factory (backend/factory/evenements.py). Absents
#: d'ici à la livraison : le hub les délivrait avec un avertissement par
#: événement, et un abonné qui filtre par type ne les aurait pas vus.
FACTORY_TOPICS: frozenset[str] = frozenset({
    "factory.travail.cree",
    "factory.travail.transition",
    "factory.travail.decision",
    "factory.travail.supprime",
    "factory.travail.fusion",
    "factory.travail.refuse",
    "factory.travail.rapport_etape",
    "factory.travail.strategie",
    "factory.travail.file",
    "factory.role.demarre",
    "factory.role.termine",
    "factory.role.ecart_modele",
    "factory.role.panne",
    "factory.role.bascule_fenetre",
    "factory.role.verdict_douteux",
    "factory.tache.terminee",
    "factory.tache.a_reparer",
    "factory.travail.gabarit",
    "factory.travail.revues_sans_verdict",
    "factory.role.repli_modele",
    "factory.machine.debit_effondre",
    "factory.acceptation.posee",
    "factory.acceptation.jouee",
    "factory.acceptation.a_vide",
    "factory.acceptation.corrigee",
    "factory.analyse.statique",
    "factory.acceptation.retablie",
    "factory.acceptation.arbitree",
    "factory.role.session_neuve",
    "factory.socle.pose",
    "factory.livrables.retablis",
    "factory.lot.relu",
    "factory.construction.reprise",
    "factory.travail.recette",
    "factory.plan.refuse",
    "factory.atelier.prepare",
    "factory.echec.classe",
    "factory.reparation.vide",
})

#: routines de l'agent (backend/services/routines_agent.py `ROUTINES_EVENTS`) : jamais déclarés, chacun
#: était délivré avec un avertissement (vu le 2026-10-23 à la modification du briefing).
ROUTINES_TOPICS: frozenset[str] = frozenset({
    "agent.routine.creee",
    "agent.routine.approuvee",
    "agent.routine.suspendue",
    "agent.routine.modifiee",
    "agent.routine.declenchee",
    "agent.routine.reprise",
    "agent.routine.supprimee",
    "agent.routine.passage",
    "agent.routine.ticker_tiers",
    "agent.briefing.pret",
    "agent.briefing.echec",
})

#: Everything the system may legitimately publish.
BASELINE_TOPICS: frozenset[str] = (
    LEGACY_TOPICS
    | RAL_TOPICS
    | RUNTIME_TOPICS
    | SECURITY_TOPICS
    | SUBSYSTEM_TOPICS
    | BENCHMARK_TOPICS
    | MOBILE_TOPICS
    | STUDIO_TOPICS
    | SUIVI_TOPICS
    | FACTORY_TOPICS
    | ROUTINES_TOPICS
)

__all__ = [
    "BASELINE_TOPICS",
    "LEGACY_TOPICS",
    "RAL_TOPICS",
    "RUNTIME_TOPICS",
    "SECURITY_TOPICS",
    "SUBSYSTEM_TOPICS",
    "BENCHMARK_TOPICS",
    "MOBILE_TOPICS",
    "STUDIO_TOPICS",
    "SUIVI_TOPICS",
    "FACTORY_TOPICS",
    "ROUTINES_TOPICS",
]
