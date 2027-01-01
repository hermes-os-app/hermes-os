"""B3 (décision de l'opérateur, 2026-11-12) : pour JS/TS, la porte qualité bloque sur `tsc --noEmit` et sur les erreurs
d'eslint, comme sur ruff. Exécutés dans le conteneur jetable de l'audit, jamais sur l'hôte : `tsc` et la configuration
d'eslint viennent de `node_modules`, du code tiers. Sans `node_modules`, rien n'est mesuré et c'est dit : un
« Cannot find module » de dépendances jamais installées ne doit pas renvoyer un travail en réparation."""
from __future__ import annotations

from backend.factory import analyse_statique, atelier

M = atelier._MARQUE


def test_le_script_ne_lance_tsc_et_eslint_que_s_ils_sont_installes(tmp_path):
    (tmp_path / "web").mkdir()
    (tmp_path / "web" / "package.json").write_text("{}")
    (tmp_path / "web" / "tsconfig.json").write_text("{}")
    script = atelier._script_audit(atelier.manifestes(str(tmp_path)), str(tmp_path))
    assert "--noEmit" not in script
    assert f"{M} tsc-absent web" in script
    (tmp_path / "web" / "node_modules" / ".bin").mkdir(parents=True)
    for b in ("tsc", "eslint"):
        (tmp_path / "web" / "node_modules" / ".bin" / b).write_text("")
    (tmp_path / "web" / "eslint.config.js").write_text("export default []")
    script = atelier._script_audit(atelier.manifestes(str(tmp_path)), str(tmp_path))
    assert f"{M} tsc web" in script and "--noEmit" in script
    assert f"{M} eslint web" in script and "--quiet" in script and "--fix" not in script


def test_lire_audit_lit_tsc_et_eslint_avec_le_chemin_depuis_la_racine():
    sortie = (f"{M} tsc web\nsrc/app.ts(12,5): error TS2322: Type 'string' is not assignable to type 'number'.\n"
              f"{M} eslint web\n"
              '[{"filePath":"/workspace/web/src/b.ts","messages":[{"severity":2,"line":3,"ruleId":"no-undef",'
              '"message":"\'x\' is not defined."},{"severity":1,"line":4,"ruleId":"semi","message":"w"}]}]\n'
              f"{M} tsc-absent api\n")
    lu = atelier.lire_audit(sortie)
    assert lu["tsc"] == [{"fichier": "web/src/app.ts", "ligne": 12, "regle": "tsc-TS2322",
                          "message": "Type 'string' is not assignable to type 'number'."}]
    assert lu["eslint"] == [{"fichier": "web/src/b.ts", "ligne": 3, "regle": "eslint-no-undef",
                             "message": "'x' is not defined."}]
    assert lu["non_mesure"] == ["api : tsconfig.json sans node_modules, tsc non lancé"]


def test_une_erreur_tsc_sur_un_fichier_modifie_bloque_et_pas_une_ancienne():
    audit = {"ran": True, "npm": [], "pip": [], "eslint": [],
             "tsc": [{"fichier": "src/neuf.ts", "ligne": 1, "regle": "tsc-TS2322", "message": "m"},
                     {"fichier": "src/ancien.ts", "ligne": 1, "regle": "tsc-TS2322", "message": "m"}]}
    mesure = analyse_statique.avec_dependances({"ran": False}, audit, chemins=["src/neuf.ts"])
    assert [c["fichier"] for c in analyse_statique.bloquants(mesure)] == ["src/neuf.ts"]
