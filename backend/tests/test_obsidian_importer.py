"""Obsidian vault import — HOS-2026-09-26 (mega-prompt §10, PR #10g). Real
filesystem, real KnowledgeGraph: an adapter that reflects a vault's notes
and [[wikilinks]] as graph nodes/edges, never the other way around.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from backend.integrations.obsidian.importer import (
    ObsidianVaultNotConfiguredError, import_vault, vault_path,
)
from backend.memory.knowledge_graph import KnowledgeGraph


@pytest.fixture
def graph() -> KnowledgeGraph:
    return KnowledgeGraph()


def _write(root: Path, rel: str, text: str) -> None:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


class TestVaultPath:
    def test_none_when_unset(self, monkeypatch):
        monkeypatch.delenv("OBSIDIAN_VAULT_PATH", raising=False)
        assert vault_path() is None

    def test_reads_env_var(self, monkeypatch):
        monkeypatch.setenv("OBSIDIAN_VAULT_PATH", "/some/vault")
        assert vault_path() == Path("/some/vault")


class TestImportVault:
    def test_raises_when_not_a_directory(self, tmp_path, graph):
        with pytest.raises(ObsidianVaultNotConfiguredError):
            import_vault(tmp_path / "does-not-exist", graph)

    def test_each_note_becomes_an_obsidian_node(self, tmp_path, graph):
        _write(tmp_path, "Alpha.md", "no links here")
        _write(tmp_path, "sub/Beta.md", "also no links")

        summary = import_vault(tmp_path, graph)

        assert summary.notes_imported == 2
        nodes = graph.find_nodes(node_type="obsidian")
        assert {n.label for n in nodes} == {"Alpha", "Beta"}
        alpha = next(n for n in nodes if n.label == "Alpha")
        assert alpha.properties["path"] == "Alpha.md"
        assert alpha.properties["vault"] == tmp_path.name
        assert alpha.node_id == "obsidian:Alpha.md"

    def test_wikilink_resolves_to_a_real_edge(self, tmp_path, graph):
        _write(tmp_path, "Alpha.md", "see [[Beta]] for more")
        _write(tmp_path, "Beta.md", "the target note")

        summary = import_vault(tmp_path, graph)

        assert summary.links_resolved == 1
        assert summary.links_unresolved == 0
        edges = graph.get_all_edges()
        assert len(edges) == 1
        assert edges[0].relation == "links_to"
        assert edges[0].source_id == "obsidian:Alpha.md"
        assert edges[0].target_id == "obsidian:Beta.md"

    def test_wikilink_with_heading_and_alias_still_resolves(self, tmp_path, graph):
        _write(tmp_path, "Alpha.md", "see [[Beta#Section|the section]]")
        _write(tmp_path, "Beta.md", "target")

        summary = import_vault(tmp_path, graph)

        assert summary.links_resolved == 1
        assert graph.get_all_edges()[0].target_id == "obsidian:Beta.md"

    def test_wikilink_to_a_missing_note_is_unresolved_not_an_edge(self, tmp_path, graph):
        _write(tmp_path, "Alpha.md", "see [[Ghost]]")

        summary = import_vault(tmp_path, graph)

        assert summary.links_resolved == 0
        assert summary.links_unresolved == 1
        assert graph.get_all_edges() == []

    def test_frontmatter_is_stripped_before_link_extraction(self, tmp_path, graph):
        _write(tmp_path, "Alpha.md", "---\ntags: [[Beta]]\n---\nno real link here")
        _write(tmp_path, "Beta.md", "target")

        summary = import_vault(tmp_path, graph)

        assert summary.links_resolved == 0
        assert summary.links_unresolved == 0

    def test_reimport_is_idempotent_no_duplicate_nodes_or_edges(self, tmp_path, graph):
        _write(tmp_path, "Alpha.md", "see [[Beta]]")
        _write(tmp_path, "Beta.md", "target")

        import_vault(tmp_path, graph)
        second = import_vault(tmp_path, graph)

        assert second.notes_imported == 2
        assert len(graph.find_nodes(node_type="obsidian")) == 2
        assert len(graph.get_all_edges()) == 1

    def test_symlink_escaping_the_vault_is_not_imported(self, tmp_path, graph):
        outside = tmp_path.parent / "outside_secret.md"
        outside.write_text("private", encoding="utf-8")
        vault = tmp_path / "vault"
        vault.mkdir()
        (vault / "escape.md").symlink_to(outside)

        summary = import_vault(vault, graph)

        assert summary.notes_imported == 0
        assert graph.find_nodes(node_type="obsidian") == []


class TestObsidianImportRoute:
    def test_returns_409_when_vault_not_configured(self, client, monkeypatch):
        monkeypatch.delenv("OBSIDIAN_VAULT_PATH", raising=False)
        resp = client.post("/system/integrations/obsidian/import")
        assert resp.status_code == 409

    def test_imports_a_real_vault_through_the_real_container(self, client, monkeypatch, tmp_path):
        _write(tmp_path, "Alpha.md", "see [[Beta]]")
        _write(tmp_path, "Beta.md", "target")
        monkeypatch.setenv("OBSIDIAN_VAULT_PATH", str(tmp_path))
        # Le service d'embedding est épinglé « tombé » au lieu d'être lu sur
        # la machine : ce test passait là où :8095 répond et échouait sur la
        # CI (0 + 1 == 2, sonde du 2026-10-07) — l'issue dépendait de
        # l'hôte, pas du code.
        from backend.embeddings.client import EmbeddingClient, EmbeddingServiceError

        def _injoignable(self, textes):
            raise EmbeddingServiceError("hermes-os-embedding injoignable (épinglé par le test)")

        monkeypatch.setattr(EmbeddingClient, "embed", _injoignable)

        resp = client.post("/system/integrations/obsidian/import")

        assert resp.status_code == 200
        body = resp.json()
        assert {k: body[k] for k in ("notes_imported", "links_resolved", "links_unresolved")} == {
            "notes_imported": 2, "links_resolved": 1, "links_unresolved": 0}
        # 2026-09-27 : chaque note est aussi offerte à l'index documentaire.
        # Service tombé : depuis le Lot B (2026-09-30), la première note en
        # échec arrête la passe au lieu de faire attendre chaque suivante
        # son propre délai — l'échec est compté, l'arrêt est dit, et la
        # passe suivante reprendra là. Rien n'est perdu en silence.
        assert body["notes_indexed"] == 0
        assert body["notes_not_indexed"] == 1
        assert body["interrupted"] is True

        memory_manager = client.app.state.container.get("memory_manager")
        assert len(memory_manager.graph.find_nodes(node_type="obsidian")) == 2


class TestContentReachesTheSearchIndex:
    """2026-09-27 : l'import ne remplissait que le graphe. Le contenu des
    notes n'atteignait jamais l'index que lisent `/research`, l'outil
    mémoire de l'Assistant et Hermes Agent — un vault visible, introuvable."""

    def test_each_note_body_is_indexed_without_frontmatter(self, tmp_path, graph):
        _write(tmp_path, "Alpha.md", "---\ntags: [x]\n---\nLe cache KV grandit avec la fenêtre.")
        _write(tmp_path, "Vide.md", "---\ntags: [y]\n---\n")
        indexes = []
        summary = import_vault(tmp_path, graph,
                               indexer=lambda i, t, m: indexes.append((i, t, m)) or 1)
        assert summary.notes_indexed == 1
        assert indexes[0][0] == "obsidian:Alpha.md"
        assert indexes[0][1] == "Le cache KV grandit avec la fenêtre."
        assert indexes[0][2]["source"] == "obsidian/Alpha.md"

    def test_an_indexing_failure_is_counted_and_the_graph_still_imports(self, tmp_path, graph):
        _write(tmp_path, "Alpha.md", "texte")

        def _panne(*_a):
            raise ConnectionError("embedding service down")

        summary = import_vault(tmp_path, graph, indexer=_panne)
        assert summary.notes_imported == 1
        assert summary.notes_indexed == 0
        assert summary.notes_not_indexed == 1
        assert graph.get_node("obsidian:Alpha.md") is not None

    def test_without_an_indexer_nothing_is_indexed(self, tmp_path, graph):
        _write(tmp_path, "Alpha.md", "texte")
        assert import_vault(tmp_path, graph).notes_indexed == 0


