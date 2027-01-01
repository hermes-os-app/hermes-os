"""Une description de compétence en scalaire YAML replié se lit en entier.

Incident nommé (tour des vues, 2026-09-28) : `description: >` suivi de
lignes indentées — la forme de `omarchy` et `diagnose-crash` — s'affichait
« > » dans la vue Skills.
"""
from backend.skills.registre import _entete


def test_folded_description_is_joined():
    src = "---\nname: omarchy\ndescription: >\n  REQUIRED for desktop\n  customization.\nplatforms: [linux]\n---\n"
    champs = _entete(src)
    assert champs["description"] == "REQUIRED for desktop customization."
    assert champs["platforms"] == "[linux]"


def test_literal_block_keeps_lines():
    assert _entete("---\ndescription: |\n  a\n  b\n---\n")["description"] == "a\nb"


def test_plain_value_unchanged():
    assert _entete('---\nname: "x"\ndescription: fait y\n---\n') == {"name": "x", "description": "fait y"}
