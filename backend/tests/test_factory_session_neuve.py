"""Un incrément qui va compacter repart dans une session neuve (proposition 7 du 2026-11-11).

Depuis le 2026-11-01, 9 sessions sur 36 du constructeur Q3 (fenêtre 64k) ont compacté, jusqu'à 5 fois, 100 à 145 s chacune, puis
relu les mêmes fichiers : le résumé vient du modèle et perd des consignes. `.hermes/avancement.md` est écrit d'après le disque.
"""
from __future__ import annotations

import asyncio
from types import SimpleNamespace

from backend.factory import execution
from backend.factory.orchestrateur import DemandeRole, ResultatRole
from backend.runtime import relais_agent


def test_une_compaction_arrete_l_increment_ferme_sa_session_et_note_l_avancement(tmp_path, monkeypatch):
    from backend.mission import routes as mission_routes
    from backend.ral.adapters import sessions_de_mission

    pauses, fermees = [], []

    async def ecrit_puis_compacte(mid, detache=False):
        (tmp_path / "app.py").write_text("print(1)\n")
        with relais_agent._verrou:
            relais_agent._compactions["travail:fact_w:FACTORY_BUILDER:t1"] = 1.0
        await asyncio.sleep(60)

    async def pause(mid):
        pauses.append(mid)

    class Sessions:
        async def fermer(self, cle):
            fermees.append(cle)

    relais_agent.reset_pour_tests()
    monkeypatch.setattr(mission_routes, "start_mission", ecrit_puis_compacte)
    monkeypatch.setattr(mission_routes, "pause_mission", pause)
    monkeypatch.setattr(sessions_de_mission, "registre", lambda: Sessions())
    monkeypatch.setattr(execution, "SONDE_S", 0.05)
    d = SimpleNamespace(role=SimpleNamespace(id="FACTORY_BUILDER", ecrit=True, revue=False), workspace=str(tmp_path),
                        travail_id="fact_w", projet_id="p", par_tache=True, portee_session="fact_w:FACTORY_BUILDER",
                        taches=[{"id": "t1"}])
    try:
        _, res = asyncio.run(execution.ExecuteurParMission()._lancer_sous_surveillance(
            d, "m1", 30, couper_la_compaction=True))
    finally:
        relais_agent.reset_pour_tests()
    assert res.raison_blocage == execution.COMPACTION and pauses == ["m1"]
    assert fermees == ["travail:fact_w:FACTORY_BUILDER:t1"]
    assert "app.py" in (tmp_path / ".hermes" / "avancement.md").read_text(encoding="utf-8")


def _demande() -> DemandeRole:
    role = SimpleNamespace(id="FACTORY_BUILDER", ecrit=True, revue=False)
    return DemandeRole(travail_id="fact_w", cycle=0, role=role, prompt="Construis t1.", workspace="/w", projet_id="p",
                       titre="t", portee_session="fact_w:FACTORY_BUILDER", par_tache=True)


def test_la_relance_part_dans_une_portee_neuve_avec_la_consigne_de_reprise_puis_laisse_compacter(monkeypatch):
    vus = []

    async def une_mission(self, d, metadata, delai, *, couper_la_compaction=False):
        vus.append((d.portee_session, metadata["portee_session"], d.prompt, couper_la_compaction))
        if couper_la_compaction:
            return ResultatRole(statut="erreur", raison_blocage=execution.COMPACTION)
        return ResultatRole(statut="termine", sortie="STATUS: READY")

    monkeypatch.setattr(execution.ExecuteurParMission, "_une_mission", une_mission)
    res = asyncio.run(execution.ExecuteurParMission().executer(_demande()))
    assert res.statut == "termine"
    assert [v[0] for v in vus] == ["fact_w:FACTORY_BUILDER", "fact_w:FACTORY_BUILDER:neuve1",
                                   "fact_w:FACTORY_BUILDER:neuve2"]
    assert all(v[0] == v[1] for v in vus)
    assert vus[1][2].startswith(execution.REPRISE_NEUVE) and vus[1][2].endswith("Construis t1.")
    assert not vus[2][2].startswith(execution.REPRISE_NEUVE * 2)
    assert [v[3] for v in vus] == [True, True, False]
    # Le rôle reste reconnu dans la portée neuve : ses outils refusés et suites retirées le suivent.
    from backend.ral.adapters import sessions_de_mission as sm

    assert sm._role_de_la_cle("travail:fact_w:FACTORY_BUILDER:neuve1:t1") == "FACTORY_BUILDER"


