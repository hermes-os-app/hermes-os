"""`Ctrl+K` dans les contenus, et le coffre personnel qui n'entrait jamais dans l'index (2026-12-24)."""
from __future__ import annotations

import sqlite3

import pytest

from backend.integrations.obsidian.importer import import_vault
from backend.knowledge import acces_agent, recherche
from backend.knowledge.service import KnowledgeService
from backend.knowledge.vaults import RegistreVaults
from backend.memory.index_lexical import IndexLexical
from backend.memory.knowledge_graph import KnowledgeGraph
from backend.memory.synchro import EtatSynchro
from backend.recherche import partout


@pytest.fixture()
def base(tmp_path, monkeypatch):
    chemin = tmp_path / "hermes.db"
    with sqlite3.connect(chemin) as c:
        c.executescript("""
        CREATE TABLE conversation_session(session_id TEXT, title TEXT, title_custom TEXT, updated_at TEXT);
        CREATE TABLE conversation_message(id INTEGER PRIMARY KEY, session_id TEXT, role TEXT, content TEXT);
        CREATE TABLE factory_travail(id TEXT, titre TEXT, demande TEXT);
        CREATE TABLE memory_long(id TEXT, content TEXT, etat TEXT, created_at TEXT);
        INSERT INTO conversation_session VALUES('c1','Vacances',NULL,'2026-12-20');
        INSERT INTO conversation_message VALUES(1,'c1','user','On part où ?'),(2,'c1','assistant','Prométhée se joue à Avignon en juillet');
        INSERT INTO factory_travail VALUES('f1','Site','un site sur Prométhée'),('f2','Site','un site sur Prométhée, relancé');
        INSERT INTO memory_long VALUES('m1','Prométhée est validé','actif','1'),('m2','Prométhée est abandonné','ecarte','2');
        """)

    class Reglages:
        sqlite_path = chemin

    monkeypatch.setattr("backend.core.config.get_settings", lambda: Reglages)
    monkeypatch.setattr(partout, "FAMILLES", partout.FAMILLES[1:])
    return chemin


def test_sans_accent_on_trouve_dans_les_messages_les_travaux_et_les_souvenirs(base):
    r = partout.chercher("promethee")
    assert [x["id"] for x in r["resultats"]] == ["message:c1", "travail:f2", "souvenir:m1"]
    assert "Prométhée se joue" in r["resultats"][0]["extrait"]
    assert r["resultats"][0]["param"] == "c1" and r["illisibles"] == []


def test_un_mot_de_plus_resserre_la_liste(base):
    assert [x["id"] for x in partout.chercher("promethee avignon")["resultats"]] == ["message:c1"]


def test_un_magasin_illisible_est_nomme_et_ne_prive_pas_des_autres(base):
    with sqlite3.connect(base) as c:
        c.execute("DROP TABLE factory_travail")
    r = partout.chercher("promethee")
    assert r["illisibles"] == ["travaux"] and len(r["resultats"]) == 2


class Echo:
    """L'index par mots et l'état de synchronisation, réels ; ni modèle ni embedding."""

    def __init__(self, dossier):
        self.lexical = IndexLexical(dossier / "c.db")
        self.synchro = EtatSynchro(dossier / "c.db")

    def index_document(self, ident, texte, meta, project_id=None):
        self.lexical.ajouter([(f"{ident}-0", texte, meta)])
        return 1

    def supprimer_document(self, ident):
        self.lexical.supprimer([f"{ident}-0"])

    def documents_sous(self, dossier):
        return self.lexical.documents_sous(dossier)

    def recall(self, *_a, **_k):
        return []

    def recall_lexical(self, requete, n_results=10, **_k):
        with sqlite3.connect(self.lexical._chemin) as c:
            import json
            return [{"id": i, "metadata": json.loads(m), "content": t, "bm25": 1.0}
                    for i, m, t in c.execute("SELECT id, meta, contenu FROM morceaux")]

    def search_memories_pour_agent(self, *_a, **_k):
        return []


@pytest.fixture()
def coffres(tmp_path):
    hermes, perso = tmp_path / "Hermes OS", tmp_path / "Coffre"
    hermes.mkdir(), perso.mkdir()
    (perso / "Film.md").write_text("Prométhée est validé.", encoding="utf-8")
    registre = RegistreVaults(tmp_path / "v.json", config_obsidian=tmp_path / "absent.json")
    registre.definir_hermes(str(hermes))
    registre.definir_personnel(str(perso), True)
    return registre, perso, Echo(tmp_path)


