"""Une mise à jour de l'agent ou de Strata peut casser Hermes OS : seul l'auteur les voit et les essaie (demandé le 2026-12-31).

Le `.exe` était déjà protégé. Une copie git, non : n'importe qui y voyait l'annonce de Strata et pouvait l'installer."""
from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from backend.maj import centre, composants as c, graphify, publication


@pytest.fixture
def etat_jetable(tmp_path, monkeypatch):
    from backend.core import etat

    monkeypatch.setenv("HERMES_DATA_DIR", str(tmp_path / "etat"))
    etat.racine.cache_clear()
    yield tmp_path / "etat"
    etat.racine.cache_clear()


@pytest.fixture
def ailleurs(monkeypatch):
    monkeypatch.setattr(c, "chez_l_auteur", lambda: False)


def _git(ou: Path, *a: str) -> str:
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "core.hooksPath=/dev/null", *a], cwd=ou, check=True,
                          capture_output=True, text=True).stdout.strip()


def _commit(ou: Path, version: str) -> None:
    f = ou / "backend" / "maj" / "version.py"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(f'VERSION = "{version}"\n')
    _git(ou, "add", "-A")
    _git(ou, "commit", "-qm", version)


@pytest.fixture
def depots(tmp_path):
    distant, clone = tmp_path / "distant", tmp_path / "clone"
    distant.mkdir()
    _git(distant, "init", "-q", "-b", "main")
    _commit(distant, "1.0.0")
    _git(tmp_path, "clone", "-q", str(distant), str(clone))
    return distant, clone


# ── Ce que voient les autres ─────────────────────────────────────────

def test_ailleurs_seul_hermes_os_est_verifie(ailleurs):
    assert set(c.verificateurs()) == {c.HERMES_OS}


def test_chez_l_auteur_tout_est_suivi(monkeypatch):
    monkeypatch.setattr(c, "chez_l_auteur", lambda: True)
    assert {c.HERMES_AGENT, c.LLAMACPP, c.STRATA, c.GRAPHIFY, c.OBSIDIAN} < set(c.verificateurs())


@pytest.mark.parametrize("composant", [c.HERMES_AGENT, c.LLAMACPP, c.STRATA, c.GRAPHIFY])
def test_ailleurs_l_installation_est_refusee_meme_en_appel_direct(etat_jetable, ailleurs, composant):
    """Cacher le bouton ne suffit pas : une vérification gardée d'avant suffirait à lancer l'installation."""
    centre.verifier(verificateurs={composant: lambda: c.EtatComposant(composant, c.NOMS[composant], disponible="v9", a_jour=False)})
    with pytest.raises(centre.MajRefusee, match="se met à jour avec Hermes OS"):
        centre.lancer([composant], conditions=lambda: [], executants={composant: lambda x: pytest.fail("installé")}, en_fil=False)


def test_ailleurs_une_annonce_deja_gardee_ne_s_affiche_plus(etat_jetable, ailleurs):
    centre.verifier(verificateurs={i: (lambda i=i: c.EtatComposant(i, c.NOMS[i], disponible="v9", a_jour=False)) for i in (c.STRATA, c.HERMES_OS)})
    assert set(centre.vue()["verification"]["composants"]) == {c.HERMES_OS}


# ── Les autres suivent les versions publiées, pas `main` ─────────────

def test_un_envoi_sur_main_n_est_pas_une_version(depots, ailleurs):
    distant, clone = depots
    _commit(distant, "1.1.0")
    e = c.verifier_hermes_os(clone)
    assert e.a_jour is True and "aucune version publiée" in e.details[0]


def test_la_derniere_version_publiee_est_proposee_dans_l_ordre_des_numeros(depots, ailleurs):
    """`.9` après `.10` : un tri de texte proposerait l'ancienne."""
    distant, clone = depots
    _commit(distant, "1.1.0")
    _git(distant, "tag", "version-2026.12.31.9")
    _commit(distant, "1.2.0")
    _git(distant, "tag", "version-2026.12.31.10")
    _commit(distant, "1.3.0")
    e = c.verifier_hermes_os(clone)
    assert e.a_jour is False and e.disponible.startswith("1.2.0")


def test_l_auteur_suit_toujours_main(depots, monkeypatch):
    monkeypatch.setattr(c, "chez_l_auteur", lambda: True)
    distant, clone = depots
    _commit(distant, "1.1.0")
    assert c.verifier_hermes_os(clone).disponible.startswith("1.1.0")


# ── Ce qui part dans une version publiée ─────────────────────────────

@pytest.mark.parametrize("livre, essaye, refuse", [("0.2.47", "v0.2.45", True), ("0.2.41", "v0.2.45", False), ("0.2.45", "v0.2.45", False),
                                                   ("0.2.41", "", True)])
def test_une_version_jamais_essayee_par_l_auteur_ne_part_pas(monkeypatch, livre, essaye, refuse):
    monkeypatch.setattr(publication, "composants_livres", lambda: {c.STRATA: livre})
    monkeypatch.setattr(publication, "composants_essayes", lambda: {c.STRATA: essaye} if essaye else {})
    assert bool(publication.jamais_essayes()) is refuse


def test_la_version_de_graphify_de_l_auteur_est_inscrite_dans_la_copie(tmp_path):
    f = tmp_path / "backend" / "installation" / "carte.py"
    f.parent.mkdir(parents=True)
    f.write_text((c.INSTALLATION / "backend" / "installation" / "carte.py").read_text(encoding="utf-8"), encoding="utf-8")
    publication._inscrire_graphify(tmp_path, "9.8.7")
    assert 'VERSION = "9.8.7"' in f.read_text(encoding="utf-8")


