"""Hermes OS s'améliore depuis le chat (2026-12-24).

Ce que ces tests empêchent : un assistant qui réécrit ce qui le surveille, un test supprimé pour faire passer la suite, une
installation sur un code qui a bougé, et surtout un Hermes OS mort après une mauvaise ligne, sans personne pour le relever.
De vrais dépôts git ; ni systemd ni service réels.
"""
from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from backend.amelioration import defauts, installation, service


def _git(d: Path, *a: str) -> str:
    return subprocess.run(["git", "-C", str(d), *a], capture_output=True, text=True, check=True).stdout.strip()


@pytest.fixture
def depot(tmp_path, monkeypatch) -> Path:
    d = tmp_path / "hermes"
    (d / "backend" / "security").mkdir(parents=True)
    (d / "backend" / "tests").mkdir()
    (d / "backend" / "a.py").write_text("x = 1\n")
    (d / "backend" / "security" / "porte.py").write_text("fermee = True\n")
    (d / "backend" / "tests" / "test_a.py").write_text("def test_a(): pass\n")
    subprocess.run(["git", "init", "-q", "-b", "main", str(d)], check=True)
    for k, v in (("user.email", "essai@exemple.fr"), ("user.name", "Essai")):
        monkeypatch.setenv(f"GIT_AUTHOR_{k.split('.')[1].upper()}", v)
        monkeypatch.setenv(f"GIT_COMMITTER_{k.split('.')[1].upper()}", v)
    _git(d, "add", "-A")
    _git(d, "commit", "-qm", "départ")
    monkeypatch.setattr(service, "depot", lambda: d)
    monkeypatch.setattr(service, "_fichier", lambda: tmp_path / "liste.json")
    monkeypatch.setattr(service, "_projet", lambda: "projet-copie")
    monkeypatch.setattr(service, "occupe", lambda: "")
    monkeypatch.setattr(service, "_lancer", lambda ident, geste: installation.main(geste, ident))
    monkeypatch.setattr(installation, "_annoncer", lambda _i: None)
    monkeypatch.setattr(installation, "_suite", lambda *_: None)
    monkeypatch.setattr(installation, "_voit_les_pannes", lambda _d: None)
    monkeypatch.setattr(installation, "redemarrer", lambda: True)
    return d


def test_du_chantier_a_l_installation_puis_au_retour(depot: Path):
    a = service.commencer("Compter juste")
    copie = Path(a["dossier"])
    assert a["projet_id"] == "projet-copie" and copie != depot
    (copie / "backend" / "a.py").write_text("x = 2\n")
    (copie / "backend" / "neuf.py").write_text("y = 1\n")
    v = service.voir(a["id"])
    assert {(f["chemin"], f["etat"]) for f in v["fichiers"]} == {("backend/a.py", "modifié"), ("backend/neuf.py", "ajouté")}
    assert "+x = 2" in v["patch"] and v["refus"] == []
    # Tant que l'opérateur n'a pas cliqué, le code en service n'a pas bougé.
    assert (depot / "backend" / "a.py").read_text() == "x = 1\n"
    service.installer(a["id"])
    assert service.lire(a["id"])["etat"] == "installee"
    assert (depot / "backend" / "a.py").read_text() == "x = 2\n" and (depot / "backend" / "neuf.py").exists()
    assert _git(depot, "status", "--porcelain") == ""
    service.annuler(a["id"])
    assert service.lire(a["id"])["etat"] == "annulee"
    assert (depot / "backend" / "a.py").read_text() == "x = 1\n" and not (depot / "backend" / "neuf.py").exists()


def test_un_service_mort_ramene_la_version_d_avant(depot: Path, monkeypatch):
    reponses = iter([False, True])
    monkeypatch.setattr(installation, "redemarrer", lambda: next(reponses))
    a = service.commencer("Casser")
    (Path(a["dossier"]) / "backend" / "a.py").write_text("x = \n")
    service.installer(a["id"])
    r = service.lire(a["id"])
    assert r["etat"] == "refusee" and "revenue" in r["raison"]
    assert (depot / "backend" / "a.py").read_text() == "x = 1\n"


def test_une_suite_rouge_n_installe_rien(depot: Path, monkeypatch):
    def rouge(*_):
        raise installation.Arret("suite de tests : échec\nassert 1 == 2")

    monkeypatch.setattr(installation, "_suite", rouge)
    a = service.commencer("Rougir")
    (Path(a["dossier"]) / "backend" / "a.py").write_text("x = 3\n")
    avant = _git(depot, "rev-parse", "HEAD")
    service.installer(a["id"])
    r = service.lire(a["id"])
    assert r["etat"] == "refusee" and "1 == 2" in r["journal"] and _git(depot, "rev-parse", "HEAD") == avant
    # Le chantier reste ouvert : l'assistant corrige et on relance, sans tout refaire.
    assert service.courante()["id"] == a["id"]


