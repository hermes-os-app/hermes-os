"""Ce que la Factory a repris du mode autonome : pause/reprise, rapport final,
apprentissage mémoire, entrée en langage naturel, jalons.

Faux exécuteur, comme `test_software_factory.py` : on prouve le pilotage, pas
qu'un modèle sait tenir un rôle (c'est la démonstration réelle qui le dira).
Chaque test nomme le défaut qu'il empêche.
"""
from __future__ import annotations

import asyncio

import pytest

from backend.factory import entree, jalons, memoire, rapport
from backend.factory.etats import Etat, TransitionInterdite, verifier
from backend.factory.orchestrateur import Orchestrateur
from backend.factory.store import StoreFactory
from backend.memory.db import init_db, make_engine, make_session_factory
from backend.tests.test_software_factory import (CHANGES, PASS, FauxExecuteur, _orch, _travail)


@pytest.fixture
def store(tmp_path):
    moteur = make_engine(str(tmp_path / "factory.db"))
    init_db(moteur)
    return StoreFactory(make_session_factory(moteur))


# ── pause / reprise ──────────────────────────────────────────────────


def test_la_pause_n_est_possible_que_sur_un_travail_actif():
    assert verifier(Etat.BUILDING, Etat.PAUSED)[1] is Etat.PAUSED
    with pytest.raises(TransitionInterdite):
        verifier(Etat.WAITING_APPROVAL, Etat.PAUSED)  # attend Aegis, pas l'opérateur
    with pytest.raises(TransitionInterdite):
        verifier(Etat.COMPLETED, Etat.PAUSED)


def test_un_travail_inactif_se_suspend_et_reprend_ou_il_etait(store, tmp_path):
    t = _travail(store, tmp_path)
    o = _orch(store, FauxExecuteur())
    store.transitionner(t["id"], Etat.TRIAGED)
    p = o.pauser(t["id"])
    assert p["statut"] == "PAUSED" and p["pause_demandee"] is False
    r = o.reprendre(t["id"])
    assert r["statut"] == "TRIAGED"  # reprise là où la pause a eu lieu, pas au début


def test_un_travail_suspendu_ne_se_deroule_pas(store, tmp_path):
    t = _travail(store, tmp_path)
    ex = FauxExecuteur()
    o = _orch(store, ex)
    o.pauser(t["id"])
    fin = asyncio.run(o.derouler(t["id"]))
    assert fin["statut"] == "PAUSED" and ex.appels == []


def test_la_pause_demandee_en_cours_de_route_est_prise_a_la_frontiere_d_etape(store, tmp_path):
    """Le rôle engagé termine (aucun n'est coupé au milieu) ; le suivant ne part pas."""
    t = _travail(store, tmp_path)

    class Pausant(FauxExecuteur):
        async def executer(self, d):
            if d.role.id == "SPEC_WRITER":
                orch.pauser(t["id"])  # l'opérateur appuie pendant le rôle
            return await super().executer(d)

    ex = Pausant()
    orch = _orch(store, ex)
    fin = asyncio.run(orch.derouler(t["id"]))
    assert fin["statut"] == "PAUSED"
    assert ex.roles() == ["SPEC_WRITER"]  # rôle engagé terminé, pas de MISSION_PLANNING
    assert store.lire(t["id"])["specification"], "la sortie du rôle engagé est gardée"
    # Reprise : le travail va au bout.
    orch.reprendre(t["id"])
    fin = asyncio.run(orch.derouler(t["id"]))
    assert fin["statut"] == "COMPLETED"


def test_reprendre_un_travail_non_suspendu_est_refuse(store, tmp_path):
    t = _travail(store, tmp_path)
    with pytest.raises(ValueError):
        _orch(store, FauxExecuteur()).reprendre(t["id"])


# ── rapport ──────────────────────────────────────────────────────────


def test_le_rapport_vient_de_la_base_et_porte_la_paire_succes_qualite(store, tmp_path):
    t = _travail(store, tmp_path)
    fin = asyncio.run(_orch(store, FauxExecuteur({"CODE_REVIEW": [CHANGES, PASS]})).derouler(t["id"]))
    assert fin["statut"] == "COMPLETED"
    r = rapport.construire(store, t["id"])
    assert r["succes"] is True and r["qualite"] == "verifiee"
    assert r["cycles"] == 2 and r["reprises"] == 1
    assert "src/calc.py" in r["fichiers"]["crees"]
    assert any("CODE_REVIEW" in lecon and "flottants" in lecon for lecon in r["lecons"])
    assert [d["vers"] for d in r["decisions"]][-1] == "COMPLETED"
    assert r["modeles"] == {"faux": r["modeles"]["faux"]}


