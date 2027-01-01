import json
from datetime import UTC, datetime, timedelta

import pytest

from backend.conversation.attente_prevue import attente_prevue
from backend.conversation.tours import TourRow
from backend.memory.db import init_db, make_engine, make_session_factory


@pytest.fixture
def session(tmp_path):
    moteur = make_engine(str(tmp_path / "t.db"))
    init_db(moteur)
    with make_session_factory(moteur)() as s:
        yield s


def _tours(session, conversation: str, *attentes: float, modele: str = "m") -> None:
    for i, a in enumerate(attentes):
        session.add(TourRow(id=f"{conversation}-{i}", session_id=conversation, statut="termine", runtime="r", modele=modele,
                            debut=datetime.now(UTC) + timedelta(seconds=i), metriques=json.dumps({"ttft_s": {"valeur": a}})))
    session.commit()


def test_la_premiere_question_et_les_suivantes_ont_chacune_leur_attente(session):
    for n in range(3):
        _tours(session, f"c{n}", 47.0 + n, 5.0, 6.0)
    assert attente_prevue(session, "m", "nouvelle") == 48
    assert attente_prevue(session, "m", "c1") in (5, 6)


def test_sans_assez_de_mesures_rien_n_est_annonce(session):
    _tours(session, "c0", 40.0)
    _tours(session, "c1", 40.0, modele="autre")
    assert attente_prevue(session, "m", "nouvelle") is None
