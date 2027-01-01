"""Lot roadmap du 2026-10-14 : preuve ↔ tentative, stagnation, reprise honnête.

Quatre écarts, chacun mesuré dans le code avant d'être comblé — jamais
supposé :

1. **Preuve ↔ tentative.** `ContexteExecution.attempt` (posé par
   `MissionExecutor.execute_task`, `task.retries + 1`) repart à 1 à chaque
   reprise de **mission** (`retry_policy.preparer_reprise` remet tous les
   nœuds à `PENDING`, donc une `TaskExecution` neuve). Deux tentatives de
   mission distinctes produisaient donc des preuves marquées toutes deux
   `(mission, nœud, tâche, attempt=1)` — indiscernables l'une de l'autre
   dans le journal. `mission_attempt` (porté par `ContexteExecution` et la
   nouvelle colonne `execution_journal.mission_attempt`) lève l'ambiguïté.

2. **Statuts de mission.** `MissionStatus.COMPLETED` ne dit que « tous les
   nœuds ont fini sans échec » — une mission dont le disque contredit le
   succès annoncé (HOS-092) passe `COMPLETED` tout autant, et
   `MissionReport.success`/`status` ne la distinguaient pas d'une réussite
   vérifiée. `MissionReport.qualite` (repris d'`AutonomousReport.qualite`,
   HOS-121) porte désormais cette distinction pour les deux chemins, et
   les écritures de mémoire/évolution (`routes._succes_verifie`,
   `AutonomousMemoryLoop.process_report`) s'y appuient au lieu du statut
   brut.

3. **Stagnation.** `retry_policy.decide()` ne regardait que le plafond de
   tentatives, jamais si la tentative précédente avait changé quoi que ce
   soit. `verification_precedente` + `RetryDecision.stagnation` arrêtent
   les reprises automatiques quand la cause et les fichiers touchés sont
   identiques à la fois précédente — fondé sur l'absence de progrès
   mesurable, jamais sur une durée.

4. **Reprise.** `routes._remettre_les_noeuds_orphelins` remettait déjà un
   nœud `RUNNING` orphelin à `PENDING` sans jamais rejouer un nœud
   `COMPLETED` — correct, mais silencieux sur le fait que ce nœud a pu
   laisser un effet non revérifié. `MissionNode.a_revalider` + l'événement
   `mission.noeud_a_revalider` rendent ce fait visible sans bloquer la
   reprise déjà choisie par ce module.
"""

from __future__ import annotations

import uuid

import pytest

from backend.mission.mission_models import Mission, MissionNode, MissionStatus, NodeStatus
from backend.mission.retry_policy import RetryDecision, decide
from backend.mission.verification import qualite_de

OBJECTIVE = "Create REPORT.md summarising the findings."


def _verification(**over):
    base = {
        "measured": True, "reported_success": True, "contradicted": True,
        "workspace": "/ws", "summary": "no file was created, modified or deleted",
        "created": [], "modified": [], "deleted": [],
    }
    base.update(over)
    return base


# ── 1. Preuve ↔ tentative ────────────────────────────────────────────

class TestPreuveRattacheeALaTentative:
    def test_mission_attempt_distingue_deux_reprises_de_mission(self):
        """L'incident : `task.retries` repart à 1 à chaque reprise de
        mission — deux tentatives de mission distinctes publiaient donc
        des preuves identiques en `(mission, nœud, tâche, attempt)`."""
        from backend.runs import contexte_execution
        from backend.runs.journal_execution import JournalExecution

        contexte_execution.oublier_tout()
        journal = JournalExecution()
        mission = uuid.uuid4().hex

        for tentative in (1, 2):
            jeton = contexte_execution.lier(
                mission_id=mission, node_id="n1", task_id="n1-task",
                mission_attempt=tentative)
            try:
                journal.consigner(
                    "execution.task_started",
                    {"task_id": "n1-task", "title": "Écrire", "attempt": 1})
            finally:
                contexte_execution.delier(jeton)

        entrees = journal.lire(mission)
        assert [e["attempt"] for e in entrees] == [1, 1]
        # L'ambiguïté que ce lot ferme : même (mission, nœud, tâche,
        # attempt), deux tentatives de *mission* différentes.
        assert [e["mission_attempt"] for e in entrees] == [1, 2]

    def test_mission_attempt_vient_de_mission_metadata_attempts(self):
        """`node_execution._tentative_mission` lit `mission.metadata
        ["attempts"]` — le compteur que `retry_policy.preparer_reprise`
        incrémente à chaque reprise."""
        from backend.mission.node_execution import _tentative_mission

        assert _tentative_mission(None) == 1

        class _M:
            metadata = {"attempts": 3}

        assert _tentative_mission(_M()) == 3

    def test_contexte_execution_porte_les_deux_compteurs_sans_se_marcher_dessus(self):
        """`attempt` (tâche) et `mission_attempt` (mission) sont posés par
        deux couches différentes (`node_execution` puis
        `MissionExecutor.execute_task`) qui ne se connaissent pas — l'une
        ne doit jamais effacer ce que l'autre a posé."""
        from backend.runs.contexte_execution import delier, lier, oublier_tout

        oublier_tout()
        j1 = lier(mission_id="m1", node_id="n1", task_id="t1", mission_attempt=2)
        try:
            j2 = lier(attempt=3)  # ce que MissionExecutor.execute_task pose
            try:
                from backend.runs.contexte_execution import courant

                ctx = courant()
                assert ctx.mission_attempt == 2
                assert ctx.attempt == 3
                assert ctx.mission_id == "m1"
            finally:
                delier(j2)
        finally:
            delier(j1)