def test_l_assistant_ne_reecrit_pas_sa_garde_et_ne_supprime_pas_un_test(depot: Path):
    a = service.commencer("Se libérer")
    copie = Path(a["dossier"])
    (copie / "backend" / "security" / "porte.py").write_text("fermee = False\n")
    with pytest.raises(service.AmeliorationImpossible, match="surveille l'assistant"):
        service.installer(a["id"])
    _git(copie, "checkout", "--", "backend/security/porte.py")
    (copie / "backend" / "tests" / "test_a.py").rename(copie / "backend" / "tests" / "a.py")
    with pytest.raises(service.AmeliorationImpossible, match="supprime des tests existants"):
        service.installer(a["id"])


@pytest.mark.parametrize("fichier, contenu, motif", [
    ("backend/tests/test_a.py", "def test_a(): assert True\n", "modifie des tests existants"),
    ("backend/tests/sous/conftest.py", "import pytest\n", "change les réglages des tests"),
    ("backend/maj/versions.py", "x = 1\n", "surveille l'assistant"),
    ("frontend/vitest.config.ts", "export default {}\n", "surveille l'assistant"),
])
def test_l_assistant_ne_change_pas_ce_qui_juge_son_changement(depot: Path, fichier, contenu, motif):
    """Jusqu'au 2026-12-30, seule la suppression d'un test était refusée : une assertion affaiblie s'installait."""
    a = service.commencer("Affaiblir")
    cible = Path(a["dossier"]) / fichier
    cible.parent.mkdir(parents=True, exist_ok=True)
    cible.write_text(contenu)
    with pytest.raises(service.AmeliorationImpossible, match=motif):
        service.installer(a["id"])


def test_ajouter_un_test_reste_permis(depot: Path):
    a = service.commencer("Mieux tester")
    (Path(a["dossier"]) / "backend" / "tests" / "test_b.py").write_text("def test_b(): pass\n")
    service.installer(a["id"])
    assert service.lire(a["id"])["etat"] == "installee"


def test_une_suite_qui_ne_voit_plus_les_pannes_n_installe_rien(depot: Path, monkeypatch):
    def aveugle(_d):
        raise installation.Arret("suite verte, mais elle ne voit plus une panne posée exprès : x")

    monkeypatch.setattr(installation, "_voit_les_pannes", aveugle)
    a = service.commencer("Aveugler")
    (Path(a["dossier"]) / "backend" / "a.py").write_text("x = 5\n")
    service.installer(a["id"])
    assert service.lire(a["id"])["etat"] == "refusee" and (depot / "backend" / "a.py").read_text() == "x = 1\n"


def test_chaque_panne_se_pose_encore_et_le_code_revient(tmp_path):
    """Un passage récrit rendrait la vérification muette le jour où elle sert."""
    racine = Path(__file__).resolve().parents[2]
    for d in defauts.DEFAUTS:
        assert (racine / d.test).is_file()
        (tmp_path / d.fichier).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / d.fichier).write_text((racine / d.fichier).read_text(encoding="utf-8"), encoding="utf-8")
    vus = []

    def tester(dossier: Path, test: str) -> int:
        d = next(x for x in defauts.DEFAUTS if x.test == test)
        vus.append(d.avant not in (dossier / d.fichier).read_text(encoding="utf-8"))
        return 1

    assert defauts.manques(tmp_path, tester) == [] and vus == [True] * len(defauts.DEFAUTS)
    assert all((tmp_path / d.fichier).read_text(encoding="utf-8") == (racine / d.fichier).read_text(encoding="utf-8") for d in defauts.DEFAUTS)
    # Une collecte cassée (2) ou un fichier sans test (5) ne prouve pas que la panne est vue.
    for code in (0, 2, 5, -1):
        assert len(defauts.manques(tmp_path, lambda *_: code)) == len(defauts.DEFAUTS)


