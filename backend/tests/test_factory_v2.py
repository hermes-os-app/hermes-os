"""Factory v2 (2026-10-30) : recettes, plan borné, atelier, échecs classés, arrêt après deux échecs, surveillance.

Incidents : cinq essais de Carnet sans aboutir. Essai 4 (fact_45f0e4fc68b7) : « Initialisation » portait 19 livrables.
Essai 5 (fact_ccb2dfe04b54) : `ImportError: email-validator` — les tests tournaient sur l'hôte avec l'interpréteur de
Hermes OS, et une réparation de 94 min a cherché dans le code une cause d'environnement. Ces tests prouvent le
pilotage avec de faux exécuteurs ; ils ne prouvent pas qu'un modèle construit bien.
"""
from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from backend.factory import atelier, consignes, recettes
from backend.factory.orchestrateur import ResultatRole
from backend.tests.test_factory_construction_par_tache import ExecuteurParTache, _verif
from backend.tests.test_software_factory import _orch, _travail, store  # noqa: F401

CARNET = ("Carnet : gestionnaire de notes multi-utilisateur. API FastAPI + SQLite, authentification JWT, CLI, "
          "tests pytest, front en HTML/CSS.")


# ── recettes ─────────────────────────────────────────────────────────

@pytest.mark.parametrize("titre,demande,attendue", [
    ("Carnet", CARNET, "application_web"),
    ("Site premium", "Un site vitrine premium pour un studio de design, une seule page", "site_statique"),
    ("Convertisseur", "Un script en ligne de commande qui convertit des températures", "script"),
    ("Appli", "Une application Android (APK) de liste de courses", "application_android"),
    ("API seule", "Une API FastAPI de comptage, testée par pytest", "script"),
    ("Bug", "Corrige la division par zéro dans calc.py", "correction"),
    # Premier site de la v2 : « script.js » ne fait pas d'un site un script en ligne de commande.
    ("Site premium", "Un site vitrine d'une page : HTML, CSS et un peu de JavaScript. Fichiers : index.html, style.css, "
                     "script.js, README.md", "site_statique"),
])
def test_la_recette_se_choisit_sur_le_texte_sans_modele(titre, demande, attendue):
    assert recettes.classer(titre, demande).id == attendue


def test_la_grille_de_la_recette_borne_les_revues_sans_jamais_laisser_du_code_sans_relecture():
    script = recettes.RECETTES["script"]
    gardees, hors = recettes.grille(script, ["CODE_REVIEW", "SECURITY_REVIEW", "UI_REVIEW", "UX_REVIEW"])
    assert gardees == ["CODE_REVIEW", "SECURITY_REVIEW"] and hors == ["UI_REVIEW", "UX_REVIEW"]
    site = recettes.RECETTES["site_statique"]
    assert recettes.grille(site, ["CODE_REVIEW", "SECURITY_REVIEW"])[0] == ["CODE_REVIEW"]


# ── plan borné ───────────────────────────────────────────────────────

def _plan(*livrables_par_tache):
    return [{"id": f"t{i}", "titre": f"tâche {i}", "objectif": "o", "depend_de": [f"t{i - 1}"] if i > 1 else [],
             "livrables": [f"f{i}_{k}.py" for k in range(n)], "validation": ""}
            for i, n in enumerate(livrables_par_tache, 1)]


def test_un_plan_dont_une_tache_porte_le_projet_entier_est_refuse():
    """Carnet, essai 4 : 19 livrables dans « Initialisation »."""
    assert "19 livrables" in consignes.defaut_de_plan(_plan(19, 2))
    assert "plus de la moitié" in consignes.defaut_de_plan(_plan(6, 2, 2))
    assert consignes.defaut_de_plan(_plan(3, 3)) == ""
    assert consignes.defaut_de_plan(_plan(4, 4, 4)) == ""


def test_hermes_os_decoupe_lui_meme_un_plan_encore_trop_lourd_en_parties_chainees():
    plan = consignes.decouper_plan(_plan(19, 2))
    assert consignes.defaut_de_plan(plan) == ""
    t1 = [t for t in plan if t["id"] == "t1" or t["id"].startswith("t1-")]
    assert [t["id"] for t in t1][-1] == "t1"  # la dernière partie garde l'id : t2 attend la tâche entière
    assert sum(len(t["livrables"]) for t in t1) == 19
    for avant, apres in zip(t1, t1[1:]):
        assert apres["depend_de"] == [avant["id"]]
    assert next(t for t in plan if t["id"] == "t2")["depend_de"] == ["t1"]


def test_le_planificateur_refait_le_plan_une_fois_avec_la_raison_du_refus(store, tmp_path):
    lourd = ('```json\n{"taches": [{"id": "t1", "titre": "Init", "objectif": "tout", "depend_de": [], "livrables": ['
             + ", ".join(f'"f{i}.py"' for i in range(9)) + '], "validation": ""}, {"id": "t2", "titre": "b", '
             '"objectif": "o", "depend_de": ["t1"], "livrables": ["g.py"], "validation": ""}]}\n```')
    ex = ExecuteurParTache()
    ex.scenario["MISSION_PLANNING"] = [lourd, lourd]
    t = _travail(store, tmp_path, criteres=["a", "b", "c", "d"])
    fin = asyncio.run(_orch(store, ex).derouler(t["id"]))
    plans = [d for d in ex.appels if d.role.id == "MISSION_PLANNING"]
    assert len(plans) == 2 and "refusé par Hermes OS" in plans[1].prompt
    assert consignes.defaut_de_plan(fin["plan"]) == ""  # découpé par Hermes OS au second refus


# ── atelier ──────────────────────────────────────────────────────────

