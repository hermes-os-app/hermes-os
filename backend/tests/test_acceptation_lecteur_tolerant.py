"""Le lecteur des tests d'acceptation tolère les variantes réelles de TEST_DESIGNER (Factory v4, décision Q18).

Banc du 2026-10-29 au 11-12 : 13 réponses illisibles, 175 min perdues ; 8 auraient été lues avec ces trois tolérances.
Ce qui reste refusé : un nom hors contrat, un fichier qui ne compile pas."""
from __future__ import annotations

from backend.factory import acceptation

T = "```"
TEST = "def test_add():\n    assert 1 + 1 == 2\n"


def test_le_nom_en_commentaire_de_la_premiere_ligne_est_lu():
    sortie = f"Voici les tests.\n\n{T}python\n# test_t1_add.py\n{TEST}{T}\n"
    lu = acceptation.lire(sortie)
    assert set(lu["fichiers"]) == {"test_t1_add.py"}
    assert any("commentaire" in x for x in lu["tolere"])


def test_le_nom_en_titre_juste_avant_le_code_est_lu():
    sortie = f"### `test_t1_add.py`\n\n{T}python\n{TEST}{T}\n\n**t2_api.test.mjs**\n{T}js\nimport test from 'node:test';\ntest('x', () => {{}});\n{T}\n"
    lu = acceptation.lire(sortie)
    assert set(lu["fichiers"]) == {"test_t1_add.py", "t2_api.test.mjs"}


def test_les_chevrons_sont_retires_et_un_gabarit_ignore():
    sortie = (f"Format attendu :\nFICHIER: <nom>\n{T}python\n...\n{T}\n\n"
              f"FICHIER: <test_t1_add.py>\n{T}python\n{TEST}{T}\n")
    lu = acceptation.lire(sortie)
    assert set(lu["fichiers"]) == {"test_t1_add.py"}
    assert any("gabarit" in x for x in lu["tolere"]) and any("chevrons" in x for x in lu["tolere"])


def test_une_reponse_coupee_perd_son_dernier_test_pas_les_autres():
    sortie = (f"FICHIER: test_t1_add.py\n{T}python\n{TEST}\n\ndef test_sub():\n    assert 2 - 1 == 1\n\n"
              "def test_mul():\n    assert 2 * 3 ==")
    lu = acceptation.lire(sortie)
    contenu = lu["fichiers"]["test_t1_add.py"]
    assert "test_sub" in contenu and "test_mul" not in contenu
    assert any("coupée" in x for x in lu["tolere"])


def test_ce_qui_reste_refuse():
    # Un seul test, coupé : rien à garder.
    try:
        acceptation.lire(f"FICHIER: test_t1_add.py\n{T}python\ndef test_add():\n    assert 1 +")
    except acceptation.TestsIllisibles:
        pass
    else:
        raise AssertionError("un fichier sans aucun test complet a été posé")
    # Un nom hors contrat reste refusé, avec sa raison.
    lu = acceptation.lire_par_fichier(f"FICHIER: helpers.py\n{T}python\nX = 1\n{T}\n")
    assert "helpers.py" in lu["refus"] and not lu["fichiers"]


def test_le_format_canonique_reste_lu_sans_tolerance():
    lu = acceptation.lire(f"FICHIER: test_t1_add.py\n{T}python\n{TEST}{T}\nDEPENDANCES: aucune\n")
    assert set(lu["fichiers"]) == {"test_t1_add.py"} and lu["tolere"] == []


def test_nom_en_commentaire_suivi_d_une_description():
    """`frole_bbc966c61dee` (2026-11-07) : `# conftest.py — fixtures partagées pour les tests d'acceptation`."""
    sortie = f"{T}python\n# test_t1_add.py — addition, cas simples\n{TEST}{T}\n"
    assert set(acceptation.lire(sortie)["fichiers"]) == {"test_t1_add.py"}


def test_la_derniere_version_d_un_fichier_l_emporte_refus_compris():
    """`frole_4c834ae65512` : un brouillon refusé plus haut faisait rejeter la version finale, correcte."""
    sortie = (f"Brouillon :\nFICHIER: test_t1_add.py\n{T}python\ndef test_add(:\n{T}\n\n"
              f"Version finale :\nFICHIER: test_t1_add.py\n{T}python\n{TEST}{T}\n")
    lu = acceptation.lire(sortie)
    assert lu["fichiers"]["test_t1_add.py"] == TEST


def test_un_fichier_recommence_au_milieu_d_une_ligne_garde_sa_reprise():
    """`frole_4c834ae65512` : `client.get("/FICHIER: test_t3.py` puis une nouvelle clôture ouvrante."""
    sortie = (f"FICHIER: test_t3_notes.py\n{T}python\ndef test_a():\n    x = get(\"/FICHIER: test_t3_notes.py\n"
              f"{T}python\n{TEST}{T}\n")
    assert acceptation.lire(sortie)["fichiers"]["test_t3_notes.py"] == TEST


def _js(ligne: str) -> str:
    return "FICHIER: t1_semver.test.mjs\n```javascript\nimport { test } from \"node:test\";\n" + ligne + "\n```\nDEPENDANCES: aucune\n"


def test_un_test_js_impossible_a_reussir_est_refuse_avant_la_construction():
    """fact_2bd0b76f7f6e (2026-12-23) : `-0` attendu et `npm test` lancé depuis un test, une heure de construction perdue."""
    from backend.factory import acceptation

    oppose = acceptation.lire_par_fichier(_js('test("a", () => { assert.equal(ab, -ba, `x`); });'))
    assert "-0" in oppose["refus"]["t1_semver.test.mjs"]
    suite = acceptation.lire_par_fichier(_js('test("a", () => { execFileSync("npm", ["test"], { cwd: RACINE }); });'))
    assert "NODE_TEST_CONTEXT" in suite["refus"]["t1_semver.test.mjs"]


def test_un_test_js_ordinaire_passe():
    from backend.factory import acceptation

    for ligne in ('assert.equal(f(), -1);', 'assert.equal(f(), -Infinity);', 'assert.equal(a - b, 0);',
                  'test("npm test : le script existe", () => { assert.equal(pkg.scripts.test, "node --test"); });',
                  'execFileSync("node", ["src/cli.js", "--test"]);'):
        lu = acceptation.lire_par_fichier(_js(ligne))
        assert lu["refus"] == {}, ligne