def test_un_succes_contredit_par_le_disque_n_est_pas_un_succes(store, tmp_path):
    """Le défaut que `AutonomousReport.qualite` empêche : COMPLETED au-dessus d'une vérification contredite."""
    t = _travail(store, tmp_path)
    store.transitionner(t["id"], Etat.CANCELLED)
    r = rapport.construire(store, t["id"])
    assert r["succes"] is False and r["qualite"] == "non_mesuree"
    assert r["termine"] is True


# ── apprentissage ────────────────────────────────────────────────────


class FausseMemoire:
    def __init__(self):
        self.episodes = []

    def record_episode(self, episode, **kw):
        self.episodes.append(episode)

    def recommend_for_mission(self, mission_type, tags):
        return {"similar_missions": len(self.episodes), "similar_success_rate": 100.0,
                "similar_lessons": [l for e in self.episodes for l in e.lessons_learned
                                    if set(tags) & set(e.tags)],
                "similar_incidents": []}


@pytest.fixture
def mem():
    m = FausseMemoire()
    memoire.poser(m)
    yield m
    memoire.poser(None)


def test_un_travail_clos_ecrit_un_episode_et_le_suivant_le_relit(store, tmp_path, mem):
    t1 = _travail(store, tmp_path)
    ex = FauxExecuteur({"CODE_REVIEW": [CHANGES, PASS]})
    asyncio.run(Orchestrateur(store, ex, checkpoint=lambda w, t: "cp1",
                              apres_terminal=lambda tid: memoire.enregistrer(store, tid),
                              connaissances=memoire.connaissances).derouler(t1["id"]))
    assert len(mem.episodes) == 1
    ep = mem.episodes[0]
    assert ep.success is True and ep.mission_type == "software_factory"
    assert any("flottants" in l for l in ep.lessons_learned)

    t2 = store.creer(titre="Suite", demande="Ajoute sub", projet_id="p1", workspace=str(tmp_path),
                     criteres=[], contraintes=[], max_reprises=2, proprietaire="moi")
    ex2 = FauxExecuteur()
    asyncio.run(Orchestrateur(store, ex2, checkpoint=lambda w, t: "cp1",
                              connaissances=memoire.connaissances).derouler(t2["id"]))
    spec = next(d for d in ex2.appels if d.role.id == "SPEC_WRITER")
    assert "Travaux comparables en mémoire" in spec.prompt and "flottants" in spec.prompt


def test_une_lecon_ne_sort_pas_de_son_projet(store, tmp_path, mem):
    """Banc du 2026-11-06 : `app/depot.py:2` d'une autre mission revenait aux travaux sans lien."""
    t1 = _travail(store, tmp_path)
    asyncio.run(Orchestrateur(store, FauxExecuteur({"CODE_REVIEW": [CHANGES, PASS]}), checkpoint=lambda w, t: "cp1",
                              apres_terminal=lambda tid: memoire.enregistrer(store, tid)).derouler(t1["id"]))
    autre = {"id": "x", "projet_id": "autre-projet"}

    assert "flottants" in memoire.connaissances({"id": "y", "projet_id": t1["projet_id"]})
    assert "flottants" not in memoire.connaissances(autre)
    assert memoire.connaissances({"id": "z", "projet_id": ""}) == ""
    assert memoire.reproches_recurrents(store, {"id": "z", "projet_id": ""}) == []


def test_sans_memoire_le_travail_tourne_quand_meme(store, tmp_path):
    memoire.poser(None)
    t = _travail(store, tmp_path)
    fin = asyncio.run(Orchestrateur(store, FauxExecuteur(), checkpoint=lambda w, t: "cp1",
                                    apres_terminal=lambda tid: memoire.enregistrer(store, tid),
                                    connaissances=memoire.connaissances).derouler(t["id"]))
    assert fin["statut"] == "COMPLETED"


