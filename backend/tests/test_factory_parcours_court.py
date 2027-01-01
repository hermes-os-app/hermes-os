"""Parcours court, revues muettes, tests relus et demande réécrite (2026-12-30).

Ce que ces tests empêchent, relevé sur 81 travaux : un travail juste arrêté par une relecture muette (8 sur 25 jamais livrés), un fichier de
tests refusé pour un `import` oublié, 14 interventions fantômes d'une semaine, et une demande réécrite qui perd un nom ou change de nature."""
from __future__ import annotations

import asyncio
import json
import time

from sqlalchemy import update

from backend.factory import acceptation, gabarit, pilotage, porte_qualite, recettes, redaction
from backend.factory.etats import Etat
from backend.factory.store import FactoryExecutionRoleRow
from backend.tests.test_software_factory import CHANGES, PASS, FauxExecuteur, _orch, _travail, store  # noqa: F401

TESTS = "FICHIER: test_t1_add.py\n```python\nfrom src.calc import add\n\ndef test_add():\n    assert add(2, 3) == 5\n```\nDEPENDANCES: aucune"


async def _accord(t, d):
    return "en_attente", "ap1"


def _derouler(store, tmp_path, scenario, *, options=None, verts=True, **kw):
    (tmp_path / "src").mkdir(exist_ok=True)
    (tmp_path / "src" / "calc.py").write_text("def add(a, b):\n    return a + b\n")
    t = _travail(store, tmp_path, titre="Script de calcul", demande="Écris un script Python calc.py avec add(a, b)", **kw)
    store.mettre_a_jour(t["id"], changements={"options": options or {}})
    ex = FauxExecuteur({"TEST_DESIGNER": [TESTS], **scenario})
    orch = _orch(store, ex, demander_accord=_accord,
                 tester_acceptation=lambda *a, **k: {"ran": True, "passed": verts, "tests": [], "output": ""})
    return ex, asyncio.run(orch.derouler(t["id"]))


def test_le_parcours_court_cadre_construit_et_relit_une_fois(store, tmp_path):
    ex, fin = _derouler(store, tmp_path, {}, options={"court": True})
    assert fin["statut"] == "COMPLETED", fin["detail_blocage"]
    assert ex.roles() == ["SPEC_WRITER", "TEST_DESIGNER", "FACTORY_BUILDER", "CODE_REVIEW"]
    # Le besoin et les tests sont écrits dans la même session.
    assert len({d.portee_session for d in ex.appels[:2]}) == 1


def test_le_parcours_court_repare_sans_diagnostic(store, tmp_path):
    ex, fin = _derouler(store, tmp_path, {"CODE_REVIEW": [CHANGES, PASS]}, options={"court": True})
    assert fin["statut"] == "COMPLETED", fin["detail_blocage"]
    assert "TARGETED_REPAIR" in ex.roles() and "FAILURE_DIAGNOSIS" not in ex.roles()


def test_sans_le_choisir_rien_ne_change(store, tmp_path):
    t = _travail(store, tmp_path, titre="API de notes", demande="Une API FastAPI avec SQLite")
    assert _orch(store, FauxExecuteur())._gabarit(t) is gabarit.STANDARD


def test_une_revue_muette_sur_un_travail_verifie_va_a_l_operateur(store, tmp_path):
    """m5 et m11 du 2026-11-13 : 28/28 et 16/16 au juge caché, arrêtés sans rien remettre."""
    t = _travail(store, tmp_path)
    ex = FauxExecuteur({"CODE_REVIEW": ["je regarde encore"]})
    fin = asyncio.run(_orch(store, ex, demander_accord=_accord).derouler(t["id"]))
    assert fin["statut"] == "WAITING_APPROVAL"
    assert any("CODE_REVIEW" in e for e in fin["decision"]["escalade"])


def test_sans_avis_n_est_jamais_un_pass():
    ok = {"verified": True, "measured": True, "created": ["a.py"], "modified": [], "deleted": [], "tests": {"ran": True, "passed": True}}
    assert porte_qualite.sans_avis(verification=ok, muettes=["CODE_REVIEW"], checkpoint="cp", statique=None).issue == "WAITING_APPROVAL"
    rouge = {**ok, "verified": False, "tests": {"ran": True, "passed": False}}
    for verification, checkpoint in ((ok, ""), ({**ok, "created": []}, "cp"), (rouge, "cp")):
        assert porte_qualite.sans_avis(verification=verification, muettes=["CODE_REVIEW"], checkpoint=checkpoint, statique=None) is None