class TestSynchronisationIncrementale:
    """§9.3 Lot B, item 9 : chaque import ré-embarquait tout le vault —
    plusieurs secondes de CPU par note — pour une seule note modifiée."""

    def test_reimport_n_embarque_que_la_note_modifiee_et_retire_la_disparue(
            self, tmp_path, graph):
        from backend.memory.synchro import EtatSynchro

        vault = tmp_path / "vault"
        for nom in ("Alpha", "Beta", "Gamma"):
            _write(vault, f"{nom}.md", f"Contenu de {nom}.")
        etat = EtatSynchro(tmp_path / "connaissance.db")
        indexes, retires = [], []

        def indexer(i, t, m):
            indexes.append(i)
            return 1

        premier = import_vault(vault, graph, indexer=indexer, synchro=etat,
                               supprimer=retires.append)
        assert premier.notes_indexed == 3
        indexes.clear()
        _write(vault, "Beta.md", "Contenu de Beta, réécrit.")
        (vault / "Gamma.md").unlink()
        second = import_vault(vault, graph, indexer=indexer, synchro=etat,
                              supprimer=retires.append)
        assert indexes == ["obsidian:Beta.md"]
        assert retires == ["obsidian:Gamma.md"]
        assert (second.notes_indexed, second.notes_unchanged, second.notes_removed) == (1, 1, 1)

    def test_service_tombe_arrete_la_passe_sans_rien_retirer(self, tmp_path, graph):
        from backend.embeddings.client import EmbeddingServiceError
        from backend.memory.synchro import EtatSynchro

        vault = tmp_path / "vault"
        for nom in ("Alpha", "Beta"):
            _write(vault, f"{nom}.md", f"Contenu de {nom}.")
        appels = []

        def panne(i, t, m):
            appels.append(i)
            raise EmbeddingServiceError("hermes-os-embedding injoignable")

        resume = import_vault(vault, graph, indexer=panne,
                              synchro=EtatSynchro(tmp_path / "c.db"), supprimer=print)
        # Une seule tentative, pas une par note : chacune aurait attendu
        # son propre délai pour échouer pareil.
        assert len(appels) == 1 and resume.interrupted and resume.notes_not_indexed == 1


