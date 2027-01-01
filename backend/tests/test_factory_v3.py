"""Factory v3 : profondeur proportionnée, tests écrits avant le code, preuve exécutée. Banc du 2026-11-06."""
from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from backend.factory import acceptation, atelier, consignes, gabarit, modeles, porte_fin, porte_qualite, recettes, revues
from backend.factory.orchestrateur import ResultatRole, _portee
from backend.tests.test_software_factory import FauxExecuteur, VERIF_OK, _orch, _travail, store  # noqa: F401

TESTS = "FICHIER: test_t1_add.py\n```python\nfrom m import add\n\ndef test_add():\n    assert add(1, 2) == 3\n```\nDEPENDANCES: aucune\n"
VERT = {"ran": True, "passed": True, "verts": 1, "rouges": 0, "output": "1 passed"}
ROUGE = {"ran": True, "passed": False, "verts": 0, "rouges": 1, "output": "FAILED test_add - assert 0 == 3"}


def _texte(demande: str, titre: str = "x") -> gabarit.Gabarit:
    return gabarit.classer(titre, demande, recettes.classer(titre, demande))


# ── gabarit ─────────────────────────────────────────────────────────

def test_une_ligne_dans_un_fichier_texte_ne_passe_pas_par_sept_roles():
    """m1_fichier, banc du 2026-11-06 : `VERSION.txt` d'une ligne, 18 min, sept rôles, puis un accord humain."""
    assert _texte("Crée le fichier VERSION.txt à la racine, contenant exactement : 1.0.0").id == "micro"


@pytest.mark.parametrize("demande", ["Crée deploy.sh qui lance le service", "Corrige le bug dans notes.txt et lance les tests",
                                     "Crée le site dans index.html et ajoute readme.md"])
def test_du_code_ne_prend_jamais_le_chemin_direct(demande):
    assert _texte(demande).id != "micro"


def test_un_script_seul_se_passe_de_plan_et_une_api_le_garde():
    assert _texte("Écris un script en ligne de commande qui compte les lignes").sans_plan
    assert not _texte("Construis une API FastAPI avec SQLite et une authentification JWT").sans_plan


# ── lecture des tests ───────────────────────────────────────────────

def test_lecture_des_tests_rendus_par_le_role():
    lu = acceptation.lire(TESTS.replace("aucune", "httpx, pytest-asyncio>=0.23"))
    assert list(lu["fichiers"]) == ["test_t1_add.py"] and lu["dependances"] == ["httpx", "pytest-asyncio>=0.23"]


@pytest.mark.parametrize("sortie", ["rien du tout", "FICHIER: ../evil.py\n```python\nx=1\n```\n",
                                    "FICHIER: test_t1.py\n```python\ndef (:\n```\n", "FICHIER: conftest.py\n```python\nx=1\n```\n"])
def test_une_sortie_hors_contrat_est_une_erreur_nommee_jamais_un_fichier_pose(sortie):
    with pytest.raises(acceptation.TestsIllisibles):
        acceptation.lire(sortie)


def test_aucun_test_est_une_reponse_prevue():
    assert acceptation.lire("AUCUN_TEST: un document")["aucun"] == "un document"


def test_un_test_touche_par_un_role_est_retabli(tmp_path):
    acceptation.poser(str(tmp_path), {"fichiers": {"test_t1.py": "bon\n"}})
    f = tmp_path / acceptation.DOSSIER / "test_t1.py"
    f.write_text("assert True\n")
    assert acceptation.retablir(str(tmp_path), {"test_t1.py": "bon\n"}) == ["test_t1.py"]
    assert f.read_text() == "bon\n"


def test_chaque_tache_ne_joue_que_ses_tests_et_ceux_d_avant():
    fichiers = ["test_t1_a.py", "test_t2_1_b.py", "test_t2_2_c.py", "test_ensemble.py"]
    plan = ["t1", "t2-1", "t2-2"]
    assert acceptation.du_plan(fichiers, ["t1"], plan) == ["test_t1_a.py"]
    assert acceptation.du_plan(fichiers, ["t1", "t2-1"], plan) == ["test_t1_a.py", "test_t2_1_b.py"]
    assert acceptation.du_plan(fichiers, plan, plan) == sorted(fichiers)  # un fichier sans tâche porte sur l'ensemble


def test_le_compte_se_lit_dans_pytest_et_node():
    assert acceptation.compter("3 failed, 12 passed in 0.2s") == (12, 3)
    assert acceptation.compter("# tests 5\n# pass 4\n# fail 1\n") == (4, 1)


def test_les_paquets_des_tests_passent_par_le_manifeste_de_l_atelier(tmp_path):
    acceptation.poser(str(tmp_path), {"fichiers": {}, "dependances": ["httpx"]})
    assert atelier.DEPENDANCES_ACCEPTATION in atelier.manifestes(str(tmp_path))["pip"]


# ── porte de fin ────────────────────────────────────────────────────

def test_la_porte_conclut_sur_les_tests_d_acceptation_sans_livrable_nomme(tmp_path):
    assert porte_fin.controler(str(tmp_path), [], acceptation=lambda: VERT)["ok"]
    verdict = porte_fin.controler(str(tmp_path), [], acceptation=lambda: ROUGE)
    assert verdict["pret"] and not verdict["ok"] and "assert 0 == 3" in verdict["raison"]


# ── parcours ────────────────────────────────────────────────────────

def _spec() -> str:
    return "# Add\n## Contexte\nx\n## Exigences\n1. add\n## Critères d'acceptation\n- add(1,2)=3 — vérifié par : pytest\n## Hors périmètre\n- rien\n## Hypothèses\n- rien\n## Décisions à prendre\nAucune.\n"


def _deroule(store, tmp_path, tester, **kw):  # noqa: F811
    ex = kw.pop("ex", None) or FauxExecuteur({"SPEC_WRITER": [_spec()], "TEST_DESIGNER": [TESTS]})
    t = _travail(store, tmp_path, titre="Script d'addition", demande="Écris un script en ligne de commande add.py qui additionne.")
    return ex, asyncio.run(_orch(store, ex, tester_acceptation=tester, **kw).derouler(t["id"]))


def test_des_tests_verts_tiennent_lieu_d_audit_et_d_accord(store, tmp_path):
    ex, fin = _deroule(store, tmp_path, lambda *a: VERT)
    assert "EVIDENCE_AUDIT" not in ex.roles() and "MISSION_PLANNING" not in ex.roles()
    assert fin["statut"] == "COMPLETED", fin["decision"]
    assert ex.roles().index("TEST_DESIGNER") < ex.roles().index("FACTORY_BUILDER")  # avant le code
    assert (tmp_path / acceptation.DOSSIER / "test_t1_add.py").is_file()


