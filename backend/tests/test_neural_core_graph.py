"""Neural Core 3D backend contract — GET /memory/graph (mega-prompt §8/§9, 2026-09-26).

Before this, `KnowledgeGraph.traverse()` existed and worked (HOS-047) but
had no HTTP route: the Neural Core 3D view the mega-prompt asks for had
nothing to fetch. These tests prove the projection is a real, wired
read-only view of `MemoryManager.graph` — not a second graph store, and
not just a route that 404s once a real container is behind it.
"""

from __future__ import annotations

import pytest

from backend.memory import neural_core_graph
from backend.memory.knowledge_graph import KnowledgeGraph
from backend.memory.memory_models import KnowledgeNode


def _graph_with_a_small_mission() -> KnowledgeGraph:
    g = KnowledgeGraph()
    g.add_node(KnowledgeNode(node_id="m1", node_type="mission", label="Mission 1",
                              properties={"status": "done", "provenance": "hos-agent"}))
    g.add_node(KnowledgeNode(node_id="t1", node_type="task", label="Task 1", properties={}))
    g.add_node(KnowledgeNode(node_id="x1", node_type="a_future_type", label="Unknown-typed node"))
    g.add_edge("m1", "t1", relation="contains", weight=2.0)
    return g


class TestNeuralCoreGraphDTO:
    def test_global_snapshot_normalizes_known_types(self):
        dto = neural_core_graph.global_graph_dto(_graph_with_a_small_mission())
        types = {n["id"]: n["type"] for n in dto["nodes"]}
        assert types["m1"] == "MISSION"
        assert types["t1"] == "TASK"

    def test_unknown_node_type_falls_back_instead_of_breaking(self):
        """The frontend renders a fixed shape/color per type — an evolving
        `KnowledgeNode.node_type` vocabulary must degrade, not crash."""
        dto = neural_core_graph.global_graph_dto(_graph_with_a_small_mission())
        types = {n["id"]: n["type"] for n in dto["nodes"]}
        assert types["x1"] == "UNKNOWN"

    def test_provenance_surfaced_separately_from_metadata(self):
        dto = neural_core_graph.global_graph_dto(_graph_with_a_small_mission())
        mission = next(n for n in dto["nodes"] if n["id"] == "m1")
        assert mission["provenance"] == "hos-agent"
        assert "provenance" not in mission["metadata"]
        assert mission["metadata"]["status"] == "done"

    def test_oversized_property_is_dropped_not_shipped(self):
        g = KnowledgeGraph()
        g.add_node(KnowledgeNode(node_id="big", node_type="document", label="Big doc",
                                  properties={"body": "x" * 5000, "title": "ok"}))
        dto = neural_core_graph.global_graph_dto(g)
        meta = dto["nodes"][0]["metadata"]
        assert "body" not in meta
        assert meta["title"] == "ok"

    def test_global_snapshot_bounds_node_count_and_reports_truncation(self):
        g = KnowledgeGraph()
        for i in range(10):
            g.add_node(KnowledgeNode(node_id=f"n{i}", node_type="task", label=str(i)))
        dto = neural_core_graph.global_graph_dto(g, limit=3)
        assert len(dto["nodes"]) == 3
        assert dto["truncated"] is True

    def test_global_snapshot_serves_every_node_by_default(self):
        """2026-11-13 : la coupure à 500, dans l'ordre d'insertion, servait
        400 missions et tâches et cachait 311 nœuds sur 811, dont toutes les
        mémoires, skills et benchmarks. Le Neural Core montre la totalité."""
        g = KnowledgeGraph()
        for i in range(811):
            g.add_node(KnowledgeNode(node_id=f"n{i}", node_type="memory" if i > 700 else "task", label=str(i)))
        dto = neural_core_graph.global_graph_dto(g)
        assert len(dto["nodes"]) == 811
        assert dto["truncated"] is False
        assert sum(n["type"] == "MEMORY" for n in dto["nodes"]) == 110

    def test_edges_only_included_when_both_endpoints_in_snapshot(self):
        dto = neural_core_graph.global_graph_dto(_graph_with_a_small_mission())
        assert len(dto["edges"]) == 1
        assert dto["edges"][0] == {
            "source": "m1", "target": "t1", "relation": "contains",
            "weight": 2.0, "properties": {},
        }

    def test_subgraph_uses_existing_traverse_contract_unchanged(self):
        g = _graph_with_a_small_mission()
        dto = neural_core_graph.subgraph_dto(g, "m1", depth=1)
        assert dto["traversal_depth"] == 1
        ids = {n["id"] for n in dto["nodes"]}
        assert {"m1", "t1"} <= ids

    def test_subgraph_reattaches_full_node_properties(self):
        """`KnowledgeGraph.traverse()`'s own BFS payload only carries
        id/type/label — the DTO layer must re-fetch the real node to give
        the inspector panel something to show."""
        g = _graph_with_a_small_mission()
        dto = neural_core_graph.subgraph_dto(g, "m1", depth=0)
        mission = next(n for n in dto["nodes"] if n["id"] == "m1")
        assert mission["metadata"]["status"] == "done"


