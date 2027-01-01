"""Knowledge — routes `/api/v1/knowledge/*` sur l'application réelle.

Le vault et la racine d'état sont ceux, temporaires, que pose le
conftest racine : aucune écriture chez l'opérateur."""
from __future__ import annotations

import time

import pytest

from backend.knowledge import instance
from backend.knowledge.collecteurs import Sources
from backend.knowledge.journal import JournalExport
from backend.knowledge.service import KnowledgeService
from backend.knowledge.vaults import RegistreVaults
from backend.memory.knowledge_graph import KnowledgeGraph
from backend.memory.memory_models import KnowledgeNode


@pytest.fixture(autouse=True)
def service(tmp_path, monkeypatch):
    """Le service tel que le démarrage du backend le pose (`main.py`),
    sur des sources et un vault temporaires — le `client` de test ne
    traverse pas le lifespan."""
    monkeypatch.delenv("OBSIDIAN_VAULT_PATH", raising=False)
    registre = RegistreVaults(tmp_path / "r.json", config_obsidian=tmp_path / "absent.json")
    registre.definir_hermes(str(tmp_path / "vault"))
    svc = KnowledgeService(registre=registre, journal=JournalExport(tmp_path / "k.db"),
                           sources=Sources(tmp_path / "absent.db", tmp_path / "absent_os.db"))
    svc.graphe = KnowledgeGraph()
    instance.poser(svc)
    yield svc
    instance.poser(None)


def _attendre_fin(client, delai=10.0):
    fin = time.monotonic() + delai
    while time.monotonic() < fin:
        etat = client.get("/api/v1/knowledge/etat").json()
        if not etat["job_courant"]:
            return etat
        time.sleep(0.05)
    raise AssertionError("job toujours en cours")


def test_etat_dit_les_familles_non_capturees(client):
    r = client.get("/api/v1/knowledge/etat")
    assert r.status_code == 200
    etat = r.json()
    assert etat["vaults"][0]["genre"] == "hermes" and etat["vaults"][0]["ecriture"] is True
    assert "apprentissages" in etat["familles_non_capturees"]


def test_simulation_de_backfill_ne_cree_pas_le_vault(client):
    vault = instance.service().registre.hermes().racine
    assert client.post("/api/v1/knowledge/jobs",
                       json={"genre": "backfill", "simulation": True}).status_code == 202
    etat = _attendre_fin(client)
    dernier = etat["jobs"][0]
    assert dernier["genre"] == "backfill" and dernier["simulation"] is True
    assert dernier["statut"] == "termine"
    assert not any(vault.rglob("*.md")) if vault.exists() else True


def test_genre_de_job_inconnu_refuse(client):
    assert client.post("/api/v1/knowledge/jobs", json={"genre": "tout"}).status_code == 422


def test_chemin_et_provenance_dans_le_graphe(client):
    g = instance.service().graphe
    for nid, typ in (("mission:mz", "mission"), ("model:mz", "model"),
                     ("obsidian:v:n.md", "obsidian")):
        g.add_node(KnowledgeNode(node_id=nid, node_type=typ, label=nid, properties={}))
    g.add_edge("mission:mz", "model:mz", relation="servie_par")
    g.add_edge("obsidian:v:n.md", "mission:mz", relation="projette")
    r = client.get("/api/v1/knowledge/graphe/chemin",
                   params={"de": "obsidian:v:n.md", "a": "model:mz"}).json()
    assert r["trouve"] and [n["id"] for n in r["noeuds"]] == [
        "obsidian:v:n.md", "mission:mz", "model:mz"]
    p = client.get("/api/v1/knowledge/graphe/provenance/mission:mz").json()
    assert {"id": "obsidian:v:n.md", "label": "obsidian:v:n.md"} in p["cite_par"]


def test_sante_mesuree(client):
    ids = {c["id"] for c in client.get("/api/v1/knowledge/sante").json()["controles"]}
    assert {"vault_hermes", "conflits", "erreurs", "dernier_job", "contexte_agent"} <= ids


def test_le_lifespan_reel_pose_le_service_knowledge():
    """Incident du 2026-10-16 : `Sources.par_defaut` importait un
    `settings` qui n'existe pas ; le lifespan avalait l'erreur en warning et
    toutes les routes /knowledge répondaient 503 — invisible dans les tests
    qui posent leur propre service, trouvé par le smoke HTTP."""
    from fastapi.testclient import TestClient

    from backend.main import create_app

    app = create_app()
    with TestClient(app):
        assert app.state.knowledge is not None
        assert instance.service() is app.state.knowledge