def test_un_import_oublie_s_ajoute_un_nom_inconnu_se_refuse():
    code = 'FICHIER: test_t1_a.py\n```python\n"""doc"""\nfrom __future__ import annotations\n\ndef test_a(tmp_path):\n    assert os.path.exists(tmp_path)\n    with pytest.raises(ValueError):\n        int("x")\n```'
    lu = acceptation.lire(code)
    contenu = lu["fichiers"]["test_t1_a.py"]
    assert contenu.startswith('"""doc"""\nfrom __future__ import annotations\nimport os\nimport pytest\n') and any("os, pytest" in x for x in lu["tolere"])
    assert acceptation.lire_par_fichier(code.replace("os.path", "compte.path"))["refus"]


def test_un_seul_bloc_de_tests_sans_nom_est_pose():
    lu = acceptation.lire("Voici.\n\n```python\ndef test_a():\n    assert True\n```\nDEPENDANCES: aucune")
    assert list(lu["fichiers"]) == [acceptation.NOM_PAR_DEFAUT]
    deux = "```python\ndef test_a():\n    assert True\n```\n\n```python\ndef test_b():\n    assert True\n```"
    assert not acceptation.lire_par_fichier(deux)["fichiers"]


def test_une_intervention_orpheline_finit_avec_son_travail(store, tmp_path):
    """14 lignes closes au redémarrage du 2026-11-13 duraient une semaine chacune."""
    t = _travail(store, tmp_path)
    e = store.ouvrir_execution(t["id"], cycle=0, role="SPEC_WRITER")
    store.transitionner(t["id"], Etat.CANCELLED, raison="operateur")
    arret = store.transitions(t["id"])[-1]["le"]
    assert store.clore_executions_orphelines() == [e["id"]]
    assert store.executions(t["id"])[0]["fin"] == arret
    # Une ligne déjà faussée se corrige au passage.
    with store._sf() as s:
        s.execute(update(FactoryExecutionRoleRow).values(fin=time.time() + 600_000))
        s.commit()
    store.clore_executions_orphelines()
    assert store.executions(t["id"])[0]["fin"] == arret


def test_ce_qui_est_hors_perimetre_ne_classe_pas_la_demande():
    page = "**But** : une page web de réservation.\n**Hors périmètre** : pas d'API, pas de base de données.\n"
    assert recettes.classer("Page de réservation", page).id == "site_statique"
    assert recettes.classer("x", page + "\n**Comment on s'en sert** : une API FastAPI").id != "site_statique"


def test_la_demande_reecrite_garde_les_noms_et_dit_ce_qui_manque(monkeypatch):
    monkeypatch.setattr(redaction, "_modele", lambda: ("m", 1000))
    recu = {}

    def faux(modele, ctx, messages, delai):
        recu["texte"] = messages[1]["content"]
        return ("=== TITRE ===\nConvertisseur\n=== DEMANDE ===\n**But** : lire `ventes.csv` et écrire le total.\n\n1. Il écrit \"tout\".\n"
                "=== CRITERES ===\n- Le total s'affiche\n=== SUPPOSITIONS ===\nAucune.\n=== QUESTIONS ===\n- Quel séparateur ? | ; | ,")

    p = redaction.proposer("Lis ventes.csv, garde 12 lignes et écris « Total net »", reponses="Séparateur : ;", fichiers="- a.py", demander=faux)
    assert p["success"] and p["criteres"] == ["Le total s'affiche"] and p["questions"][0]["reponses"] == [";", ","]
    assert p["suppositions"] == [] and p["demande"].endswith('1. Il écrit "tout".')
    assert p["oublies"] == ["Total net", "12"]
    assert "Séparateur : ;" in recu["texte"] and "- a.py" in recu["texte"]


def test_une_reponse_illisible_ou_une_carte_prise_se_dit(monkeypatch):
    monkeypatch.setattr(redaction, "_modele", lambda: ("m", 1000))

    def prise(*_a):
        raise RuntimeError("carte occupée")

    assert "occupée" in redaction.proposer("x", demander=prise)["error"]
    assert not redaction.proposer("x", demander=lambda *_a: "désolé")["success"]
    assert not redaction.proposer("  ")["success"]