def test_un_paquet_declare_mais_introuvable_est_un_echec_d_environnement(tmp_path):
    """Carnet, essai 5 : `pydantic[email]` déclaré, `email-validator` absent de l'interpréteur qui testait."""
    (tmp_path / "requirements.txt").write_text("fastapi==0.115.0\npydantic[email]==2.9.2\n")
    sortie = "E   ImportError: email-validator is not installed, run `pip install pydantic[email]`"
    assert atelier.classer_echec(sortie, str(tmp_path))[0] == "environnement"


def test_un_module_importe_sans_etre_declare_se_repare_en_le_declarant(tmp_path):
    (tmp_path / "requirements.txt").write_text("fastapi==0.115.0\n")
    classe, explication = atelier.classer_echec("ModuleNotFoundError: No module named 'jwt'", str(tmp_path))
    assert classe == "dependance_non_declaree" and "requirements" in explication


def test_un_module_local_introuvable_reste_un_defaut_de_code(tmp_path):
    (tmp_path / "app").mkdir()
    assert atelier.classer_echec("ModuleNotFoundError: No module named 'app.models'", str(tmp_path))[0] == "code"
    assert atelier.classer_echec("assert 1 == 2", str(tmp_path))[0] == "code"


def test_l_atelier_est_ignore_par_git_et_ne_s_active_qu_a_la_demande(tmp_path):
    assert not atelier.actif(str(tmp_path))
    assert atelier.preparer(str(tmp_path)) == {"statut": "inactif"}
    atelier.initialiser(str(tmp_path))
    assert atelier.actif(str(tmp_path))
    assert (tmp_path / ".hermes/atelier/.gitignore").read_text() == "*\n"


def test_l_empreinte_ne_change_qu_avec_un_manifeste(tmp_path):
    (tmp_path / "backend").mkdir()
    (tmp_path / "backend/requirements.txt").write_text("fastapi==0.115.0\n")
    assert atelier.manifestes(str(tmp_path))["pip"] == ["backend/requirements.txt"]
    avant = atelier.empreinte(str(tmp_path))
    (tmp_path / "app.py").write_text("x = 1\n")
    assert atelier.empreinte(str(tmp_path)) == avant
    (tmp_path / "backend/requirements.txt").write_text("fastapi==0.115.0\nsqlmodel==0.0.22\n")
    assert atelier.empreinte(str(tmp_path)) != avant


def test_les_tests_d_un_workspace_dote_d_un_atelier_ne_tournent_plus_sur_l_hote(tmp_path, monkeypatch):
    from backend.mission import verification

    (tmp_path / "test_x.py").write_text("def test_x():\n    pass\n")
    atelier.initialiser(str(tmp_path))
    vus = []
    monkeypatch.setattr(atelier, "tester", lambda ws, runner, pid=None: vus.append((runner, pid)) or {"ran": True})
    assert verification._verdict_des_tests(str(tmp_path), True, "p1") == {"ran": True}
    assert vus == [("pytest", "p1")]


def test_aucun_test_collecte_n_est_pas_un_echec_meme_via_npm(tmp_path, monkeypatch):
    """Banc des constructeurs (2026-10-30) : un `package.json` dont le script `test` lance pytest, au premier incrément
    (aucun test encore) : `npm test` rendait le code 5 de pytest, lu comme un échec ; deux échecs, travail bloqué."""
    import subprocess

    atelier.initialiser(str(tmp_path))
    monkeypatch.setattr(atelier, "preparer", lambda *a, **k: {"statut": "pret"})
    monkeypatch.setattr(atelier, "_autoriser", lambda *a, **k: None)
    monkeypatch.setattr(atelier, "_docker", lambda: "docker")
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: SimpleNamespace(
        returncode=5, stdout="no tests ran in 0.00s\n", stderr=""))
    r = atelier.tester(str(tmp_path), "npm_test", "p1")
    assert r["ran"] is False and "aucun test" in r["reason"]


# ── l'orchestrateur ──────────────────────────────────────────────────

def test_deux_echecs_sur_le_meme_increment_arretent_le_travail(store, tmp_path, monkeypatch):
    """Avant : la tâche restait en échec et les suivantes se construisaient sur un socle cassé."""
    # Ce test mesure ce blocage-là, pas H2 : les deux stratégies d'avant BLOCKED sont coupées ici
    # (test_les_reprises_sont_bornees_a_deux et test_factory_h2_strategies couvrent H2).
    monkeypatch.setattr("backend.factory.strategies.ESSAIS_MAX", 0)
    t = _travail(store, tmp_path)
    ex = ExecuteurParTache(echecs=[("FACTORY_BUILDER", "t2"), ("TARGETED_REPAIR", "t2")])
    fin = asyncio.run(_orch(store, ex).derouler(t["id"]))
    construites = [(d.role.id, d.taches[0]["id"]) for d in ex.appels if d.taches]
    assert ("FACTORY_BUILDER", "t3") not in construites
    assert fin["statut"] == "BLOCKED" and fin["raison_blocage"] == "increment_en_echec"
    assert fin["changements"]["construction"]["faites"] == ["t1"]  # le déblocage reprend à t2


class ExecuteurCoupe(ExecuteurParTache):
    async def executer(self, d):
        if d.role.id == "FACTORY_BUILDER" and d.taches and d.taches[0]["id"] == "t2":
            self.appels.append(d)
            return ResultatRole(statut="erreur", mission_id="m-coupee",
                                erreur="délai dépassé : FACTORY_BUILDER n'a pas rendu en 30 min")
        return await super().executer(d)


def test_une_construction_coupee_par_le_delai_de_l_increment_passe_a_la_reparation(store, tmp_path):
    """Carnet (fact_964a5dc0666f) : t4 écrivait encore quand ses 30 min ont expiré, et le travail s'est bloqué en
    « service indisponible » avec le fichier à moitié fait sur le disque."""
    t = _travail(store, tmp_path)
    ex = ExecuteurCoupe()
    fin = asyncio.run(_orch(store, ex).derouler(t["id"]))
    reparations = [d for d in ex.appels if d.role.id == "TARGETED_REPAIR" and d.taches[0]["id"] == "t2"]
    assert reparations and "coupée avant d'avoir rendu" in reparations[0].prompt
    assert fin["statut"] != "BLOCKED" or fin["raison_blocage"] != "service_indisponible"
    assert "t2" in fin["changements"]["construction"]["faites"]