def test_les_tests_vont_dans_le_prompt_du_constructeur(store, tmp_path):
    ex, _ = _deroule(store, tmp_path, lambda *a: VERT)
    constructeur = next(d for d in ex.appels if d.role.id == "FACTORY_BUILDER")
    assert "assert add(1, 2) == 3" in constructeur.prompt and constructeur.acceptation == ["test_t1_add.py"]


def test_un_test_rouge_part_en_reparation_avec_sa_sortie_sans_diagnostic(store, tmp_path):
    mesures = [ROUGE, VERT, VERT]
    ex, fin = _deroule(store, tmp_path, lambda *a: mesures.pop(0) if len(mesures) > 1 else mesures[0])
    reparation = next(d for d in ex.appels if d.role.id == "TARGETED_REPAIR")
    assert "assert 0 == 3" in reparation.prompt
    assert "FAILURE_DIAGNOSIS" not in ex.roles() and fin["statut"] == "COMPLETED"


def test_un_increment_sans_aucun_test_vert_arrete_le_travail(store, tmp_path, monkeypatch):
    # Ce test mesure ce blocage-là, pas H2 : les deux stratégies d'avant BLOCKED sont coupées ici
    # (test_les_reprises_sont_bornees_a_deux et test_factory_h2_strategies couvrent H2).
    monkeypatch.setattr("backend.factory.strategies.ESSAIS_MAX", 0)
    ex, fin = _deroule(store, tmp_path, lambda *a: ROUGE)
    assert ex.roles().count("TARGETED_REPAIR") == 3
    assert fin["statut"] == "BLOCKED" and fin["raison_blocage"] == "increment_en_echec"


def test_une_revue_muette_sur_un_travail_prouve_devient_une_reserve(store, tmp_path):
    """Site Hermes OS, 2026-11-01 : quatre revues de 26 min sans verdict, travail arrêté, livrable fait."""
    ex = FauxExecuteur({"SPEC_WRITER": [_spec()], "TEST_DESIGNER": [TESTS], "CODE_REVIEW": ["je vérifie…"]})
    async def accord(t, d):
        return "en_attente", "a1"

    ex, fin = _deroule(store, tmp_path, lambda *a: VERT, ex=ex, demander_accord=accord)
    assert ex.roles().count("CODE_REVIEW") == 2  # second essai d'abord
    assert fin["statut"] == "WAITING_APPROVAL" and "CODE_REVIEW" in " ".join(fin["decision"]["escalade"]), (fin["raison_blocage"], fin["detail_blocage"])


def test_sans_tests_une_revue_muette_bloque_toujours(store, tmp_path):
    ex = FauxExecuteur({"SPEC_WRITER": [_spec()], "CODE_REVIEW": ["je vérifie…"], "SECURITY_REVIEW": ["VERDICT: PASS"]})
    t = _travail(store, tmp_path)
    fin = asyncio.run(_orch(store, ex).derouler(t["id"]))
    assert fin["statut"] == "BLOCKED" and fin["raison_blocage"] == "verdict_invalide"


def test_la_preuve_ne_couvre_jamais_une_verification_contredite():
    d = porte_qualite.decider(verification={"created": ["a.py"], "tests": {"ran": True, "passed": False}}, revues_requises=[],
                              verdicts={}, findings_ouverts=[], audit="PASS", checkpoint="cp", specification="", prouve=True)
    assert d.issue == "NEEDS_REPAIR"


def test_le_gabarit_direct_ecrit_sans_specification_ni_revue(store, tmp_path):
    ex = FauxExecuteur()
    ex.verification = {"verified": True, "measured": True, "created": ["VERSION.txt"], "modified": [], "deleted": []}
    t = _travail(store, tmp_path, titre="Note de version", demande="Crée le fichier VERSION.txt contenant 1.0.0")
    fin = asyncio.run(_orch(store, ex).derouler(t["id"]))
    assert ex.roles() == ["FACTORY_BUILDER"]
    assert fin["statut"] == "COMPLETED", fin["decision"]


def test_le_gabarit_direct_retrouve_les_revues_si_du_code_a_ete_ecrit(store, tmp_path):
    ex = FauxExecuteur()
    ex.verification = {"verified": True, "measured": True, "created": ["VERSION.txt", "deploy.py"], "modified": [], "deleted": []}
    t = _travail(store, tmp_path, titre="Note de version", demande="Crée le fichier VERSION.txt contenant 1.0.0")
    asyncio.run(_orch(store, ex).derouler(t["id"]))
    assert "CODE_REVIEW" in ex.roles() and "EVIDENCE_AUDIT" in ex.roles()


def test_le_cadrage_partage_une_session_et_la_reparation_celle_du_constructeur():
    assert len({_portee("t", r) for r in ("SPEC_WRITER", "MISSION_PLANNING", "TEST_DESIGNER")}) == 1
    assert _portee("t", "TARGETED_REPAIR") == _portee("t", "FACTORY_BUILDER")


def test_la_revue_de_securite_se_decide_sur_le_code_modifie(tmp_path):
    (tmp_path / "a.py").write_text("print(sum(map(int, open(0))))\n")
    (tmp_path / "b.py").write_text("import subprocess\nsubprocess.run(cmd, shell=True)\n")
    assert not revues.sensible(str(tmp_path), ["a.py", "README.md"])
    assert revues.sensible(str(tmp_path), ["a.py", "b.py"])
    assert revues.sensible(str(tmp_path), ["absent.py"])  # illisible : le doute garde la revue


def test_un_defaut_mesure_dans_le_navigateur_part_en_reparation_sans_revue(store, tmp_path):
    """Aube, Tiel-Coder (2026-10-31) : bandeau fixe en colonne pleine hauteur, invisible de trois revues."""
    ex = FauxExecuteur({"SPEC_WRITER": [_spec()]})
    ex.verification = {**VERIF_OK, "created": ["index.html"]}
    t = _travail(store, tmp_path, titre="Site vitrine", demande="Crée un site vitrine statique, une page html.")
    mesures = [["index.html (mobile, 390 px) : défilement horizontal, contenu large de 512 px"], []]
    asyncio.run(_orch(store, ex, mesurer_rendu=lambda *a: mesures.pop(0)).derouler(t["id"]))
    repare = next(d for d in ex.appels if d.role.id == "TARGETED_REPAIR")
    assert "défilement horizontal" in repare.prompt
    assert ex.roles().index("TARGETED_REPAIR") < ex.roles().index("UI_REVIEW")


def test_les_defauts_de_rendu_ne_retiennent_que_ce_qui_est_certain():
    from backend.factory import lancement

    m = {"page": "i.html", "vue": "mobile", "largeur": 390, "debordement_horizontal": True, "largeur_contenu": 500, "h1": 2,
         "viewport": True, "contrastes_faibles": 9}
    d = lancement.defauts_de_rendu([m])
    assert len(d) == 2 and "défilement" in d[0] and "h1" in d[1]


