"""`scripts/maj.py` est le vrai appelant de `MiseAJour` (#18, prérequis A).

## Ce que ce test empêche

`MiseAJour`, `backend/maj/code.py` et `backend/maj/paquet.py` avaient un
moteur testé et aucun appelant hors des tests. Ce fichier vérifie que
`scripts/maj.py` appelle réellement ce moteur — pas une réimplémentation,
pas un moteur parallèle — et que ses erreurs, son mode essai à blanc et
son code de sortie sont explicites.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from backend.maj.mise_a_jour import MiseAJour
from backend.maj.version import ecrire_version_installee
from scripts import maj as maj_cli


@pytest.fixture
def etat(tmp_path, monkeypatch) -> Path:
    monkeypatch.setenv("HERMES_DATA_DIR", str(tmp_path / "etat"))
    import backend.core.etat as module

    module.racine.cache_clear()
    racine = module.racine()
    ecrire_version_installee("1.0.0", racine)
    yield racine
    module.racine.cache_clear()


@pytest.fixture
def paquet(tmp_path) -> Path:
    racine = tmp_path / "paquet-v2"
    (racine / "backend").mkdir(parents=True)
    (racine / "backend" / "app.py").write_text("VERSION 2", encoding="utf-8")
    (racine / "hermes.json").write_text(
        json.dumps({"version": "1.1.0", "racines": ["backend"]}),
        encoding="utf-8")
    return racine


@pytest.fixture
def installation(tmp_path) -> Path:
    """Un arbre de code **isolé**, jamais le vrai dépôt.

    `MiseAJour()` sans `installation=` cible la racine réelle du dépôt —
    c'est le comportement voulu en production, où le script tourne depuis
    l'installation qu'il met à jour. Un test qui appellerait
    `maj_cli.main([..., "--appliquer"])` sans forcer cette racine
    remplacerait le `backend/` de ce dépôt pour de vrai.
    """
    racine = tmp_path / "hermes-installe"
    (racine / "backend").mkdir(parents=True)
    (racine / "backend" / "app.py").write_text("VERSION 1", encoding="utf-8")
    return racine


def test_sans_appliquer_le_moteur_n_est_pas_invoque(etat, paquet, monkeypatch,
                                                     capsys):
    appele = []
    monkeypatch.setattr(MiseAJour, "appliquer",
                        lambda self, *a, **k: appele.append((a, k)))

    code = maj_cli.main(["maj.py", str(paquet)])

    assert code == 0
    assert appele == []
    assert "essai à blanc" in capsys.readouterr().out


def test_appliquer_invoque_reellement_le_moteur(etat, paquet, installation,
                                                monkeypatch):
    """Le point d'entrée appelle `MiseAJour.appliquer` pour de vrai — pas
    une copie de sa logique — et le remplacement de code a réellement
    lieu sur l'arbre isolé."""
    appels = []
    original = MiseAJour.appliquer

    def espion(self, *a, **k):
        appels.append((a, k))
        return original(self, *a, **k)

    class MiseAJourIsolee(MiseAJour):
        def __init__(self, *a, **k):
            k.setdefault("installation", installation)
            k.setdefault("valider", lambda: True)
            super().__init__(*a, **k)

    monkeypatch.setattr(MiseAJourIsolee, "appliquer", espion)
    monkeypatch.setattr(maj_cli, "MiseAJour", MiseAJourIsolee)

    code = maj_cli.main(["maj.py", str(paquet), "--appliquer"])

    assert code == 0
    assert len(appels) == 1
    assert appels[0][0][0] == str(paquet)
    assert (installation / "backend" / "app.py").read_text(
        encoding="utf-8") == "VERSION 2"
    from backend.maj.version import lire_version_installee
    assert lire_version_installee(etat) == "1.1.0"


def test_un_paquet_invalide_ne_touche_pas_au_moteur(etat, tmp_path,
                                                     monkeypatch, capsys):
    appele = []
    monkeypatch.setattr(MiseAJour, "appliquer",
                        lambda self, *a, **k: appele.append((a, k)))

    vide = tmp_path / "pas-un-paquet"
    vide.mkdir()

    code = maj_cli.main(["maj.py", str(vide), "--appliquer"])

    assert code == 2
    assert appele == []
    assert "paquet invalide" in capsys.readouterr().err


def test_un_echec_du_moteur_ressort_dans_le_code_de_sortie(etat, paquet,
                                                            monkeypatch,
                                                            capsys):
    from backend.maj.mise_a_jour import Issue

    ratee = Issue(reussie=False, depuis="1.0.0", vers="1.1.0",
                 raison="échec avant modification : simulé")
    monkeypatch.setattr(MiseAJour, "appliquer",
                        lambda self, *a, **k: ratee)

    code = maj_cli.main(["maj.py", str(paquet), "--appliquer"])

    assert code == 1
    assert "échec" in capsys.readouterr().out


def test_le_paquet_est_un_argument_obligatoire(etat):
    with pytest.raises(SystemExit):
        maj_cli.main(["maj.py"])


def test_aucun_reseau_dans_le_point_d_entree():
    """Même garde que le moteur : le canal de distribution n'existe pas."""
    import ast
    import inspect

    arbre = ast.parse(inspect.getsource(maj_cli))
    noms = {n.module for n in ast.walk(arbre)
            if isinstance(n, ast.ImportFrom) and n.module}
    noms |= {a.name for n in ast.walk(arbre)
             if isinstance(n, ast.Import) for a in n.names}
    interdits = [m for m in noms
                 if any(x in m for x in ("httpx", "requests", "urllib",
                                         "socket"))]
    assert not interdits, interdits