class ExecuteurSansEcriture(ExecuteurParTache):
    """t2 : le constructeur a écrit son livrable (`f2.py`, déposé par le test) puis relu sans fin jusqu'à l'arrêt."""

    async def executer(self, d):
        if d.role.id == "FACTORY_BUILDER" and d.taches and d.taches[0]["id"] == "t2":
            self.appels.append(d)
            # La mesure voit le livrable créé avant l'arrêt (Carnet t6-1) : ce n'est pas un rôle qui n'a rien écrit.
            return ResultatRole(statut="bloque", mission_id="m-arretee", raison_blocage="sans_progression",
                                erreur="FACTORY_BUILDER n'a modifié aucun fichier depuis 20 min : arrêté par Hermes OS",
                                verification=_verif("f2.py"))
        return await super().executer(d)


def test_un_constructeur_arrete_sans_ecriture_dont_les_livrables_sont_la_ne_bloque_pas_le_travail(store, tmp_path):
    """Carnet, t5 (fact_964a5dc0666f) : livrables écrits, puis des relectures sans fin ; l'arrêt « sans écriture »
    bloquait le travail alors que rien ne prouvait un défaut. Si un livrable manque, le blocage reste."""
    (tmp_path / "f2.py").write_text("def f2():\n    return 2  # livrable présent et non vide, au-dessus du seuil\n" * 3)
    t = _travail(store, tmp_path)
    ex = ExecuteurSansEcriture()
    fin = asyncio.run(_orch(store, ex).derouler(t["id"]))
    assert "t2" in fin["changements"]["construction"]["faites"] and "t3" in fin["changements"]["construction"]["faites"]
    assert fin["raison_blocage"] != "sans_progression"

    # Livrable absent : ce n'est pas fini, mais pas une panne non plus — la réparation (second essai) reprend
    # l'incrément ; Carnet t6 (rien écrit en 20 min) bloquait le travail au premier arrêt.
    (tmp_path / "f2.py").unlink()
    t2 = _travail(store, tmp_path)
    ex2 = ExecuteurSansEcriture()
    asyncio.run(_orch(store, ex2).derouler(t2["id"]))
    assert [d for d in ex2.appels if d.role.id == "TARGETED_REPAIR" and d.taches[0]["id"] == "t2"]


# ── la porte de fin ──────────────────────────────────────────────────

def test_la_porte_de_fin_exige_des_livrables_presents_a_la_syntaxe_valide_et_des_tests_verts(tmp_path):
    from backend.factory import porte_fin

    assert not porte_fin.controler(str(tmp_path), ["app.py"])["pret"]
    (tmp_path / "app.py").write_text("def f(:\n" + "#" * 100)
    v = porte_fin.controler(str(tmp_path), ["app.py"])
    assert v["pret"] and not v["ok"] and "syntaxe" in v["raison"]
    (tmp_path / "app.py").write_text("def f():\n    return 1\n" + "#" * 100)
    (tmp_path / "test_app.py").write_text("def test_f():\n    assert True\n")
    rouge = lambda ws, runner, pid: {"ran": True, "passed": False, "output": "FAILED test_f"}  # noqa: E731
    vert = lambda ws, runner, pid: {"ran": True, "passed": True, "output": "1 passed"}  # noqa: E731
    assert "tests en échec" in porte_fin.controler(str(tmp_path), ["app.py"], tester=rouge)["raison"]
    assert porte_fin.controler(str(tmp_path), ["app.py"], tester=vert)["ok"]


def test_un_increment_fini_est_conclu_par_hermes_os_sans_attendre_l_agent(tmp_path, monkeypatch):
    """Carnet t5/t6-1 : livrables écrits et tests verts, puis 25 à 40 min de relectures jusqu'à l'arrêt « sans
    écriture ». La porte conclut dès que les livrables sont posés et immobiles."""
    from backend.factory import execution, porte_fin
    from backend.mission import routes as mission_routes

    pauses = []

    async def ecrit_puis_relit(mid, detache=False):
        (tmp_path / "f1.py").write_text("def f1():\n    return 1\n" + "#" * 100)
        await asyncio.sleep(60)  # l'agent relit sans fin

    async def pause(mid):
        pauses.append(mid)

    monkeypatch.setattr(mission_routes, "start_mission", ecrit_puis_relit)
    monkeypatch.setattr(mission_routes, "pause_mission", pause)
    monkeypatch.setattr(execution, "SONDE_S", 0.05)
    monkeypatch.setattr(porte_fin, "STABLE_S", 0.2)
    d = SimpleNamespace(role=SimpleNamespace(id="FACTORY_BUILDER", ecrit=True, revue=False), workspace=str(tmp_path),
                        travail_id="w", projet_id="p", par_tache=True,
                        taches=[{"id": "t1", "livrables": ["f1.py"]}])
    _, res = asyncio.run(execution.ExecuteurParMission()._lancer_sous_surveillance(d, "m1", 30))
    assert res is not None and res.statut == "termine" and "STATUS: READY" in res.sortie
    assert res.verification["created"] == ["f1.py"] and pauses == ["m1"]


def _verif_env():
    return {"verified": True, "measured": True, "created": ["f2.py"], "modified": [], "deleted": [],
            "tests": {"ran": False, "environnement": True, "runner": "pytest",
                      "reason": "atelier non préparé (installation) : No matching distribution"}}


class ExecuteurEnvironnement(ExecuteurParTache):
    async def executer(self, d):
        res = await super().executer(d)
        if d.role.id == "FACTORY_BUILDER" and d.taches and d.taches[0]["id"] == "t2":
            res.verification = _verif_env()
            res.verification["verdict"] = "contredit"
        return res