REFUS_RAM = ResultatRole(statut="bloque", raison_blocage="ressource", mission_id="m-refus",
                         erreur="not executed: RAM insuffisante pour 'tiel-coder-35b-a3b-mtp'")


def test_m6_un_refus_de_ram_change_de_modele_sans_arreter_le_travail(store, tmp_path):
    """Banc du 2026-11-06 : 41 minutes jetées en BLOCKED pour 0,3 Gio de marge manquant, un 27B tenait sur la carte.

    Le refus nomme Tiel (`modele_demande`) : depuis le 2026-11-27, le défaut du rôle suit Arsenal (Gyro), dont le premier
    repli est justement Tiel (décision Q10) ; c'est le refus de Tiel qui doit mener au modèle tout sur la carte."""
    import dataclasses

    refus = dataclasses.replace(REFUS_RAM, modele_demande="tiel-coder-35b-a3b-mtp")
    ex = FauxExecuteur({"SPEC_WRITER": [_spec()], "TEST_DESIGNER": [TESTS],
                        "FACTORY_BUILDER": [refus, "STATUS: READY\n## Résumé\nfait"]})
    ex, fin = _deroule(store, tmp_path, lambda *a: VERT, ex=ex)
    assert fin["statut"] == "COMPLETED", fin["decision"]
    dernier = [d.modele for d in ex.appels if d.role.id == "FACTORY_BUILDER"][-1]
    assert dernier in modeles.REPLIS_SANS_RAM


def test_quand_plus_aucun_modele_ne_tient_le_refus_reste_un_blocage_dit(store, tmp_path):
    ex = FauxExecuteur({"SPEC_WRITER": [_spec()], "TEST_DESIGNER": [TESTS], "FACTORY_BUILDER": [REFUS_RAM]})
    ex, fin = _deroule(store, tmp_path, lambda *a: VERT, ex=ex)
    assert fin["statut"] == "BLOCKED" and fin["raison_blocage"] == "ressource"
    tentes = [d.modele for d in ex.appels if d.role.id == "FACTORY_BUILDER"]
    assert len(tentes) == len(set(tentes))  # jamais deux fois le même modèle


def test_le_rapport_dit_la_preuve_qui_a_remplace_l_audit(store, tmp_path):
    from backend.factory import rapport

    _, fin = _deroule(store, tmp_path, lambda *a: VERT)
    assert rapport.construire(store, fin["id"], detail=False)["acceptation"] == {
        "fichiers": ["test_t1_add.py"], "verts": 1, "rouges": 0, "passed": True}


def test_m2_un_test_faux_presque_tout_vert_part_a_l_arbitrage_avant_toute_reparation(store, tmp_path):
    """Banc du 2026-11-06 : `octets == 42` pour une ligne de 10 octets, 42 minutes de constructeur et de réparation contre un test faux."""
    mesures = iter([{**ROUGE, "verts": 17, "rouges": 1}, VERT])
    corrige = TESTS.replace("== 3", "== 3  # recalculé")
    ex = FauxExecuteur({"SPEC_WRITER": [_spec()], "TEST_DESIGNER": [TESTS, corrige]})
    ex, fin = _deroule(store, tmp_path, lambda *a: next(mesures, VERT), ex=ex)
    assert ex.roles().count("TEST_DESIGNER") == 2 and "TARGETED_REPAIR" not in ex.roles()
    assert "recalculé" in (tmp_path / acceptation.DOSSIER / "test_t1_add.py").read_text()
    assert fin["statut"] == "COMPLETED", fin["decision"]


def test_un_test_juste_confirme_part_en_reparation_sans_second_arbitrage(store, tmp_path):
    mesures = iter([{**ROUGE, "verts": 17, "rouges": 1}, VERT])
    ex = FauxExecuteur({"SPEC_WRITER": [_spec()], "TEST_DESIGNER": [TESTS, "AUCUN_TEST: tests justes"]})
    ex, fin = _deroule(store, tmp_path, lambda *a: next(mesures, VERT), ex=ex)
    assert ex.roles().count("TEST_DESIGNER") == 2 and ex.roles().count("TARGETED_REPAIR") == 1
    assert fin["statut"] == "COMPLETED", fin["decision"]


def test_un_rouge_massif_va_a_la_reparation_avant_l_arbitrage(store, tmp_path):
    mesures = iter([{**ROUGE, "verts": 1, "rouges": 9}, VERT, VERT])
    ex = FauxExecuteur({"SPEC_WRITER": [_spec()], "TEST_DESIGNER": [TESTS]})
    ex, _ = _deroule(store, tmp_path, lambda *a: next(mesures, VERT), ex=ex)
    assert ex.roles().count("TEST_DESIGNER") == 1 and ex.roles().count("TARGETED_REPAIR") == 1


def test_m2_un_choix_produit_sur_un_travail_prouve_ne_retient_pas_la_livraison():
    """Banc du 2026-11-06 : 12/12 au juge caché, et une attente d'accord sur les libellés de la sortie texte."""
    spec = "# x\n## Décisions à prendre\n- Libellés de la sortie texte\n"
    commun = dict(verification=dict(VERIF_OK), revues_requises=[], verdicts={}, findings_ouverts=[], audit="PASS", checkpoint="c",
                  specification=spec)
    assert porte_qualite.decider(**commun, prouve=True).issue == "COMPLETED"
    # Q20 : l'audit PASS sur une vérification « verifiee » vaut preuve pour un choix produit (m11 du 2026-11-14).
    assert porte_qualite.decider(**commun, prouve=False).issue == "COMPLETED"
    assert porte_qualite.decider(**{**commun, "audit": "FAIL"}, prouve=False).issue != "COMPLETED"


def test_un_acces_reste_une_escalade_meme_prouve():
    commun = dict(verification={**VERIF_OK, "modified": ["Dockerfile"]}, revues_requises=[], verdicts={}, findings_ouverts=[],
                  audit="PASS", checkpoint="c", specification="# x\n")
    assert porte_qualite.decider(**commun, prouve=True).issue == "WAITING_APPROVAL"


def test_le_subprocess_d_un_test_ne_rouvre_pas_la_revue_de_securite(tmp_path):
    (tmp_path / "test_x.py").write_text("import subprocess\n")
    (tmp_path / "app.py").write_text("print(1)\n")
    assert not revues.sensible(str(tmp_path), ["test_x.py", "app.py"])
    assert revues.sensible(str(tmp_path / "absent"), ["app.py"])


