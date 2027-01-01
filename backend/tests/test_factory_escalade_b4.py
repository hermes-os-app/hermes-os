"""B4 (Factory v4) : l'escalade « accès et identité » se décide sur le contenu et des noms précis.

Incidents empêchés : `*auth*` prenait `author.py`, `*token*` un `tokenizer.py`, `*session*` une `session_de_jeu.py`, et `*.sh` /
`scripts/*` envoyaient en accord humain un `run.sh` de démonstration ; à l'inverse, un hachage de mot de passe dans
`app/comptes.py` passait sans accord parce que son nom ne disait rien.
"""
from __future__ import annotations

from backend.factory import porte_qualite as pq


def test_les_faux_amis_par_le_nom_n_escaladent_plus():
    assert pq.raisons_escalade(["author.py", "tokenizer.py", "app/session_de_jeu.py", "run.sh", "scripts/outil.py"], "") == []


def test_les_noms_precis_escaladent_toujours():
    r = pq.raisons_escalade(["app/auth.py", ".env", "api/oauth_google.py", "security/regles.py", ".github/workflows/ci.yml"], "")
    assert any(e.startswith("acces_identite") and "app/auth.py" in e and ".env" in e for e in r)
    assert any(e.startswith("deploiement_ci") for e in r)


def test_le_code_d_acces_escalade_quel_que_soit_son_nom(tmp_path):
    (tmp_path / "app").mkdir()
    (tmp_path / "app" / "comptes.py").write_text("from passlib.hash import bcrypt\n\ndef creer(m):\n    return bcrypt.hash(m)\n")
    (tmp_path / "app" / "notes.py").write_text("def lister():\n    return []\n")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_comptes.py").write_text("import bcrypt\n")
    acces = pq.fichiers_acces(str(tmp_path), ["app/comptes.py", "app/notes.py", "tests/test_comptes.py"])
    assert acces == ["app/comptes.py"]
    assert any(e.startswith("acces_identite : app/comptes.py") for e in pq.raisons_escalade(["app/comptes.py"], "", acces))