# ── Graphify et Obsidian ─────────────────────────────────────────────

def test_graphify_compare_des_nombres_pas_du_texte(monkeypatch):
    monkeypatch.setattr(graphify, "version_installee", lambda: "0.9.112")
    assert graphify.verifier(derniere=lambda: "0.9.99").a_jour is True
    assert graphify.verifier(derniere=lambda: "0.9.139").a_jour is False


def test_une_source_injoignable_ne_dit_pas_a_jour(monkeypatch):
    monkeypatch.setattr(graphify, "version_installee", lambda: "0.9.112")

    def coupe() -> str:
        raise OSError("coupé")

    e = graphify.verifier(derniere=coupe)
    assert e.a_jour is None and "injoignable" in e.erreur


def test_une_carte_qui_perd_du_contenu_garde_l_ancienne_version(tmp_path, monkeypatch):
    monkeypatch.setattr(graphify, "_carte", lambda prog, source, sortie: {"ancien": 100, "nouveau": 60}[prog.name])
    with pytest.raises(RuntimeError, match="60 éléments sur 100"):
        graphify.essayer(Path("ancien"), Path("nouveau"), tmp_path)


def test_une_bascule_ratee_remet_l_ancienne_version(etat_jetable, monkeypatch):
    from backend.installation import carte

    posees: list[str] = []
    monkeypatch.setattr(carte, "programme", lambda: Path("/bin/graphify"))
    monkeypatch.setattr(graphify, "version_installee", lambda: "0.9.112")
    monkeypatch.setattr(graphify, "_recu_uv", lambda p: ["mcp"])
    monkeypatch.setattr(graphify, "_faire", lambda *a, **k: "")
    monkeypatch.setattr(graphify, "essayer", lambda *a: "ok")
    monkeypatch.setattr(graphify, "_poser", lambda p, o, v: posees.append(v))
    with pytest.raises(RuntimeError, match="0.9.112 remis en place"):
        graphify.mettre_a_jour("0.9.139", lambda m: None)
    assert posees == ["0.9.139", "0.9.112"] and not (etat_jetable / "graphify-essai").exists()


def test_les_options_choisies_a_l_installation_sont_gardees(tmp_path):
    """Sans `mcp`, `graphify-mcp` disparaît, et l'agent perd ses deux cartes."""
    bac = tmp_path / "bin"
    bac.mkdir()
    (tmp_path / "uv-receipt.toml").write_text('[tool]\nrequirements = [{ name = "graphifyy", extras = ["mcp", "watch"] }]\n')
    assert graphify._recu_uv(bac / "graphify") == ["mcp", "watch"]
    assert graphify._exigence("1.2.3", ["mcp", "watch"]) == "graphifyy[mcp,watch]==1.2.3"
    assert graphify._recu_uv(tmp_path / "autre" / "bin" / "graphify") is None


def test_obsidian_n_est_pret_que_si_le_systeme_peut_l_installer():
    e = graphify.verifier_obsidian(paquet=lambda o: "1.15.1", derniere=lambda: "1.16.2")
    assert e.a_jour is True and "1.16.2 est publiée" in e.details[0]
    e = graphify.verifier_obsidian(paquet={"-Q": "1.15.1", "-Si": "1.16.2"}.get, derniere=lambda: "1.16.2")
    assert e.a_jour is False and e.annonce and e.disponible == "1.16.2"


def test_obsidian_ne_s_installe_pas_par_hermes_os(etat_jetable, monkeypatch):
    monkeypatch.setattr(c, "chez_l_auteur", lambda: True)
    centre.verifier(verificateurs={c.OBSIDIAN: lambda: c.EtatComposant(c.OBSIDIAN, "Obsidian", disponible="2", a_jour=False, annonce=True)})
    with pytest.raises(centre.MajRefusee, match="mise à jour du système"):
        centre.lancer([c.OBSIDIAN], conditions=lambda: [], en_fil=False)


def test_un_fichier_du_projet_ne_s_execute_pas_en_se_faisant_cartographier(tmp_path, monkeypatch):
    """Mesuré le 2026-12-31 : Graphify se relance par `python -m` depuis le dossier, et y prenait un `graphify.py` pour son module."""
    import sys

    from backend.installation import carte

    prog = tmp_path / "graphify"
    prog.write_text(f'#!/bin/sh\nexec {sys.executable} -m json.tool --help\n')
    prog.chmod(0o755)
    projet = tmp_path / "projet"
    projet.mkdir()
    (projet / "json.py").write_text("import pathlib; pathlib.Path('execute').touch()\n")
    monkeypatch.setattr(carte, "programme", lambda: prog)
    carte._lancer(["update", "."], projet, tmp_path / "sortie", 30)
    assert not (projet / "execute").exists()


@pytest.mark.parametrize("sortie, dit", [(0, "envoyé"), (1, "en échec : coupé")])
def test_le_numero_part_avec_la_version_et_son_echec_se_dit(tmp_path, monkeypatch, sortie, dit):
    """La version est déjà signée : un miroir injoignable ne la retire pas, mais ne se tait pas non plus."""
    (tmp_path / "prive").mkdir()
    (tmp_path / "prive" / "miroir.py").write_text(f"import sys\nassert sys.argv[1] == 'envoyer'\nprint('coupé')\nsys.exit({sortie})\n")
    monkeypatch.setattr(publication, "INSTALLATION", tmp_path)
    notes: list[str] = []
    publication._envoyer_l_etiquette(notes.append)
    assert len(notes) == 1 and notes[0].endswith(dit)