def test_un_echec_d_environnement_est_regle_par_hermes_os_sans_reparation_de_code(store, tmp_path):
    t = _travail(store, tmp_path)
    ex = ExecuteurEnvironnement()
    preparations = []
    orch = _orch(store, ex, atelier=lambda ws, pid, forcer=False: preparations.append(forcer) or {"statut": "pret"},
                 tester=lambda ws, runner, pid: {"ran": True, "passed": True})
    import backend.factory.orchestrateur as o

    reel = o.controle_de_tache
    o.controle_de_tache = lambda tache, v, q, **kw: "tests en échec" if (v or {}).get("tests", {}).get("environnement") \
        else reel(tache, v, q, **kw)
    try:
        fin = asyncio.run(orch.derouler(t["id"]))
    finally:
        o.controle_de_tache = reel
    assert True in preparations  # réinstallation forcée
    assert not [d for d in ex.appels if d.role.id == "TARGETED_REPAIR"]
    assert fin["statut"] == "COMPLETED"


def test_un_echec_d_environnement_que_hermes_os_ne_regle_pas_arrete_le_travail(store, tmp_path):
    t = _travail(store, tmp_path)
    ex = ExecuteurEnvironnement()
    orch = _orch(store, ex, atelier=lambda ws, pid, forcer=False: {"statut": "pret"} if not forcer else
                 {"statut": "echec", "cause": "installation", "sortie": "No matching distribution"},
                 tester=lambda ws, runner, pid: {"ran": False})
    import backend.factory.orchestrateur as o

    reel = o.controle_de_tache
    o.controle_de_tache = lambda tache, v, q, **kw: "tests en échec" if (v or {}).get("tests", {}).get("environnement") \
        else reel(tache, v, q, **kw)
    try:
        fin = asyncio.run(orch.derouler(t["id"]))
    finally:
        o.controle_de_tache = reel
    assert fin["statut"] == "BLOCKED" and fin["raison_blocage"] == "environnement"
    assert not [d for d in ex.appels if d.role.id == "TARGETED_REPAIR"]


def test_un_atelier_qui_ne_se_prepare_pas_arrete_le_travail_avant_toute_construction(store, tmp_path):
    t = _travail(store, tmp_path)
    ex = ExecuteurParTache()
    fin = asyncio.run(_orch(store, ex, atelier=lambda ws, pid, forcer=False: {
        "statut": "echec", "cause": "proxy_indisponible", "sortie": "proxy"}).derouler(t["id"]))
    assert fin["statut"] == "BLOCKED" and fin["raison_blocage"] == "environnement"
    assert not [d for d in ex.appels if d.role.id == "FACTORY_BUILDER"]


def test_une_revue_hors_de_la_grille_de_la_recette_n_est_pas_lancee(store, tmp_path):
    t = _travail(store, tmp_path, titre="Convertisseur", demande="Un script en ligne de commande, avec une page html d'aide")
    class AvecPage(ExecuteurParTache):
        async def executer(self, d):
            res = await super().executer(d)
            if d.role.id == "FACTORY_BUILDER" and d.taches and d.taches[0]["id"] == "t1":
                res.verification = _verif("aide.html")
            return res

    ex = AvecPage()
    fin = asyncio.run(_orch(store, ex).derouler(t["id"]))
    relues = {d.role.id for d in ex.appels if d.role.revue}
    assert "UI_REVIEW" not in relues and "UX_REVIEW" not in relues
    assert "hors de la grille" in fin["applicabilite"]["UI_REVIEW"]["raison"]


# ── exécution ────────────────────────────────────────────────────────

def test_un_increment_a_trente_minutes_et_une_revue_garde_son_delai():
    from backend.factory import execution

    ecrit = SimpleNamespace(revue=False, ecrit=True)
    assert execution.delai_du_role(SimpleNamespace(role=ecrit, par_tache=True)) == execution.DELAI_INCREMENT_S == 1800
    assert execution.delai_du_role(SimpleNamespace(role=ecrit, par_tache=False)) == execution.DELAI_ROLE_S
    assert execution.delai_du_role(SimpleNamespace(role=SimpleNamespace(revue=True, ecrit=False), par_tache=True)) \
        == execution.DELAI_REVUE_S


def test_la_limite_sans_ecriture_laisse_passer_une_longue_generation():
    """Premier site de la v2 : un appel de génération de 8 min (modèle 27B, ~25 jetons/s) n'écrit aucun fichier pendant
    ce temps ; la limite de 10 min arrêtait un constructeur qui travaillait."""
    from backend.factory import execution

    assert 900 < execution.SANS_ECRITURE_S < execution.DELAI_INCREMENT_S


def test_un_role_qui_n_ecrit_plus_rien_est_arrete(tmp_path, monkeypatch):
    from backend.factory import execution
    from backend.mission import routes as mission_routes

    pauses = []

    async def jamais(mid, detache=False):
        await asyncio.sleep(60)

    async def pause(mid):
        pauses.append(mid)

    monkeypatch.setattr(mission_routes, "start_mission", jamais)
    monkeypatch.setattr(mission_routes, "pause_mission", pause)
    monkeypatch.setattr(execution, "SANS_ECRITURE_S", 0.3)
    monkeypatch.setattr(execution, "SONDE_S", 0.1)
    d = SimpleNamespace(role=SimpleNamespace(id="FACTORY_BUILDER", ecrit=True, revue=False), workspace=str(tmp_path),
                        travail_id="w", par_tache=True)
    lance, arret = asyncio.run(execution.ExecuteurParMission()._lancer_sous_surveillance(d, "m1", 30))
    assert arret is not None and arret.statut == "bloque" and arret.raison_blocage == "sans_progression"
    assert pauses == ["m1"]