class TestMemoryManagerGraphProperty:
    def test_graph_property_is_the_same_instance_add_graph_node_writes_to(self):
        from backend.memory.memory_manager import MemoryManager

        mm = MemoryManager()
        mm.add_graph_node(KnowledgeNode(node_id="p1", node_type="agent", label="Probe"))
        assert mm.graph.get_node("p1") is not None


class TestKnowledgeGraphRoute:
    """Hits `/api/v1/memory/graph` — the path the Memory Center actually
    calls (`frontend/src/services/client.ts`). Until 2026-09-26 these tests
    hit a bare `/memory/graph` served by a second, shadowed implementation
    that nothing in production reached, while the real route answered an
    empty graph to every call without `node_id`."""

    @pytest.fixture(autouse=True)
    def _hermes_home_isole(self, tmp_path, monkeypatch):
        # Depuis le 2026-10-02 la route relit routines et mémoire de l'agent
        # sous `$HERMES_HOME` : sans ce dossier vide, le graphe « vide par
        # défaut » contenait la routine réelle de l'opérateur.
        monkeypatch.setenv("HERMES_HOME", str(tmp_path / "hermes"))

    def test_get_memory_graph_empty_by_default(self, client):
        resp = client.get("/api/v1/memory/graph")
        assert resp.status_code == 200
        body = resp.json()
        assert body == {"nodes": [], "edges": [], "truncated": False}

    def test_route_relit_les_routines_de_l_agent(self, client, tmp_path):
        """2026-10-02 : une routine n'arrive jamais par le bus du graphe —
        sans relecture par la route, elle n'aurait pas eu de sphère, ou en
        aurait gardé une après sa suppression."""
        import json

        cron = tmp_path / "hermes" / "cron"
        cron.mkdir(parents=True)
        (cron / "jobs.json").write_text(json.dumps({"jobs": [{"id": "j1", "name": "Briefing", "prompt": "x"}]}))
        ids = {n["id"]: n["type"] for n in client.get("/api/v1/memory/graph").json()["nodes"]}
        assert ids.get("routine:j1") == "ROUTINE"

        (cron / "jobs.json").write_text(json.dumps({"jobs": []}))
        ids = {n["id"] for n in client.get("/api/v1/memory/graph").json()["nodes"]}
        assert "routine:j1" not in ids

    def test_get_memory_graph_reflects_a_real_node_through_the_real_container(self, client):
        container = client.app.state.container
        memory_manager = container.get("memory_manager")
        memory_manager.add_graph_node(
            KnowledgeNode(node_id="live1", node_type="skill", label="Live Skill")
        )

        resp = client.get("/api/v1/memory/graph")
        assert resp.status_code == 200
        body = resp.json()
        assert any(n["id"] == "live1" and n["type"] == "SKILL" for n in body["nodes"])

    def test_get_memory_graph_with_node_id_returns_subgraph(self, client):
        container = client.app.state.container
        memory_manager = container.get("memory_manager")
        memory_manager.add_graph_node(KnowledgeNode(node_id="root1", node_type="mission", label="Root"))
        memory_manager.add_graph_node(KnowledgeNode(node_id="child1", node_type="task", label="Child"))
        memory_manager.add_graph_edge("root1", "child1", relation="contains")

        resp = client.get("/api/v1/memory/graph", params={"node_id": "root1", "depth": 1})
        assert resp.status_code == 200
        body = resp.json()
        assert body["traversal_depth"] == 1
        assert {"root1", "child1"} <= {n["id"] for n in body["nodes"]}

    def test_global_view_is_not_unconditionally_empty(self, client):
        """The incident: the canonical route returned `{"nodes": [], "edges": []}`
        whenever no `node_id` was given — the Memory Center's only call —
        so the operator read "no mission has written to the graph yet"
        over a graph that held nodes.

        Last in this class on purpose: `backend.main.app` is a process
        singleton, so nodes added here persist into later tests, and the
        empty-by-default test above must run against an untouched graph."""
        memory_manager = client.app.state.container.get("memory_manager")
        memory_manager.add_graph_node(KnowledgeNode(node_id="g1", node_type="mission", label="G1"))
        memory_manager.add_graph_node(KnowledgeNode(node_id="g2", node_type="task", label="G2"))
        memory_manager.add_graph_edge("g1", "g2", relation="contains")

        body = client.get("/api/v1/memory/graph").json()

        assert {"g1", "g2"} <= {n["id"] for n in body["nodes"]}
        edge = next(e for e in body["edges"] if e["source"] == "g1")
        assert (edge["target"], edge["relation"]) == ("g2", "contains")


