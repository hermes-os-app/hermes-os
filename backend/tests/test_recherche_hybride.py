"""Index plein texte, lot de candidats du reranker et remplacement des
morceaux (§9.3 Lot B, item 7). Chaque test nomme le défaut qu'il empêche."""
from __future__ import annotations

import sqlite3

import pytest
from chromadb import EmbeddingFunction

from backend.memory.index_lexical import IndexLexical, requete_fts
from backend.memory.semantic import DocumentStore


class _Embedding(EmbeddingFunction):
    """Sans réseau : un vecteur qui ne sait rien du sens, pour que seule
    la jambe lexicale puisse retrouver un identifiant exact."""

    def __init__(self) -> None:
        pass

    def __call__(self, input):
        return [[float(len(t) % 7), 1.0] for t in input]

    @staticmethod
    def name() -> str:
        return "fake-hybride"

    def get_config(self) -> dict:
        return {}

    @staticmethod
    def build_from_config(config: dict) -> "_Embedding":
        return _Embedding()


@pytest.fixture
def store(tmp_path):
    return DocumentStore(_Embedding(), persist_directory=str(tmp_path / "chroma"),
                         lexical=IndexLexical(tmp_path / "connaissance.db"))


def test_requete_fts_neutralise_les_operateurs_et_les_mots_vides():
    """FTS5 lit `-`, `:` et `"` comme des opérateurs : une question
    ordinaire levait une erreur de syntaxe."""
    requete = requete_fts('Que fait "Qwen3-VL" : NOT le réglage vram_gb_max ?')
    assert '"qwen3-vl"' in requete and '"vram_gb_max"' in requete
    assert '"le"' not in requete and '"que"' not in requete
    # Aucune erreur de syntaxe sur la requête produite.
    c = sqlite3.connect(":memory:")
    c.execute("CREATE VIRTUAL TABLE t USING fts5(x)")
    c.execute("SELECT * FROM t WHERE t MATCH ?", (requete,)).fetchall()


def test_requete_vide_ne_cherche_rien(tmp_path):
    assert requete_fts("le la de ?") == ""
    assert IndexLexical(tmp_path / "x.db").chercher("le la de ?") == []


def test_un_identifiant_exact_est_retrouve_par_la_jambe_lexicale(store):
    """Un embedding rapproche des sens, pas des chaînes : un identifiant
    exact n'a aucune garantie de tomber près du passage qui le contient."""
    for i in range(30):
        store.add_document(f"bruit-{i}", f"Paragraphe sans rapport numéro {i}.", {"n": i})
    store.add_document("cible-0", "La marge se règle par vram_gb_max dans models.yaml.",
                       {"source": "models"})
    vecteurs = store.search("Où se règle vram_gb_max ?", n_results=5, max_distance=None)
    assert "cible-0" not in [h["id"] for h in vecteurs]
    hits = store.candidats("Où se règle vram_gb_max ?", n_vecteurs=5, n_lexical=3)
    # Les vecteurs d'abord, entiers et dans leur ordre : l'union n'en
    # retire rien (la fusion RRF, mesurée, en faisait sortir) ; la jambe
    # lexicale ajoute ce qu'ils n'ont pas vu.
    assert [h["id"] for h in hits[:5]] == [h["id"] for h in vecteurs]
    cible = next(h for h in hits[5:] if h["id"] == "cible-0")
    assert cible["bm25"] is not None and cible["distance"] is None


def test_le_filtre_de_metadonnees_s_applique_aux_deux_jambes(store):
    store.add_document("p1-0", "Le jeton secret_alpha du projet un.", {"project_id": "un"})
    store.add_document("p2-0", "Le jeton secret_alpha du projet deux.", {"project_id": "deux"})
    hits = store.candidats("secret_alpha", n_vecteurs=5, where={"project_id": "un"})
    assert [h["id"] for h in hits] == ["p1-0"]


def test_reindexer_un_document_plus_court_retire_ses_anciens_morceaux(store):
    """`upsert` seul gardait les morceaux au-delà du nouveau compte : la
    recherche servait encore l'ancienne version du document."""
    store.remplacer_document("doc", [(f"ancien texte obsolete_{i}", {}) for i in range(5)])
    store.remplacer_document("doc", [("nouveau texte", {}), ("suite", {})])
    assert sorted(store.ids_du_document("doc")) == ["doc-0", "doc-1"]
    assert all("obsolete" not in h["content"] for h in store.candidats("obsolete_4"))
    assert _ids_lexicaux(store) == {"doc-0", "doc-1"}


def _ids_lexicaux(store) -> set[str]:
    return store._lexical.ids()


def test_un_prefixe_ne_supprime_pas_les_morceaux_d_un_document_voisin(store):
    store.remplacer_document("notes/a", [("un", {}), ("deux", {})])
    store.remplacer_document("notes/ab", [("trois", {})])
    store.supprimer_document("notes/a")
    assert store.ids_du_document("notes/ab") == ["notes/ab-0"]


def test_le_miroir_lexical_se_reconstruit_depuis_chroma(tmp_path):
    """Au premier démarrage après le Lot B, la collection porte déjà tout
    l'index : le miroir doit la rattraper sans ré-embarquer."""
    sans = DocumentStore(_Embedding(), persist_directory=str(tmp_path / "chroma"))
    sans.add_document("ancien-0", "Le seuil MAX_RELEVANT_DISTANCE vaut 0,95.", {"s": 1})
    avec = DocumentStore(_Embedding(), persist_directory=str(tmp_path / "chroma"),
                         lexical=IndexLexical(tmp_path / "connaissance.db"))
    assert avec._lexical.chercher("MAX_RELEVANT_DISTANCE")[0][0] == "ancien-0"
    # Et un morceau retiré de Chroma hors de sa vue disparaît du miroir.
    sans.supprimer(["ancien-0"])
    DocumentStore(_Embedding(), persist_directory=str(tmp_path / "chroma"),
                  lexical=IndexLexical(tmp_path / "connaissance.db"))
    assert IndexLexical(tmp_path / "connaissance.db").ids() == set()


def test_un_passage_deja_vu_par_les_vecteurs_n_est_pas_double(store):
    store.add_document("seul-0", "Le jeton unique_beta.", {})
    hits = store.candidats("unique_beta", n_vecteurs=5, n_lexical=5)
    assert [h["id"] for h in hits] == ["seul-0"]


def test_un_filtre_non_pris_en_charge_est_refuse_pas_ignore(tmp_path):
    """Ignoré, un filtre `$or` aurait laissé passer les documents d'un
    autre projet."""
    index = IndexLexical(tmp_path / "x.db")
    with pytest.raises(ValueError):
        index.chercher("x", where={"$or": [{"a": 1}]})