def test_une_memoire_en_panne_n_echoue_pas_un_travail(store, tmp_path):
    class Cassee(FausseMemoire):
        def record_episode(self, *a, **k):
            raise RuntimeError("base verrouillée")

    memoire.poser(Cassee())
    try:
        t = _travail(store, tmp_path)
        fin = asyncio.run(Orchestrateur(store, FauxExecuteur(), checkpoint=lambda w, t: "cp1",
                                        apres_terminal=lambda tid: memoire.enregistrer(store, tid)
                                        ).derouler(t["id"]))
        assert fin["statut"] == "COMPLETED"
    finally:
        memoire.poser(None)


# ── langage naturel ──────────────────────────────────────────────────

PROJETS = [{"id": "p1", "name": "Hermes OS"}, {"id": "p2", "name": "Hermes"}, {"id": "p3", "name": "Carnet360"}]


def test_le_projet_est_reconnu_par_son_nom_le_plus_long():
    r = entree.resoudre("Ajoute un export CSV dans Hermes OS. Avec tests.", PROJETS)
    assert r["projet_id"] == "p1" and r["titre"] == "Ajoute un export CSV dans Hermes OS."


def test_un_projet_non_cite_n_est_pas_devine():
    with pytest.raises(entree.ProjetAmbigu) as e:
        entree.resoudre("Ajoute un export CSV", PROJETS)
    assert {p["id"] for p in e.value.candidats} == {"p1", "p2", "p3"}


def test_deux_projets_cites_sont_ambigus():
    with pytest.raises(entree.ProjetAmbigu) as e:
        entree.resoudre("Copie le module de Carnet360 vers Hermes", PROJETS)
    assert {p["id"] for p in e.value.candidats} == {"p2", "p3"}


def test_un_projet_donne_doit_etre_autorise():
    with pytest.raises(entree.ProjetAmbigu):
        entree.resoudre("Fais x", PROJETS, projet_id="inconnu")
    assert entree.resoudre("Fais x", PROJETS, projet_id="p3")["projet_id"] == "p3"


# ── jalons ───────────────────────────────────────────────────────────


class Banc:
    """Programmes branchés sur un vrai store et un faux lanceur : le travail
    d'un jalon est créé en base ; on le clôt à la main pour tester l'enchaînement."""

    def __init__(self, store, workspace):
        self.store, self.lances = store, []
        self.workspace = str(workspace)

        def ouvrir(**kw):
            ouvert = next((t for t in store.lister() if t["projet_id"] == kw["projet_id"]
                           and t["statut"] not in ("COMPLETED", "FAILED", "CANCELLED")), None)
            if ouvert:
                raise jalons.ProjetOccupe(ouvert["id"])
            return store.creer(max_reprises=2, proprietaire="moi", **kw)

        self.prog = jalons.Programmes(store, ouvrir_travail=ouvrir, lancer=self.lances.append)

    def creer(self, n=3):
        return self.prog.creer(titre="Gros projet", demande="tout", projet_id="p1",
                               workspace=self.workspace,
                               jalons=[{"titre": f"J{i}", "demande": f"fais {i}"} for i in range(1, n + 1)])

    def terminer(self, tid, vers="COMPLETED"):
        """Clore par un chemin que la machine à états autorise (pas de saut)."""
        if vers == "COMPLETED":
            for etat in ("TRIAGED", "SPECIFIED", "PLANNED", "BUILDING", "VERIFYING", "REVIEWING", "AUDITING"):
                self.store.transitionner(tid, etat)
        self.store.transitionner(tid, vers)

    def clore(self, tid, vers="COMPLETED"):
        self.terminer(tid, vers)
        return self.prog.avancer_pour_travail(tid)


def test_rien_ne_tourne_avant_la_validation_du_plan(store, tmp_path):
    b = Banc(store, tmp_path)
    p = b.creer()
    assert p["statut"] == "propose" and b.lances == [] and store.lister() == []


def test_les_jalons_s_enchainent_un_travail_apres_l_autre(store, tmp_path):
    b = Banc(store, tmp_path)
    p = b.prog.valider(b.creer()["id"])
    assert len(b.lances) == 1 and p["jalons"][0]["statut"] == "en_cours"
    b.clore(b.lances[0])
    assert len(b.lances) == 2, "le jalon 2 part à la clôture du 1"
    t2 = store.lire(b.lances[1])
    assert any("jalon 1" in c.lower() for c in t2["contraintes"]), "le jalon suivant sait ce qui est livré"
    b.clore(b.lances[1])
    b.clore(b.lances[2])
    fin = store.lire_programme(p["id"])
    assert fin["statut"] == "termine" and all(j["statut"] == "termine" for j in fin["jalons"])


