"""Le choix de combinaison de modèles, façon sélecteur d'un chat (2026-11-04)."""
from __future__ import annotations

import pytest

from backend.jarvis import carnet as module_carnet
from backend.jarvis import controleur as module_controleur
from backend.jarvis.carnet import Carnet
from backend.jarvis.reglages import combinaisons, reglages

COMBINAISONS = {"rapide": {"libelle": "Rapide", "detail": "A", "modele": "modele-a"},
                "soignee": {"libelle": "Soignée", "detail": "B", "modele": "modele-b"}}


@pytest.fixture
def carnet_isole(tmp_path, monkeypatch):
    from backend.core import etat

    monkeypatch.setattr(etat, "chemin", lambda *morceaux: tmp_path.joinpath(*morceaux))
    (tmp_path / "jarvis").mkdir()
    c = Carnet()
    monkeypatch.setattr(module_carnet, "combinaisons", lambda: COMBINAISONS)
    monkeypatch.setattr(module_controleur, "combinaisons", lambda: COMBINAISONS)
    monkeypatch.setattr(module_controleur, "carnet", lambda: c)
    return c


def test_chaque_combinaison_vise_un_role_declare():

    roles = {m for m in _modeles_declares()}
    assert {c["modele"] for c in combinaisons().values()} <= roles


def _modeles_declares() -> set[str]:
    import yaml

    from backend.jarvis.reglages import FICHIER

    brut = yaml.safe_load((FICHIER.parent / "models.yaml").read_text(encoding="utf-8"))
    return {str(cle) for cle in _cles(brut)}


def _cles(noeud):
    if isinstance(noeud, dict):
        for cle, valeur in noeud.items():
            yield cle
            yield from _cles(valeur)
    elif isinstance(noeud, list):
        for valeur in noeud:
            yield from _cles(valeur)


def test_le_defaut_du_carnet_existe_dans_la_configuration():
    assert module_carnet.OPTIONS["combinaison"] in reglages()["agents"]["combinaisons"]


def test_une_combinaison_inconnue_est_refusee(carnet_isole):
    with pytest.raises(ValueError):
        carnet_isole.regler({"combinaison": "fantome"})


def test_une_tache_garde_le_modele_choisi_a_sa_creation(carnet_isole, tmp_path):
    k = module_controleur.Controleur()
    carnet_isole.regler({"combinaison": "soignee"})
    t = k.creer("tache_courte", "Compte les fichiers")
    carnet_isole.regler({"combinaison": "rapide"})
    assert t.modele == "modele-b"


def test_une_combinaison_retiree_retombe_sur_le_defaut(carnet_isole, monkeypatch):
    k = module_controleur.Controleur()
    carnet_isole.regler({"combinaison": "soignee"})
    monkeypatch.setattr(module_controleur, "combinaisons", lambda: {})
    assert k.creer("tache_courte", "Compte les fichiers").modele == ""


@pytest.mark.parametrize("phrase, attendue", [("Passe en mode soigné.", "soignee"), ("Mode rapide", "rapide"),
                                              ("Utilise le mode soignée pour la suite", "soignee")])
def test_la_voix_choisit_la_combinaison(carnet_isole, monkeypatch, phrase, attendue):
    from backend.voice import jarvis_quotidien
    from backend.mobile.commandes import normaliser

    monkeypatch.setattr(jarvis_quotidien, "combinaisons", lambda: COMBINAISONS)
    monkeypatch.setattr(jarvis_quotidien, "carnet", lambda: carnet_isole)
    sortie = jarvis_quotidien._combinaison(normaliser(phrase))
    assert sortie is not None and carnet_isole.options()["combinaison"] == attendue


def test_une_phrase_ordinaire_ne_change_pas_de_combinaison(carnet_isole, monkeypatch):
    from backend.voice import jarvis_quotidien

    monkeypatch.setattr(jarvis_quotidien, "combinaisons", lambda: COMBINAISONS)
    assert jarvis_quotidien._combinaison("mets du lait sur la liste") is None


def test_le_gabarit_de_spark_ne_refuse_plus_le_niveau_de_l_agent():
    """2026-11-04 : `medium` valait HTTP 400 sur Spark, et cinq étapes en « aucun constat rendu » en 2 minutes."""
    from pathlib import Path

    from backend.runtime.llamacpp_catalog import GABARITS

    assert "Unexpected reasoning effort" not in (GABARITS / "spark-x2.6-4b.jinja").read_text(encoding="utf-8")
    # 2026-11-13 : Spark archivé (tri du SSD), le catalogue ne le résout plus ; le profil garde son gabarit
    # pour le jour où il revient.
    racine = Path(__file__).resolve().parents[2]
    assert "gabarit: spark-x2.6-4b.jinja" in (racine / "config/models.yaml").read_text(encoding="utf-8")


def test_une_combinaison_bornee_ne_sert_que_ses_recettes(carnet_isole, monkeypatch):
    """2026-11-04 : Spark gagne un peu sur le code, mais une recherche y a pris 55 min et une tâche courte a expiré."""
    bornee = {"rapide": COMBINAISONS["rapide"], "soignee": {**COMBINAISONS["soignee"], "recettes": ["recherche"]}}
    monkeypatch.setattr(module_controleur, "combinaisons", lambda: bornee)
    monkeypatch.setattr(module_carnet, "combinaisons", lambda: bornee)
    k = module_controleur.Controleur()
    carnet_isole.regler({"combinaison": "soignee"})
    assert k.creer("tache_courte", "Compte les fichiers").modele == ""
    assert k.creer("recherche", "Le télescope").modele == "modele-b"
