"""Les versions publiées arrivent sur la copie publique sans travail non publié (2026-12-31). Tout se joue sur des dépôts provisoires."""
import importlib.util
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "prive" / "miroir.py"
pytestmark = pytest.mark.skipif(not SCRIPT.is_file(), reason="la copie publique n'emporte pas prive/")


def _git(ou, *args):
    return subprocess.run(["git", "-C", str(ou), "-c", "user.name=essai", "-c", "user.email=essai@exemple.invalid", "-c", "commit.gpgsign=false",
                           *args], capture_output=True, text=True, check=True).stdout.strip()


@pytest.fixture
def monde(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("miroir_essai", SCRIPT)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    amont, prive, public = tmp_path / "amont.git", tmp_path / "prive", tmp_path / "public.git"
    for d in (amont, public):
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(d)], check=True)
    subprocess.run(["git", "clone", "-q", str(amont), str(prive)], check=True, capture_output=True)
    _git(prive, "checkout", "-q", "-B", "main")
    _git(prive, "commit", "-q", "--allow-empty", "-m", "début")
    graine = tmp_path / "graine"
    subprocess.run(["git", "clone", "-q", str(public), str(graine)], check=True, capture_output=True)
    _git(graine, "commit", "-q", "--allow-empty", "-m", "vide")
    _git(graine, "push", "-q", "origin", "HEAD:main")
    monkeypatch.setattr(m, "RACINE", prive)
    monkeypatch.setattr(m, "DEPOT", f"file://{public}")

    def livrer(texte, fichier="README.md"):
        (prive / fichier).parent.mkdir(parents=True, exist_ok=True)
        (prive / fichier).write_text(texte)
        _git(prive, "add", "-A")
        _git(prive, "commit", "-q", "-m", "livraison")
        _git(prive, "push", "-q", "origin", "HEAD:main")
    return m, prive, public, livrer


def _etiquettes(public):
    return _git(public, "tag").split()


def test_une_version_publiee_arrive_sur_le_miroir_et_n_y_bouge_plus(monde):
    m, prive, public, livrer = monde
    livrer("un")
    _git(prive, "tag", "version-1")
    assert m.main("envoyer") == 0 and _etiquettes(public) == ["version-1"]
    avant = _git(public, "rev-parse", "version-1")
    assert _git(public, "show", "version-1:README.md") == "un"
    livrer("deux")
    assert m.main("envoyer") == 0 and _git(public, "rev-parse", "version-1") == avant != _git(public, "rev-parse", "main")


def test_une_version_publiee_apres_l_envoi_est_posee_au_passage_suivant(monde):
    m, prive, public, livrer = monde
    livrer("un")
    m.main("envoyer")
    livrer("note", "prive/note.txt")  # rien de tout cela ne part : le miroir n'a pas de nouvel enregistrement
    _git(prive, "tag", "version-1")
    assert m.main("envoyer") == 0 and _git(public, "rev-parse", "version-1") == _git(public, "rev-parse", "main")


def test_du_travail_non_publie_ne_recoit_jamais_l_etiquette(monde, capsys):
    m, prive, public, livrer = monde
    livrer("un")
    m.main("envoyer")
    livrer("publié")
    _git(prive, "tag", "version-2")
    livrer("pas encore publié")
    assert m.main("envoyer") == 0 and _etiquettes(public) == [] and "non posée" in capsys.readouterr().out


def test_une_etiquette_hors_de_main_ne_part_pas(monde):
    m, prive, public, livrer = monde
    livrer("un")
    _git(prive, "commit", "-q", "--allow-empty", "-m", "jamais poussé")
    _git(prive, "tag", "version-3")
    assert m.main("envoyer") == 0 and _etiquettes(public) == []