def test_un_jalon_echoue_bloque_le_programme_au_lieu_d_etre_saute(store, tmp_path):
    """Sauter un jalon bâtirait le suivant sur un livrable absent."""
    b = Banc(store, tmp_path)
    p = b.prog.valider(b.creer()["id"])
    b.clore(b.lances[0], "FAILED")
    p = store.lire_programme(p["id"])
    assert p["statut"] == "bloque" and "jalon 1" in p["raison"]
    assert len(b.lances) == 1


def test_reprendre_relance_un_travail_neuf_sur_le_jalon_echoue(store, tmp_path):
    b = Banc(store, tmp_path)
    p = b.prog.valider(b.creer()["id"])
    b.clore(b.lances[0], "FAILED")
    b.prog.reprendre(p["id"])
    assert len(b.lances) == 2 and b.lances[1] != b.lances[0]
    assert store.lire_programme(p["id"])["jalons"][0]["travail_id"] == b.lances[1]


def test_un_redemarrage_rattrape_le_jalon_clos_pendant_l_arret(store, tmp_path):
    b = Banc(store, tmp_path)
    p = b.prog.valider(b.creer()["id"])
    b.terminer(b.lances[0])  # clos sans callback : backend arrêté
    b.prog.reconcilier()
    assert len(b.lances) == 2
    assert store.lire_programme(p["id"])["jalons"][0]["statut"] == "termine"


def test_un_projet_occupe_retient_le_jalon_sans_le_perdre(store, tmp_path):
    b = Banc(store, tmp_path)
    store.creer(titre="autre", demande="x", projet_id="p1", workspace=str(tmp_path),
                criteres=[], contraintes=[], max_reprises=2, proprietaire="moi")
    p = b.prog.valider(b.creer(1)["id"])
    assert b.lances == [] and p["statut"] == "en_cours" and "attente" in p["raison"]


def test_un_programme_sans_jalon_ou_trop_long_est_refuse(store, tmp_path):
    b = Banc(store, tmp_path)
    with pytest.raises(jalons.ProgrammeInvalide):
        b.prog.creer(titre="t", demande="d", projet_id="p1", workspace=b.workspace, jalons=[])
    with pytest.raises(jalons.ProgrammeInvalide):
        b.prog.creer(titre="t", demande="d", projet_id="p1", workspace=b.workspace,
                     jalons=[{"titre": "x", "demande": "y"}] * (jalons.MAX_JALONS + 1))


def test_les_jalons_proposes_suivent_l_ordre_des_dependances():
    plan = [{"id": "b", "titre": "B", "objectif": "faire B", "depend_de": ["a"], "livrables": [], "validation": "pytest"},
            {"id": "a", "titre": "A", "objectif": "faire A", "depend_de": [], "livrables": [], "validation": ""}]
    assert [j["titre"] for j in jalons.jalons_depuis_plan(plan)] == ["A", "B"]


def test_la_proposition_de_jalons_passe_par_le_role_de_planification(store, tmp_path):
    from backend.factory.roles import registre

    plan = ('```json\n{"taches": [{"id": "t1", "titre": "Socle", "objectif": "bâtir le socle", "depend_de": [], '
            '"livrables": [], "validation": "pytest"}, {"id": "t2", "titre": "API", "objectif": "l\'API", '
            '"depend_de": ["t1"], "livrables": [], "validation": ""}]}\n```')
    ex = FauxExecuteur({"MISSION_PLANNING": [plan]})
    b = Banc(store, tmp_path)
    p = store.creer_programme(titre="Gros", demande="un gros projet", projet_id="p1",
                              workspace=str(tmp_path), jalons=[])
    liste = asyncio.run(jalons.proposer_jalons(ex, registre(), p))
    assert [j["titre"] for j in liste] == ["Socle", "API"]
    assert ex.roles() == ["MISSION_PLANNING"]
    saved = b.prog.enregistrer_proposition(p["id"], liste)
    assert saved["statut"] == "propose" and b.lances == []


# ── routes ───────────────────────────────────────────────────────────


