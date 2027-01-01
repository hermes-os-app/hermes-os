"""`code.remplacer()` ne détruit plus l'installation active avant d'avoir
une nouvelle version prête (#18, prérequis B).

## Le défaut que ceci empêche

`remplacer()` faisait `rmtree` puis `copytree` directement dans l'arbre
actif : un processus interrompu entre les deux laissait l'installation
partiellement détruite, invisible tant que personne ne relançait
l'application. Il met désormais en scène chaque racine à part, valide,
puis bascule par deux renommages — une opération de métadonnées, pas une
copie — et garde l'ancien contenu récupérable jusqu'à la bascule
suivante.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from backend.maj import code as _code
from backend.maj.code import RemplacementImpossible


@pytest.fixture
def installation(tmp_path) -> Path:
    racine = tmp_path / "installation"
    (racine / "backend").mkdir(parents=True)
    (racine / "backend" / "app.py").write_text("VERSION 1", encoding="utf-8")
    (racine / "backend" / "ancien.py").write_text("v1 seulement",
                                                   encoding="utf-8")
    (racine / "backend" / "__pycache__").mkdir()
    (racine / "backend" / "__pycache__" / "app.pyc").write_text(
        "compilé v1", encoding="utf-8")
    return racine


@pytest.fixture
def paquet(tmp_path) -> Path:
    racine = tmp_path / "paquet"
    (racine / "backend").mkdir(parents=True)
    (racine / "backend" / "app.py").write_text("VERSION 2", encoding="utf-8")
    return racine


def test_remplacement_reussi(installation, paquet):
    remplacees = _code.remplacer(installation, paquet, ("backend",))

    assert remplacees == ["backend"]
    assert (installation / "backend" / "app.py").read_text(
        encoding="utf-8") == "VERSION 2"
    assert not (installation / "backend" / "ancien.py").exists()


def test_un_dossier_preserve_niche_survit_a_la_bascule(installation, paquet):
    """`__pycache__` n'est pas à la racine de l'installation mais niché
    sous `backend/` — la bascule ne doit pas le perdre."""
    _code.remplacer(installation, paquet, ("backend",))

    assert (installation / "backend" / "__pycache__" / "app.pyc").read_text(
        encoding="utf-8") == "compilé v1"


def test_activation_reussie_ne_laisse_pas_de_staging(installation, paquet):
    _code.remplacer(installation, paquet, ("backend",))

    staging = installation / _code.DOSSIER_STAGING
    assert not staging.exists() or not any(staging.iterdir())


def test_echec_pendant_le_staging_laisse_l_active_intacte(installation, paquet,
                                                           monkeypatch):
    """Un échec avant la bascule (copie interrompue, mise en scène vide,
    etc.) ne doit toucher ni le contenu ni la présence de l'arbre actif."""
    original = _code.shutil.copytree

    def copytree_qui_echoue(*a, **k):
        raise OSError("disque plein simulé")

    monkeypatch.setattr(_code.shutil, "copytree", copytree_qui_echoue)

    with pytest.raises(OSError):
        _code.remplacer(installation, paquet, ("backend",))

    assert (installation / "backend" / "app.py").read_text(
        encoding="utf-8") == "VERSION 1"
    assert (installation / "backend" / "ancien.py").exists()
    monkeypatch.setattr(_code.shutil, "copytree", original)


def test_une_mise_en_scene_vide_est_refusee_avant_toute_bascule(tmp_path):
    """Racine présente mais vide, et rien de préservé à reporter : la
    mise en scène serait réellement vide, refusée avant toute bascule."""
    installation_sans_preserve = tmp_path / "installation-nue"
    (installation_sans_preserve / "backend").mkdir(parents=True)
    (installation_sans_preserve / "backend" / "app.py").write_text(
        "VERSION 1", encoding="utf-8")

    paquet_vide = tmp_path / "paquet-vide"
    (paquet_vide / "backend").mkdir(parents=True)  # racine présente, vide

    with pytest.raises(RemplacementImpossible):
        _code.remplacer(installation_sans_preserve, paquet_vide, ("backend",))

    assert (installation_sans_preserve / "backend" / "app.py").exists()


def test_le_staging_est_nettoye_apres_un_echec(installation, paquet,
                                               monkeypatch):
    def copytree_qui_echoue(*a, **k):
        raise OSError("simulé")

    monkeypatch.setattr(_code.shutil, "copytree", copytree_qui_echoue)
    with pytest.raises(OSError):
        _code.remplacer(installation, paquet, ("backend",))

    nouveau = _code._chemin_nouveau(installation, "backend")
    assert not nouveau.exists()


def test_une_interruption_avant_activation_ne_touche_pas_a_l_active(
        installation, paquet):
    """Simule le point d'arrêt juste après la mise en scène, avant la
    bascule : construit la mise en scène à la main, comme le ferait
    `remplacer()` jusqu'à ce point, puis n'active rien."""
    nouveau = _code._chemin_nouveau(installation, "backend")
    nouveau.parent.mkdir(parents=True, exist_ok=True)
    import shutil
    shutil.copytree(paquet / "backend", nouveau, ignore=_code._ignorer)

    assert (installation / "backend" / "app.py").read_text(
        encoding="utf-8") == "VERSION 1"
    assert (installation / "backend" / "ancien.py").exists()

    # Un `remplacer()` normal, relancé ensuite, doit repartir proprement :
    # la mise en scène abandonnée est jetée, pas réutilisée.
    remplacees = _code.remplacer(installation, paquet, ("backend",))
    assert remplacees == ["backend"]
    assert (installation / "backend" / "app.py").read_text(
        encoding="utf-8") == "VERSION 2"


def test_une_interruption_pendant_la_bascule_est_recuperee_au_prochain_appel(
        installation, paquet):
    """Simule l'instant entre les deux renommages : la cible a été
    renommée en `.precedent` mais `.nouveau` n'a pas encore pris sa
    place. L'appel suivant doit retrouver l'installation active plutôt
    que la laisser absente."""
    cible = installation / "backend"
    precedent = _code._chemin_precedent(installation, "backend")
    precedent.parent.mkdir(parents=True, exist_ok=True)
    import os
    os.rename(cible, precedent)
    assert not cible.exists()

    _code._reprendre_apres_interruption(installation, "backend")

    assert cible.exists()
    assert (cible / "app.py").read_text(encoding="utf-8") == "VERSION 1"
    assert not precedent.exists()


def test_ancien_etat_intact_si_le_remplacement_est_refuse(installation,
                                                          tmp_path):
    paquet_incomplet = tmp_path / "paquet-incomplet"
    paquet_incomplet.mkdir()  # pas de sous-dossier "backend"

    with pytest.raises(RemplacementImpossible):
        _code.remplacer(installation, paquet_incomplet, ("backend",))

    assert (installation / "backend" / "app.py").read_text(
        encoding="utf-8") == "VERSION 1"


def test_une_racine_qui_s_echappe_de_l_installation_est_refusee(installation,
                                                                paquet):
    with pytest.raises(RemplacementImpossible):
        _code.remplacer(installation, paquet, ("../evasion",))


def test_une_racine_de_paquet_qui_s_echappe_est_refusee(installation,
                                                         tmp_path):
    paquet_malicieux = tmp_path / "paquet-malicieux"
    paquet_malicieux.mkdir()

    with pytest.raises(RemplacementImpossible):
        _code.remplacer(installation, paquet_malicieux, ("..",))