# ── 2. Statuts de mission : qualite distingue COMPLETED de vérifié ──

class TestQualiteDeMission:
    def test_qualite_contredite_quand_verification_contredit_le_succes(self):
        """Le cas qui a coûté cher : `status == COMPLETED`, `success ==
        True`, et pourtant rien n'a changé sur le disque."""
        assert qualite_de(_verification()) == "contredite"

    def test_qualite_non_mesuree_sans_workspace(self):
        assert qualite_de(None) == "non_mesuree"

    def test_mission_report_qualite_distincte_de_status_et_success(self):
        """L'écart exact que ce lot comble : `MissionReport` n'avait que
        `status`/`success`, et les deux valent `completed`/`True` même
        quand le disque contredit — `qualite` porte désormais la vraie
        réponse, sans que `status`/`success` aient bougé (aucun
        consommateur existant ne casse)."""
        from backend.mission.mission_models import MissionReport

        rapport = MissionReport(
            mission_id="m1", status="completed", success=True,
            verification=_verification())

        assert rapport.status == "completed"
        assert rapport.success is True
        assert rapport.qualite == "contredite"
        assert rapport.to_dict()["qualite"] == "contredite"

    def test_mission_report_qualite_verifiee_reste_verifiee(self):
        """Pas de régression dans l'autre sens : une mission réellement
        vérifiée reste `verifiee`, pas rabaissée par erreur."""
        from backend.mission.mission_models import MissionReport

        verif = _verification(
            contradicted=False, verified=True,
            tests={"ran": True, "passed": True}, created=["REPORT.md"])
        rapport = MissionReport(mission_id="m1", status="completed",
                                success=True, verification=verif)
        assert rapport.qualite == "verifiee"

    def test_succes_verifie_de_routes_refuse_un_succes_contredit(self):
        """`routes._succes_verifie` est ce que `_record_episode`/
        `_feed_evolution_engine` consultent désormais au lieu du statut
        brut — sans ça, une mission contredite polluait la mémoire
        épisodique et le taux de réussite de l'Evolution Engine."""
        from backend.mission.routes import _succes_verifie

        m = Mission(title="t", status=MissionStatus.COMPLETED)
        m.metadata["verification"] = _verification()
        assert _succes_verifie(m) is False

        m2 = Mission(title="t2", status=MissionStatus.COMPLETED)
        assert _succes_verifie(m2) is True  # pas de vérification : non mesurée, pas contredite

        m3 = Mission(title="t3", status=MissionStatus.FAILED)
        assert _succes_verifie(m3) is False


# ── 3. Stagnation ─────────────────────────────────────────────────────

