"""G-47 : le graphe de connaissances était vide — rien ne l'alimentait,
et le Neural Core n'aurait projeté qu'un vide."""
from types import SimpleNamespace

from backend.memory.alimentation_graphe import AlimentationGraphe
from backend.memory.knowledge_graph import KnowledgeGraph
from backend.memory.neural_core_graph import global_graph_dto


def _mission():
    noeud = SimpleNamespace(node_id="n1", title="Écrire le rapport", preferred_agent="atlas",
                            status=SimpleNamespace(value="completed"))
    return SimpleNamespace(mission_id="m1", title="Rapport", status=SimpleNamespace(value="completed"),
                           context=SimpleNamespace(project_id="p1"), nodes=[noeud])


def test_reconstruit_depuis_les_sources_de_verite():
    g = KnowledgeGraph()
    alim = AlimentationGraphe(g)
    alim.reconstruire(
        agents=["atlas"], runtimes=["llama-server"],
        modeles={"ornith": {"gguf": "o.gguf", "context_max": 196608}, "ancien": {"note": "sans gguf"}},
        roles={"standard": {"model": "ornith"}},
        projets=[SimpleNamespace(id="p1", name="Hermes", root_path="/x", validation_status="valid")],
        missions=[_mission()],
    )
    dto = global_graph_dto(g)
    types = sorted({n["type"] for n in dto["nodes"]})
    assert types == ["AGENT", "MISSION", "MODEL", "ROLE", "RUNTIME", "TASK", "WORKSPACE"]
    assert "model:ancien" not in {n["id"] for n in dto["nodes"]}
    rel = {(e["source"], e["relation"], e["target"]) for e in dto["edges"]}
    assert ("task:m1:n1", "fait_partie_de", "mission:m1") in rel
    assert ("task:m1:n1", "confiee_a", "agent:atlas") in rel
    assert ("mission:m1", "dans", "workspace:p1") in rel
    assert ("model:ornith", "servi_par", "runtime:llama-server") in rel


def test_suit_le_bus_sans_doublon_ni_boucle():
    g = KnowledgeGraph()
    alim = AlimentationGraphe(g)
    for _ in range(2):  # un événement rejoué réécrit le même nœud
        alim.sur_evenement("task.assigned", {"mission_id": "m2", "node_id": "t", "agent_id": "echo", "title": "Tester"})
    alim.sur_evenement("mission.node_failed", {"mission_id": "m2", "node_id": "t", "error": "timeout"})
    alim.sur_evenement("graph.updated", {"source": "x", "target": "y"})

    stats = g.stats()
    assert stats["by_type"] == {"task": 1, "mission": 1, "agent": 1, "incident": 1}
    assert len([e for e in g.get_all_edges() if e.relation == "confiee_a"]) == 1
    assert g.get_node("task:m2:t").properties["statut"] == "failed"


def test_sources_supplementaires_et_anciens_tags():
    """2026-09-27 : plus de neurones, tous réels — et un message écrit sous
    un ancien tag se rattache au modèle sous son nom réel."""
    g = KnowledgeGraph()
    alim = AlimentationGraphe(g)
    alim.reconstruire(
        runtimes=["hermes-agent", "hermes-os"],
        modeles={"ornith-1.5-9b-192k": {"gguf": "o.gguf"}},
        roles={"standard": {"model": "ornith-1.5-9b-192k", "tier": "quality"}},
        routage={"conversation": ["standard"]},
        skills=[{"nom": "arxiv", "categorie": "research", "description": "papiers"}],
        conversations=[{"id": "c1", "titre": "Bonjour", "modeles": ["ornith-15-9b-128k"], "messages": 2}],
        benchmarks=[{"model": "ornith-15-9b-128k", "role": "standard", "runs": 3, "termines": 2}],
        capacites=[{"categorie": "stt", "fournisseur": "faster-whisper", "statut": "REAL"}],
    )
    rel = {(e.source_id, e.relation, e.target_id) for e in g.get_all_edges()}
    assert ("conversation:c1", "servie_par", "model:ornith-1.5-9b-192k") in rel
    assert ("benchmark:ornith-1.5-9b-192k:standard", "mesure", "model:ornith-1.5-9b-192k") in rel
    assert ("routage:conversation", "prefere", "role:standard") in rel
    assert ("role:standard", "sert", "model:ornith-1.5-9b-192k") in rel
    assert ("skill:arxiv", "fournie_par", "runtime:hermes-agent") in rel
    assert ("capacite:stt", "rattachee_a", "runtime:hermes-os") in rel


def _graphe_avec_runtimes():
    g = KnowledgeGraph()
    alim = AlimentationGraphe(g)
    alim.reconstruire(runtimes=["hermes-agent", "hermes-os"], roles={"standard": {}},
                      interfaces=[{"cle": "openai", "label": "API compatible OpenAI", "roles": ["standard", "absent"]}])
    return g, alim


def _routine(**kw):
    return {"id": "r1", "nom": "Briefing quotidien", "horaire": "0 6 * * *", "approbation": "approuvee",
            "active": True, "etat": "scheduled", "genre": "briefing", "consigne": "texte long", **kw}


