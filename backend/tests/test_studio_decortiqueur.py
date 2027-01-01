"""Le décortiqueur du Studio (2026-12-20) : deux passes, la seconde seulement sous le bail de la carte, et rien hors
des dossiers du Studio."""
import json
import subprocess
from contextlib import contextmanager
from pathlib import Path

import pytest

from backend.studio import decortiqueur as D
from backend.studio.arbitrage import Occupation


@pytest.fixture
def studio(tmp_path, monkeypatch):
    monkeypatch.setenv("HERMES_STUDIO_GENERATIONS", str(tmp_path))
    py = tmp_path / "python"; py.write_text("")
    monkeypatch.setattr(D, "PYTHON", py)
    video = tmp_path / "Projets" / "Bleach" / "reference" / "ref.mp4"
    video.parent.mkdir(parents=True); video.write_bytes(b"x")
    D._en_cours.clear()
    return tmp_path, video


def _faux(appels):
    def executer(cmd, **kw):
        appels.append((cmd, kw.get("env") or {}))
        sortie = Path(cmd[3])
        if "--sans-vision" in cmd:
            (sortie / "plans.json").write_text(json.dumps([{"plan": 1, "duree": 1.4}]))
        return subprocess.CompletedProcess(cmd, 0)
    return executer


@contextmanager
def _carte(obtenu=True, douteuse=False):
    yield Occupation(obtenu=obtenu, liberation_douteuse=douteuse, detail="un rendu tourne")


def test_deux_passes_et_la_seconde_sous_bail(studio):
    racine, video = studio
    appels = []
    r = D.lancer("Bleach", str(video), 4.0, 42.0, executer=_faux(appels), reserver=_carte, attendre=True)
    assert r["success"] and r["dossier"] == "Projets/Bleach/decortique/ref"
    assert "--sans-vision" in appels[0][0] and "--vision-seule" in appels[1][0]
    # Le bail est tenu par le backend : l'outil ne doit pas poser une seconde réservation.
    assert appels[1][1].get("DECORTIQUEUR_BAIL_TENU") == "1" and "DECORTIQUEUR_BAIL_TENU" not in appels[0][1]
    (a,) = D.lister("Bleach")
    assert a["phase"] == "fini" and a["plans"] == [{"plan": 1, "duree": 1.4}]


def test_carte_prise_garde_les_mesures_et_dit_pourquoi(studio):
    racine, video = studio
    appels = []
    D.lancer("Bleach", str(video), executer=_faux(appels), reserver=lambda: _carte(obtenu=False), attendre=True)
    assert len(appels) == 1  # aucune passe carte sans bail
    (a,) = D.lister("Bleach")
    assert a["phase"] == "echec" and "carte est prise" in a["erreur"] and a["plans"]


def test_liberation_douteuse_ne_lance_rien(studio):
    racine, video = studio
    appels = []
    D.lancer("Bleach", str(video), executer=_faux(appels), reserver=lambda: _carte(douteuse=True), attendre=True)
    assert len(appels) == 1


def test_sans_vision_ne_touche_pas_la_carte(studio):
    racine, video = studio
    def interdit():
        raise AssertionError("bail demandé sans vision")
    appels = []
    D.lancer("Bleach", str(video), vision=False, executer=_faux(appels), reserver=interdit, attendre=True)
    assert len(appels) == 1 and D.lister("Bleach")[0]["phase"] == "fini"


@pytest.mark.parametrize("chemin", ["/etc/passwd", "../../etc/passwd.mp4", "Projets/Bleach/absente.mp4"])
def test_rien_hors_des_dossiers_du_studio(studio, chemin):
    with pytest.raises(D.DecortiqueurRefuse):
        D.lancer("Bleach", chemin, executer=_faux([]), reserver=_carte)


def test_refus_clairs(studio):
    racine, video = studio
    with pytest.raises(D.DecortiqueurRefuse, match="projet"):
        D.lancer("", str(video))
    with pytest.raises(D.DecortiqueurRefuse, match="après"):
        D.lancer("Bleach", str(video), 10, 5)


