"""L'ordre de dispatch de plusieurs nœuds prêts est expliqué, et dit quand il vient du départage par identifiant.

Essai ACP du 2026-10-29 : trois nœuds prêts aux scores identiques servis dans l'ordre inverse de leurs identifiants.
Sans la trace des scores, ce départage arbitraire passait pour un ordonnancement réfléchi.
"""
from backend.mission.graph_executor import GraphExecutor
from backend.mission.mission_models import Mission, MissionNode, MissionStatus


def _lancer(noeuds, aretes=()):
    evenements: list[tuple[str, dict]] = []
    ex = GraphExecutor(on_event=lambda t, p, **k: evenements.append((t, p)), execute_node=lambda n: True)
    mission = Mission(title="t", description="d", objective="o")
    mission.nodes = noeuds
    ex.build_graph(mission, mission.nodes, list(aretes))
    mission.status = MissionStatus.READY
    ex.start_mission(mission)
    ex.execute_step(mission)
    return evenements


def test_trois_noeuds_identiques_sont_servis_par_identifiant_et_la_trace_le_dit():
    ev = _lancer([MissionNode(node_id=i, title=i) for i in ("a", "b", "c")])
    ordre = [p for t, p in ev if t == "mission.ordre_cognitif"]
    assert len(ordre) == 1
    noeuds = ordre[0]["noeuds"]
    assert [n["node_id"] for n in noeuds] == ["c", "b", "a"]  # identifiants décroissants, scores égaux
    assert all(n["depart_par_identifiant"] for n in noeuds)


def test_un_noeud_seul_ne_produit_pas_de_trace():
    ev = _lancer([MissionNode(node_id="seul", title="seul")])
    assert not [t for t, _ in ev if t == "mission.ordre_cognitif"]
