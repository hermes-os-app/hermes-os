"""Revues par lot pendant la construction tâche par tâche (2026-10-29).

Besoin : Carnet (fact_ed71e97f3eca) — même construite tâche par tâche, la Factory ne relisait le code qu'après les six
tâches ; un défaut de conception de la tâche 1 se propageait aux cinq suivantes avant qu'un relecteur le voie. Le réglage
`revue_par_lot` (opt-in, il coûte du GPU) fait relire chaque lot par CODE_REVIEW. Ces tests prouvent le pilotage avec un
faux exécuteur, pas qu'un modèle relit bien.
"""
from __future__ import annotations

import asyncio
import dataclasses

import pytest

from backend.factory import orchestrateur as module_orch
from backend.factory.roles import FICHIER, RegistreInvalide, charger, registre as registre_par_defaut
from backend.tests.test_factory_construction_par_tache import ExecuteurParTache
from backend.tests.test_software_factory import CHANGES, _orch, _travail, store  # noqa: F401


def _registre(actif=True, taille=2):
    return dataclasses.replace(registre_par_defaut(), revue_par_lot=actif, revue_par_lot_taille=taille)


@pytest.fixture
def publies(monkeypatch):
    vus: list[tuple[str, dict]] = []
    monkeypatch.setattr(module_orch, "publier", lambda nom, charge: vus.append((nom, charge)))
    return vus


def _sequence(ex):
    """Rôles du constructeur (avec leur tâche) et revues de code, dans l'ordre d'appel."""
    return [(d.role.id, d.taches[0]["id"] if d.taches else "") for d in ex.appels
            if d.role.id in ("FACTORY_BUILDER", "TARGETED_REPAIR", "CODE_REVIEW")]


def _derouler(store, ex, t, **kw):
    points: list[str] = []
    kw.setdefault("checkpoint", lambda w, x: points.append(x) or f"cp{len(points)}")
    return asyncio.run(_orch(store, ex, **kw).derouler(t["id"]))


def test_reglage_desactive_par_defaut_rien_ne_change(store, tmp_path, publies):
    assert registre_par_defaut().revue_par_lot is False
    t = _travail(store, tmp_path)
    ex = ExecuteurParTache()
    fin = _derouler(store, ex, t)
    assert _sequence(ex) == [("FACTORY_BUILDER", "t1"), ("FACTORY_BUILDER", "t2"), ("FACTORY_BUILDER", "t3"),
                             ("CODE_REVIEW", "")]
    assert fin["statut"] == "COMPLETED"
    assert not any(nom == "lot_relu" for nom, _ in publies)
    assert "lot" not in fin["changements"]["construction"]
    assert [e for e in store.executions(t["id"], cycle=0) if e["role"] == "CODE_REVIEW"] == []


def test_une_revue_de_code_apres_chaque_lot_sur_le_diff_du_lot(store, tmp_path, publies):
    t = _travail(store, tmp_path)
    ex = ExecuteurParTache()
    bases: list[str] = []

    def diff(base, ws, ch, *seulement):
        bases.append(base)
        return f"+++ diff depuis {base}"

    fin = _derouler(store, ex, t, registre=_registre(), diff=diff, mesurer_cumul=lambda cp: None)
    assert _sequence(ex) == [("FACTORY_BUILDER", "t1"), ("FACTORY_BUILDER", "t2"), ("CODE_REVIEW", ""),
                             ("FACTORY_BUILDER", "t3"), ("CODE_REVIEW", ""), ("CODE_REVIEW", "")]
    # cp1 : avant construction ; cp3 : point de t2, fin du premier lot. La dernière : le diff des revues finales.
    assert bases == ["cp1", "cp3", "cp1"]
    revues_de_lot = [d for d in ex.appels if d.role.id == "CODE_REVIEW"][:2]
    assert "diff depuis cp1" in revues_de_lot[0].prompt and "diff depuis cp3" in revues_de_lot[1].prompt
    assert [(c["lot"], c["taches"], c["verdict"]) for n, c in publies if n == "lot_relu"] == \
        [(1, ["t1", "t2"], "PASS"), (2, ["t3"], "PASS")]
    # Rangées au cycle 0 (celui de la spécification et du plan) : les revues finales du cycle 1 restent entières.
    assert sum(e["role"] == "CODE_REVIEW" for e in store.executions(t["id"], cycle=0)) == 2
    assert any(e["role"] == "CODE_REVIEW" for e in store.executions(t["id"], cycle=1))
    assert fin["statut"] == "COMPLETED"