def test_un_role_qui_n_ecrit_pas_repart_aussi_dans_une_session_neuve(tmp_path, monkeypatch):
    """C2 (décision de l'opérateur, 2026-11-12) : partout. Du 1er au 7 novembre, les rôles qui n'écrivent pas ont compacté
    17 fois (SPEC_WRITER 11, CODE_REVIEW 3, FAILURE_DIAGNOSIS 2, UI_REVIEW 1) contre 5 pour le constructeur, que seul ce
    mécanisme couvrait. Leur session porte la clé exacte `travail:<id>:<RÔLE>`, sans tâche."""
    from backend.mission import routes as mission_routes
    from backend.ral.adapters import sessions_de_mission

    pauses, fermees = [], []

    async def compacte(mid, detache=False):
        with relais_agent._verrou:
            relais_agent._compactions["travail:fact_w:SPEC_WRITER"] = 1.0
        await asyncio.sleep(60)

    async def pause(mid):
        pauses.append(mid)

    class Sessions:
        async def fermer(self, cle):
            fermees.append(cle)

    relais_agent.reset_pour_tests()
    monkeypatch.setattr(mission_routes, "start_mission", compacte)
    monkeypatch.setattr(mission_routes, "pause_mission", pause)
    monkeypatch.setattr(sessions_de_mission, "registre", lambda: Sessions())
    monkeypatch.setattr(execution, "SONDE_S", 0.05)
    d = SimpleNamespace(role=SimpleNamespace(id="SPEC_WRITER", ecrit=False, revue=False), workspace=str(tmp_path),
                        travail_id="fact_w", projet_id="p", par_tache=False, portee_session="fact_w:SPEC_WRITER", taches=[])
    try:
        _, res = asyncio.run(execution.ExecuteurParMission()._lancer_sous_surveillance(
            d, "m1", 30, couper_la_compaction=True))
    finally:
        relais_agent.reset_pour_tests()
    assert res.raison_blocage == execution.COMPACTION and pauses == ["m1"]
    assert fermees == ["travail:fact_w:SPEC_WRITER"]
    assert not (tmp_path / ".hermes" / "avancement.md").exists()  # rien d'écrit à noter


def test_la_compaction_d_un_autre_role_ne_coupe_pas_celui_ci():
    relais_agent.reset_pour_tests()
    try:
        with relais_agent._verrou:
            relais_agent._compactions["travail:fact_w:SPEC_WRITER_BIS"] = 1.0
        assert relais_agent.compaction_de_la_portee("fact_w:SPEC_WRITER") is None
        with relais_agent._verrou:
            relais_agent._compactions["travail:fact_w:SPEC_WRITER:neuve1"] = 1.0
        assert relais_agent.compaction_de_la_portee("fact_w:SPEC_WRITER") == "travail:fact_w:SPEC_WRITER:neuve1"
    finally:
        relais_agent.reset_pour_tests()


def test_la_reprise_d_un_role_qui_lit_ne_parle_pas_d_avancement(monkeypatch):
    vus = []

    async def une_mission(self, d, metadata, delai, *, couper_la_compaction=False):
        vus.append(d.prompt)
        if couper_la_compaction and len(vus) == 1:
            return ResultatRole(statut="erreur", raison_blocage=execution.COMPACTION)
        return ResultatRole(statut="termine", sortie="VERDICT: PASS")

    monkeypatch.setattr(execution.ExecuteurParMission, "_une_mission", une_mission)
    role = SimpleNamespace(id="CODE_REVIEW", ecrit=False, revue=True)
    d = DemandeRole(travail_id="fact_w", cycle=0, role=role, prompt="Relis.", workspace="/w", projet_id="p", titre="t",
                    portee_session="fact_w:CODE_REVIEW")
    asyncio.run(execution.ExecuteurParMission().executer(d))
    assert vus[1].startswith(execution.REPRISE_NEUVE_LECTURE) and "avancement.md" not in vus[1]