def test_un_role_arrete_interrompt_aussi_le_tour_de_l_agent(tmp_path, monkeypatch):
    """Carnet (fact_964a5dc0666f) : la mission mise en pause, le tour d'agent continuait — le constructeur coupé écrivait
    encore pendant la réparation. Seules les sessions de ce travail sont interrompues."""
    from backend.factory import execution
    from backend.mission import routes as mission_routes
    from backend.ral.adapters import sessions_de_mission

    interrompues = []

    class Registre:
        async def sessions_actives(self):
            return [{"cle": "travail:w:FACTORY_BUILDER:m1-task"}, {"cle": "travail:autre:FACTORY_BUILDER:m9-task"}]

        async def interrompre(self, cle):
            interrompues.append(cle)
            return True

    async def jamais(mid, detache=False):
        await asyncio.sleep(60)

    async def pause(mid):
        pass

    monkeypatch.setattr(mission_routes, "start_mission", jamais)
    monkeypatch.setattr(mission_routes, "pause_mission", pause)
    monkeypatch.setattr(sessions_de_mission, "registre", lambda: Registre())
    monkeypatch.setattr(execution, "SANS_ECRITURE_S", 0.3)
    monkeypatch.setattr(execution, "SONDE_S", 0.1)
    d = SimpleNamespace(role=SimpleNamespace(id="FACTORY_BUILDER", ecrit=True, revue=False), workspace=str(tmp_path),
                        travail_id="w", par_tache=True)
    _, arret = asyncio.run(execution.ExecuteurParMission()._lancer_sous_surveillance(d, "m1", 30))
    assert arret is not None
    assert interrompues == ["travail:w:FACTORY_BUILDER:m1-task"]


def test_un_role_qui_ecrit_n_est_pas_arrete(tmp_path, monkeypatch):
    from backend.factory import execution
    from backend.mission import routes as mission_routes

    async def ecrit(mid, detache=False):
        for i in range(6):
            (tmp_path / f"f{i}.py").write_text("x")
            await asyncio.sleep(0.1)
        return {"ok": True}

    monkeypatch.setattr(mission_routes, "start_mission", ecrit)
    monkeypatch.setattr(execution, "SANS_ECRITURE_S", 0.35)
    monkeypatch.setattr(execution, "SONDE_S", 0.05)
    d = SimpleNamespace(role=SimpleNamespace(id="FACTORY_BUILDER", ecrit=True, revue=False), workspace=str(tmp_path),
                        travail_id="w", par_tache=True)
    lance, arret = asyncio.run(execution.ExecuteurParMission()._lancer_sous_surveillance(d, "m1", 30))
    assert arret is None and lance == {"ok": True}


# ── le téléphone ─────────────────────────────────────────────────────

def test_un_travail_arrete_ou_termine_previent_le_telephone():
    from backend.mobile.notifications import _TRADUCTEURS

    f = _TRADUCTEURS["factory.travail.transition"]
    assert f({"vers": "BLOCKED", "titre": "Carnet", "raison": "increment_en_echec", "detail": "t2"})[1] == "Travail arrêté"
    assert f({"vers": "COMPLETED", "titre": "Carnet"})[1] == "Travail terminé"
    assert f({"vers": "BUILDING"}) is None


def test_le_constructeur_sait_que_l_atelier_existe_et_n_est_plus_interdit_de_dependances():
    texte = consignes.consigne("FACTORY_BUILDER")
    assert ".hermes/atelier/venv" in texte and "aucune dépendance (apt, npm, pip)" not in texte
    assert "au plus 6 fichiers" in consignes.consigne("MISSION_PLANNING")


def test_resultat_role_inchange():
    # Garde-fou de forme : la v2 n'ajoute aucun champ au résultat d'un rôle.
    assert set(ResultatRole.__dataclass_fields__) == {"statut", "sortie", "mission_id", "modele", "modele_demande",
                                                      "verification", "erreur", "raison_blocage", "approbation_id"}


# ── corrections après le premier site (2026-10-30) ───────────────────

from backend.factory import porte_qualite, revues  # noqa: E402
from backend.tests.test_software_factory import CHANGES, PASS, VERIF_OK, ExecuteurParRole, FauxExecuteur  # noqa: E402

_UI_FINDING = ("VERDICT: CHANGES\n## Findings\n1. `style.css:121` — le titre de la section passe derrière la barre "
               "fixe : correction : ajouter scroll-margin-top à la section\n## Notes\n")
_ACCORD = []


async def _accord_en_attente(travail, decision):
    _ACCORD.append(decision)
    return "en_attente", "appr_1"


def test_des_reserves_non_bloquantes_apres_les_reprises_vont_a_l_operateur_pas_en_blocage(store, tmp_path):
    """Premier site de la v2 : une remarque d'interface cosmétique a laissé un site présentable en « reprises
    épuisées ». Code et sécurité PASS, vérifié sur disque : l'opérateur reçoit le travail avec ses réserves."""
    _ACCORD.clear()
    t = _travail(store, tmp_path, titre="Application web", demande="API et interface")
    ex = FauxExecuteur({"UI_REVIEW": [_UI_FINDING]})
    ex.verification = {**VERIF_OK, "created": ["src/calc.py", "web/components/bouton.tsx"]}
    fin = asyncio.run(_orch(store, ex, demander_accord=_accord_en_attente).derouler(t["id"]))
    assert fin["statut"] == "WAITING_APPROVAL" and fin["approbation_id"] == "appr_1"
    assert fin["decision"]["origine"] == "reserves_non_bloquantes"
    assert "scroll-margin-top" in fin["decision"]["escalade"][0]


def test_un_changes_de_code_ou_de_securite_reste_bloquant_apres_les_reprises(store, tmp_path):
    t = _travail(store, tmp_path)
    ex = FauxExecuteur({"CODE_REVIEW": [CHANGES]})
    fin = asyncio.run(_orch(store, ex, demander_accord=_accord_en_attente).derouler(t["id"]))
    assert fin["statut"] == "BLOCKED" and fin["raison_blocage"] == "reprises_epuisees"