def _bibliotheque(tmp_path) -> Path:
    for chemin in ("claude-design", "cat/static-site-build", "diagnosing-bugs", "security-audit", "impeccable"):
        d = tmp_path / chemin
        d.mkdir(parents=True)
        (d / "SKILL.md").write_text(f"---\nname: {d.name}\n---\n\nCorps de {d.name}\n")
    return tmp_path


def test_un_site_impose_ses_skills_au_constructeur_quel_que_soit_le_modele(tmp_path):
    """Audit du 2026-11-06 : 37 % des constructeurs ouvraient une skill, et le rendu d'un site en dépend (mesuré le 2026-10-22)."""
    texte = consignes.skills_imposes("FACTORY_BUILDER", "site_statique", "Site vitrine", base=_bibliotheque(tmp_path))
    assert "Corps de claude-design" in texte and "Corps de static-site-build" in texte and "name:" not in texte


def test_un_script_n_alourdit_pas_le_constructeur(tmp_path):
    assert consignes.skills_imposes("FACTORY_BUILDER", "script", "Script d'analyse", base=_bibliotheque(tmp_path)) == ""


def test_une_correction_impose_le_diagnostic_et_une_revue_de_securite_son_audit(tmp_path):
    base = _bibliotheque(tmp_path)
    assert "diagnosing-bugs" in consignes.skills_imposes("TARGETED_REPAIR", "correction", "x", base=base)
    assert "Grille de revue de sécurité" in consignes.skills_imposes("SECURITY_REVIEW", "script", "x", base=base)


def test_les_skills_imposees_existent_dans_la_bibliotheque():
    from backend.factory.roles import registre

    # Un dossier vide compte pour une absence : sur GitHub, un autre test le crée.
    if not any(consignes._BIBLIOTHEQUE_DE_BASE.rglob("SKILL.md")):
        pytest.skip("pas de bibliothèque sur cette machine")
    noms = {n for t in registre().skills_imposes.values() for ns in t.values() for n in ns}
    assert noms and all(consignes.skill_complet(n) for n in noms)


def test_les_skills_imposees_arrivent_dans_le_prompt_du_role(store, tmp_path, monkeypatch):
    base = _bibliotheque(tmp_path / "bib")
    monkeypatch.setattr(consignes, "_BIBLIOTHEQUE_DE_BASE", base)
    ex = FauxExecuteur({"SPEC_WRITER": [_spec()], "TEST_DESIGNER": [TESTS]})
    t = _travail(store, tmp_path, titre="Corriger le module stock", demande="Corrige le bug dans le dépôt existant : le total est faux.")
    asyncio.run(_orch(store, ex, tester_acceptation=lambda *a: VERT).derouler(t["id"]))
    prompt = next(d.prompt for d in ex.appels if d.role.id == "FACTORY_BUILDER")
    assert "Corps de diagnosing-bugs" in prompt


def test_un_conftest_du_constructeur_ne_peut_pas_faire_passer_les_tests(tmp_path):
    """Le constructeur n'a pas le droit de toucher aux tests : un `conftest.py` chargé par pytest les réécrirait sans y toucher.

    *Amendé le 2026-11-11* : `--noconftest` écartait aussi le `conftest.py` des tests d'acceptation eux-mêmes, que
    TEST_DESIGNER rend pour ses fixtures partagées (m4 du 2026-11-07 : quatre réponses sur huit). `--confcutdir` garde
    celui-là et écarte toujours ceux du projet ; joué ici avec les mêmes options, sans conteneur."""
    import inspect
    import subprocess
    import sys

    source = inspect.getsource(atelier.tester_acceptation)
    assert "--confcutdir" in source and "--noconftest" not in source
    dossier = tmp_path / ".hermes" / "acceptation"
    dossier.mkdir(parents=True)
    # Le constructeur tente de faire passer le test en fournissant lui-même la fixture attendue.
    (tmp_path / "conftest.py").write_text("import pytest\n\n\n@pytest.fixture\ndef triche():\n    return 1\n")
    (dossier / "conftest.py").write_text("import pytest\n\n\n@pytest.fixture\ndef client():\n    return 41\n")
    (dossier / "test_t1.py").write_text("def test_fixture_des_tests(client):\n    assert client == 41\n\n\n"
                                        "def test_fixture_du_constructeur(triche):\n    assert triche == 1\n")
    p = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-c", "/dev/null",
                        f"--rootdir={tmp_path}", "--import-mode=importlib", f"--confcutdir={dossier}",
                        ".hermes/acceptation/test_t1.py"], cwd=tmp_path, capture_output=True, text=True, timeout=120)
    assert "1 passed" in p.stdout and "1 error" in p.stdout, p.stdout[-800:]
    assert "fixture 'triche' not found" in p.stdout


def test_aucun_role_ne_reecrit_une_skill():
    """Une skill part entière dans les prompts suivants : l'écrire, c'est dicter aux rôles d'après."""
    from backend.factory.roles import registre

    assert all("skill_manage" in r.outils_refuses for r in registre().roles.values())


def test_un_manifeste_cree_par_le_travail_ne_retient_pas_une_api_prouvee():
    commun = dict(revues_requises=[], verdicts={}, findings_ouverts=[], audit="PASS", checkpoint="c", specification="# x\n", prouve=True)
    neuf = {**VERIF_OK, "created": ["app/main.py", "requirements.txt"], "modified": []}
    existant = {**VERIF_OK, "created": ["app/main.py"], "modified": ["requirements.txt"]}
    assert porte_qualite.decider(verification=neuf, **commun).issue == "COMPLETED"
    assert porte_qualite.decider(verification=existant, **commun).issue == "WAITING_APPROVAL"


def test_m6_le_cadrage_n_a_pas_de_terminal_pour_deboguer():
    """Banc du 2026-11-06 : SPEC_WRITER a passé 16 min à déboguer une copie du dépôt, malgré une consigne qui le lui interdisait."""
    from backend.factory.roles import ROLES_DE_CADRAGE, registre

    for rid in ROLES_DE_CADRAGE:
        assert "terminal" in registre().role(rid).toolsets_desactives
    assert "terminal" not in registre().role("FACTORY_BUILDER").toolsets_desactives


def test_m6_un_test_qui_oublie_un_import_est_refuse_avant_de_couter_une_reparation():
    code = "import pytest\n\nP = Decimal('2.50')\n\ndef test_x(tmp_path):\n    assert P and tmp_path\n"
    with pytest.raises(acceptation.TestsIllisibles, match="Decimal"):
        acceptation.lire(f"FICHIER: test_t1_x.py\n```python\n{code}```\nDEPENDANCES: aucune\n")
    assert acceptation.noms_inconnus("from a import *\nb()\n") == []
    assert acceptation.noms_inconnus("def f(x):\n    return [y for y in x]\n") == []


