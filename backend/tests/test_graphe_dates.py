"""Dates des nœuds du graphe (Neural Core « galaxie-horloge », 2026-11-13).

La galaxie place chaque nœud selon l'âge de sa dernière activité. Avant ce
jour, aucun nœud ne portait de date. Deux pièges que ces tests empêchent :

* `alimentation_graphe.actualiser` réécrit les sources volatiles à chaque
  `GET /memory/graph`. Si la réécriture d'un nœud inchangé le datait, tout le
  graphe paraîtrait actif à chaque ouverture de la vue.
* Le graphe est reconstruit au démarrage. Si cette reconstruction datait les
  nœuds à « maintenant », un redémarrage ferait croire que tout vient de bouger.
  Un nœud sans date connue reste sans date : l'interface le dit, elle n'invente pas.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from backend.memory import neural_core_graph
from backend.memory.knowledge_graph import KnowledgeGraph
from backend.memory.memory_models import KnowledgeNode

HIER = datetime(2026, 11, 12, 10, 0, tzinfo=timezone.utc)


def _noeud(**kw) -> KnowledgeNode:
    return KnowledgeNode(node_id="m1", node_type="mission", label="M", **kw)


def test_un_noeud_sans_date_de_source_reste_sans_date():
    g = KnowledgeGraph()
    g.add_node(_noeud())
    n = g.get_node("m1")
    assert n.created_at is None and n.updated_at is None


def test_la_date_de_la_source_est_gardee():
    g = KnowledgeGraph()
    g.add_node(_noeud(created_at=HIER, updated_at=HIER))
    assert g.get_node("m1").created_at == HIER
    assert g.get_node("m1").updated_at == HIER


def test_reecrire_un_noeud_inchange_ne_le_date_pas():
    g = KnowledgeGraph()
    g.add_node(_noeud(properties={"statut": "fait"}, created_at=HIER, updated_at=HIER))
    g.add_node(_noeud(properties={"statut": "fait"}))
    n = g.get_node("m1")
    assert n.created_at == HIER and n.updated_at == HIER


def test_un_changement_observe_date_la_mise_a_jour_et_garde_la_creation():
    evenements = []
    g = KnowledgeGraph(on_event=lambda topic, p, **kw: evenements.append((topic, p)))
    g.add_node(_noeud(properties={"statut": "en_cours"}, created_at=HIER))
    avant = datetime.now(timezone.utc)
    g.add_node(_noeud(properties={"statut": "fait"}))
    n = g.get_node("m1")
    assert n.created_at == HIER
    assert n.updated_at is not None and n.updated_at >= avant
    # Le temps réel : la vue doit apprendre la modification, pas seulement la création.
    assert evenements[-1][0] == "graph.updated" and evenements[-1][1]["node"] == "m1"


def test_le_dto_porte_les_dates_en_iso_ou_null():
    g = KnowledgeGraph()
    g.add_node(_noeud(created_at=HIER, updated_at=HIER + timedelta(hours=2)))
    g.add_node(KnowledgeNode(node_id="x", node_type="agent", label="X"))
    par_id = {n["id"]: n for n in neural_core_graph.global_graph_dto(g)["nodes"]}
    assert par_id["m1"]["cree_le"] == "2026-11-12T10:00:00+00:00"
    assert par_id["m1"]["maj_le"] == "2026-11-12T12:00:00+00:00"
    assert par_id["x"]["cree_le"] is None and par_id["x"]["maj_le"] is None


# ── Alimentation : la date vient de la source, ou de l'instant d'un événement ──

def test_une_mission_reconstruite_garde_ses_dates_de_source():
    from types import SimpleNamespace

    from backend.memory.alimentation_graphe import AlimentationGraphe

    g = KnowledgeGraph()
    m = SimpleNamespace(mission_id="m9", title="M9", status=None, context=None, nodes=[],
                        created_at=HIER, updated_at=HIER + timedelta(hours=1))
    AlimentationGraphe(g)._mission(m)
    n = g.get_node("mission:m9")
    assert n.created_at == HIER and n.updated_at == HIER + timedelta(hours=1)


def test_un_evenement_du_bus_date_ce_qu_il_cree_et_ce_qu_il_change():
    from backend.memory.alimentation_graphe import AlimentationGraphe

    g = KnowledgeGraph()
    a = AlimentationGraphe(g)
    avant = datetime.now(timezone.utc)
    a.sur_evenement("mission.created", {"mission_id": "m1", "title": "M"})
    n = g.get_node("mission:m1")
    assert n.created_at is not None and n.created_at >= avant
    a.sur_evenement("mission.completed", {"mission_id": "m1"})
    n = g.get_node("mission:m1")
    assert n.properties["statut"] == "completed" and n.updated_at >= avant


def test_une_reconstruction_ne_date_pas_ce_qui_n_a_pas_de_date():
    from backend.memory.alimentation_graphe import AlimentationGraphe

    g = KnowledgeGraph()
    AlimentationGraphe(g).noeud("agent", "hermes", "hermes")
    assert g.get_node("agent:hermes").created_at is None


# ── Passe 2 : le graphe complet (2026-11-13) ──

def test_une_note_de_coffre_est_datee_par_son_export_sinon_par_son_fichier(tmp_path):
    from backend.integrations.obsidian.importer import import_vault

    (tmp_path / "exportee.md").write_text("---\njour: '2026-10-18'\nmaj: '2026-10-18T14:20:14Z'\n---\n# A\n")
    (tmp_path / "perso.md").write_text("# B\n")
    g = KnowledgeGraph()
    import_vault(tmp_path, g, vault_id="v1")
    notes = {n.label: n for n in g.find_nodes(node_type="obsidian")}
    assert notes["exportee"].updated_at == datetime(2026, 10, 18, 14, 20, 14, tzinfo=timezone.utc)
    assert notes["exportee"].created_at == datetime(2026, 10, 18, tzinfo=timezone.utc)
    assert notes["perso"].updated_at is not None  # la date du fichier


def test_les_coffres_actifs_entrent_dans_le_graphe_sans_indexation(tmp_path, monkeypatch):
    """Incident du 2026-11-13 : 0 note dans le graphe pour 2 854 exportées,
    parce que seule l'indexation (après un export qui écrit) les y mettait."""
    from types import SimpleNamespace

    from backend.knowledge import vaults
    from backend.memory.alimentation_graphe import notes_des_coffres

    (tmp_path / "n.md").write_text("# N\n")
    coffre = SimpleNamespace(id="v1", nom="Perso", genre="personnel", actif=True, racine=tmp_path)
    monkeypatch.setattr(vaults, "RegistreVaults", lambda: SimpleNamespace(tous=lambda: [coffre]))
    g = KnowledgeGraph()
    assert notes_des_coffres(g) == {"Perso": 1}
    assert [n.label for n in g.find_nodes(node_type="obsidian")] == ["n"]