def test_les_reserves_exigent_une_verification_et_un_point_de_restauration():
    base = dict(verdicts={"CODE_REVIEW": "PASS", "UI_REVIEW": "CHANGES"}, findings={"UI_REVIEW": ["x"]})
    ok = {**VERIF_OK, "created": ["a.html"]}
    assert porte_qualite.reserves(verification=ok, checkpoint="cp1", **base) is not None
    assert porte_qualite.reserves(verification=ok, checkpoint="", **base) is None
    assert porte_qualite.reserves(verification={**ok, "created": []}, checkpoint="cp1", **base) is None
    assert porte_qualite.reserves(verification=ok, checkpoint="cp1", verdicts={"CODE_REVIEW": "CHANGES"},
                                  findings={}) is None


def test_une_reparation_qui_ne_modifie_aucun_fichier_est_rejouee_sans_consommer_de_reprise(store, tmp_path):
    t = _travail(store, tmp_path)
    vide = {**VERIF_OK, "created": [], "modified": []}
    ex = ExecuteurParRole({"CODE_REVIEW": ["VERDICT: CHANGES\n## Findings\n1. src/calc.py:3 — x\n## Notes\n", PASS]},
                          {"TARGETED_REPAIR": vide})
    asyncio.run(_orch(store, ex).derouler(t["id"]))
    reparations = [d for d in ex.appels if d.role.id == "TARGETED_REPAIR"]
    assert len(reparations) >= 2  # la réparation vide est rejouée
    assert "AUCUN fichier" in reparations[1].prompt


def test_des_remarques_precises_se_passent_de_diagnostic(store, tmp_path):
    precis = ["CODE_REVIEW #1 : `style.css:459` — les titres collants masquent le texte : correction : retirer "
              "position: sticky des deux règles"]
    assert revues.findings_precis(precis)
    assert not revues.findings_precis(["le site est moche"])
    assert not revues.findings_precis(["CODE_REVIEW #1 : quelque chose ne va pas dans le code, voir le fichier principal"])
    t = _travail(store, tmp_path)
    ex = FauxExecuteur({"CODE_REVIEW": [
        "VERDICT: CHANGES\n## Findings\n1. `src/calc.py:3` — add ne gère pas les flottants : correction : utiliser "
        "Decimal pour l'addition\n## Notes\n", PASS]})
    asyncio.run(_orch(store, ex).derouler(t["id"]))
    assert "FAILURE_DIAGNOSIS" not in ex.roles()
    assert "FAILURE_DIAGNOSIS" in {e["role"] for e in store.executions(t["id"], cycle=1)}


def test_un_site_garde_le_modele_d_arsenal_de_chaque_revue(store, tmp_path):
    """Réécrit le 2026-11-13 (était « un site est jugé par un seul modèle, celui qui voit », Factory v2 : un chargement
    de moins par cycle). La revue de code ne reçoit aucune image ; sur Saluki elle bouclait (m11, 16/16 au juge caché,
    bloqué en `verdict_invalide`). Décision de l'opérateur : chaque revue suit son modèle d'Arsenal."""
    t = _travail(store, tmp_path, titre="Site vitrine", demande="Un site vitrine : index.html et style.css")
    ex = ExecuteurParRole({}, {"FACTORY_BUILDER": {**VERIF_OK, "created": ["index.html", "style.css"]}})
    asyncio.run(_orch(store, ex).derouler(t["id"]))
    code = next(d for d in ex.appels if d.role.id == "CODE_REVIEW")
    assert code.modele == ""  # aucun modèle imposé : le routeur applique Arsenal
    ex2 = FauxExecuteur()
    t2 = _travail(store, tmp_path, titre="Convertisseur", demande="Un script en ligne de commande")
    asyncio.run(_orch(store, ex2).derouler(t2["id"]))
    assert next(d for d in ex2.appels if d.role.id == "CODE_REVIEW").modele == ""


def test_les_brouillons_ont_leur_dossier_hors_des_livrables():
    assert ".hermes/tmp" in consignes.consigne("FACTORY_BUILDER")
    assert "lignes que la remarque désigne" in consignes.consigne("TARGETED_REPAIR")


def test_une_tache_dont_les_livrables_sont_deja_sur_le_disque_n_est_pas_un_echec(tmp_path):
    """Carnet (fact_964a5dc0666f) : t2 avait écrit `api/auth.py` et `api/user.py`, livrables de t3. Le constructeur de t3
    n'avait rien à écrire ; « aucun fichier modifié » a compté pour deux échecs et arrêté le travail."""
    from backend.factory.orchestrateur import controle_de_tache

    (tmp_path / "api").mkdir()
    (tmp_path / "api/auth.py").write_text("def hash_password(p):\n    return p[::-1]\n" * 6)
    (tmp_path / "api/user.py").write_text("class User:\n    pass\n" * 8)
    tache = {"id": "t3", "livrables": ["api/auth.py", "api/user.py"]}
    rien = {"created": [], "modified": [], "deleted": [], "tests": {"ran": False}}
    assert controle_de_tache(tache, rien, "contredite", workspace=str(tmp_path)) == ""
    # Sans workspace, ou avec un livrable absent, vide ou des tests qui échouent : toujours un échec.
    assert controle_de_tache(tache, rien, "contredite")
    assert controle_de_tache({**tache, "livrables": [*tache["livrables"], "api/notes.py"]}, rien, "contredite",
                             workspace=str(tmp_path))
    (tmp_path / "api/user.py").write_text("x = 1\n")
    assert controle_de_tache(tache, rien, "contredite", workspace=str(tmp_path))  # squelette de 6 octets
    (tmp_path / "api/user.py").write_text("class User:\n    pass\n" * 8)
    echec = {**rien, "tests": {"ran": True, "passed": False, "output": "FAILED", "runner": "pytest", "exit_code": 1}}
    assert controle_de_tache(tache, echec, "contredite", workspace=str(tmp_path))