def test_fonctionnalites_du_lot_e_deviennent_des_spheres():
    """2026-10-02 : routines, canal Telegram, API compatible OpenAI,
    mémoires et boucles d'outils existaient sans une sphère au Neural Core."""
    g, alim = _graphe_avec_runtimes()
    alim.actualiser(
        canaux=[{"cle": "telegram", "label": "Telegram", "etat": "configuré"}],
        routines=[_routine()],
        souvenirs=[{"id": "s1", "type": "fait", "contenu": "Un  second\nécran", "origine": "agent", "projet": None}],
        memoire_agent=[{"cible": "memoire", "fichier": "MEMORY.md", "entrees": 3}],
        boucles=[{"motif": "repetition", "outils": ["read_file"], "nombre": 4, "session": "s", "a": 1.0}],
    )
    dto = global_graph_dto(g)
    types = {n["id"]: n["type"] for n in dto["nodes"]}
    assert types["routine:r1"] == "ROUTINE"
    assert types["canal:telegram"] == "CHANNEL"
    assert types["interface:openai"] == "INTERFACE"
    assert types["memory:long:s1"] == "MEMORY"
    assert types["memory:agent:memoire"] == "MEMORY"
    assert types["incident:boucle:s:repetition:read_file"] == "INCIDENT"
    rel = {(e["source"], e["relation"], e["target"]) for e in dto["edges"]}
    assert ("routine:r1", "executee_par", "runtime:hermes-agent") in rel
    assert ("routine:r1", "diffuse_vers", "canal:telegram") in rel
    assert ("interface:openai", "expose", "role:standard") in rel
    assert ("memory:long:s1", "gardee_par", "runtime:hermes-os") in rel
    assert ("memory:agent:memoire", "tenue_par", "runtime:hermes-agent") in rel
    # La consigne d'une routine n'a rien à faire dans une vue en orbite.
    assert "consigne" not in g.get_node("routine:r1").properties
    assert g.get_node("memory:long:s1").label == "Un second écran"


def test_un_etat_disparu_de_sa_source_quitte_le_graphe():
    """Une routine supprimée, un canal révoqué : la sphère qui resterait
    prétendrait un état que la source ne porte plus."""
    g, alim = _graphe_avec_runtimes()
    alim.actualiser(canaux=[{"cle": "telegram", "label": "Telegram", "etat": "configuré"}],
                    routines=[_routine(derniere_erreur="timeout")])
    alim.actualiser(routines=[_routine()])
    assert "derniere_erreur" not in g.get_node("routine:r1").properties  # remplacées, pas fusionnées
    alim.actualiser(canaux=[], routines=[])
    assert g.get_node("routine:r1") is None
    assert g.get_node("canal:telegram") is None
    assert g.get_node("runtime:hermes-agent") is not None


def test_une_source_illisible_ne_retire_rien():
    g, alim = _graphe_avec_runtimes()
    alim.actualiser(routines=[_routine()])
    alim.actualiser(routines=None)
    assert g.get_node("routine:r1") is not None


def test_le_briefing_ne_pointe_vers_telegram_que_si_le_canal_existe():
    g, alim = _graphe_avec_runtimes()
    alim.actualiser(canaux=[], routines=[_routine()])
    assert not [e for e in g.get_all_edges() if e.relation == "diffuse_vers"]


def test_sources_volatiles_ne_divulguent_pas_le_jeton_telegram(tmp_path, monkeypatch):
    import json
    import os

    from backend.memory.alimentation_graphe import sources_volatiles

    cfg = tmp_path / "telegram.json"
    cfg.write_text(json.dumps({"token": "123:SECRET", "chat_id": 42}))
    os.chmod(cfg, 0o600)
    monkeypatch.setenv("HERMES_TELEGRAM_CONFIG", str(cfg))
    monkeypatch.setenv("HERMES_HOME", str(tmp_path / "hermes"))
    s = sources_volatiles()
    assert s["canaux"] == [{"cle": "telegram", "label": "Telegram", "etat": "configuré"}]
    assert "SECRET" not in json.dumps(s, default=str)
    # Aucune routine sur disque : une liste vide, pas `None` — l'absence
    # de fichier n'est pas une panne.
    assert s["routines"] == []


def test_un_souvenir_perime_reste_dans_le_graphe_marque_fantome():
    """Refonte Mémoire : ce qui a été abandonné se voit (anneau pâle) sans être pris pour ce que l'agent rappelle."""
    g, alim = _graphe_avec_runtimes()
    alim.actualiser(souvenirs=[
        {"id": "v", "type": "fait", "contenu": "constructeur : 27B", "origine": "humain", "projet": None, "etat": "actif"},
        {"id": "p", "type": "fait", "contenu": "constructeur : Tiel", "origine": "humain", "projet": None, "etat": "obsolete"},
    ])
    noeuds = {n["id"]: n for n in global_graph_dto(g)["nodes"]}
    assert noeuds["memory:long:v"]["metadata"]["etat"] == "actif"
    assert noeuds["memory:long:p"]["metadata"]["etat"] == "obsolete"