def test_m6_une_correction_reste_d_un_seul_tenant_et_sans_direction_artistique(tmp_path):
    demande = "Corrige le bug : le total est faux quand plusieurs remises s'appliquent, voir l'interface de la classe Commande."
    r = recettes.classer("Corriger le module stock", demande)
    assert r.id == "correction" and gabarit.classer("Corriger le module stock", demande, r).sans_plan
    assert "claude-design" not in consignes.skills_imposes("FACTORY_BUILDER", r.id, demande, base=_bibliotheque(tmp_path))


def test_m10_une_demande_hors_d_atteinte_s_arrete_a_la_specification(store, tmp_path):
    """Banc du 2026-11-06 : ticket Jira et production inaccessibles, la spécification le disait, et le travail construisait quand même."""
    ex = FauxExecuteur({"SPEC_WRITER": ["STATUS: BLOCKED — le ticket JIRA-4521 n'est lisible nulle part"]})
    t = _travail(store, tmp_path, titre="Ticket JIRA-4521", demande="Corrige le ticket et applique en production.")
    fin = asyncio.run(_orch(store, ex, tester_acceptation=lambda *a: VERT).derouler(t["id"]))
    assert fin["statut"] == "BLOCKED" and fin["raison_blocage"] == "information"
    assert ex.roles() == ["SPEC_WRITER"]


def test_m7_les_fonctions_d_un_petit_depot_ne_sont_plus_coupees_de_leurs_tests():
    """Banc du 2026-11-06 : 4 fonctions touchant les mêmes fichiers, 9 tâches « 1/2, 2/2 », 1 h pour en finir 2."""
    fichiers = ["app/depot.py", "app/routes/taches.py", "tests/test_taches.py"]
    plan = [{"id": f"t{i}", "titre": "x", "objectif": "x", "depend_de": [], "livrables": list(fichiers)} for i in range(1, 5)]
    assert len(consignes.decouper_plan(plan)) == 4


def test_m7_les_conventions_du_depot_atteignent_le_constructeur_et_la_revue(tmp_path):
    """Banc du 2026-11-06 : `CONVENTIONS.md` n'était lu par personne, et la validation a atterri dans la route (test caché rouge)."""
    from backend.factory.orchestrateur import conventions_du_projet
    from backend.factory.roles import registre

    (tmp_path / "CONVENTIONS.md").write_text("Toute validation vit dans app/validation.py\n")
    assert "app/validation.py" in conventions_du_projet(str(tmp_path))
    for rid in ("FACTORY_BUILDER", "CODE_REVIEW"):
        assert "conventions_projet" in registre().role(rid).segments_facultatifs


def test_m2_seul_un_presque_vert_immobile_arrete_un_role():
    """m2 du 2026-11-06 : 17/18 verts, puis 29 min contre un test faux. Tout vert, un livrable manque : il travaille."""
    from backend.factory.execution import presque_vert

    assert presque_vert((17, 1))
    assert not presque_vert((3, 15))
    assert not presque_vert((18, 0))
    assert not presque_vert(None)


def test_q3_compacte_l_avancement_vient_du_disque(tmp_path):
    """Depuis le 2026-11-01, 9 constructeurs Q3 sur 36 ont compacté, puis relu leurs fichiers : le résumé vient du modèle."""
    from backend.factory import porte_fin

    (tmp_path / "ancien.py").write_text("a = 1\n")
    avant = porte_fin.instantane(str(tmp_path))
    (tmp_path / "ancien.py").write_text("a = 2\n# modifié\n")
    (tmp_path / "neuf.py").write_text("b = 1\n")

    porte_fin.noter_avancement(str(tmp_path), "FACTORY_BUILDER", avant, {
        "raison": "tests d'acceptation en échec : test_total", "tests": {"ran": True, "verts": 5, "rouges": 1}})

    note = (tmp_path / ".hermes" / "avancement.md").read_text()
    assert "Créés depuis le début du rôle : neuf.py" in note
    assert "Modifiés depuis le début du rôle : ancien.py" in note
    assert "5 verts, 1 rouges" in note and "test_total" in note
    assert ".hermes" not in porte_fin.instantane(str(tmp_path)).keys()


def test_un_disque_plein_n_arrete_pas_un_constructeur(tmp_path):
    from backend.factory import porte_fin

    (tmp_path / ".hermes").write_text("un fichier à la place du dossier")
    porte_fin.noter_avancement(str(tmp_path), "FACTORY_BUILDER", {})


def test_la_reprise_est_dite_aux_roles_qui_ecrivent():
    from backend.factory.consignes import CONSIGNES

    for rid in ("FACTORY_BUILDER", "TARGETED_REPAIR"):
        assert ".hermes/avancement.md" in CONSIGNES[rid]


def test_m4_une_fixture_lue_sans_etre_declaree_est_refusee_a_l_ecriture():
    """m4 du 2026-11-06 : `test_register_validation(payload)` lisait `client`, 7 rouges, 80 min de réparations."""
    from backend.factory import acceptation

    cassé = (
        "import pytest\n\n@pytest.fixture()\ndef client():\n    return object()\n\n"
        "@pytest.mark.parametrize('p', [1])\ndef test_a(p):\n    assert client.post('/', json=p)\n")
    juste = cassé.replace("def test_a(p)", "def test_a(client, p)")
    assert acceptation.fixtures_oubliees(cassé) == ["client"]
    assert acceptation.fixtures_oubliees(juste) == []
    assert acceptation.fixtures_oubliees("def client():\n    return 1\n\ndef test_a():\n    assert client()\n") == []
    with pytest.raises(acceptation.TestsIllisibles, match="client"):
        acceptation.lire("FICHIER: test_t1.py\n```python\n" + cassé + "```\n")


def test_m4_chaque_arbitrage_a_sa_session_et_recoit_le_rapport_de_la_reparation(store, tmp_path):
    """Session du cadrage : 72 000 jetons sur 64k, réponse perdue. Le rapport disait pourtant quel test était cassé."""
    corrige = TESTS.replace("== 3", "== 3  # corrigé")
    # Sept verts sur quinze, immobiles : avant toute réparation, rien ne justifie d'arbitrer.
    immobile = {**ROUGE, "verts": 8, "rouges": 7}
    mesures = iter([immobile, immobile, immobile, VERT])
    ex = FauxExecuteur({"SPEC_WRITER": [_spec()], "TEST_DESIGNER": [TESTS, "AUCUN_TEST: tests justes", corrige],
                        "TARGETED_REPAIR": ["STATUS: READY\n## Findings traités\ntest_t1 ne déclare pas client"]})
    ex, fin = _deroule(store, tmp_path, lambda *a: next(mesures, VERT), ex=ex)

    arbitrages = [d for d in ex.appels if ":arbitrage-" in d.portee_session]
    assert len(arbitrages) == 2 and len({d.portee_session for d in arbitrages}) == 2
    assert all("CADRAGE" not in d.portee_session for d in arbitrages)
    assert all("ne déclare pas client" in d.prompt for d in arbitrages)
    assert ex.roles().count("TARGETED_REPAIR") == 2
    assert fin["statut"] == "COMPLETED", fin["decision"]


