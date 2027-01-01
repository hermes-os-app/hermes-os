"""Une note sans rapport avec la question n'est plus jointe (2026-12-27) : « la capitale du Portugal » recevait des notes de projet."""
import pytest

from backend.knowledge import compilateur, pertinence, recherche
from backend.memory.index_lexical import IndexLexical


@pytest.fixture()
def index(tmp_path):
    i = IndexLexical(tmp_path / "mots.db")
    i.ajouter([(f"p{n}", f"Le projet numéro {n} avance, voir la carte.", {}) for n in range(40)])
    i.ajouter([("a", "Prométhée vole le feu.", {}), ("b", "La quantification du cache consomme la VRAM.", {})])
    return i


def test_un_mot_rare_pese_plus_qu_un_mot_partout(index):
    r = index.raretes(["prometh", "projet", "portug"])
    assert r["portug"] > r["prometh"] > 3 * r["projet"] > 0


@pytest.mark.parametrize("question, texte, attendu", [
    ("Où en est mon projet Prométhée ?", "Le film Prométhée est validé, projet clos.", "joindre"),
    ("Quelle est la capitale du Portugal ?", "Projet : la carte de la capitale.", "citer"),
    ("Quelle est la capitale du Portugal ?", "Le projet avance.", "rien"),
    ("Combien font 17 fois 23 ?", "Combien de fois le projet a avancé.", "rien"),
    ("Écris-moi une phrase, s'il te plaît", "Une phrase du projet.", "rien"),
])
def test_le_verdict_suit_les_mots_du_sujet(index, question, texte, attendu):
    assert pertinence.Pertinence(question, index).verdict(texte) == attendu


def test_une_question_sur_lui_cite_ses_notes_sans_mot_commun(index):
    j = pertinence.Pertinence("Qui suis-je ?", index)
    assert j.verdict("Goûts et façon de travailler", note=True) == "citer" and j.verdict("Doc technique") == "rien"


def test_sans_index_on_ne_juge_pas():
    assert pertinence.Pertinence("Prométhée", None).verdict("n'importe quoi") == "joindre"


def test_trois_extraits_au_plus_puis_des_noms_a_ouvrir(index, monkeypatch):
    def note(i, extrait):
        return {"id": i, "genre": "note", "titre": i, "extrait": extrait, "provenance": {}, "source": {"chemin": f"{i}.md", "vault_id": "v"}}
    monkeypatch.setattr(recherche, "rechercher", lambda *a, **k: {"results": [
        *(note(f"film{n}", "Prométhée vole le feu.") for n in range(5)), note("autre", "Il vole haut."), note("rien", "Le projet avance.")]})
    monkeypatch.setenv("HERMES_KNOWLEDGE_CONTEXTE", "1")
    monkeypatch.setattr(compilateur, "_index_par_mots", lambda e: index)
    texte, rapport = compilateur.compiler("Prométhée et son feu volé")
    etats = [e["etat"] for e in rapport["elements"]]
    assert etats == ["complet"] * 3 + ["omis"] * 2 + ["cite", "omis"]
    assert 'knowledge_note(vault_id="v", path="autre.md")' in texte and "projet avance" not in texte
