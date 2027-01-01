"""L'embedding ne doit coûter que ce qui sert : banc Factory du 2026-11-06, service à 790 % de CPU sans arrêt pour une note par passe."""
from __future__ import annotations

import time

import pytest

from backend.embeddings import client
from backend.integrations.obsidian.importer import _elements
from backend.knowledge import service as ksvc
from backend.memory.semantic import DocumentStore
from backend.tests.test_recherche_hybride import _Embedding


@pytest.fixture
def compteur(tmp_path):
    fonction = _Embedding()
    textes: list[str] = []
    vrai = fonction.__class__.__call__

    class Compte(fonction.__class__):
        def __call__(self, input):  # noqa: A002
            textes.extend(input)
            return vrai(self, input)

    store = DocumentStore(Compte(), persist_directory=str(tmp_path / "c"))
    return store, textes


def test_le_journal_du_jour_ne_repart_pas_en_entier_pour_une_ligne_ajoutee(compteur):
    store, embarques = compteur
    store.remplacer_document("jour", [("matin", {"a": 1}), ("midi", {"a": 1})])
    embarques.clear()
    store.remplacer_document("jour", [("matin", {"a": 2}), ("midi", {"a": 2}), ("soir", {"a": 2})])
    assert embarques == ["soir"]
    lu = store._collection.get(ids=["jour-0"], include=["metadatas", "documents"])
    assert lu["documents"] == ["matin"] and lu["metadatas"][0]["a"] == 2  # le vecteur est repris, pas la note d'avant


def test_un_morceau_decale_garde_son_vecteur(compteur):
    store, embarques = compteur
    store.remplacer_document("jour", [("b", {"x": 1})])
    embarques.clear()
    store.remplacer_document("jour", [("a", {"x": 1}), ("b", {"x": 1})])
    assert embarques == ["a"]


def test_la_telemetrie_reste_dans_le_vault_mais_sort_de_l_index(tmp_path):
    notes = [tmp_path / n for n in ("alerte.md", "routage.md", "mission.md")]
    for n in notes:
        n.write_text("x")
    metas = {notes[0]: {"hos_type": "evolution"}, notes[1]: {"hos_id": "routage:2026-11-06"},
             notes[2]: {"hos_type": "mission"}}
    gardes = _elements(tmp_path, notes, metas=metas)
    assert len(gardes) == 1 and "mission" in gardes[0].element_id


def _service(repos, indexees):
    s = ksvc.KnowledgeService.__new__(ksvc.KnowledgeService)
    s.apres_export, s.repos, s._index_du = (lambda b: indexees.append(b)), repos, None
    return s


def test_l_indexation_attend_le_repos():
    indexees: list[dict] = []
    au_repos = [False]
    s = _service(lambda: au_repos[0], indexees)
    s._index_du = (time.monotonic(), {"id": "j"})
    s._indexer_si_permis()
    assert indexees == [] and s._index_du is not None
    au_repos[0] = True
    s._indexer_si_permis()
    assert indexees == [{"id": "j"}] and s._index_du is None


def test_un_index_ne_prend_jamais_plus_de_six_heures_de_retard():
    indexees: list[dict] = []
    s = _service(lambda: False, indexees)
    s._index_du = (time.monotonic() - ksvc.INDEX_RETARD_MAX_S - 1, {"id": "j"})
    s._indexer_si_permis()
    assert indexees == [{"id": "j"}]


def test_la_factory_et_la_voix_cedent_chacune_sans_liberer_l_autre():
    try:
        client.ceder("factory:t", True)
        client.ceder_a_la_voix(True)
        client.ceder_a_la_voix(False)
        assert client.indexation_cedee()
    finally:
        client.ceder("factory:t", False)
    assert not client.indexation_cedee()


def test_le_cache_de_prompts_est_borne_sauf_sur_les_serveurs_voix(monkeypatch):
    """9 à 13 Go de RAM anonyme par défaut (2026-10-15), et un MoE refusé pour 0,3 Gio (2026-11-06)."""
    import asyncio

    from backend.runtime.llamacpp_catalog import LlamaCppProfile
    from backend.runtime.llamacpp_server import CACHE_RAM_MIO, LlamaServerManager

    lances: list[list[str]] = []

    class Arret(Exception):
        pass

    def popen(argv, **_k):
        lances.append(list(argv))
        raise Arret

    monkeypatch.setattr("backend.runtime.llamacpp_server.subprocess.Popen", popen)
    monkeypatch.setattr("backend.runtime.llamacpp_server._ram_disponible_gio", lambda: None)  # sans mesure, la petite réserve
    m = LlamaServerManager(binary="/bin/false")

    async def rien():
        return None

    monkeypatch.setattr(m, "_kill_foreign_squatter", rien)
    for extra in ((), ("--no-cache-idle-slots",)):
        with pytest.raises(Arret):
            asyncio.run(m._start_locked(LlamaCppProfile("t", "/m.gguf", "q4_0", "q4_0", 1024, extra_args=extra)))
    assert str(CACHE_RAM_MIO) in lances[0] and "--cache-ram" not in lances[1]


def test_la_reserve_de_contexte_grandit_pour_tout_modele_quand_la_ram_le_permet():
    """Mesuré sur Tiel seul le 2026-12-24 (17,3 s de relecture avec 2 Gio, 0,4 s avec 4) : la règle vaut pour tous, sans nommer un modèle."""
    from backend.runtime.llamacpp_server import CACHE_RAM_LARGE_MIO, CACHE_RAM_MIO, reserve_de_contexte

    assert reserve_de_contexte(None, 20.0) == CACHE_RAM_LARGE_MIO
    assert reserve_de_contexte(12.0, 20.0) == CACHE_RAM_MIO  # un MoE dont les experts vivent en RAM
    assert reserve_de_contexte(None, 8.0) == CACHE_RAM_MIO
    assert reserve_de_contexte(None, None) == CACHE_RAM_MIO