def test_le_graphe_entier_est_servi_compresse_quand_le_client_l_accepte(client, tmp_path, monkeypatch):
    """2026-11-13 : avec les notes de coffre, le graphe dépasse 4 Mo de JSON."""
    monkeypatch.setenv("HERMES_HOME", str(tmp_path / "hermes"))
    r = client.get("/api/v1/memory/graph", headers={"Accept-Encoding": "gzip"})
    assert r.status_code == 200
    assert r.headers.get("content-encoding") == "gzip"
    assert "nodes" in r.json()


def test_la_galaxie_compacte_ne_perd_ni_noeud_ni_lien_et_ne_se_renvoie_pas_inchangee(client, tmp_path, monkeypatch):
    """2026-12-23 : 5,2 Mo et 2,2 s à chaque ouverture de la Mémoire, relus toutes les cinq minutes même inchangés."""
    from backend.api import lecture_a_part

    monkeypatch.setenv("HERMES_HOME", str(tmp_path / "hermes"))
    lecture_a_part.oublier()
    m = client.app.state.container.get("memory_manager")
    m.add_graph_node(KnowledgeNode(node_id="g1", node_type="mission", label="G1", properties={"etat": "actif", "chemin": "/x" * 40}))
    m.add_graph_node(KnowledgeNode(node_id="g2", node_type="inconnu-au-bataillon", label="G2"))
    m.add_graph_edge("g1", "g2", relation="contains")
    entier = client.get("/api/v1/memory/graph").json()

    r = client.get("/api/v1/memory/graph", params={"forme": "compacte"})
    c = r.json()
    lignes = {n[0]: n for n in c["nodes"]}
    assert set(lignes) == {n["id"] for n in entier["nodes"]}
    assert {i: c["types"][n[1]] for i, n in lignes.items()} == {n["id"]: n["type"] for n in entier["nodes"]}
    assert lignes["g1"][5] == {"etat": "actif"}, "le chemin attend la fiche"
    ids = [n[0] for n in c["nodes"]]
    assert {(ids[s], ids[t], c["relations"][k]) for s, t, k in c["edges"]} == {(e["source"], e["target"], e["relation"]) for e in entier["edges"]}

    marque = r.headers["etag"]
    assert client.get("/api/v1/memory/graph", params={"forme": "compacte"}, headers={"If-None-Match": marque}).status_code == 304