@pytest.fixture
def api(store, tmp_path, monkeypatch):
    from types import SimpleNamespace

    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from backend.factory import routes as froutes
    from backend.factory import service
    from backend.projects import store as pstore

    ws = tmp_path / "ws"
    ws.mkdir()
    monkeypatch.setattr(service, "_orchestrateur", _orch(store, FauxExecuteur()))
    monkeypatch.setattr(service, "_programmes", None)
    # Le lancement réel ouvre une tâche de fond : ici on n'en veut pas.
    monkeypatch.setattr(service, "lancer", lambda tid: True)
    monkeypatch.setattr(pstore, "authorized_root", lambda pid: str(ws) if pid in ("p1", "p2") else None)
    monkeypatch.setattr(pstore, "get_project_store", lambda: SimpleNamespace(list=lambda: [
        SimpleNamespace(id="p1", name="Carnet360"), SimpleNamespace(id="p2", name="Atelier"),
        SimpleNamespace(id="p9", name="Fantome")]))
    app = FastAPI()
    app.include_router(froutes.router, prefix="/api/v1")
    return TestClient(app)


def test_pause_reprise_et_rapport_par_l_api(api):
    r = api.post("/api/v1/factory/travaux", json={"titre": "T", "demande": "D", "projet_id": "p1",
                                                   "demarrer": False})
    tid = r.json()["id"]
    assert "PAUSED" in r.json()["transitions_permises"]
    p = api.post(f"/api/v1/factory/travaux/{tid}/pause")
    assert p.status_code == 200 and p.json()["statut"] == "PAUSED"
    assert api.post(f"/api/v1/factory/travaux/{tid}/pause").status_code == 409  # déjà suspendu
    assert api.post(f"/api/v1/factory/travaux/{tid}/demarrer").status_code == 409
    assert api.post(f"/api/v1/factory/travaux/{tid}/reprendre").json()["statut"] == "RECEIVED"
    assert api.post(f"/api/v1/factory/travaux/{tid}/reprendre").status_code == 409
    rap = api.get(f"/api/v1/factory/travaux/{tid}/rapport").json()
    assert rap["succes"] is False and rap["termine"] is False
    assert [d["raison"] for d in rap["decisions"]][-2:] == ["pause_operateur", "reprise"]


def test_une_phrase_devient_un_travail_si_le_projet_est_reconnu(api):
    r = api.post("/api/v1/factory/travaux/depuis-phrase",
                 json={"phrase": "Ajoute un export CSV à Carnet360", "demarrer": False})
    assert r.status_code == 200 and r.json()["projet_id"] == "p1"
    assert r.json()["demande"] == "Ajoute un export CSV à Carnet360"


def test_une_phrase_sans_projet_reconnu_rend_les_candidats_autorises_seulement(api):
    r = api.post("/api/v1/factory/travaux/depuis-phrase", json={"phrase": "Ajoute un export CSV"})
    assert r.status_code == 422
    # Fantome n'est pas autorisé : il n'est jamais proposé comme workspace.
    assert {c["id"] for c in r.json()["detail"]["candidats"]} == {"p1", "p2"}


def test_un_programme_se_cree_se_valide_puis_s_annule_par_l_api(api):
    corps = {"titre": "Gros", "demande": "tout", "projet_id": "p1",
             "jalons": [{"titre": "J1", "demande": "un"}, {"titre": "J2", "demande": "deux"}]}
    p = api.post("/api/v1/factory/programmes", json=corps).json()
    assert p["statut"] == "propose" and len(p["jalons"]) == 2
    assert api.post("/api/v1/factory/programmes", json={**corps, "projet_id": "pX"}).status_code == 400
    vide = api.post("/api/v1/factory/programmes", json={**corps, "jalons": []}).json()
    assert api.post(f"/api/v1/factory/programmes/{vide['id']}/valider", json={}).status_code == 409
    v = api.post(f"/api/v1/factory/programmes/{p['id']}/valider", json={}).json()
    assert v["statut"] == "en_cours" and v["jalons"][0]["travail_id"]
    tid = v["jalons"][0]["travail_id"]
    a = api.post(f"/api/v1/factory/programmes/{p['id']}/annuler").json()
    assert a["statut"] == "annule"
    assert api.get(f"/api/v1/factory/travaux/{tid}").json()["statut"] == "CANCELLED"
    assert api.post(f"/api/v1/factory/programmes/{p['id']}/annuler").status_code == 409
    assert api.get("/api/v1/factory/programmes/inconnu").status_code == 404