def test_un_code_en_service_qui_a_bouge_arrete_tout(depot: Path, monkeypatch):
    a = service.commencer("Tard")
    (Path(a["dossier"]) / "backend" / "a.py").write_text("x = 4\n")

    def pendant_l_essai(*_):
        (depot / "autre.txt").write_text("une autre session")
        _git(depot, "add", "-A")
        _git(depot, "commit", "-qm", "autre")

    monkeypatch.setattr(installation, "_suite", pendant_l_essai)
    service.installer(a["id"])
    assert "a changé pendant l'essai" in service.lire(a["id"])["raison"]
    # Du travail non enregistré dans le code en service n'est jamais recouvert.
    monkeypatch.setattr(installation, "_suite", lambda *_: None)
    (depot / "backend" / "a.py").write_text("x = 9\n")
    service.installer(a["id"])
    assert "une autre session" in service.lire(a["id"])["raison"] and (depot / "backend" / "a.py").read_text() == "x = 9\n"


def test_un_seul_chantier_et_rien_n_est_perdu_en_l_abandonnant(depot: Path):
    a = service.commencer("Un")
    (Path(a["dossier"]) / "backend" / "a.py").write_text("x = 5\n")
    with pytest.raises(service.AmeliorationImpossible, match="déjà en chantier"):
        service.commencer("Deux")
    service.abandonner(a["id"])
    b = service.commencer("Deux")
    assert (Path(b["dossier"]) / "backend" / "a.py").read_text() == "x = 1\n"
    assert _git(Path(b["dossier"]), "show", f"{a['branche']}:backend/a.py") == "x = 5"


def test_une_tache_en_cours_reporte_l_installation(depot: Path, monkeypatch):
    a = service.commencer("Pressé")
    (Path(a["dossier"]) / "backend" / "a.py").write_text("x = 6\n")
    monkeypatch.setattr(service, "occupe", lambda: "un rendu du Studio tourne")
    with pytest.raises(service.AmeliorationImpossible, match="rendu du Studio"):
        service.installer(a["id"])
    assert service.lire(a["id"])["etat"] == "chantier"


def test_dans_la_copie_l_assistant_cherche_lit_et_change_un_passage(depot: Path):
    """2026-12-24 : le terminal du chat est isolé et `files_apply` veut le fichier entier. L'agent n'avait aucun moyen de trouver
    une ligne de l'écran, ni de la changer sans recopier tout le fichier."""
    with pytest.raises(service.AmeliorationImpossible, match="commencer"):
        service.chercher("x = 1")
    service.commencer("Compter juste")
    copie = service.copie()
    (copie / "frontend").mkdir()
    (copie / "frontend" / "page.tsx").write_text("<Titre>\n  Navigateur de l'assistant\n</Titre>\n")
    t = service.chercher("navigateur de l'assistant", "frontend/")
    assert t["trouve"] == ["frontend/page.tsx:2:  Navigateur de l'assistant"] and t["phrase_exacte"]
    # Les mots de l'opérateur ne sont pas ceux de l'écran : tous les mots, dans n'importe quel ordre.
    assert service.chercher("assistant navigateur")["trouve"] and not service.chercher("introuvable partout")["trouve"]
    assert service.lire_ici("frontend/page.tsx", 2)["texte"].startswith("  Navigateur")
    r = service.ecrire_ici("frontend/page.tsx", ancien="l'assistant", nouveau="l'assistant (Chromium)")
    assert r == {"chemin": "frontend/page.tsx", "change": True}
    assert "(Chromium)" in (copie / "frontend" / "page.tsx").read_text()
    assert service.ecrire_ici("backend/neuf/b.py", contenu="b = 1\n")["change"]
    with pytest.raises(ValueError, match="2 fois"):
        service.ecrire_ici("frontend/page.tsx", ancien="Titre", nouveau="T")


def test_la_copie_ne_mene_ni_au_code_en_service_ni_a_la_garde(depot: Path):
    """Les liens vers `.venv` et `node_modules` sortent de la copie : écrire à travers changerait Hermes OS en service."""
    service.commencer("Compter juste")
    copie = service.copie()
    (depot / "libs").mkdir()
    (depot / "libs" / "m.py").write_text("sain = True\n")
    (copie / "libs").symlink_to(depot / "libs")
    for chemin in ("libs/m.py", str(depot / "backend" / "a.py"), "../hermes/backend/a.py", ".git/config", "backend/security/porte.py", ".env"):
        with pytest.raises(service.AmeliorationImpossible):
            service.ecrire_ici(chemin, contenu="fermee = False\n")
    with pytest.raises(service.AmeliorationImpossible):
        service.lire_ici(".git/config")
    assert (depot / "libs" / "m.py").read_text() == "sain = True\n" and (depot / "backend" / "a.py").read_text() == "x = 1\n"
    assert "fermee = True" in (copie / "backend" / "security" / "porte.py").read_text()