def test_le_coffre_personnel_reveille_l_index_puis_se_tait(coffres):
    registre, perso, _echo = coffres
    s = KnowledgeService.__new__(KnowledgeService)
    s.registre, s._coffres_vus, s._index_du = registre, None, None
    s._guetter_les_coffres()
    assert s._index_du is not None
    s._index_du = None
    s._guetter_les_coffres()
    assert s._index_du is None, "un coffre inchangé ne relance rien"
    (perso / "Autre.md").write_text("neuve", encoding="utf-8")
    s._guetter_les_coffres()
    assert s._index_du is not None


def _importer(registre, perso, echo):
    v = next(x for x in registre.personnels())
    return import_vault(perso, KnowledgeGraph(), indexer=echo.index_document, synchro=echo.synchro,
                        supprimer=echo.supprimer_document, vault_id=v.id, genre=v.genre)


def test_l_operateur_trouve_sa_note_et_l_agent_n_en_a_que_l_adresse(coffres, monkeypatch):
    registre, perso, echo = coffres
    _importer(registre, perso, echo)
    monkeypatch.setattr("backend.knowledge.vaults.RegistreVaults", lambda *a, **k: registre)
    [note] = partout.dans_les_notes(["promethee"], lexical=echo.lexical)
    assert note["titre"] == "Film" and note["lien"] == str(perso / "Film.md")

    [vue] = acces_agent.recherche_agent("prométhée", echo=echo)["resultats"]
    assert "validé" not in vue["extrait"] and vue["source"]["chemin"] == "Film.md"
    assert acces_agent.recherche_agent("prométhée", echo=echo, sans_conversations=True)["resultats"] == []


def test_marquer_une_note_deja_indexee_la_retire_aux_agents(coffres):
    """L'en-tête n'est pas dans le texte indexé : la marque posée après coup ne changeait rien à l'index."""
    registre, perso, echo = coffres
    _importer(registre, perso, echo)
    assert recherche.rechercher("prométhée", pour_agent=True, echo=echo)["total"] == 1
    (perso / "Film.md").write_text("---\nconfidentialite: personnel\n---\nProméthée est validé.", encoding="utf-8")
    _importer(registre, perso, echo)
    assert recherche.rechercher("prométhée", pour_agent=True, echo=echo)["total"] == 0
    assert recherche.rechercher("prométhée", echo=echo, mode="mots", genres=["note"])["total"] == 1


def test_un_dossier_disparu_quitte_l_index_un_disque_debranche_non(coffres, tmp_path, monkeypatch):
    """Vingt-neuf documents effacés du dépôt le 2026-12-23 répondaient encore."""
    _r, _p, echo = coffres
    from backend.memory.synchro import Element

    (tmp_path / "docs").mkdir()
    for nom, dossier in (("vieux", tmp_path / "docs" / "architecture"), ("disque", tmp_path / "HDD" / "notes")):
        echo.synchro.synchroniser(f"dossier::{nom}:{dossier}", [Element(f"{nom}/a.md", lambda: "texte", {})],
                                  indexer=echo.index_document, supprimer=echo.supprimer_document)
    racine = tmp_path / "depot"
    (racine / "docs").mkdir(parents=True)
    (racine / "docs" / "GUIDE.md").write_text("à jour", encoding="utf-8")
    # Importés un par un, sans dossier d'origine : l'un du dépôt, l'autre de l'opérateur, dans un dossier au nom voisin.
    echo.index_document("ancien-guide.md", "périmé", {"source_path": f"{racine}/docs/ancien-guide.md"})
    echo.index_document("contrat", "à lui", {"source_path": f"{racine}-perso/contrat.pdf"})
    monkeypatch.setattr("backend.knowledge.service.__file__", str(racine / "backend" / "knowledge" / "service.py"))
    KnowledgeService.__new__(KnowledgeService)._indexer_la_documentation(echo)
    assert echo.lexical.ids() == {"disque/a.md-0", "contrat-0", "hermes-os/GUIDE.md-0"}