def test_une_note_supprimee_quitte_aussi_le_graphe(tmp_path, graph):
    """§9.3 Lot B : retirée de l'index, la note restait dans le graphe avec
    ses liens jusqu'au redémarrage suivant."""
    vault = tmp_path / "vault"
    _write(vault, "Alpha.md", "Voir [[Beta]].")
    _write(vault, "Beta.md", "Seule.")
    import_vault(vault, graph)
    assert graph.get_node("obsidian:Beta.md") is not None
    (vault / "Beta.md").unlink()
    import_vault(vault, graph)
    assert graph.get_node("obsidian:Beta.md") is None
    assert graph.get_node("obsidian:Alpha.md") is not None
    assert not [e for e in graph.get_all_edges() if "Beta" in e.target_id]


def test_retirer_un_noeud_retire_ses_aretes_des_deux_cotes(graph):
    from backend.memory.memory_models import KnowledgeNode

    for n in "abc":
        graph.add_node(KnowledgeNode(node_id=n, node_type="t", label=n))
    graph.add_edge("a", "b", "r")
    graph.add_edge("b", "c", "r")
    assert graph.remove_node("b") and not graph.remove_node("b")
    assert graph.get_all_edges() == []
    assert graph.get_neighbors("a") == [] and graph.traverse("a")


def test_un_gabarit_vide_n_est_pas_une_connaissance(tmp_path):
    """2026-12-24 : « combien font 17 fois 23 ? » recevait « Titre », le gabarit que Hermes OS pose dans son coffre."""
    from backend.integrations.obsidian.importer import _iter_notes
    from backend.knowledge.rendu import DOSSIERS, GABARITS

    systeme = tmp_path / DOSSIERS["systeme"]
    systeme.mkdir()
    for nom, texte in GABARITS.items():
        (systeme / nom).write_text(texte, encoding="utf-8")
    (systeme / "Ma note.md").write_text("à moi", encoding="utf-8")
    (tmp_path / "README.md").write_text("à moi aussi", encoding="utf-8")
    assert [n.name for n in _iter_notes(tmp_path.resolve())] == ["Ma note.md", "README.md"]