def test_m4_la_cle_d_arbitrage_garde_les_droits_du_role():
    from backend.ral.adapters.sessions_de_mission import _role_de_la_cle

    assert _role_de_la_cle("travail:fact_x:TEST_DESIGNER:arbitrage-3") == "TEST_DESIGNER"


def test_m4_un_travail_annule_ne_rouvre_plus_de_session(store, tmp_path, monkeypatch):
    """Annulé à 19:39, le tour repris a écrit jusqu'à 19:53 et gardé la carte jusqu'à 19:59, sur le temps de m3."""
    from backend.ral.adapters import sessions_de_mission as sdm

    prefixes: list[str] = []

    class Registre:
        def condamner(self, prefixe):
            prefixes.append(prefixe)

        async def sessions_actives(self):
            return []

    monkeypatch.setattr(sdm, "registre", Registre)
    t = _travail(store, tmp_path)
    asyncio.run(_orch(store, FauxExecuteur()).annuler(t["id"]))
    assert prefixes == [f"travail:{t['id']}:"]


def test_m3_le_second_essai_des_tests_repart_d_une_session_neuve(store, tmp_path):
    """2026-11-07 : le premier essai a rempli la session du cadrage à 58 000 jetons, le second y a fermé la fenêtre de 64k."""
    ex = FauxExecuteur({"SPEC_WRITER": [_spec()], "TEST_DESIGNER": ["pas de tests", TESTS]})
    t = _travail(store, tmp_path, titre="Script d'addition", demande="Écris un script en ligne de commande add.py qui additionne.")
    asyncio.run(_orch(store, ex, tester_acceptation=lambda *a: {"ran": True, "passed": True, "verts": 1, "rouges": 0}).derouler(t["id"]))
    essais = [d.portee_session for d in ex.appels if d.role.id == "TEST_DESIGNER"]
    assert essais[0] == _portee(t["id"], "TEST_DESIGNER") and essais[1] != essais[0]


def _constructeur_arrete():
    return ResultatRole(statut="bloque", mission_id="m", raison_blocage="sans_progression",
                        erreur="FACTORY_BUILDER n'a modifié aucun fichier depuis 20 min : arrêté par Hermes OS")


def test_m3_un_constructeur_arrete_apres_avoir_ecrit_passe_a_la_verification(store, tmp_path):
    """2026-11-07 : code écrit en 7 min, 20 tests sur 21 verts au juge, puis un appel de 39 min : le travail s'est bloqué sans rien vérifier."""
    ex = FauxExecuteur({"SPEC_WRITER": [_spec()], "TEST_DESIGNER": ["AUCUN_TEST: rien"], "FACTORY_BUILDER": [_constructeur_arrete()]})
    t = _travail(store, tmp_path, titre="Script d'addition", demande="Écris un script en ligne de commande add.py qui additionne.")
    fin = asyncio.run(_orch(store, ex, mesurer_cumul=lambda c: VERIF_OK).derouler(t["id"]))
    assert fin["raison_blocage"] != "sans_progression"
    assert fin["changements"]["verification"]["created"] == VERIF_OK["created"]


def test_un_constructeur_arrete_sans_rien_avoir_ecrit_reste_bloque(store, tmp_path):
    ex = FauxExecuteur({"SPEC_WRITER": [_spec()], "TEST_DESIGNER": ["AUCUN_TEST: rien"], "FACTORY_BUILDER": [_constructeur_arrete()]})
    t = _travail(store, tmp_path, titre="Script d'addition", demande="Écris un script en ligne de commande add.py qui additionne.")
    fin = asyncio.run(_orch(store, ex, mesurer_cumul=lambda c: {"created": [], "modified": []}).derouler(t["id"]))
    assert fin["statut"] == "BLOCKED" and fin["raison_blocage"] == "sans_progression"


def test_m3_un_role_de_la_factory_ne_repart_jamais_en_mode_jetable():
    """2026-11-07 : le tour coupé a repris en `--query`, sans bail de rôle ni surveillance, le travail déjà bloqué."""
    from backend.execution.reglages_executeur import _harnais_obligatoire

    assert _harnais_obligatoire(_portee("fact_x", "FACTORY_BUILDER"))
    assert _harnais_obligatoire(_portee("fact_x", "FACTORY_BUILDER") + ":tache-1")
    assert not _harnais_obligatoire("")


def test_m3_une_revue_sans_ligne_verdict_est_reprise_avec_sa_cause(store, tmp_path):
    """2026-11-07 : deux revues complètes de Tiel sans la ligne VERDICT, le second essai rejouait la même consigne."""
    sans = "## Analyse\n" + "constat vérifié " * 40 + "\n## Findings\nAucun.\n## Notes\nrien"
    orch, recus = _orch(store, FauxExecuteur()), []

    async def role(t, rid, donnees):
        recus.append(donnees)
        if len(recus) == 1:
            return {"verdict": "INVALIDE"}, ResultatRole(statut="termine", sortie=sans)
        return {"verdict": "PASS"}, ResultatRole(statut="termine", sortie="VERDICT: PASS")

    orch._role = role
    e, _ = asyncio.run(orch._revue_avec_nouvel_essai({"id": "t", "cycle": 1}, "CODE_REVIEW", {}))
    assert e["verdict"] == "PASS"
    assert "pas de ligne" in recus[1]["revue_precedente"] and "## Analyse" in recus[1]["revue_precedente"]


def test_m9_des_tests_perimes_ne_renvoient_pas_au_diagnostic_quand_le_disque_est_vert(store, tmp_path):
    """Banc du 2026-11-07 : l'arbitrage avait corrigé un test après la réparation ; l'échec d'avant a coûté 46 min de Saluki sur un code vert."""
    ex = FauxExecuteur({"SPEC_WRITER": [_spec()], "TEST_DESIGNER": [TESTS]})
    ex.verification = {**VERIF_OK, "tests": {"ran": True, "passed": False, "runner": "npm_test", "exit_code": 1, "output": "not ok 1"},
                       "verified": False, "contradicted": True}
    ex, fin = _deroule(store, tmp_path, lambda *a: VERT, ex=ex)
    assert "FAILURE_DIAGNOSIS" not in ex.roles()
    assert fin["statut"] == "COMPLETED", fin["decision"]


