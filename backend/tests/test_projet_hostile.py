"""Un projet dont les liens mènent hors de lui : ni lu, ni servi, ni publié, ni écrasé (2026-12-31).

L'agent écrit dans le projet depuis son conteneur. Un lien y est inoffensif ; c'est Hermes OS, sur la machine, qui le suivrait."""
from __future__ import annotations

import io
import json
import os
import time
import zipfile
from types import SimpleNamespace

import pytest

pytestmark = pytest.mark.skipif(os.name == "nt", reason="créer un lien demande un droit sous Windows")
SECRET = "cle-privee-de-la-machine"


@pytest.fixture
def machine(tmp_path):
    maison, projet = tmp_path / "maison", tmp_path / "projet"
    maison.mkdir()
    projet.mkdir()
    (maison / "secret.txt").write_text(SECRET, encoding="utf-8")
    (maison / "index.html").write_text(SECRET, encoding="utf-8")
    return maison, projet


def test_l_apercu_ne_sert_pas_un_fichier_de_la_machine(machine, monkeypatch):
    from backend.factory import apercu

    maison, projet = machine
    (projet / "sous").mkdir()
    (projet / "sous" / "index.html").symlink_to(maison / "secret.txt")
    (projet / "lien.txt").symlink_to(maison / "secret.txt")
    (projet / "dossier").symlink_to(maison)
    monkeypatch.setitem(apercu._actifs, "t", SimpleNamespace(genre="statique", workspace=str(projet), dernier_usage=time.monotonic()))
    for chemin in ("sous", "sous/index.html", "lien.txt", "dossier", "dossier/secret.txt", "../maison/secret.txt"):
        assert apercu.fichier_statique("t", chemin) is None, chemin


def test_la_mise_en_ligne_refuse_un_dossier_de_sortie_qui_mene_ailleurs(machine):
    from backend.sites import mise_en_ligne as M

    maison, projet = machine
    (projet / M.SORTIES[0]).symlink_to(maison) if M.SORTIES[0] not in ("", ".") else (projet / "dist").symlink_to(maison)
    with pytest.raises(M.MiseEnLigneRefusee):
        M.dossier_du_site(str(projet))


def test_un_point_de_retour_n_emporte_pas_un_fichier_de_la_machine(machine, tmp_path):
    from backend.checkpoints import repli_fichiers as R

    maison, projet = machine
    (projet / "a.txt").write_text("un", encoding="utf-8")
    (projet / "vol.txt").symlink_to(maison / "secret.txt")
    R.prendre(str(projet), tmp_path / "point")
    assert not [f for f in (tmp_path / "point").rglob("*") if f.is_file() and SECRET in f.read_text(encoding="utf-8")]


@pytest.mark.parametrize("lien", ["dossier", "fichier"])
def test_revenir_en_arriere_n_ecrit_pas_hors_du_projet(machine, tmp_path, lien):
    from backend.checkpoints import repli_fichiers as R

    maison, projet = machine
    (projet / "conf").mkdir()
    (projet / "conf" / "secret.txt").write_text("remplacé par le projet", encoding="utf-8")
    R.prendre(str(projet), tmp_path / "point")
    (projet / "conf" / "secret.txt").unlink()
    if lien == "dossier":
        (projet / "conf").rmdir()
        (projet / "conf").symlink_to(maison)
    else:
        (projet / "conf" / "secret.txt").symlink_to(maison / "secret.txt")
    R.restaurer(str(projet), tmp_path / "point")
    assert (maison / "secret.txt").read_text(encoding="utf-8") == SECRET, "un fichier de la machine a été écrasé"
    assert (projet / "conf" / "secret.txt").read_text(encoding="utf-8") == "remplacé par le projet"
    assert not (projet / "conf").is_symlink()


def test_une_archive_qui_gonfle_est_refusee_avant_d_etre_ouverte(monkeypatch):
    from backend.conversation import importation

    monkeypatch.setattr(importation, "TAILLE_MAX", 1_000_000)
    flux = io.BytesIO()
    with zipfile.ZipFile(flux, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("conversations.json", json.dumps(["0" * 5_000_000]))
    assert len(flux.getvalue()) < 100_000
    flux.seek(0)
    with pytest.raises(importation.ImportRefuse, match="trop grosse"):
        list(importation.lire(flux))