def test_hermes_os_tranche_chaque_tache_en_increments_de_deux_fichiers(store, tmp_path):
    """Carnet t6 : six fichiers d'un coup, une génération de 20 min, rien d'écrit. Le plan accepté est tranché."""
    from backend.tests.test_factory_construction_par_tache import ExecuteurParTache

    plan = ('```json\n{"taches": [{"id": "t1", "titre": "tests", "objectif": "x", "depend_de": [], '
            '"livrables": ["a.py", "b.py", "c.py"], "validation": "pytest"}]}\n```')
    ex = ExecuteurParTache()
    ex.scenario["MISSION_PLANNING"] = [plan]
    t = _travail(store, tmp_path)
    fin = asyncio.run(_orch(store, ex).derouler(t["id"]))
    assert [(x["id"], x["livrables"]) for x in fin["plan"]] == [("t1-1", ["a.py", "b.py"]), ("t1", ["c.py"])]


def test_la_carte_du_projet_donne_les_signatures_sans_le_contenu(tmp_path):
    """Carnet t6-2 : 20 min à relire en entier une page de 40 ko et une CLI pour écrire deux fichiers de tests."""
    from backend.factory.carte import carte

    (tmp_path / "api").mkdir()
    (tmp_path / "api" / "notes.py").write_text(
        "from fastapi import APIRouter\nrouter = APIRouter()\n\n@router.get('/notes/{nid}')\n"
        "def lire(nid, db):\n    return {'secret': 'contenu'}\n\nclass Note:\n    titre: str\n")
    (tmp_path / "index.html").write_text('<main id="liste"><form id="nouvelle-note"></form></main>')
    c = carte(str(tmp_path), ["t1"])
    assert "GET /notes/{nid} → def lire(nid, db)" in c and "class Note champs: titre" in c
    assert "ids: liste, nouvelle-note" in c and "t1" in c
    assert "secret" not in c


def test_un_piege_connu_reconnu_dans_le_probleme_recoit_son_conseil():
    """Carnet t4 : JSON et Form dans la même route FastAPI, une heure de tâtonnements, l'indice venu de l'opérateur."""
    from backend.factory import pieges

    texte = pieges.enrichir("tests en échec : assert 422 == 201 (POST /notes/import, payload: None)")
    assert "request: Request" in texte
    assert pieges.enrichir("tout va bien") == "tout va bien"


def test_la_chronologie_d_une_intervention_vient_du_journal_de_l_agent(tmp_path):
    """Carnet : où passaient 6 h 20 de rôles ne se lisait qu'à la main dans agent.log."""
    from datetime import datetime

    from backend.factory import chronologie

    j = tmp_path / "agent.log"
    j.write_text(
        "2026-10-30 21:00:00,1 INFO [s] agent.conversation_loop: API call #1: model=m provider=c in=40000 out=500 "
        "total=40500 latency=20.0s cache=1/2\n"
        "2026-10-30 21:00:30,1 INFO agent.conversation_compression: context compression attempt telemetry: "
        '{"attempt_id":"x","aux_call_duration_ms":113095}\n'
        "2026-10-30 21:01:00,1 INFO [s] agent.tool_executor: tool read_file completed (0.2s, 50156 chars)\n"
        "2026-10-30 22:00:00,1 INFO [s] agent.conversation_loop: API call #2: model=m provider=c in=1 out=1 "
        "total=2 latency=1.0s cache=0/1\n")
    t = lambda h: datetime.strptime(f"2026-10-30 {h}", "%Y-%m-%d %H:%M:%S").timestamp()  # noqa: E731
    c = chronologie.du_journal(t("20:59:00"), t("21:30:00"), journal=j)
    assert c["appels"] == 1 and c["jetons_sortie"] == 500 and c["inference_s"] == 20.0
    assert c["compactions"] == 1 and c["compaction_s"] == 113.1 and c["outils"] == 1


def test_un_livrable_valide_efface_est_retabli_depuis_son_point(tmp_path, monkeypatch):
    """Une réparation qui vide un fichier déjà validé ne doit pas laisser le socle amputé (garde de régression)."""
    from backend.checkpoints import checkpoint as cp
    from backend.factory import garde_regression

    (tmp_path / "app.py").write_text("def f():\n    return 1\n", encoding="utf-8")
    monkeypatch.setattr(cp, "contenu_avant", lambda point, chemin: "def f():\n    return 1\n" if (point, chemin) == ("p1", "app.py") else None)
    (tmp_path / "app.py").write_text("", encoding="utf-8")
    plan = [{"id": "t1", "livrables": ["app.py", "absent_du_point.py"]}]
    assert garde_regression.retablir(plan, ["t1"], {"t1": "p1"}, str(tmp_path)) == ["app.py"]
    assert (tmp_path / "app.py").read_text(encoding="utf-8").startswith("def f()")
    # Tâche non validée ou sans point : rien n'est touché.
    (tmp_path / "app.py").write_text("", encoding="utf-8")
    assert garde_regression.retablir(plan, [], {"t1": "p1"}, str(tmp_path)) == []
    assert garde_regression.retablir(plan, ["t1"], {}, str(tmp_path)) == []


