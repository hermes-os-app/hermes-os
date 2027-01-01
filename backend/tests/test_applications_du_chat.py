"""Blender, LibreOffice et Kdenlive depuis le chat, et le navigateur de l'assistant (2026-12-24).

Un script Blender est du Python écrit par un modèle : ces tests tiennent qu'il ne voit ni le réseau, ni le dossier personnel, ni
l'original du fichier. Les programmes réels sont absents d'une machine de test : le confinement se vérifie sur l'interpréteur système.
"""
from __future__ import annotations

import shutil
from pathlib import Path

import pytest
import yaml

from backend.applications import navigateur, service


@pytest.fixture
def sorties(tmp_path, monkeypatch) -> Path:
    from backend.projects import store
    from backend.security import dossiers_lecture

    d = tmp_path / "sorties"
    d.mkdir()
    monkeypatch.setattr(service, "_sorties", lambda: d)
    monkeypatch.setattr(store, "active_validated_project_roots", lambda: [str(tmp_path / "projet")])
    monkeypatch.setattr(dossiers_lecture, "lister", lambda: [])
    (tmp_path / "projet").mkdir()
    return d


@pytest.mark.skipif(not shutil.which("bwrap") or not Path("/usr/bin/python3").exists(), reason="bubblewrap absent")
def test_un_script_n_atteint_ni_le_reseau_ni_le_dossier_personnel(sorties: Path):
    d = service._dossier_neuf("essai")
    (d / "entree.txt").write_text("copie")
    code = ("import os, pathlib, socket\n"
            f"pathlib.Path('resultat.txt').write_text('ok')\nprint('PERSO', os.path.exists({str(Path.home() / '.ssh')!r}), os.path.exists({str(Path.home() / 'Documents')!r}))\n"
            "try: socket.create_connection(('1.1.1.1', 53), 1); print('OUVERT')\nexcept OSError: print('FERME')\n"
            "try: open('/usr/essai', 'w'); print('ECRIT')\nexcept OSError: print('REFUSE')")
    r = service._lancer("essai", "Essai", ["/usr/bin/python3", "-c", code], d, entrees=frozenset({"entree.txt"}), patience=30)
    assert r["etat"] == "termine", r["journal"]
    assert "PERSO False False" in r["journal"] and "FERME" in r["journal"] and "REFUSE" in r["journal"]
    assert [Path(f).name for f in r["fichiers"]] == ["resultat.txt"]


@pytest.mark.skipif(not shutil.which("bwrap") or not Path("/usr/bin/python3").exists(), reason="bubblewrap absent")
def test_une_erreur_de_script_n_est_jamais_dite_reussie(sorties: Path):
    # Blender rend 0 après une exception Python : c'est la trace qui fait foi.
    d = service._dossier_neuf("essai")
    r = service._lancer("essai", "", ["/usr/bin/python3", "-c", "print('Traceback (most recent call last):')"], d, patience=30)
    assert r["code"] == 0 and r["etat"] == "echoue"


def test_un_fichier_ferme_a_l_assistant_le_reste_ici(sorties: Path, tmp_path: Path):
    ailleurs = tmp_path / "prive.docx"
    ailleurs.write_text("x")
    with pytest.raises(service.ApplicationRefusee, match="n'est pas ouvert"):
        service.convertir(str(ailleurs), "pdf")
    cache = tmp_path / "projet" / ".env"
    cache.write_text("x")
    with pytest.raises(service.ApplicationRefusee, match="caché"):
        service._lisible(str(cache))
    lien = tmp_path / "projet" / "lien.docx"
    lien.symlink_to(ailleurs)
    with pytest.raises(service.ApplicationRefusee, match="n'est pas ouvert"):
        service.convertir(str(lien), "pdf")


def test_une_application_ambigue_ne_s_ouvre_pas(monkeypatch):
    monkeypatch.setattr(service, "lister", lambda *_: [{"id": "a", "nom": "Foot", "fichier": "non"}, {"id": "b", "nom": "Foot Client", "fichier": "non"},
                                                       {"id": "c", "nom": "Foot Server", "fichier": "non"}])
    with pytest.raises(service.ApplicationRefusee, match="plusieurs"):
        service.ouvrir("foo")
    with pytest.raises(service.ApplicationRefusee, match="n'accepte pas de fichier"):
        service.ouvrir("Foot", "/x")
    with pytest.raises(service.ApplicationRefusee, match="aucune application"):
        service.ouvrir("inconnue")