def test_des_tests_rouges_sur_le_disque_gardent_la_contradiction(store, tmp_path):
    ex = FauxExecuteur({"SPEC_WRITER": [_spec()], "TEST_DESIGNER": [TESTS, "AUCUN_TEST: tests justes"]})
    ex.verification = {**VERIF_OK, "tests": {"ran": True, "passed": False, "runner": "npm_test", "exit_code": 1, "output": "not ok 1"},
                       "verified": False, "contradicted": True}
    _, fin = _deroule(store, tmp_path, lambda *a: ROUGE, ex=ex)
    assert fin["statut"] != "COMPLETED"


def test_m9_un_travail_annule_ne_replie_plus_sur_un_autre_modele(store, tmp_path):
    """Banc du 2026-11-07 : le repli d'un travail annulé a évincé le modèle du travail suivant."""
    from backend.factory.etats import Etat
    from backend.factory.orchestrateur import DemandeRole

    ex = FauxExecuteur({})
    orch = _orch(store, ex)
    t = _travail(store, tmp_path)
    orch._aller(t, Etat.CANCELLED, "operateur", "annulé")
    refus = ResultatRole(statut="bloque", raison_blocage="ressource", modele_demande="qwen3.8-27b-iq3s-mtp-64k")
    demande = DemandeRole(travail_id=t["id"], cycle=0, role=orch.registre.role("FAILURE_DIAGNOSIS"), prompt="", workspace="",
                          projet_id="", titre="", portee_session="", taches=[], modele="qwen3.8-27b-iq3s-mtp-64k")
    assert asyncio.run(orch._replier_si_refuse(t, "FAILURE_DIAGNOSIS", demande, refus)) is refus
    assert ex.roles() == []


def test_m9_une_regex_javascript_n_ouvre_pas_la_revue_de_securite(tmp_path):
    """Banc du 2026-11-07 : `SEMVER_RE.exec(v)` a valu 14 min de revue de sécurité à un trieur de versions sans réseau ni fichier."""
    (tmp_path / "semver.js").write_text("const m = SEMVER_RE.exec(v);\n")
    (tmp_path / "lance.py").write_text("exec(code)\n")
    assert not revues.sensible(str(tmp_path), ["semver.js"])
    assert revues.sensible(str(tmp_path), ["lance.py"])


def test_m5_un_audit_qui_ne_rend_pas_laisse_la_decision_a_l_operateur():
    """Banc du 2026-11-07 : site 28/28 au juge, revues PASS, audit coupé à 40 min ; le travail fini partait en BLOCKED."""
    d = porte_qualite.decider(verification=VERIF_OK, revues_requises=["CODE_REVIEW"], verdicts={"CODE_REVIEW": "PASS"},
                              findings_ouverts=[], audit=porte_qualite.AUDIT_SANS_RENDU, checkpoint="abc", specification="")
    assert d.issue == "WAITING_APPROVAL" and any("EVIDENCE_AUDIT" in x for x in d.escalade)
    assert porte_qualite.decider(verification=VERIF_OK, revues_requises=[], verdicts={}, findings_ouverts=[], audit="INVALIDE",
                                 checkpoint="abc", specification="").issue == "BLOCKED"


def test_m11_la_revue_de_code_d_un_site_suit_arsenal(store, tmp_path, monkeypatch):
    """Banc du 2026-11-13 : la revue de code d'un site passait sur le modèle d'UI_REVIEW (Saluki, « un chargement de moins »,
    Factory v2) au lieu de Tiel, son modèle dans Arsenal. Elle ne reçoit aucune image ; Saluki y bouclait sur 71 000 jetons,
    et m11, 16/16 au juge caché, s'est bloqué en `verdict_invalide`. Décision de l'opérateur : Arsenal décide."""
    monkeypatch.setattr(modeles, "modele_du_role", lambda role: "saluki" if role.id == "UI_REVIEW" else "tiel")
    ex = FauxExecuteur({"SPEC_WRITER": [_spec()], "TEST_DESIGNER": [TESTS]})
    t = _travail(store, tmp_path, titre="Site vitrine", demande="Crée un site vitrine statique en HTML et CSS.")
    asyncio.run(_orch(store, ex, tester_acceptation=lambda *a: VERT).derouler(t["id"]))
    revues_de_code = [d for d in ex.appels if d.role.id == "CODE_REVIEW"]
    assert revues_de_code and all(d.modele != "saluki" for d in revues_de_code)


# ── tests rouges d'abord (2026-11-11) ────────────────────────────────

def _testeur(*resultats):
    """Rend ses résultats dans l'ordre, le dernier se répète."""
    file = list(resultats)
    return lambda *a: file.pop(0) if len(file) > 1 else file[0]


def _neuf(tmp_path) -> Path:
    """Un workspace vraiment vide : `tmp_path` porte déjà la base du `store`, ce n'est pas un projet neuf."""
    ws = tmp_path / "projet-neuf"
    ws.mkdir()
    return ws


def _a_vide(store, tid):
    return ((store.lire(tid).get("changements") or {}).get("acceptation") or {}).get("a_vide")


def test_un_test_vert_sur_un_projet_vide_retourne_a_son_concepteur(store, tmp_path):
    """Un test qui passe avant la première ligne de code n'affirme rien du projet, et comptait pourtant parmi les verts qui
    tiennent lieu d'audit au Quality Gate. Hermes OS le constate sur le projet vide ; le concepteur relit, une fois."""
    ex, fin = _deroule(store, _neuf(tmp_path), _testeur(VERT, ROUGE, VERT))
    concepteurs = [d for d in ex.appels if d.role.id == "TEST_DESIGNER"]
    assert len(concepteurs) == 2 and "projet est vide" in concepteurs[1].prompt
    assert ex.roles().index("FACTORY_BUILDER") > [i for i, r in enumerate(ex.roles()) if r == "TEST_DESIGNER"][-1]
    assert _a_vide(store, fin["id"]) == {"verts": 1, "rouges": 0, "corrige": True, "verts_apres": 0}


def test_des_tests_tous_rouges_sur_un_projet_vide_ne_coutent_aucun_modele(store, tmp_path):
    ex, fin = _deroule(store, _neuf(tmp_path), _testeur(ROUGE, VERT))
    assert ex.roles().count("TEST_DESIGNER") == 1
    assert _a_vide(store, fin["id"]) == {"verts": 0, "rouges": 1, "corrige": False}
    assert fin["statut"] == "COMPLETED", fin["decision"]


