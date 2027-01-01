"""Ce que l'analyse du 2026-12-26 a trouvé dans les bases réelles, et qui ne doit pas revenir."""
from __future__ import annotations

import sqlite3
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import text

from backend.agents.aegis import LECTURES_SANS_TRACE
from backend.core.message_bus import BusMessage, MessageBus, MessageType
from backend.memory.db import make_engine
from backend.mission.mission_models import Mission, MissionStatus
from backend.mission.persistance import MagasinMissions
from backend.model_intelligence.intelligence_store import IntelligenceStore
from backend.storage.database_manager import DatabaseManager
from backend.config.config_models import DatabaseConfig


def test_la_base_principale_laisse_lire_pendant_une_ecriture(tmp_path):
    """40 « database is locked » le 2026-12-24 : une lecture attendait la fin de chaque écriture."""
    chemin = tmp_path / "h.db"
    moteur = make_engine(str(chemin))
    with moteur.begin() as c:
        c.execute(text("create table t (x int)"))
    with moteur.connect() as c:
        assert c.execute(text("pragma journal_mode")).scalar() == "wal"
    ecrivain = sqlite3.connect(chemin, isolation_level=None)
    ecrivain.execute("begin immediate")
    ecrivain.execute("insert into t values (1)")
    lecteur = sqlite3.connect(chemin, timeout=0)
    assert lecteur.execute("select count(*) from t").fetchone() == (0,)
    ecrivain.execute("rollback")


def test_la_purge_retire_les_lectures_du_bureau_apres_un_jour_et_garde_le_reste(tmp_path):
    bus = MessageBus(str(tmp_path / "m.db"))

    def poser(action: str, type_: MessageType) -> str:
        return bus.publish(from_agent="a", to_agent="aegis", type_=type_, payload={"action_type": action}).id

    lecture = poser("desktop_read", MessageType.VALIDATION_REQUEST)
    refus = poser("desktop_read", MessageType.VALIDATION_DENIED)
    autre = poser("file_write", MessageType.VALIDATION_REQUEST)
    with bus._session_factory() as s:
        for m in s.query(BusMessage):
            m.timestamp = datetime.now(UTC) - timedelta(days=2)
        s.commit()
    recente = poser("desktop_read", MessageType.VALIDATION_REQUEST)
    assert bus.purger() == 1
    assert {m.id for m in bus.list_messages()} == {refus, autre, recente}, lecture


def test_seule_la_lecture_du_bureau_se_passe_de_trace():
    assert LECTURES_SANS_TRACE == {"desktop_read"}


def test_une_mission_abandonnee_se_clot_une_interruption_recente_se_reprend(tmp_path):
    magasin = MagasinMissions(DatabaseManager(DatabaseConfig(name=str(tmp_path / "o"))))
    vieux = datetime.now(UTC) - timedelta(days=50)
    for ident, statut, debut in (("vieille", MissionStatus.RUNNING, vieux), ("recente", MissionStatus.RUNNING, datetime.now(UTC)),
                                 ("pause", MissionStatus.PAUSED, vieux)):
        magasin.enregistrer(Mission(mission_id=ident, title=ident, status=statut, created_at=debut, started_at=debut))
    assert magasin.clore_abandonnees() == ["vieille"]
    close = magasin.lire("vieille")
    assert close.status == MissionStatus.CANCELLED and "7 jours" in close.metadata["cloture"]
    assert magasin.lire("recente").status == MissionStatus.RUNNING
    assert magasin.lire("pause").status == MissionStatus.PAUSED


@pytest.fixture
def magasin(tmp_path):
    return IntelligenceStore(make_session_factory_pour(tmp_path))


def make_session_factory_pour(tmp_path):
    from backend.memory.db import init_db, make_session_factory

    moteur = make_engine(str(tmp_path / "i.db"))
    init_db(moteur)
    return make_session_factory(moteur)


def _detection(i: int, **plus) -> dict:
    return {"proposal_id": f"d{i}", "created_at": float(i), "kind": "system_detection", "status": "detected",
            "target": "agent.supervisor", "payload": {"evolution_type": "agent_improvement"}, "title": f"t{i}", **plus}


def test_les_constats_identiques_se_replient_sur_le_plus_recent(magasin):
    for i in range(1, 5):
        magasin.save_evolution(_detection(i))
    magasin.save_evolution(_detection(9, target="skills"))
    magasin.save_evolution(_detection(10, status="approved"))
    magasin.save_evolution(_detection(11, kind="scoring_policy"))
    assert magasin.regrouper_detections() == 3
    assert {d["proposal_id"] for d in magasin.evolutions()} == {"d4", "d9", "d10", "d11"}
    assert magasin.evolution("d4")["occurrences"] == 4
    assert magasin.regrouper_detections() == 0


def test_un_constat_deja_en_attente_se_met_a_jour(magasin):
    from backend.evolution.evolution_models import EvolutionProposal
    from backend.evolution.intelligence_evolution import IntelligenceEvolution

    journal = IntelligenceEvolution(magasin, policy_store=None)
    for i in range(3):
        journal.record_detection(EvolutionProposal(proposal_id=f"p{i}", description=f"lent {i}", target_component="x"),
                                 regrouper=True)
    (seul,) = magasin.evolutions()
    assert (seul["proposal_id"], seul["occurrences"], seul["title"]) == ("p0", 3, "lent 2")
