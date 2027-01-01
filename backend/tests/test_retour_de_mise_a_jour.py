"""2026-12-31 : le serveur arrêté puis démarré laisse le cockpit éteint (PartOf ne propage que l'arrêt). Le retour en arrière d'une mise à jour
manquée faisait exactement ça quand l'interface n'avait pas changé."""

import subprocess
from types import SimpleNamespace

import pytest

from backend.maj import mise_a_jour
from backend.maj import travailleur_hermes_os as t


def _git(dossier, *args):
    subprocess.run(["git", "-c", "user.name=essai", "-c", "user.email=essai@exemple.invalid", *args], cwd=dossier, check=True, capture_output=True)


@pytest.mark.parametrize("fichier, verbe", [("backend.txt", "start"), ("frontend/package-lock.json", "restart")])
def test_une_mise_a_jour_manquee_rallume_le_cockpit(monkeypatch, tmp_path, fichier, verbe):
    amont, copie = tmp_path / "amont", tmp_path / "copie"
    amont.mkdir()
    _git(amont, "init", "-q", "-b", "main")
    _git(amont, "commit", "-q", "--allow-empty", "-m", "avant")
    _git(tmp_path, "clone", "-q", str(amont), str(copie))
    (amont / fichier).parent.mkdir(exist_ok=True)
    (amont / fichier).write_text("{}")
    _git(amont, "add", ".")
    _git(amont, "commit", "-q", "-m", "après")

    ordres = []

    class Manquee:
        def __init__(self, *, installer, valider, installation):
            self.installer, self.valider = installer, valider

        def appliquer(self, *_, **__):
            self.installer()
            assert not self.valider().sain
            return SimpleNamespace(reussie=False, resume=lambda: "état remis")

    monkeypatch.setattr(mise_a_jour, "MiseAJour", Manquee)
    monkeypatch.setattr(t, "_systemctl", lambda *a: ordres.append(a))
    monkeypatch.setattr(t, "synchroniser", lambda *a: [])
    monkeypatch.setattr(t, "version_au_commit", lambda *a: "1")
    monkeypatch.setattr(t, "attendre_sante", lambda vers="", **k: (not vers, "muet"))
    vrai = subprocess.run
    monkeypatch.setattr(t.subprocess, "run", lambda c, **k: ordres.append(tuple(c[2:])) if c[0] == "systemctl" else vrai(c, **k))

    reussie, _ = t.appliquer("origin/main", copie)

    assert not reussie
    apres_l_arret = ordres[ordres.index(("stop", t.SERVICE_BACKEND)) + 1:]
    assert apres_l_arret == [("restart", t.SERVICE_BACKEND), (verbe, t.SERVICE_FRONTEND)]
