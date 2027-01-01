"""Les rôles de la Factory ne sont pas rejoués par la reprise de missions.

Incident 2026-10-21 (premier travail Factory réel, depuis le Cockpit) : un
rôle en lecture seule — SPEC_WRITER, MISSION_PLANNING, TEST_DESIGNER — qui
rend sa sortie sans toucher au disque est « contredit » par la vérification de
mission (succès annoncé, rien n'a changé). La reprise automatique le rejouait
avec « this task was already attempted … use your tools », et le rôle
écrivait alors `convertir.py` et ses tests : la planification faisait le
travail du constructeur, dont le point de restauration absorbait ensuite ces
fichiers. Ni modèle ni consigne en cause : une politique faite pour des
missions d'écriture, appliquée à des rôles qui ne doivent rien écrire.
"""
from types import SimpleNamespace

from backend.mission.graph_executor import GraphExecutor

CONTREDITE = {"measured": True, "contradicted": True, "verified": False, "verdict": "echoue",
              "created": [], "modified": [], "deleted": [], "summary": "no file was created"}


def _mission(**meta):
    return SimpleNamespace(mission_id="m1", objective="[SPEC_WRITER] x", description="", title="x",
                           metadata=dict(meta))


def _executeur():
    ex = GraphExecutor.__new__(GraphExecutor)
    ex._on_event = None  # noqa: SLF001
    return ex


def test_une_mission_ordinaire_contredite_est_toujours_reprise():
    m = _mission()
    _executeur()._suggest_retry(m, CONTREDITE)  # noqa: SLF001
    assert "retry_brief" in m.metadata


def test_un_role_factory_contredit_n_est_pas_rejoue():
    m = _mission(sans_reprise_automatique=True)
    _executeur()._suggest_retry(m, CONTREDITE)  # noqa: SLF001
    assert "retry_brief" not in m.metadata


def test_chaque_mission_de_role_declare_ne_pas_etre_reprise():
    import inspect

    from backend.factory import execution

    assert '"sans_reprise_automatique": True' in inspect.getsource(execution.ExecuteurParMission.executer)


def test_le_drapeau_survit_a_create_mission():
    """Le maillon qui l'avait perdu : `create_mission` ne recopie que les clés de
    `METADONNEES_ACCEPTEES`. Le drapeau y manquait, la reprise automatique a donc
    encore rejoué MISSION_PLANNING (« already attempted … use your tools »), qui a
    écrit `convertir.py` — constaté au cinquième lancement depuis le Cockpit."""
    from backend.mission.routes import METADONNEES_ACCEPTEES

    assert "sans_reprise_automatique" in METADONNEES_ACCEPTEES
