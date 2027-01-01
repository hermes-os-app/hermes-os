"""B3 (2026-11-14) : ce qu'un outil prouve bloque la livraison, même quand les relecteurs ont dit PASS.

Un site n'a pas de revue de sécurité (hors de sa grille) : un `eval` dans son serveur ou un fichier JavaScript qui ne compile
pas passaient la porte qualité tant qu'aucun modèle ne les relevait.
"""
from __future__ import annotations

import shutil

import pytest

from backend.factory import analyse_statique, atelier, porte_qualite

VERIF = {"verified": True, "measured": True, "created": ["app.py"], "modified": [], "deleted": [],
         "tests": {"ran": True, "passed": True}}
SPEC = "# x\n## Décisions à prendre\nAucune.\n"


def _decider(statique):
    return porte_qualite.decider(verification=VERIF, revues_requises=["CODE_REVIEW"], verdicts={"CODE_REVIEW": "PASS"},
                                 findings_ouverts=[], audit="PASS", checkpoint="c", specification=SPEC,
                                 statique=statique)


def test_un_nom_indefini_releve_par_ruff_renvoie_en_reparation_malgre_les_revues_pass():
    d = _decider({"ran": True, "bugs": [{"fichier": "app.py", "ligne": 3, "regle": "F821", "message": "Undefined name `x`"}],
                  "securite": []})
    assert d.issue == "NEEDS_REPAIR"
    assert "app.py:3 [F821]" in d.raison
    assert not next(c for c in d.conditions if c.nom == "analyse_statique").ok


def test_un_secret_en_dur_reste_une_remarque_pas_un_blocage():
    """`password = "test"` dans un script de démo : S105 remis aux revues, sans boucle de réparations forcées."""
    d = _decider({"ran": True, "bugs": [], "securite": [{"fichier": "app.py", "ligne": 1, "regle": "S105", "message": "x"}]})
    assert d.issue == "COMPLETED"


def test_eval_bloque():
    d = _decider({"ran": True, "bugs": [], "securite": [{"fichier": "app.py", "ligne": 9, "regle": "S307", "message": "eval"}]})
    assert d.issue == "NEEDS_REPAIR"


def test_sans_mesure_la_porte_ne_bloque_pas_mais_le_dit():
    d = _decider({"ran": False, "raison": "aucun fichier Python modifié"})
    assert d.issue == "COMPLETED"
    assert next(c for c in d.conditions if c.nom == "analyse_statique").detail == "non mesurée"


@pytest.mark.skipif(not shutil.which("node"), reason="node absent")
def test_un_javascript_qui_ne_compile_pas_est_un_constat_bloquant(tmp_path):
    (tmp_path / "ok.js").write_text("const a = 1;\n")
    (tmp_path / "ko.js").write_text("function f( {\n  return 1;\n}\n")
    m = analyse_statique.analyser(str(tmp_path), ["ok.js", "ko.js"])
    assert m["ran"] is True
    assert [c["fichier"] for c in analyse_statique.bloquants(m)] == ["ko.js"]


# ── Audit des dépendances ──────────────────────────────────────────────────────────────────────────────────────────


_NPM = ('{"auditReportVersion": 2, "vulnerabilities": {"minimist": {"name": "minimist", "severity": "critical", '
        '"via": [{"title": "Prototype Pollution in minimist"}], "fixAvailable": true}, '
        '"debug": {"name": "debug", "severity": "low", "via": [{"title": "ReDoS"}], "fixAvailable": true}}}')
_PIP = ('{"dependencies": [{"name": "urllib3", "version": "1.24.1", "vulns": [{"id": "PYSEC-2019-132", '
        '"fix_versions": ["1.24.3"]}, {"id": "PYSEC-2019-132", "fix_versions": ["1.24.3"]}]}]}')


def test_lire_audit_decoupe_npm_et_pip_et_dedoublonne():
    sortie = f"@@hermes-audit npm .\n{_NPM}\n@@hermes-audit pip requirements.txt\n{_PIP}\n"
    a = atelier.lire_audit(sortie)
    assert [(x["paquet"], x["severite"]) for x in a["npm"]] == [("minimist", "critical"), ("debug", "low")]
    assert [(x["paquet"], x["avis"], x["correctif"]) for x in a["pip"]] == [("urllib3", "PYSEC-2019-132", "1.24.3")]


def test_une_faille_npm_critique_bloque_une_faible_et_pip_non():
    """Mesuré le 2026-11-14 dans le vrai conteneur : minimist 0.0.8 → critical ; urllib3 1.24.1 → 13 avis sans gravité."""
    audit = {"ran": True, **atelier.lire_audit(f"@@hermes-audit npm .\n{_NPM}\n@@hermes-audit pip r.txt\n{_PIP}\n")}
    m = analyse_statique.avec_dependances({"ran": False}, audit)
    b = analyse_statique.bloquants(m)
    assert [x["regle"] for x in b] == ["npm-audit-critique"]
    assert b[0]["fichier"] == "package.json" and "minimist" in b[0]["message"]
    assert any(x["regle"] == "pip-audit" for x in m["securite"])
    assert _decider(m).issue == "NEEDS_REPAIR"


def test_l_audit_ne_laisse_pas_de_verrou_dans_le_projet():
    """`npm audit` exige un verrou : il est calculé dans une copie, le projet livré n'en reçoit pas un qu'il n'avait pas."""
    script = atelier._script_audit({"npm": ["web/package.json"], "pip": []})
    assert "mktemp -d" in script and 'cd "$t"' in script and "--ignore-scripts" in script


def test_sans_audit_la_mesure_est_inchangee():
    m = {"ran": True, "bugs": [], "securite": []}
    assert analyse_statique.avec_dependances(m, {"ran": False, "raison": "aucun manifeste"}) is m


_S608 = {"fichier": "app/notes.py", "ligne": 106, "regle": "S608",
         "message": "Possible SQL injection vector through string-based query construction"}


def test_v4b5_un_where_assemble_de_placeholders_ne_bloque_pas():
    """Banc v4b5 du 2026-11-15 : un filtre optionnel (`where_sql` fait de fragments fixes et de `?`, valeurs en paramètres)
    déclenchait S608. La porte renvoyait en réparation, le constructeur passait de la f-string à la concaténation, ruff
    signalait toujours : trois constructions jusqu'au délai, sur un faux positif que le relecteur avait lui-même nommé."""
    d = _decider({"ran": True, "bugs": [], "securite": [_S608]})
    assert d.issue == "COMPLETED"


def test_v4b5_les_revues_jugent_un_constat_non_bloquant_au_lieu_de_le_tenir_pour_un_finding():
    """Le même run : le texte remis aux revues disait de tout constat ruff « un finding tant qu'il n'est pas corrigé », et le
    relecteur a rendu CHANGES sur S608 en écrivant que c'était un faux positif. La boucle repassait par lui."""
    texte = analyse_statique.texte({"ran": True, "bugs": [], "securite": [_S608]})
    assert "app/notes.py:106 [S608]" in texte
    assert "finding tant qu'il n'est pas corrigé" not in texte and "À juger" in texte
    bloquant = analyse_statique.texte({"ran": True, "bugs": [], "securite": [{**_S608, "regle": "S307"}]})
    assert "finding tant qu'il n'est pas corrigé" in bloquant