def test_une_analyse_a_la_fois(studio):
    racine, video = studio
    D._en_cours["autre"] = True
    with pytest.raises(D.DecortiqueurRefuse, match="déjà"):
        D.lancer("Bleach", str(video), executer=_faux([]), reserver=_carte)


def test_echec_de_la_passe_processeur_ne_demande_pas_la_carte(studio):
    racine, video = studio
    def rate(cmd, **kw):
        return subprocess.CompletedProcess(cmd, 1)
    def interdit():
        raise AssertionError("bail demandé après un échec")
    D.lancer("Bleach", str(video), executer=rate, reserver=interdit, attendre=True)
    assert "processeur" in D.lister("Bleach")[0]["erreur"]


def test_les_noms_des_personnages_vont_a_la_passe_carte(studio):
    racine, video = studio
    appels = []
    D.lancer("Naruto", str(video), personnages="Rock Lee : tenue verte", executer=_faux(appels), reserver=_carte, attendre=True)
    assert "--personnages" not in appels[0][0]
    assert appels[1][0][-2:] == ["--personnages", "Rock Lee : tenue verte"]


@pytest.fixture
def lien(studio, monkeypatch):
    async def _ok(url):
        return None
    monkeypatch.setattr("backend.jarvis.pages._publique", _ok)
    return studio[0]


def _yt(appels, sortie=None, erreur=""):
    def executer(cmd, **kw):
        appels.append(cmd)
        fichier = ""
        if sortie:
            fichier = str(Path(cmd[cmd.index("-o") + 1]).parent / sortie)
            Path(fichier).write_bytes(b"x")
        return subprocess.CompletedProcess(cmd, 0 if sortie else 1, stdout=fichier + "\n", stderr=erreur)
    return executer


def test_une_video_partagee_par_son_adresse_se_range_puis_se_decortique(lien):
    """Audit E13 : un lien vu sur le téléphone passait par Telegram ou une copie à la main."""
    appels, suivis = [], []
    r = D.lancer_depuis_lien("", "https://youtu.be/abc", executer=_yt(appels, "clip.mp4"), suite=suivis.append, attendre=True)
    assert r["projet"] == "References"
    assert Path(suivis[0]) == lien / "Projets" / "References" / "reference" / "clip.mp4"
    assert appels[0][-2:] == ["--", "https://youtu.be/abc"], "une adresse ne devient jamais une option"
    assert D.lister("References") == [], "l'attente s'efface quand l'analyse prend le relais"


def test_une_video_refusee_dit_pourquoi(lien):
    D.lancer_depuis_lien("Bleach", "https://youtu.be/abc", executer=_yt([], erreur="WARNING: x\nERROR: Private video"), suite=print, attendre=True)
    (a,) = D.lister("Bleach")
    assert a["phase"] == "echec" and a["erreur"] == "Private video"


@pytest.mark.parametrize("url", ["http://exemple.org/v", "file:///etc/passwd", "--exec=x", "https://127.0.0.1/v", "https://[::1]/v"])
def test_une_adresse_privee_ou_deguisee_n_atteint_jamais_le_telechargeur(studio, url):
    with pytest.raises(D.DecortiqueurRefuse):
        D.lancer_depuis_lien("Bleach", url, executer=lambda *a, **k: pytest.fail("lancé"))


def test_la_description_passe_par_un_lanceur_que_le_catalogue_sert():
    """Le chemin d'un GGUF écrit dans l'outil avait survécu à la suppression du fichier (2026-12-29) : tout échouait en silence."""
    import importlib.util

    from backend.core.config import load_models_config

    spec = importlib.util.spec_from_file_location("vision_decortiqueur", D.OUTILS / "vision.py")
    vision = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(vision)
    script, fenetre = vision.LANCEURS["description"]
    assert script.is_file()
    servis = [e for e in load_models_config()["llamacpp"].values() if str(e.get("lanceur", "")).endswith(script.name) and e.get("available") is not False]
    assert any(e["context"] == fenetre and e.get("images") for e in servis)
