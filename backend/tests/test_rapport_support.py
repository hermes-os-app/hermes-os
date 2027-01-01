"""Le rapport de support quitte la machine : il ne doit rien dire de qui l'envoie (roadmap commerciale, phase 2.7)."""
from __future__ import annotations

import json
import os
import stat

import pytest

from backend import diagnostic as d
from backend import rapport_support as r

#: Une identité inventée, jamais celle de la machine de test.
QUI = {"accueil": "/home/camille", "utilisateur": "camille", "machine": "tour-de-camille", "depot": "/home/camille/hermes"}


def _masque(texte: str) -> str:
    return r.assainir(texte, **QUI)


@pytest.mark.parametrize("brut, attendu", [
    ("absent : /home/camille/.hermes/hermes-agent/cli.py", "absent : ~/.hermes/hermes-agent/cli.py"),
    ("GGUF not found at /home/camille/Clients/Dupont/m.gguf", "GGUF not found at ~/…/m.gguf"),
    ("/home/camille/hermes/packaging/omarchy/install.sh", "<dépôt>/packaging/omarchy/install.sh"),
    ("/mnt/HDD1/Clients/Dupont/film.mp4", "<chemin>/film.mp4"),
    ("/usr/bin/llama-server", "/usr/bin/llama-server"),
    ("écrire à camille@exemple.fr", "écrire à <e-mail>"),
    ("hôte 192.168.1.42, boucle 127.0.0.1", "hôte <ip>, boucle 127.0.0.1"),
    ("tour-de-camille a répondu à camille", "<machine> a répondu à <utilisateur>"),
])
def test_l_identite_et_les_chemins_personnels_sont_masques(brut, attendu):
    assert _masque(brut) == attendu


def test_un_chemin_windows_personnel_est_masque():
    propre = r.assainir(r"introuvable : C:\Users\camille\Clients\Dupont\m.gguf",
                        accueil=r"C:\Users\camille", utilisateur="camille", machine="PC", depot=r"C:\hermes")
    assert "camille" not in propre and "Dupont" not in propre and "m.gguf" in propre


def test_le_nom_d_une_exception_est_compte_pas_son_message():
    journal = ["Traceback (most recent call last):",
               "FileNotFoundError: /home/camille/Clients/Dupont/devis.pdf",
               "backend.execution.task_executor.RuntimeUnavailableError: mission « rupture de contrat »",
               "FileNotFoundError: autre", "INFO: rien d'anormal"]
    assert r.compter_exceptions(journal) == {"FileNotFoundError": 2, "RuntimeUnavailableError": 1}


def test_un_reglage_inconnu_ne_livre_que_sa_presence(tmp_path):
    env = tmp_path / ".env"
    env.write_text("OPENROUTER_API_KEY=sk-or-v1-abcdef0123456789\nHERMES_MOBILE_URL=https://camille.example\n"
                   "LLAMACPP_DEVICE=CUDA0\nVIDE=\n# LLAMACPP_PORT=1\n")
    assert r._configuration([env]) == {"HERMES_MOBILE_URL": "réglé", "LLAMACPP_DEVICE": "CUDA0",
                                       "OPENROUTER_API_KEY": "réglé", "VIDE": "vide"}


def test_un_rapport_qui_contient_encore_un_secret_n_est_pas_ecrit(tmp_path):
    """Le masquage rate ce qu'il ne reconnaît pas : la seconde passe compare aux valeurs exactes de la machine."""
    env = tmp_path / ".env"
    env.write_text("TELEGRAM_TOKEN=valeur-sans-forme-connue\nPIN_SECRET=1234\n")
    secrets = r.secrets_connus([env])
    assert secrets == {"valeur-sans-forme-connue"}, "« 1234 » se retrouverait dans n'importe quel rapport"
    cible = tmp_path / "rapport.json"
    with pytest.raises(ValueError) as erreur:
        r.ecrire({"constats": ["jeton valeur-sans-forme-connue"]}, cible, secrets=secrets)
    assert not cible.exists()
    assert "valeur-sans-forme-connue" not in str(erreur.value)


def test_une_section_cassee_laisse_un_rapport_lisible(tmp_path):
    def casse():
        raise RuntimeError("/home/camille/secret")

    rapport = r.composer([d.Constat("vram", "carte", d.OK, "ok")], sections={"materiel": casse})
    assert rapport["materiel"] == {"illisible": "RuntimeError"}
    fichier = r.ecrire(rapport, tmp_path / "r.json", secrets=())
    assert json.loads(fichier.read_text())["constats"][0]["sujet"] == "carte"
    if os.name != "nt":
        assert stat.S_IMODE(fichier.stat().st_mode) == 0o600


def test_la_commande_de_diagnostic_ecrit_un_seul_fichier(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(d, "diagnostiquer", lambda: [d.Constat("x", "y", d.ECHEC, "r")])
    monkeypatch.setattr(r, "composer", lambda constats: {"constats": len(constats)})
    monkeypatch.setattr(r, "secrets_connus", lambda: set())
    cible = tmp_path / "rapport.json"
    assert d.main(["--rapport", str(cible)]) == 0
    assert json.loads(cible.read_text()) == {"constats": 1} and str(cible) in capsys.readouterr().out