def test_lancement_et_references_cassees_sont_vus_sur_le_disque(tmp_path):
    """Tests verts et revues sans objection, page cassée : le README doit lancer un objet qui existe, la page des fichiers présents."""
    from backend.factory import lancement

    (tmp_path / "app").mkdir()
    (tmp_path / "app" / "main.py").write_text("from fastapi import FastAPI\napp = FastAPI()\n", encoding="utf-8")
    (tmp_path / "README.md").write_text("Lancer : `uvicorn app.main:app --reload`\n", encoding="utf-8")
    (tmp_path / "index.html").write_text('<img src="images/a.png"><a href="https://x.fr"><a href="#haut">', encoding="utf-8")
    (tmp_path / "images").mkdir()
    (tmp_path / "images" / "a.png").write_bytes(b"x")
    assert lancement.defauts(str(tmp_path)) == ""
    (tmp_path / "README.md").write_text("`uvicorn app.serveur:app` puis `uvicorn app.main:api`\n", encoding="utf-8")
    (tmp_path / "images" / "a.png").unlink()
    d = lancement.defauts(str(tmp_path))
    assert "app.serveur:app" in d and "ne définit pas `api`" in d and "index.html → images/a.png" in d


def test_un_critere_sans_test_reste_sans_preuve(tmp_path):
    """Le rapport ne déclare jamais un critère satisfait : rattaché à un test, ou « sans preuve trouvée »."""
    from backend.factory import preuves

    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_api.py").write_text(
        "def test_creer_une_tache_sans_titre_rend_422():\n    '''titre obligatoire'''\n    assert True\n", encoding="utf-8")
    r = preuves.rattacher(["Créer une tâche sans titre rend 422 (titre obligatoire)",
                           "README avec installation, lancement et tests"], str(tmp_path), True)
    assert r[0]["etat"] == "lien_probable" and r[0]["tests"] == ["tests/test_api.py::test_creer_une_tache_sans_titre_rend_422"]
    assert r[1]["etat"] == "sans_preuve_trouvee" and r[1]["tests_verts"] is None


def test_une_generation_en_cours_se_distingue_d_un_serveur_muet(monkeypatch):
    """Carnet t6 : 20 min de génération sans fichier écrit. `/slots` dit si le modèle décode encore."""
    import io
    import json as _json

    from backend.factory import vivacite

    def serveur(slots):
        return lambda url, timeout=0: io.StringIO(_json.dumps(slots))

    actif = [{"id": 0, "is_processing": True, "id_task": 7, "next_token": [{"n_decoded": 120}]}]
    monkeypatch.setattr(vivacite.urllib.request, "urlopen", serveur(actif))
    a = vivacite.sonde()
    assert a == (7, 120)
    monkeypatch.setattr(vivacite.urllib.request, "urlopen", serveur(
        [{"id": 0, "is_processing": True, "id_task": 7, "next_token": [{"n_decoded": 400}]}]))
    assert vivacite.avance(a, vivacite.sonde())            # plus de jetons : le modèle produit
    assert not vivacite.avance(a, a)                         # rien de neuf : pas une preuve de vie
    monkeypatch.setattr(vivacite.urllib.request, "urlopen", serveur([{"id": 0, "is_processing": False}]))
    assert vivacite.sonde() is None and not vivacite.avance(a, None)


def test_une_erreur_reparee_devient_une_proposition_activee_par_l_operateur(tmp_path, monkeypatch):
    """La Factory n'apprend que d'une réparation prouvée, ne retient un conseil que sur décision, et le trace dans Obsidian."""
    from backend.core import etat
    from backend.factory import apprentissage, pieges

    monkeypatch.setattr(etat, "racine", lambda: tmp_path / "etat")
    coffre = tmp_path / "coffre"
    (coffre / "Projets" / "Hermes OS").mkdir(parents=True)
    monkeypatch.setenv("HERMES_OBSIDIAN_VAULT", str(coffre))
    pieges.recharger()
    erreur = "FAILED tests/test_api.py::test_x - sqlite3.OperationalError: no such column: done_at (ligne 42)"
    p = apprentissage.noter_reparation("fact_a", "t2", erreur, ["app/db.py"])
    assert p and p["etat"] == "proposee" and "<n>" in p["signature"]
    # Même erreur dans un autre travail, numéro de ligne différent : une seule proposition, deux occurrences.
    p2 = apprentissage.noter_reparation("fact_b", "t1", erreur.replace("42", "77"), ["app/models.py"])
    assert p2["id"] == p["id"] and p2["occurrences"] == 2 and len(apprentissage.propositions()) == 1
    # Tant que l'opérateur n'a pas décidé, rien n'est conseillé.
    assert pieges.conseils(erreur) == [] or all(not i.startswith("appris_") for i, _ in pieges.conseils(erreur))
    with pytest.raises(ValueError):
        apprentissage.activer(p["id"], "court")
    apprentissage.activer(p["id"], "Ajoute la colonne done_at au schéma et recrée la base de test à chaque test.")
    assert any(i == f"appris_{p['id']}" for i, _ in pieges.conseils(erreur))
    note = (coffre / "Projets" / "Hermes OS" / apprentissage.NOTE).read_text(encoding="utf-8")
    assert "Piège activé" in note and "proposé" in note
    pieges.recharger()


def test_m9_attendre_la_carte_ne_consomme_pas_le_delai_du_role(tmp_path, monkeypatch):
    """Banc du 2026-11-07 : le briefing tenait la carte, le constructeur a reçu son premier jeton à 1747 s sur 1800 et a été coupé."""
    from backend.factory import execution
    from backend.mission import routes as mission_routes

    etat = {"attente": True}

    async def attend_puis_rend(mid, detache=False):
        await asyncio.sleep(0.4)
        etat["attente"] = False
        await asyncio.sleep(0.2)
        return {"ok": True}

    monkeypatch.setattr(mission_routes, "start_mission", attend_puis_rend)
    monkeypatch.setattr(execution, "_carte_prise_ailleurs", lambda: etat["attente"])
    monkeypatch.setattr(execution, "SONDE_S", 0.05)
    d = SimpleNamespace(role=SimpleNamespace(id="SPEC_WRITER", ecrit=False, revue=False), workspace=str(tmp_path),
                        travail_id="w", par_tache=False)
    lance, arret = asyncio.run(execution.ExecuteurParMission()._lancer_sous_surveillance(d, "m1", 0.5))
    assert arret is None and lance == {"ok": True}