def test_le_navigateur_visible_ne_vaut_que_pour_le_chat(tmp_path: Path, monkeypatch):
    from backend.ral.adapters import lanceur_agent

    monkeypatch.setattr(navigateur, "_fichier", lambda: tmp_path / "navigateur.json")
    monkeypatch.setattr(navigateur, "profil", lambda: tmp_path / "profil")
    source = tmp_path / "source"
    source.mkdir()
    (source / "config.yaml").write_text("browser: {inactivity_timeout: 90}\n")

    def lu(chat: bool) -> dict:
        return yaml.safe_load((Path(lanceur_agent.profil_avec_pythonpath(str(source), chat=chat)) / "config.yaml").read_text())["browser"]

    assert lu(False) == {"inactivity_timeout": 90}
    ferme = {"chromium_args": navigateur.ARGUMENTS}
    assert lu(True) == {"inactivity_timeout": 90, "headed": True, "user_data_dir": str(tmp_path / "profil"), **ferme}
    navigateur.regler(visible=False, garder=False)
    assert lu(True) == {"inactivity_timeout": 90, "headed": False, **ferme}


@pytest.mark.skipif(not shutil.which("bwrap") or not shutil.which("blender"), reason="Blender absent")
def test_un_rendu_dit_ce_que_l_image_montre(sorties: Path):
    """Premier essai réel, 2026-12-24 : « image générée et validée », et la sphère demandée était hors du cadre."""
    base = "s = sphere((0, 0, 1)); couleur(s, (0.1, 0.2, 0.8))\n"
    bon = service.blender(base + "camera((6, -6, 4), s)\nrendre('a.png', 64, 36)")
    assert bon["etat"] == "termine", bon["journal"]
    assert bon["dans_l_image"] == ["Sphere"] and [Path(f).name for f in bon["fichiers"]] == ["a.png"]
    rate = service.blender(base + "camera((6, -6, 4), (20, 20, 4))\nrendre('a.png', 64, 36)")
    assert rate["hors_de_l_image"] == ["Sphere"] and rate["dans_l_image"] == [] and "camera(" in rate["conseil"]
    # L'exemple donné au modèle marche tel quel, et un script raté le lui rend.
    exemple = service.blender(service.EXEMPLE_BLENDER.replace("1280, 720", "64, 36") + "\ncube((3, 0, 1), (1, 2, 3)); cylindre((0, 0, 1), (1, 0, 1), 0.2); texte('Bonjour', (0, 0, 3), (1, 1, 1))")
    assert exemple["etat"] == "termine" and set(exemple["dans_l_image"]) == {"Sphere", "Sol", "Cube"}, exemple["journal"]
    assert service.EXEMPLE_BLENDER in service.blender("bpy.ops.mesh.primitive_sphere_add()")["conseil"]


def test_seul_un_fichier_rendu_s_affiche(sorties: Path):
    d = service._dossier_neuf("essai")
    (d / "a.png").write_bytes(b"x")
    (sorties.parent / "secret.png").write_bytes(b"x")
    assert service.sortie(d.name, "a.png") == d / "a.png"
    for ident, nom in ((d.name, "../../secret.png"), ("..", "secret.png"), (d.name, "absent.png"), (".", d.name)):
        with pytest.raises(service.ApplicationRefusee):
            service.sortie(ident, nom)


def test_la_carte_ne_montre_qu_un_travail_fini():
    from backend.mcp_server import cockpit

    a = cockpit._PAR_NOM["applications.blender"]
    fini = {"id": "x", "titre": "T", "etat": "termine", "fichiers": ["/s/x/scene.blend", "/s/x/a.png"]}
    assert cockpit._carte(a, {}, fini)["fichier"] == "a.png"
    assert cockpit._carte(a, {}, {**fini, "etat": "echoue"}) is None
