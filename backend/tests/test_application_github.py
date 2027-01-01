"""L'application GitHub pousse à la place de l'opérateur : son nom se lisait sur la page d'activité d'un dépôt public (2027-01-01). Aucun appel réel."""
import importlib.util
import json
import stat
import subprocess
from pathlib import Path

import pytest

DOSSIER = Path(__file__).resolve().parents[2] / "prive"
pytestmark = pytest.mark.skipif(not DOSSIER.is_dir(), reason="la copie publique n'emporte pas prive/")
CLE = "-----BEGIN ESSAI-----\nsecret-de-cle\n-----END ESSAI-----\n"


def _charger(nom):
    spec = importlib.util.spec_from_file_location(f"{nom}_essai", DOSSIER / f"{nom}.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


@pytest.fixture
def app(tmp_path, monkeypatch):
    m = _charger("application_github")
    monkeypatch.setattr(m, "DOSSIER", tmp_path / "application")
    m.appels = []

    def demander(chemin, jeton="", methode="GET", corps=None):
        m.appels.append((methode, chemin))
        return {"id": 7, "slug": "essai", "name": "Essai", "pem": CLE, "client_secret": "secret-client", "owner": {"login": m.proprietaire}}
    m.proprietaire = m.ORGANISATION
    monkeypatch.setattr(m, "_demander", demander)
    return m


def _retour(m):
    m.page()
    return f"https://exemple.invalid/?code=abc123&state={(m.DOSSIER / 'etat').read_text()}"


def test_la_cle_reste_lisible_de_l_operateur_seul_et_ne_s_affiche_pas(app, capsys):
    assert app.main("recevoir", _retour(app)) == 0
    dit = capsys.readouterr()
    assert "secret" not in dit.out + dit.err and "abc123" not in dit.out + dit.err
    assert (app.DOSSIER / "cle.pem").read_text() == CLE and stat.S_IMODE((app.DOSSIER / "cle.pem").stat().st_mode) == 0o600
    assert stat.S_IMODE(app.DOSSIER.stat().st_mode) == 0o700
    assert json.loads((app.DOSSIER / "application.json").read_text()) == {"id": 7, "slug": "essai", "name": "Essai"}


@pytest.mark.parametrize("adresse", ["https://x/?state=s", "https://x/?code=abc&state=un-autre", "https://x/?code=abc"])
def test_une_adresse_qui_ne_vient_pas_de_la_page_n_est_jamais_echangee(app, adresse):
    app.page()
    with pytest.raises(app.Refus):
        app.recevoir(adresse)
    assert not app.appels and not (app.DOSSIER / "cle.pem").exists()


def test_une_adresse_ne_sert_qu_une_fois(app):
    adresse = _retour(app)
    app.recevoir(adresse)
    with pytest.raises(app.Refus):
        app.recevoir(adresse)


def test_une_application_d_un_autre_compte_n_est_pas_gardee(app):
    app.proprietaire = "quelqu-un"
    with pytest.raises(app.Refus):
        app.recevoir(_retour(app))
    assert not (app.DOSSIER / "cle.pem").exists()


def test_le_jeton_passe_par_l_environnement_jamais_par_la_ligne_de_commande(monkeypatch):
    m, vus = _charger("miroir"), []
    monkeypatch.setattr(m, "DEPOT", "https://github.com/hermes-os-app/hermes-os.git")
    import sys
    faux = type(sys)("application_github")
    vrai = _charger("application_github")
    faux.ORGANISATION, faux.Refus, faux.environnement, faux.jeton = vrai.ORGANISATION, vrai.Refus, vrai.environnement, lambda: "jeton-secret"
    monkeypatch.setitem(sys.modules, "application_github", faux)
    monkeypatch.setattr(m.subprocess, "run", lambda args, **k: vus.append((args, k.get("env"))) or subprocess.CompletedProcess(args, 0, "", ""))
    m.ouvrir_acces()
    m._cloner(Path("/nulle-part"))
    args, env = vus[0]
    assert args[1] == "clone" and "jeton" not in " ".join(args) and env["GIT_CONFIG_KEY_1"] == "http.https://github.com/.extraheader"
    assert env["GIT_CONFIG_VALUE_0"] == "", "un trousseau de l'opérateur ne doit pas répondre à la place de l'application"


def test_vers_un_autre_depot_l_application_ne_sert_pas(monkeypatch):
    m = _charger("miroir")
    monkeypatch.setattr(m, "DEPOT", "file:///ailleurs")
    m.ouvrir_acces()
    assert m.ACCES is None