def test_les_documents_d_echo_sont_relus_et_elagues():
    from backend.memory.alimentation_graphe import AlimentationGraphe

    g = KnowledgeGraph()
    a = AlimentationGraphe(g)
    a.actualiser(documents=[{"cle": "/x/README.md", "titre": "README", "morceaux": 4, "maj_le": 1.7e9}])
    n = g.get_node("doc:echo:/x/README.md")
    assert n is not None and n.properties["morceaux"] == 4 and n.updated_at is not None
    a.actualiser(documents=[])
    assert g.get_node("doc:echo:/x/README.md") is None


def test_une_relecture_identique_d_une_source_volatile_ne_date_rien():
    from backend.memory.alimentation_graphe import AlimentationGraphe

    g = KnowledgeGraph()
    a = AlimentationGraphe(g)
    souvenir = {"id": 1, "type": "fait", "contenu": "x", "cree_le": "2026-11-01T00:00:00+00:00"}
    a.actualiser(souvenirs=[souvenir])
    a.actualiser(souvenirs=[souvenir])
    assert g.get_node("memory:long:1").updated_at is None


def test_l_historique_des_missions_lit_la_base_au_dela_du_cache():
    from backend.mission.routes import _RegistreMissions

    reg = _RegistreMissions(maximum=2)
    reg._magasin_resolu = True
    reg._magasin_injecte = type("M", (), {"tous": lambda self: ["m1", "m2", "m3"]})()
    assert reg.historique() == ["m1", "m2", "m3"]
