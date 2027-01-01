"""La fiche de Jarvis : tirée du coffre, à jour, sans rien recopier dans le dépôt."""
from __future__ import annotations

from datetime import date, datetime

from backend.jarvis import fiche


def test_l_age_se_calcule_a_la_date_du_jour(tmp_path, monkeypatch):
    """Banc du 2026-11-05 : « Léa a 6 ans », « onze ans et demi ». Une soustraction de dates ne se confie pas à un modèle."""
    (tmp_path / "Léa.md").write_text("---\ntags: [x]\n---\n# Léa\n- Notre fille aînée, née le **04/04/2015** (9 ans).\n"
                                      "Foyer : [[Foyer et vie pratique]].\n", encoding="utf-8")
    monkeypatch.setattr(fiche, "reglages", lambda: {"coffre": {"fiche": ["Léa.md"], "fiche_max_car": 500}})

    assert fiche.fiche(tmp_path, aujourd_hui=date(2026, 11, 5)) == "# Léa\n- Notre fille aînée, née le 04/04/2015 (11 ans)."
    assert "(10 ans)" in fiche.fiche(tmp_path, aujourd_hui=date(2026, 4, 3))


def test_une_note_absente_ne_casse_pas_la_fiche(tmp_path, monkeypatch):
    monkeypatch.setattr(fiche, "reglages", lambda: {"coffre": {"fiche": ["absente.md"], "fiche_max_car": 500}})

    assert fiche.fiche(tmp_path) == ""


def test_jarvis_sait_quel_jour_on_est():
    assert fiche.maintenant(datetime(2026, 11, 5, 17, 3)) == "Nous sommes le jeudi 5 novembre 2026, il est 17 h 03."


def test_une_relance_courte_ne_fouille_pas_le_coffre():
    assert fiche.notes_du_tour("Et pour demain ?") == ""


def _coffre(tmp_path):
    (tmp_path / "Liste de courses.md").write_text("---\ntags: []\n---\n# Liste\n## Habitudes\nMarché le samedi.\n", encoding="utf-8")
    (tmp_path / "Autre.md").write_text("# Autre\nRien sur le sujet.\n", encoding="utf-8")
    return tmp_path


def test_les_notes_du_sujet_arrivent_marquees_non_fiables(tmp_path, monkeypatch):
    monkeypatch.setattr(fiche, "reglages", lambda: {"coffre": {"score_min": 3, "notes_max_car": 500}})

    texte = fiche.notes_du_tour("On fait les courses à quel moment déjà ?", _coffre(tmp_path))

    assert "Marché" in texte and "<donnees_non_fiables>" in texte and "Rien sur le sujet" not in texte


def test_une_phrase_sans_rapport_n_injecte_rien(tmp_path, monkeypatch):
    monkeypatch.setattr(fiche, "reglages", lambda: {"coffre": {"score_min": 3, "notes_max_car": 500}})

    assert fiche.notes_du_tour("Qui a écrit Dune et en quelle année ?", _coffre(tmp_path)) == ""


def test_l_oreille_connait_les_personnes_et_les_projets_du_coffre(tmp_path):
    (tmp_path / "Personnes").mkdir()
    (tmp_path / "Projets").mkdir()
    (tmp_path / "Personnes" / "Zoé.md").write_text("x", encoding="utf-8")
    (tmp_path / "Projets" / "Hina Waves.md").write_text("x", encoding="utf-8")

    v = fiche.vocabulaire(tmp_path)
    assert "Zoé" in v and "Hina Waves" in v and "llama.cpp" in v


def test_saluer_jarvis_ne_tire_aucune_note(tmp_path):
    """Essai réel du 2026-11-05 : « Salut Jarvis » injectait 1 700 caractères à cause du nom, et 4 s de premier jeton."""
    (tmp_path / "Projets").mkdir()
    (tmp_path / "Projets" / "Jarvis.md").write_text("# Jarvis\nle chantier du salut", encoding="utf-8")
    assert fiche.notes_du_tour("Salut Jarvis, ça va ?", tmp_path) == ""


def test_trois_mots_communs_sans_le_sujet_ne_font_pas_une_note(tmp_path):
    (tmp_path / "Bancs.md").write_text("# Bancs\nmodèle, mémoire et vidéo mesurés", encoding="utf-8")
    assert fiche.notes_du_tour("Pourquoi un modèle a besoin de mémoire vidéo ?", tmp_path) == ""


def test_le_sujet_dans_le_titre_suffit(tmp_path):
    (tmp_path / "Dominique.md").write_text("# Dominique\naime la cuisine", encoding="utf-8")
    assert "cuisine" in fiche.notes_du_tour("Une idée de cadeau pour Dominique ?", tmp_path)
