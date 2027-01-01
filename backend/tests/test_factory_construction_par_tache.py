"""Construction tâche par tâche (2026-10-28).

Incident : Carnet (fact_ed71e97f3eca) — six tâches dans une seule mission, une seule vérification à la fin. Un
défaut de la première tâche n'apparaissait qu'après les six (~2 h de GPU), et chaque redémarrage du backend
relançait le plan entier. Ces tests prouvent le pilotage avec un faux exécuteur, pas qu'un modèle construit bien.
"""
from __future__ import annotations

import asyncio

from backend.factory.orchestrateur import (ResultatRole, controle_de_tache, livrables_absents, ordre_du_plan)
from backend.tests.test_software_factory import FauxExecuteur, VERIF_OK, _orch, _travail, store  # noqa: F401

PLAN3 = '```json\n{"taches": [' + ", ".join(
    f'{{"id": "t{i}", "titre": "tâche {i}", "objectif": "x", "depend_de": {dep}, "livrables": ["f{i}.py"], "validation": "pytest"}}'
    for i, dep in ((1, "[]"), (2, '["t1"]'), (3, '["t2"]'))) + ']}\n```'


def _verif(fichier, passe=True):
    return {"verified": True, "measured": True, "created": [fichier], "modified": [], "deleted": [],
            "tests": {"ran": True, "passed": passe, "output": "" if passe else "FAILED test_x - assert 1 == 2",
                      "runner": "pytest", "exit_code": 0 if passe else 1}}


class ExecuteurParTache(FauxExecuteur):
    """Rend, pour chaque tâche du constructeur, une vérification qui n'écrit que son livrable."""

    def __init__(self, echecs=(), **kw):
        super().__init__({"MISSION_PLANNING": [PLAN3], **kw})
        self.echecs = list(echecs)

    async def executer(self, d):
        if d.role.id in ("FACTORY_BUILDER", "TARGETED_REPAIR") and len(d.taches) == 1:
            self.appels.append(d)
            tid = d.taches[0]["id"]
            cle = (d.role.id, tid)
            passe = cle not in self.echecs
            if cle in self.echecs:
                self.echecs.remove(cle)
            sortie = "STATUS: READY\n## Résumé\nfait"
            return ResultatRole(statut="termine", sortie=sortie, mission_id=f"m{len(self.appels)}", modele="faux",
                                verification=_verif(f"f{tid[1:]}.py", passe))
        return await super().executer(d)


def test_chaque_tache_est_une_mission_dans_l_ordre_des_dependances_avec_un_point_par_tache(store, tmp_path):
    t = _travail(store, tmp_path)
    ex = ExecuteurParTache()
    points: list[str] = []
    fin = asyncio.run(_orch(store, ex, checkpoint=lambda w, x: points.append(x) or f"cp{len(points)}").derouler(t["id"]))
    construites = [d.taches[0]["id"] for d in ex.appels if d.role.id == "FACTORY_BUILDER"]
    assert construites == ["t1", "t2", "t3"]
    assert all(d.par_tache and d.taches[0]["depend_de"] == [] for d in ex.appels if d.role.id == "FACTORY_BUILDER")
    assert points[1:] == [f"{t['id']}/t1", f"{t['id']}/t2", f"{t['id']}/t3"]  # le premier : avant construction
    assert fin["statut"] == "COMPLETED"
    assert sorted(fin["changements"]["verification"]["created"]) == ["f1.py", "f2.py", "f3.py"]


def test_une_tache_en_echec_est_reparee_tout_de_suite_avec_la_sortie_des_tests(store, tmp_path):
    t = _travail(store, tmp_path)
    ex = ExecuteurParTache(echecs=[("FACTORY_BUILDER", "t2")])
    fin = asyncio.run(_orch(store, ex).derouler(t["id"]))
    roles = [(d.role.id, d.taches[0]["id"]) for d in ex.appels if d.taches]
    assert roles[:4] == [("FACTORY_BUILDER", "t1"), ("FACTORY_BUILDER", "t2"), ("TARGETED_REPAIR", "t2"),
                         ("FACTORY_BUILDER", "t3")]
    reparation = next(d for d in ex.appels if d.role.id == "TARGETED_REPAIR")
    assert "assert 1 == 2" in reparation.prompt
    assert fin["statut"] == "COMPLETED"
    assert fin["changements"]["construction"]["echouees"] == {}


def test_une_construction_interrompue_reprend_a_la_premiere_tache_non_faite(store, tmp_path):
    t = _travail(store, tmp_path)

    class Coupure(Exception):
        pass

    class Interrompu(ExecuteurParTache):
        async def executer(self, d):
            if d.role.id == "FACTORY_BUILDER" and d.taches and d.taches[0]["id"] == "t3":
                raise Coupure("backend redémarré")
            return await super().executer(d)

    premier = Interrompu()
    apres = asyncio.run(_orch(store, premier).derouler(t["id"]))
    assert apres["statut"] == "BLOCKED"
    assert apres["changements"]["construction"]["faites"] == ["t1", "t2"]
    store.transitionner(t["id"], "BUILDING", raison="test", detail="reprise")
    ex = ExecuteurParTache()
    fin = asyncio.run(_orch(store, ex).derouler(t["id"]))
    assert [d.taches[0]["id"] for d in ex.appels if d.role.id == "FACTORY_BUILDER"] == ["t3"]
    assert fin["statut"] == "COMPLETED"


def test_un_livrable_reste_absent_apres_reparation_renvoie_en_reparation(tmp_path):
    (tmp_path / "f1.py").write_text("x")
    echouees = {"t1": {"livrables": ["f1.py"]}, "t2": {"livrables": ["f2.py", "f1.py"]}}
    assert livrables_absents(str(tmp_path), echouees) == ["t2 : f2.py"]


def test_le_controle_d_une_tache_lit_la_mesure_pas_le_recit():
    tache = {"id": "t1", "livrables": ["a.py"]}
    assert controle_de_tache(tache, VERIF_OK, "verifiee") == ""
    rien = {"verified": True, "created": [], "modified": []}
    assert "aucun fichier écrit" in controle_de_tache(tache, rien, "partielle")
    assert controle_de_tache({"id": "t2", "livrables": []}, rien, "partielle") == ""
    assert "Tests (pytest, code 1)" in controle_de_tache(tache, _verif("a.py", passe=False), "contredite")


def test_l_ordre_respecte_les_dependances_et_survit_a_un_cycle():
    plan = [{"id": "b", "depend_de": ["a"]}, {"id": "a", "depend_de": []}, {"id": "c", "depend_de": ["z"]}]
    assert [x["id"] for x in ordre_du_plan(plan)] == ["a", "b", "c"]
    cycle = [{"id": "a", "depend_de": ["b"]}, {"id": "b", "depend_de": ["a"]}]
    assert [x["id"] for x in ordre_du_plan(cycle)] == ["a", "b"]


def test_les_roles_qui_ecrivent_ne_passent_pas_leurs_fichiers_par_tool_call():
    """Carnet, 2026-10-29 : `tests/test_notes.py` envoyé quatre fois dans un `tool_call` imbriqué, JSON illisible
    remplacé par un appel vide, aucun fichier écrit en 8 minutes. La consigne désigne `write_file` et `patch`."""
    from backend.factory.consignes import CONSIGNES

    for role in ("FACTORY_BUILDER", "TARGETED_REPAIR"):
        assert "write_file" in CONSIGNES[role] and "tool_call" in CONSIGNES[role]
    assert "write_file" not in CONSIGNES["CODE_REVIEW"]