class TestStagnation:
    def test_meme_cause_memes_fichiers_est_une_stagnation(self):
        """Deux tentatives, même motif constaté, mêmes fichiers touchés
        (aucun) : rejouer une troisième fois ne changerait rien de
        mesurable."""
        precedente = _verification()
        decision = decide(_verification(), objective=OBJECTIVE,
                          attempts_made=1, max_attempts=10,
                          verification_precedente=precedente)

        assert decision.should_retry is False
        assert decision.stagnation is True
        assert "stagnation" in decision.reason

    def test_stagnation_arrete_malgre_un_plafond_non_atteint(self):
        """Le point qui distingue la stagnation du plafond : elle coupe
        *avant* que le compteur de tentatives soit épuisé."""
        decision = decide(_verification(), objective=OBJECTIVE,
                          attempts_made=1, max_attempts=50,
                          verification_precedente=_verification())
        assert decision.should_retry is False
        assert decision.attempt == 1  # jamais incrémenté : pas de nouvelle tentative

    def test_fichiers_differents_entre_deux_tentatives_n_est_pas_une_stagnation(self):
        """L'opération longue et légitime : la tentative précédente avait
        touché un fichier, celle-ci en touche un autre — il y a progrès,
        donc pas de stagnation, et le plafond ordinaire s'applique."""
        precedente = _verification(created=["draft_v1.md"])
        courante = _verification(created=["draft_v2.md"])
        decision = decide(courante, objective=OBJECTIVE, attempts_made=1,
                          verification_precedente=precedente)

        assert decision.stagnation is False
        assert decision.should_retry is True

    def test_motif_different_entre_deux_tentatives_n_est_pas_une_stagnation(self):
        """Même fichiers (aucun), mais la cause a changé — un test qui
        échouait et maintenant un manifeste qui manque est un constat
        nouveau, pas une répétition."""
        precedente = _verification(tests={"ran": True, "passed": False})
        courante = _verification(manifeste={"manquants": ["REPORT.md"]})
        decision = decide(courante, objective=OBJECTIVE, attempts_made=1,
                          verification_precedente=precedente)

        assert decision.stagnation is False

    def test_premiere_tentative_ne_stagne_jamais(self):
        """Rien à comparer : `verification_precedente` est `None` par
        défaut, et l'absence de précédent n'est pas elle-même un échec."""
        decision = decide(_verification(), objective=OBJECTIVE, attempts_made=1)
        assert decision.stagnation is False
        assert decision.should_retry is True

    def test_graph_executor_publie_un_evenement_de_stagnation_et_n_arme_pas_de_reprise(self):
        """Intégration légère : `_suggest_retry` ne doit ni poser
        `retry_brief` (ce qui armerait une reprise automatique) ni rester
        muet — l'opérateur doit voir pourquoi ça s'est arrêté."""
        from backend.mission.graph_executor import GraphExecutor

        evenements: list[tuple[str, dict]] = []
        executor = GraphExecutor(
            on_event=lambda t, p, severity="info": evenements.append((t, p)))

        mission = Mission(title="m", objective=OBJECTIVE,
                          status=MissionStatus.COMPLETED)
        mission.metadata["attempts"] = 2
        mission.metadata["verification_tentative_precedente"] = _verification()

        executor._suggest_retry(mission, _verification())

        assert "retry_brief" not in mission.metadata
        types = [t for t, _ in evenements]
        assert "mission.stagnation" in types
        assert "mission.retry_suggested" not in types

    def test_graph_executor_propage_une_vraie_reprise_sans_fausse_stagnation(self):
        """Non-régression : une première contradiction (pas de précédent
        enregistré) continue d'armer une reprise normale."""
        from backend.mission.graph_executor import GraphExecutor

        evenements: list[tuple[str, dict]] = []
        executor = GraphExecutor(
            on_event=lambda t, p, severity="info": evenements.append((t, p)))

        mission = Mission(title="m", objective=OBJECTIVE,
                          status=MissionStatus.COMPLETED)
        mission.metadata["attempts"] = 1

        executor._suggest_retry(mission, _verification())

        assert mission.metadata.get("retry_brief")
        assert "mission.retry_suggested" in [t for t, _ in evenements]
        # Posée pour le prochain tour, qui pourra la comparer.
        assert mission.metadata["verification_tentative_precedente"] == _verification()


# ── 4. Reprise : un nœud orphelin n'est pas rejoué comme vérifié ────

class TestRepriseNeRejoueParUnNoeudVerifie:
    def test_noeud_running_orphelin_est_marque_a_revalider_et_evenement_emis(self):
        from backend.core.event_hub import EventHub
        import backend.mission.routes as routes_mission

        hub = EventHub()
        captes: list[tuple[str, dict]] = []
        hub.ajouter_observateur(lambda t, p: captes.append((t, p)))

        m = Mission(title="Coupée", nodes=[
            MissionNode(title="fini"), MissionNode(title="coupé")])
        for n in m.nodes:
            n.mission_id = m.mission_id
        m.nodes[0].status = NodeStatus.COMPLETED
        m.nodes[1].status = NodeStatus.RUNNING

        import backend.core.event_hub as module
        ancien = module.get_event_hub
        module.get_event_hub = lambda: hub
        try:
            remis = routes_mission._remettre_les_noeuds_orphelins(m)
        finally:
            module.get_event_hub = ancien

        assert remis == 1
        # Le nœud déjà fini n'est jamais touché : c'est l'exigence même
        # du test (« ne rejoue pas un nœud déjà COMPLETED »).
        assert m.nodes[0].status == NodeStatus.COMPLETED
        assert m.nodes[0].a_revalider is False
        # Le nœud interrompu repart, mais pas comme s'il n'avait jamais
        # été tenté : `a_revalider` porte la réserve.
        assert m.nodes[1].status == NodeStatus.PENDING
        assert m.nodes[1].a_revalider is True
        assert "mission.noeud_a_revalider" in [t for t, _ in captes]

    def test_noeud_jamais_demarre_n_est_pas_marque_a_revalider(self):
        """Seul un nœud trouvé `RUNNING` porte la réserve — un nœud qui
        n'a jamais commencé n'a rien à revérifier."""
        import backend.mission.routes as routes_mission

        m = Mission(title="m", nodes=[MissionNode(title="jamais lancé")])
        m.nodes[0].status = NodeStatus.PENDING

        remis = routes_mission._remettre_les_noeuds_orphelins(m)

        assert remis == 0
        assert m.nodes[0].a_revalider is False
