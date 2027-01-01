"""docs/LICENCES.md suit le dépôt : un modèle ou une dépendance ajoutés sans licence relevée se voient ici."""
from __future__ import annotations

import importlib.util
from email.message import Message
from pathlib import Path

import pytest

RACINE = Path(__file__).resolve().parents[2]


def _charger():
    spec = importlib.util.spec_from_file_location("scripts_licences", RACINE / "scripts" / "licences.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


licences = _charger()


def _meta(**champs) -> Message:
    m = Message()
    for cle, valeurs in champs.items():
        for v in valeurs if isinstance(valeurs, list) else [valeurs]:
            m[cle.replace("_", "-")] = v
    return m


def test_chaque_modele_et_chaque_dependance_directe_a_sa_ligne():
    assert licences.manques() == []


def test_un_modele_du_catalogue_sans_licence_relevee_est_signale(tmp_path):
    (tmp_path / "config").mkdir()
    (tmp_path / "frontend").mkdir()
    (tmp_path / "config" / "licences.yaml").write_text("modeles: []\ncomposants: []\n")
    (tmp_path / "config" / "models.yaml").write_text("llamacpp: {nouveau-9b: {}}\nroles: {}\n")
    (tmp_path / "requirements.txt").write_text("# rien\nfastapi==1.0  # le serveur\n")
    (tmp_path / "frontend" / "package.json").write_text('{"dependencies": {"next": "15"}}')
    assert licences.manques(tmp_path) == [
        "modèle sans licence relevée : nouveau-9b (config/licences.yaml)",
        "absent de docs/LICENCES.md : fastapi", "absent de docs/LICENCES.md : next"]


@pytest.mark.parametrize("champs, attendu", [
    ({"License_Expression": "MIT"}, "MIT"),
    ({"License": "Apache 2.0"}, "Apache-2.0"),
    # Le champ libre contient parfois le texte entier de la licence : ce n'est pas un nom.
    ({"License": "Permission is hereby granted\nfree of charge", "Classifier": ["License :: OSI Approved :: MIT License"]}, "MIT"),
    ({"License": "Dual License", "Classifier": ["License :: OSI Approved :: BSD License",
                                               "License :: OSI Approved :: Apache Software License"]}, "BSD ou Apache-2.0"),
    ({}, "non trouvée"),
])
def test_la_licence_vient_des_metadonnees_et_ne_se_devine_pas(champs, attendu):
    assert licences.licence_de(_meta(**champs)) == attendu


@pytest.mark.parametrize("licence, attendu", [
    ("MIT", "oui"), ("GPL-3.0-or-later", "non en licence fermée"), ("AGPL-3.0", "non en licence fermée"),
    ("(MIT OR GPL-3.0)", "oui"), ("LGPL-3.0-or-later", "conditions"), ("non trouvée", "à vérifier"),
    ("Licence maison", "à vérifier")])
def test_ce_qu_une_licence_permet(licence, attendu):
    """piper-tts est passé de MIT à GPL-3.0 entre deux versions : le tableau doit le dire, pas le nom du paquet."""
    assert licences.usage(licence) == attendu