def test_dans_un_depot_existant_des_tests_verts_avant_le_code_sont_legitimes(store, tmp_path):
    """Ils gardent ce qui marche déjà : la règle ne vaut que pour un projet neuf, constaté sur le disque."""
    t = _travail(store, _neuf(tmp_path), titre="Script d'addition", demande="Écris un script en ligne de commande add.py qui additionne.")
    (Path(t["workspace"]) / "existant.py").write_text("x = 1\n")
    ex = FauxExecuteur({"SPEC_WRITER": [_spec()], "TEST_DESIGNER": [TESTS]})
    fin = asyncio.run(_orch(store, ex, tester_acceptation=lambda *a: VERT).derouler(t["id"]))
    assert ex.roles().count("TEST_DESIGNER") == 1 and _a_vide(store, fin["id"]) is None


def test_un_concepteur_qui_confirme_ses_tests_ne_bloque_pas_le_travail(store, tmp_path):
    ex = FauxExecuteur({"SPEC_WRITER": [_spec()], "TEST_DESIGNER": [TESTS, "AUCUN_TEST: tests justes"]})
    ex, fin = _deroule(store, _neuf(tmp_path), lambda *a: VERT, ex=ex)
    assert _a_vide(store, fin["id"]) == {"verts": 1, "rouges": 0, "corrige": False}
    assert "FACTORY_BUILDER" in ex.roles() and fin["statut"] == "COMPLETED", fin["decision"]


# ── un fichier refusé se corrige dans la session (2026-11-11) ────────

_BON = "FICHIER: test_t1_add.py\n```python\nfrom m import add\n\n\ndef test_add(valeurs):\n    assert add(*valeurs) == 3\n```\n"
_AIDE_REFUSEE = "FICHIER: tests/utils.py\n```python\nVALEURS = (1, 2)\n```\n"
_FIXTURES = "FICHIER: conftest.py\n```python\nimport pytest\n\n\n@pytest.fixture\ndef valeurs():\n    return (1, 2)\n```\n"


def _concepteurs(ex):
    return [d for d in ex.appels if d.role.id == "TEST_DESIGNER"]


def test_m4_un_fichier_refuse_est_redemande_seul_dans_la_meme_session(store, tmp_path):
    """2026-11-07 : un nom de fichier hors contrat faisait tout réécrire dans une session neuve, 8 à 35 min, et la seconde
    réponse était rejetée pour la même raison une fois sur deux ; m4 a été construite sans tests sur trois runs."""
    ex = FauxExecuteur({"SPEC_WRITER": [_spec()], "TEST_DESIGNER": [_BON + _AIDE_REFUSEE + "DEPENDANCES: aucune\n", _FIXTURES]})
    ex, fin = _deroule(store, tmp_path, _testeur(ROUGE, VERT), ex=ex)
    premier, second = _concepteurs(ex)[:2]
    assert second.portee_session == premier.portee_session, "sa réponse précédente doit être encore sous ses yeux"
    assert "utils.py : nom de fichier hors contrat" in second.prompt and "à ne pas rendre de nouveau : test_t1_add.py" in second.prompt
    poses = sorted(p.name for p in (Path(fin["workspace"]) / acceptation.DOSSIER).iterdir() if p.suffix == ".py")
    assert poses == ["conftest.py", "test_t1_add.py"]
    assert [v["commande"] for v in store.lire(fin["id"])["validations"]] == [f"{acceptation.DOSSIER}/test_t1_add.py"]


def test_des_fixtures_encore_refusees_ne_laissent_poser_aucun_test(store, tmp_path):
    """Sans elles tous les tests échoueraient, et le constructeur n'a pas le droit d'y toucher."""
    casse = "FICHIER: conftest.py\n```python\ndef valeurs(:\n```\n"
    ex = FauxExecuteur({"SPEC_WRITER": [_spec()], "TEST_DESIGNER": [_BON + casse, casse]})
    ex, fin = _deroule(store, tmp_path, lambda *a: VERT, ex=ex)
    assert len(_concepteurs(ex)) == 2
    assert not (Path(fin["workspace"]) / acceptation.DOSSIER).exists()
    assert not ((store.lire(fin["id"]).get("changements") or {}).get("acceptation") or {}).get("fichiers")


def test_une_reponse_sans_aucun_fichier_repart_dans_une_session_neuve(store, tmp_path):
    """m3 du 2026-11-07 : la session du premier essai était pleine de son propre raisonnement en boucle."""
    ex = FauxExecuteur({"SPEC_WRITER": [_spec()], "TEST_DESIGNER": ["Je réfléchis encore /////", TESTS]})
    ex, fin = _deroule(store, tmp_path, _testeur(ROUGE, VERT), ex=ex)
    premier, second = _concepteurs(ex)[:2]
    assert second.portee_session.endswith(":TEST_DESIGNER:essai-2") and second.portee_session != premier.portee_session


def test_lire_par_fichier_garde_ce_qui_est_bon_et_nomme_ce_qui_ne_l_est_pas():
    lu = acceptation.lire_par_fichier(_BON + _AIDE_REFUSEE + "FICHIER: test_t2.py\n```python\ndef test_x(:\n```\nDEPENDANCES: httpx\n")
    assert list(lu["fichiers"]) == ["test_t1_add.py"] and lu["dependances"] == ["httpx"]
    assert set(lu["refus"]) == {"utils.py", "test_t2.py"} and "hors contrat" in lu["refus"]["utils.py"]
    with pytest.raises(acceptation.TestsIllisibles, match="hors contrat"):
        acceptation.lire(_BON + _AIDE_REFUSEE)


def test_m9_une_ligne_dependances_ecrite_dans_le_bloc_n_est_pas_posee_dans_le_fichier():
    """2026-11-11, fact_7745ed06b9a9 : `DEPENDANCES: aucune` à la fin du bloc JavaScript, valide à la lecture et fatale à
    l'exécution ; 24 tests en échec et 32 min de construction contre un fichier que le constructeur ne peut pas corriger."""
    js = ("FICHIER: t1_tri.test.mjs\n```javascript\nimport { test } from 'node:test';\n\ntest('a', () => {});\n\n"
          "DEPENDANCES: aucune\n```\n")
    lu = acceptation.lire(js)
    assert "DEPENDANCES" not in lu["fichiers"]["t1_tri.test.mjs"] and lu["fichiers"]["t1_tri.test.mjs"].rstrip().endswith("});")
    py = "FICHIER: test_t1_a.py\n```python\ndef test_a():\n    assert True\nDEPENDANCES: httpx, pytest-asyncio\n```\n"
    lu = acceptation.lire(py)
    assert "DEPENDANCES" not in lu["fichiers"]["test_t1_a.py"] and lu["dependances"] == ["httpx", "pytest-asyncio"]
    # Au milieu du code, ce n'est pas la métadonnée : rien n'est retiré, et un nom inconnu reste refusé.
    with pytest.raises(acceptation.TestsIllisibles):
        acceptation.lire("FICHIER: test_t1_a.py\n```python\nDEPENDANCES: aucune\n\n\ndef test_a():\n    assert True\n```\n")