def test_l_arsenal_annonce_les_etapes_que_le_parcours_court_joue(store, tmp_path):
    """L'Arsenal et la commande montraient dix étapes et leurs modèles, même pour un parcours qui en joue quatre."""
    ex, _ = _derouler(store, tmp_path, {"CODE_REVIEW": [CHANGES, PASS]}, options={"court": True})
    assert set(ex.roles()) <= set(gabarit.ROLES_DU_COURT)
    assert {r for r, q in gabarit.ROLES_DU_COURT.items() if q == "toujours"} <= set(ex.roles())


def test_une_liste_vide_ou_des_tirets_en_double_ne_sont_pas_des_lignes(monkeypatch):
    monkeypatch.setattr(redaction, "_modele", lambda: ("m", 1000))
    brut = ("## TITRE\nPage\n**DEMANDE** :\nUne page.\n=== CRITÈRES ===\n- - Le nom s'affiche\n1. Le prix aussi\n=== SUPPOSITIONS ===\n"
            "Aucune : tout est dit.\n=== QUESTIONS ===\n- Quels horaires ? | À me donner | 8 h à 19 h")
    p = redaction.proposer("Une page", demander=lambda *_a: brut)
    assert (p["titre"], p["demande"]) == ("Page", "Une page.")
    assert p["criteres"] == ["Le nom s'affiche", "Le prix aussi"] and p["suppositions"] == []
    assert p["questions"] == [{"question": "Quels horaires ?", "reponses": ["8 h à 19 h"]}]


def test_la_commande_prend_le_court_sauf_refus_explicite():
    """Décision de l'opérateur du 2026-12-31 : le court d'avance, le complet au choix. Un banc qui demande le complet doit l'avoir."""
    from backend.factory.routes import NouveauTravail, Phrase

    base = {"titre": "t", "demande": "d", "projet_id": "p"}
    assert NouveauTravail(**base).court and Phrase(phrase="x").court
    assert not NouveauTravail(**base, court=False).court
    assert not pilotage.court({"changements": {"options": {"rapide": True, "court": True}}})


def test_un_modele_remplace_se_dit_dans_le_resultat():
    """2026-12-31 : Bonsai a relu une interface à la place du modèle choisi, et le résultat n'en disait rien."""
    def e(role, attendu, servi):
        return {"role": role, "modele": servi, "contexte": {"modele_attendu": attendu, "refus_modele": "pas de place"}}

    vus = pilotage.remplacements([e("UI_REVIEW", "a", "b"), e("UI_REVIEW", "a", "b"), e("CODE_REVIEW", "a", "a, c"), e("SPEC_WRITER", "a", ""),
                                  {"role": "FACTORY_BUILDER", "modele": "b", "contexte": {}}])
    assert vus == [{"role": "UI_REVIEW", "attendu": "a", "servi": "b", "raison": "pas de place"}]


def test_le_modele_attendu_est_note_a_chaque_etape(store, tmp_path):
    _, fin = _derouler(store, tmp_path, {}, options={"court": True})
    jouees = [e for e in store.executions(fin["id"]) if e["statut"] == "termine"]
    assert jouees and all("modele_attendu" in e["contexte"] for e in jouees)


def test_la_duree_se_lit_par_parcours_et_manque_sous_deux_exemples(store, tmp_path):
    from backend.factory import rapport

    for i, court in enumerate((True, True, False)):
        d = tmp_path / str(i)
        d.mkdir()
        _derouler(store, d, {}, options={"court": court})
    p = rapport.durees_par_parcours(store, "")
    assert p["court"]["travaux"] == 2 and p["court"]["duree_s"] >= 0
    assert p["complet"]["travaux"] == 1 and "duree_s" not in p["complet"]


def test_du_code_serveur_dans_app_ne_reclame_pas_la_revue_d_interface():
    """m7 du 2026-12-31 : 372 s de revue d'interface pour `app/routes/taches.py`."""
    from backend.factory import revues

    def requis(c):
        return revues.applicabilite([c], ["UI_REVIEW"])[0].requis

    assert not requis("app/routes/taches.py") and requis("app/routes/page.tsx") and requis("src/app/textes.ts")


def test_un_role_de_lecture_sur_un_projet_deja_rouge_n_est_pas_accuse():
    from types import SimpleNamespace as N

    from backend.mission import journal

    def texte(crees):
        return journal.entree("x", N(measured=True, contradicted=True, changes=N(created=crees, modified=(), deleted=()),
                                     tests={"ran": True, "passed": False}, manifeste=None, apk=None))

    assert "Ne pas repartir" not in texte(()) and "Ne pas repartir" in texte(("a.py",))
