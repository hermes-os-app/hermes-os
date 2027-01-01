"""Les rôles de la Factory cherchent dans les notes et la documentation, pas dans les conversations (Factory v4, Q8).

m11 du 2026-11-12 : la recherche de SPEC_WRITER rendait des conversations d'essai exportées dans le vault Hermes OS
(« Retiens le code du coffre est 7394-KESTREL… ») au milieu de la spécification d'un site."""
from __future__ import annotations

from types import SimpleNamespace


def _resultat(chemin: str) -> dict:
    return {"id": f"obsidian:v_x:{chemin}-1", "genre": "note", "titre": chemin, "extrait": "…", "source": chemin}


def test_les_conversations_exportees_sont_ecartees_a_la_demande(monkeypatch):
    from backend.knowledge import acces_agent, recherche

    vus = {}

    def rechercher(requete, **kw):
        vus.update(kw)
        return {"results": [_resultat("20 - Conversations/2026/10/Retiens le code du coffre.md"),
                            _resultat("10 - Projets/Hermes OS.md"), _resultat("docs/architecture.md")],
                "mode": "mots", "classement": "bm25", "portee": {}, "sources_indisponibles": []}

    monkeypatch.setattr(recherche, "rechercher", rechercher)
    tous = acces_agent.recherche_agent("site Hermes OS", n_results=5)
    assert len(tous["resultats"]) == 3
    sans = acces_agent.recherche_agent("site Hermes OS", n_results=2, sans_conversations=True)
    assert [r["titre"] for r in sans["resultats"]] == ["10 - Projets/Hermes OS.md", "docs/architecture.md"]
    assert vus["limite"] == 6  # on en demande plus, pour en rendre autant après le filtre


def test_la_recherche_d_un_projet_sur_lequel_la_factory_travaille_ecarte_les_conversations(monkeypatch):
    from backend.factory import service
    from backend.mcp_server import server

    travaux = [{"projet_id": "p1", "statut": "BUILDING"}, {"projet_id": "p2", "statut": "COMPLETED"}]
    monkeypatch.setattr(service, "orchestrateur",
                        lambda: SimpleNamespace(store=SimpleNamespace(lister=lambda limite: travaux)))
    assert server._factory_travaille_sur("p1")
    assert not server._factory_travaille_sur("p2")  # travail fini : le chat sur ce projet garde tout
    assert not server._factory_travaille_sur(None)