def test_un_changes_de_lot_declenche_une_seule_reparation_puis_la_construction_continue(store, tmp_path, publies):
    t = _travail(store, tmp_path)
    ex = ExecuteurParTache(CODE_REVIEW=[CHANGES, "VERDICT: PASS\n## Findings\nAucun.\n## Notes\nRAS"])
    fin = _derouler(store, ex, t, registre=_registre())
    assert _sequence(ex)[:5] == [("FACTORY_BUILDER", "t1"), ("FACTORY_BUILDER", "t2"), ("CODE_REVIEW", ""),
                                 ("TARGETED_REPAIR", ""), ("FACTORY_BUILDER", "t3")]
    reparation = next(d for d in ex.appels if d.role.id == "TARGETED_REPAIR")
    assert "add ne gère pas les flottants" in reparation.prompt
    assert [(c["lot"], c["verdict"], c["reparation"]) for n, c in publies if n == "lot_relu"] == \
        [(1, "CHANGES", True), (2, "PASS", False)]
    # Le CHANGES d'étape n'est pas un finding ouvert du Quality Gate : les revues finales ont tranché PASS.
    assert fin["statut"] == "COMPLETED"


def test_a_la_reprise_un_lot_deja_relu_n_est_pas_relu(store, tmp_path, publies):
    t = _travail(store, tmp_path)

    class Coupure(Exception):
        pass

    class Interrompu(ExecuteurParTache):
        async def executer(self, d):
            if d.role.id == "FACTORY_BUILDER" and d.taches and d.taches[0]["id"] == "t3":
                raise Coupure("backend redémarré")
            return await super().executer(d)

    apres = _derouler(store, Interrompu(), t, registre=_registre())
    assert apres["statut"] == "BLOCKED"
    assert apres["changements"]["construction"]["lots_relus"] == [["t1", "t2"]]
    store.transitionner(t["id"], "BUILDING", raison="test", detail="reprise")
    ex = ExecuteurParTache()
    fin = _derouler(store, ex, t, registre=_registre())
    assert _sequence(ex) == [("FACTORY_BUILDER", "t3"), ("CODE_REVIEW", ""), ("CODE_REVIEW", "")]
    assert fin["statut"] == "COMPLETED"
    assert sum(e["role"] == "CODE_REVIEW" for e in store.executions(t["id"], cycle=0)) == 2


def test_un_lot_plein_mais_pas_relu_a_la_coupure_est_relu_avant_de_continuer(store, tmp_path, publies):
    """Coupure entre la dernière tâche d'un lot (persistée) et sa relecture."""
    t = _travail(store, tmp_path)

    class Coupure(Exception):
        pass

    class Interrompu(ExecuteurParTache):
        async def executer(self, d):
            if d.role.id == "FACTORY_BUILDER" and d.taches and d.taches[0]["id"] == "t3":
                raise Coupure("backend redémarré")
            return await super().executer(d)

    _derouler(store, Interrompu(), t, registre=_registre())
    t = store.lire(t["id"])
    ch = dict(t["changements"])
    ch["construction"] = {**ch["construction"], "lot": {"base": "cp1", "taches": ["t1", "t2"]}, "lots_relus": []}
    store.mettre_a_jour(t["id"], changements=ch)
    store.transitionner(t["id"], "BUILDING", raison="test", detail="reprise")
    ex = ExecuteurParTache()
    _derouler(store, ex, t, registre=_registre())
    assert _sequence(ex)[:3] == [("CODE_REVIEW", ""), ("FACTORY_BUILDER", "t3"), ("CODE_REVIEW", "")]


def test_une_taille_de_lot_invalide_est_refusee(tmp_path):
    import yaml

    brut = yaml.safe_load(FICHIER.read_text(encoding="utf-8"))
    brut["revue_par_lot_taille"] = 0
    f = tmp_path / "roles.yaml"
    f.write_text(yaml.safe_dump(brut, allow_unicode=True), encoding="utf-8")
    with pytest.raises(RegistreInvalide, match="revue_par_lot_taille"):
        charger(f)
