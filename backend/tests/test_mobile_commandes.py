"""Hermes Mobile — couche de commandes (§9.3b Lot B).

Les incidents empêchés :

* une phrase dictée qui déclenche une modification sans que l'opérateur
  ait vu ce qui allait être fait (Whisper qui entend « arrête » pour
  « reprends ») ;
* une commande qui ferait plus que l'appareil — appel privilégié, portée
  ignorée, accord en arborescence glissé depuis le téléphone ;
* une phrase ordinaire avalée par la couche de commandes au lieu d'aller à
  l'agent (« recherche les dernières infos sur Qwen3 »).
"""
from __future__ import annotations

import asyncio
import os

import pytest
from starlette.testclient import TestClient

from backend.mobile import appareils, commandes
from backend.mobile.appareils import PORTEES, RegistreAppareils
from backend.mobile.commandes import Interpretation, Pilote, interpreter


# ── Reconnaissance ─────────────────────────────────────────────────────

@pytest.mark.parametrize("phrase,commande", [
    # Les exemples du cahier des charges, tels que Whisper les rend.
    ("Lance une mission pour analyser mon projet LifeQuest.", "mission.create"),
    ("Hermes, lance une mission pour analyser mon projet LifeQuest", "mission.create"),
    ("Où en est la mission ?", "mission.status"),
    ("Quel est l'état de la mission ?", "mission.status"),
    ("Mets-la en pause.", "mission.pause"),
    ("Mets la mission en pause", "mission.pause"),
    ("Reprends la mission.", "mission.resume"),
    ("Annule la mission", "mission.cancel"),
    ("Démarre la mission", "mission.start"),
    ("Lance le benchmark ToolCall-15.", "benchmark.start"),
    ("Lance le benchmark toolcall 15 sur qwen", "benchmark.start"),
    ("Arrête le benchmark", "benchmark.cancel"),
    ("Quel modèle est actuellement chargé ?", "runtime.models"),
    ("Y a-t-il des approbations en attente ?", "approval.list"),
    ("Accorde la demande", "approval.accept"),
    ("Refuse la demande", "approval.reject"),
    ("Mets le travail en pause", "travail.pause"),
    ("Où en est le travail ?", "travail.status"),
    ("Où en est Hermes ?", "system.status"),
    # Les pronoms ne volent pas l'objet nommé après eux.
    ("Reprends-la.", "mission.resume"),
    ("Annule-la", "mission.cancel"),
    ("Arrête le travail", "travail.cancel"),
    ("Annule le benchmark", "benchmark.cancel"),
    ("Démarre le benchmark doc QA", "benchmark.start"),
])
def test_les_phrases_du_cahier_sont_reconnues(phrase, commande):
    i = interpreter(phrase)
    assert i is not None and i.commande == commande, (phrase, i)


@pytest.mark.parametrize("phrase", [
    "Hermes, recherche les dernières informations sur Qwen3.",
    "Explique-moi le cache KV",
    "Écris un poème sur la mission Apollo",
    "Lance le benchmark de mes rêves",  # suite inconnue : pas une commande
    "",
])
def test_une_phrase_ordinaire_va_a_l_agent(phrase):
    assert interpreter(phrase) is None


def test_l_objectif_garde_accents_et_majuscules():
    i = interpreter("Lance une mission pour analyser mon projet LifeQuest et résumer l'état.")
    assert i.arguments["objectif"] == "analyser mon projet LifeQuest et résumer l'état"


def test_le_banc_retient_la_suite_et_le_modele_dit():
    i = interpreter("Lance le benchmark ToolCall-15 sur qwen 3.6")
    assert i.arguments["suite"] == "toolcall15"
    assert i.arguments["modele_dit"] == "qwen 3 6"


# ── Pilote, avec des routes doublées ───────────────────────────────────

class Routes:
    """Ce que les vraies routes rendraient, et le journal des appels."""

    def __init__(self):
        self.appels: list[tuple[str, str, dict | None]] = []
        self.missions = [
            {"mission_id": "m-ancienne", "title": "Ancienne", "status": "completed", "nodes": 2},
            {"mission_id": "m-1", "title": "Analyser LifeQuest", "status": "running", "nodes": 4},
        ]
        self.approbations = [{"id": "ap-1", "description": "écrire README.md", "status": "pending"}]
        self.interrompues: list[dict] = []

    async def __call__(self, methode, chemin, corps):
        self.appels.append((methode, chemin, corps))
        if methode == "GET" and chemin == "/api/v1/missions":
            return 200, {"missions": self.missions}
        if methode == "POST" and chemin == "/api/v1/missions":
            return 200, {"mission_id": "m-neuve", "nodes": 4, "status": "created"}
        if methode == "POST" and chemin.startswith("/api/v1/missions/"):
            verbe = chemin.split("/")[-1].split("?")[0]
            return 200, {"status": {"pause": "paused", "resume": "running",
                                    "start": "running", "cancel": "cancelled"}[verbe]}
        if chemin.startswith("/api/v1/missions/") and chemin.endswith("/progress"):
            return 200, {"total": 4, "completed": 1, "failed": 0}
        if chemin == "/api/v1/runtime/resources/loaded-models":
            return 200, {"models": [{"name": "qwen3.6-35b-a3b"}]}
        if chemin == "/api/v1/models/benchmark-suite/roles":
            return 200, {"fleet": [{"tag": "qwen3.6-35b-a3b"}, {"tag": "gemma4-12b"}]}
        if chemin == "/api/v1/models/benchmark-suite/reconnues/runs":
            return 200, {"success": True, "run_id": "rec_1"}
        if chemin.startswith("/api/v1/cockpit/overview"):
            return 200, {"compte": {"actives": 1, "interrompues": len(self.interrompues)},
                         "travail": {"actives": [], "interrompues": self.interrompues}}
        if chemin.startswith("/api/v1/security/approvals"):
            return 200, self.approbations
        if methode == "DECISION":
            return 200, {"id": chemin, "status": "approved"}
        return 404, {"detail": "inconnu"}


def _executer(coro):
    return asyncio.run(coro)


def test_une_lecture_s_execute_sans_confirmation():
    routes, pilote = Routes(), Pilote()
    r = _executer(pilote.proposer(routes, "app", PORTEES, interpreter("Quel modèle est chargé ?")))
    assert r.ok and r.proposition is None
    assert "qwen3.6-35b-a3b" in r.message


def test_une_modification_devient_une_proposition_sans_rien_executer():
    routes, pilote = Routes(), Pilote()
    r = _executer(pilote.proposer(routes, "app", PORTEES, interpreter("Mets-la en pause")))
    assert r.ok and r.proposition is not None
    # La mission visée est nommée avant la confirmation.
    assert "Analyser LifeQuest" in r.proposition["libelle"]
    assert not [a for a in routes.appels if a[0] == "POST"]


def test_la_confirmation_execute_exactement_ce_qui_a_ete_montre():
    routes, pilote = Routes(), Pilote()
    r = _executer(pilote.proposer(routes, "app", PORTEES, interpreter("Mets la mission en pause")))
    p = pilote.prendre(r.proposition["id"], "app")
    res = _executer(pilote.executer(routes, "app", PORTEES, p.commande, p.arguments))
    assert res.ok and "pause" in res.message
    assert ("POST", "/api/v1/missions/m-1/pause", None) in routes.appels


def test_une_proposition_ne_sert_qu_une_fois_et_qu_a_son_appareil():
    routes, pilote = Routes(), Pilote()
    r = _executer(pilote.proposer(routes, "app", PORTEES, interpreter("Annule la mission")))
    with pytest.raises(commandes.ErreurCommande):
        pilote.prendre(r.proposition["id"], "autre-appareil")
    pilote.prendre(r.proposition["id"], "app")
    with pytest.raises(commandes.ErreurCommande):
        pilote.prendre(r.proposition["id"], "app")


def test_une_proposition_expire():
    t = [0.0]
    routes, pilote = Routes(), Pilote(horloge=lambda: t[0])
    r = _executer(pilote.proposer(routes, "app", PORTEES, interpreter("Annule la mission")))
    t[0] += commandes.DUREE_PROPOSITION_S + 1
    with pytest.raises(commandes.ErreurCommande, match="expirée"):
        pilote.prendre(r.proposition["id"], "app")


def test_la_creation_dit_le_nombre_de_taches_et_l_attente():
    routes, pilote = Routes(), Pilote()
    res = _executer(pilote.executer(routes, "app", PORTEES, "mission.create",
                                    {"objectif": "analyser mon projet LifeQuest"}))
    assert res.message == "Mission créée. 4 tâches. En attente de démarrage."
    # « Démarre-la » vise ensuite celle qu'on vient de créer.
    routes.missions.append({"mission_id": "m-neuve", "title": "analyser", "status": "created"})
    r = _executer(pilote.proposer(routes, "app", PORTEES, interpreter("Démarre la mission")))
    assert r.proposition["arguments"] == {"mission_id": "m-neuve"}


def test_le_demarrage_est_detache():
    """Un téléphone ne tient pas une requête ouverte pendant toute une
    mission."""
    routes, pilote = Routes(), Pilote()
    _executer(pilote.executer(routes, "app", PORTEES, "mission.start", {"mission_id": "m-1"}))
    assert ("POST", "/api/v1/missions/m-1/start?detache=true", None) in routes.appels


def test_sans_mission_dans_le_bon_etat_on_le_dit():
    routes, pilote = Routes(), Pilote()
    routes.missions = [{"mission_id": "m", "title": "x", "status": "completed"}]
    r = _executer(pilote.proposer(routes, "app", PORTEES, interpreter("Mets la mission en pause")))
    assert not r.ok and r.proposition is None


def test_une_portee_absente_refuse_la_commande():
    routes, pilote = Routes(), Pilote()
    r = _executer(pilote.proposer(routes, "app", ("chat",), interpreter("Mets la mission en pause")))
    assert not r.ok and "missions" in r.message
    assert routes.appels == []


def test_une_mission_interrompue_n_est_pas_visee_par_pause():
    """Mesuré le 2026-10-08 : des missions `running` sans rien qui les fasse
    avancer, après un redémarrage. « Mets-la en pause » ne doit pas viser un
    fantôme — la situation du Cockpit sait lesquelles le sont."""
    routes, pilote = Routes(), Pilote()
    routes.missions.append({"mission_id": "m-fantome", "title": "Fantôme", "status": "running"})
    routes.interrompues = [{"mission_id": "m-fantome", "goal_id": ""}]
    r = _executer(pilote.proposer(routes, "app", PORTEES, interpreter("Mets la mission en pause")))
    assert r.proposition["arguments"] == {"mission_id": "m-1"}


def test_annuler_peut_viser_une_mission_interrompue():
    routes, pilote = Routes(), Pilote()
    routes.missions = [{"mission_id": "m-fantome", "title": "Fantôme", "status": "running"}]
    routes.interrompues = [{"mission_id": "m-fantome", "goal_id": ""}]
    r = _executer(pilote.proposer(routes, "app", PORTEES, interpreter("Annule la mission")))
    assert r.proposition["arguments"] == {"mission_id": "m-fantome"}
    r = _executer(pilote.proposer(routes, "app", PORTEES, interpreter("Mets la mission en pause")))
    assert not r.ok


def test_l_etat_du_systeme_distingue_en_cours_et_interrompu():
    routes, pilote = Routes(), Pilote()
    routes.interrompues = [{"mission_id": "a"}, {"mission_id": "b"}, {"goal_id": "c"}]
    r = _executer(pilote.proposer(routes, "app", PORTEES, interpreter("Où en est Hermes ?")))
    assert "1 travail en cours" in r.message
    assert "3 interrompus" in r.message


def test_le_banc_prend_le_modele_charge_quand_rien_n_est_dit():
    routes, pilote = Routes(), Pilote()
    r = _executer(pilote.proposer(routes, "app", PORTEES,
                                  interpreter("Lance le benchmark ToolCall-15")))
    assert r.proposition["arguments"] == {"suite": "toolcall15", "modele": "qwen3.6-35b-a3b"}


def test_le_banc_refuse_un_modele_inconnu_de_la_flotte():
    routes, pilote = Routes(), Pilote()
    r = _executer(pilote.proposer(routes, "app", PORTEES,
                                  interpreter("Lance le benchmark ToolCall-15 sur llama")))
    assert not r.ok and "inconnu" in r.message


def test_l_accord_du_telephone_passe_par_la_decision_forcee():
    routes, pilote = Routes(), Pilote()
    r = _executer(pilote.proposer(routes, "app", PORTEES, interpreter("Accorde la demande")))
    assert "écrire README.md" in r.proposition["libelle"]
    p = pilote.prendre(r.proposition["id"], "app")
    _executer(pilote.executer(routes, "app", PORTEES, p.commande, p.arguments))
    assert ("DECISION", "ap-1", {"approved": True}) in routes.appels


def test_plusieurs_demandes_en_attente_ne_sont_pas_devinees():
    routes, pilote = Routes(), Pilote()
    routes.approbations.append({"id": "ap-2", "description": "y", "status": "pending"})
    r = _executer(pilote.proposer(routes, "app", PORTEES, interpreter("Accorde la demande")))
    assert not r.ok and "2 demandes" in r.message


# ── Bout en bout, sur l'application réelle ──────────────────────────────

@pytest.fixture
def registre(tmp_path):
    r = RegistreAppareils(tmp_path / "appareils.db")
    appareils.remplacer_registre(r)
    yield r
    appareils.remplacer_registre(None)


@pytest.fixture(scope="module")
def app():
    from backend.main import create_app
    return create_app()


def _appareil(app, portees=None) -> tuple[TestClient, dict]:
    c = TestClient(app)
    c.headers.pop("X-Hermes-Token", None)
    op = {"X-Hermes-Token": os.environ["HERMES_API_TOKEN"]}
    code = c.post("/api/v1/mobile/pairing", headers=op,
                  json={"scopes": portees} if portees else {}).json()["code"]
    jeton = c.post("/api/v1/mobile/pair", json={"code": code}).json()["access_token"]
    return c, {"Authorization": f"Bearer {jeton}"}


def test_une_phrase_non_reconnue_rend_command_null(app, registre):
    c, bearer = _appareil(app)
    r = c.post("/api/v1/mobile/commands/interpret", headers=bearer,
               json={"text": "Recherche les dernières informations sur Qwen3"})
    assert r.status_code == 200 and r.json() == {"command": None}


def test_le_parcours_complet_sur_les_vraies_routes(app, registre, monkeypatch):
    """Phrase → proposition → confirmation → route réelle des missions,
    rejugée par la garde avec le jeton de l'appareil."""
    from backend.mission import routes as mission_routes

    # Pas de planification réelle : elle appellerait le modèle.
    monkeypatch.setattr(mission_routes, "_plan_nodes", lambda mission, payload: ([], []))
    c, bearer = _appareil(app)
    r = c.post("/api/v1/mobile/commands/interpret", headers=bearer,
               json={"text": "Lance une mission pour analyser mon projet LifeQuest"}).json()
    assert r["command"] == "mission.create" and r["proposition"]
    avant = {m.mission_id for m in mission_routes._missions.values()}
    r = c.post("/api/v1/mobile/commands/execute", headers=bearer,
               json={"proposition_id": r["proposition"]["id"]}).json()
    assert r["ok"], r
    nouvelles = {m.mission_id for m in mission_routes._missions.values()} - avant
    assert len(nouvelles) == 1
    mission = mission_routes._missions[nouvelles.pop()]
    assert mission.objective == "analyser mon projet LifeQuest"


def test_la_commande_ne_depasse_pas_les_portees_de_l_appareil(app, registre):
    """Même nommée explicitement, une commande hors portée est refusée."""
    c, bearer = _appareil(app, ["chat"])
    r = c.post("/api/v1/mobile/commands/interpret", headers=bearer,
               json={"command": "mission.status"}).json()
    assert r["ok"] is False and "missions" in r["message"]


def test_les_commandes_exigent_un_appareil(app, registre):
    c = TestClient(app)  # jeton d'API, pas d'appareil
    r = c.post("/api/v1/mobile/commands/interpret", json={"text": "Où en est Hermes ?"})
    assert r.status_code == 403


def test_une_proposition_d_un_autre_appareil_est_un_409(app, registre, monkeypatch):
    a, bearer_a = _appareil(app)
    _, bearer_b = _appareil(app)
    from backend.mission import routes as mission_routes

    monkeypatch.setattr(mission_routes, "_plan_nodes", lambda mission, payload: ([], []))
    p = a.post("/api/v1/mobile/commands/interpret", headers=bearer_a,
               json={"text": "Lance une mission pour tester"}).json()["proposition"]
    r = a.post("/api/v1/mobile/commands/execute", headers=bearer_b,
               json={"proposition_id": p["id"]})
    assert r.status_code == 409


def test_interpret_avec_commande_nommee_inconnue_est_un_422(app, registre):
    c, bearer = _appareil(app)
    r = c.post("/api/v1/mobile/commands/interpret", headers=bearer,
               json={"command": "system.shutdown"})
    assert r.status_code == 422


def test_la_porte_refuse_un_chemin_qui_sort_du_client(tmp_path):
    """Sans client HTTP qui normalise : la porte elle-même doit tenir."""
    from backend.mobile.porte import PorteMobile

    (tmp_path / "client").mkdir()
    (tmp_path / "secret.txt").write_text("secret")
    porte = PorteMobile(lambda *a: None, racine_client=tmp_path / "client")
    envoyes = []

    async def send(m):
        envoyes.append(m)

    asyncio.run(porte._statique({"method": "GET"}, send, "/mobile/../secret.txt"))
    assert envoyes[0]["status"] == 404


# ── Projet de travail (2026-10-08) ──────────────────────────────────────
# L'incident : une mission lancée du téléphone n'avait aucun projet — donc
# aucun outil de fichier — et rien ne le disait avant la confirmation.

class RoutesAvecProjets(Routes):
    def __init__(self):
        super().__init__()
        self.projets = {
            "p-ok": {"id": "p-ok", "name": "Jardin", "root_path": "/home/x/Projects/Jardin",
                     "status": "active", "validation_status": "valid"},
            "p-ko": {"id": "p-ko", "name": "Vieux", "root_path": "/home/x/Projects/Vieux",
                     "status": "active", "validation_status": "invalid"},
        }

    async def __call__(self, methode, chemin, corps):
        if methode == "GET" and chemin.startswith("/api/v1/projects/"):
            self.appels.append((methode, chemin, corps))
            p = self.projets.get(chemin.rsplit("/", 1)[-1])
            return (200, p) if p else (404, {"detail": "inconnu"})
        if methode == "PROJET":
            self.appels.append((methode, chemin, corps))
            return 200, {"projet_id": "p-neuf", "nom": chemin,
                         "chemin": f"/home/x/Projects/{chemin}"}
        if methode == "POST" and chemin == "/api/v1/factory/travaux/depuis-phrase":
            self.appels.append((methode, chemin, corps))
            return 200, {"id": "fact_1", "statut": "RUNNING"}
        if methode == "GET" and chemin == "/api/v1/factory/travaux":
            return 200, [{"id": "fact_2", "titre": "Écrire le script", "statut": "BUILDING"},
                         {"id": "fact_1", "titre": "Ancien travail", "statut": "COMPLETED"}]
        if methode == "POST" and chemin == "/api/v1/factory/travaux/fact_2/pause":
            self.appels.append((methode, chemin, corps))
            return 200, {"id": "fact_2", "statut": "PAUSED"}
        return await super().__call__(methode, chemin, corps)


def _proposer(routes, commande, arguments):
    return _executer(Pilote().proposer(routes, "app", PORTEES, Interpretation(commande, arguments)))


def test_sans_projet_la_proposition_dit_qu_aucun_fichier_ne_sera_ecrit():
    r = _proposer(RoutesAvecProjets(), "mission.create", {"objectif": "écrire un README"})
    assert "sans projet" in r.proposition["libelle"]
    assert "projet_id" not in r.proposition["arguments"]


def test_la_mission_dans_un_projet_porte_ses_deux_liens():
    """`project_id` pour les outils de fichier, `local_path` pour Aegis :
    l'un sans l'autre, la mission est refusée ou aveugle."""
    routes, pilote = RoutesAvecProjets(), Pilote()
    r = _executer(pilote.proposer(routes, "app", PORTEES, Interpretation(
        "mission.create", {"objectif": "écrire un README", "projet_id": "p-ok"})))
    assert "dans le projet « Jardin »" in r.proposition["libelle"]
    p = pilote.prendre(r.proposition["id"], "app")
    _executer(pilote.executer(routes, "app", PORTEES, p.commande, p.arguments))
    charge = next(c for m, ch, c in routes.appels if m == "POST" and ch == "/api/v1/missions")
    assert charge["project_id"] == "p-ok"
    assert charge["local_path"] == "/home/x/Projects/Jardin"


def test_le_travail_dans_un_projet_porte_son_projet():
    routes, pilote = RoutesAvecProjets(), Pilote()
    r = _executer(pilote.proposer(routes, "app", PORTEES, Interpretation(
        "travail.create", {"objectif": "ranger les notes", "projet_id": "p-ok"})))
    p = pilote.prendre(r.proposition["id"], "app")
    _executer(pilote.executer(routes, "app", PORTEES, p.commande, p.arguments))
    demande = next(c for m, ch, c in routes.appels if ch == "/api/v1/factory/travaux/depuis-phrase")
    assert demande["projet_id"] == "p-ok"


def test_mettre_le_travail_en_pause_vise_le_plus_recent_qui_avance():
    """L'ancien moteur autonome recevait ce but ; c'est la Factory désormais. Le
    travail visé est le plus récent dans un état où la pause a un sens — pas un
    travail terminé."""
    routes, pilote = RoutesAvecProjets(), Pilote()
    r = _executer(pilote.proposer(routes, "app", PORTEES, Interpretation("travail.pause", {})))
    assert "Écrire le script" in r.proposition["libelle"]
    p = pilote.prendre(r.proposition["id"], "app")
    _executer(pilote.executer(routes, "app", PORTEES, p.commande, p.arguments))
    assert any(ch == "/api/v1/factory/travaux/fact_2/pause" for m, ch, c in routes.appels)


@pytest.mark.parametrize("projet_id,motif", [("p-ko", "pas validé"), ("p-absent", "introuvable")])
def test_un_projet_non_valide_est_refuse_avant_la_confirmation(projet_id, motif):
    """Aegis refuserait la mission au lancement ; le dire avant de proposer."""
    routes = RoutesAvecProjets()
    r = _proposer(routes, "mission.create", {"objectif": "x", "projet_id": projet_id})
    assert not r.ok and r.proposition is None and motif in r.message
    assert not [a for a in routes.appels if a[0] == "POST"]


def test_creer_un_projet_est_une_proposition_qui_ne_prend_qu_un_nom():
    routes, pilote = RoutesAvecProjets(), Pilote()
    r = _executer(pilote.proposer(routes, "app", PORTEES, Interpretation(
        "project.create", {"nom": "Jardin 2", "chemin": "/etc"})))
    assert r.proposition["arguments"] == {"nom": "Jardin 2"}
    assert "~/Projects/Jardin 2" in r.proposition["libelle"]
    assert routes.appels == []
    p = pilote.prendre(r.proposition["id"], "app")
    res = _executer(pilote.executer(routes, "app", PORTEES, p.commande, p.arguments))
    assert res.ok and res.donnees["projet_id"] == "p-neuf"
    assert ("PROJET", "Jardin 2", None) in routes.appels


@pytest.mark.parametrize("nom", ["", "../etc", "/etc", "a/b", ".cache"])
def test_un_nom_de_projet_qui_sort_de_la_racine_est_refuse(nom):
    r = _proposer(RoutesAvecProjets(), "project.create", {"nom": nom})
    assert not r.ok and r.proposition is None


def test_creer_un_projet_exige_la_portee_missions_ou_autonome():
    r = _executer(Pilote().proposer(RoutesAvecProjets(), "app", ("chat",),
                                    Interpretation("project.create", {"nom": "Jardin"})))
    assert not r.ok


@pytest.fixture
def projets_isoles(tmp_path, monkeypatch):
    """Jamais de dossier dans le vrai ~/Projects ni de projet dans le vrai
    magasin pendant un test."""
    from backend.projects import espace
    from backend.tests.test_mission_du_chat_a_un_workspace import _Magasin

    magasin = _Magasin()
    monkeypatch.setattr(espace, "racine_des_projets", lambda: tmp_path / "Projects")
    monkeypatch.setattr("backend.projects.store.get_project_store", lambda: magasin)
    return tmp_path / "Projects"


def _creer_par_commande(c, bearer, nom):
    r = c.post("/api/v1/mobile/commands/interpret", headers=bearer,
               json={"command": "project.create", "arguments": {"nom": nom}}).json()
    if not r.get("proposition"):
        return r
    return c.post("/api/v1/mobile/commands/execute", headers=bearer,
                  json={"proposition_id": r["proposition"]["id"]}).json()


def test_la_commande_cree_le_dossier_et_le_valide(app, registre, projets_isoles):
    c, bearer = _appareil(app)
    r = _creer_par_commande(c, bearer, "Jardin")
    assert r["ok"], r
    assert r["donnees"]["chemin"] == str(projets_isoles / "Jardin")
    assert (projets_isoles / "Jardin").is_dir()


def test_la_commande_n_adopte_pas_un_dossier_rempli(app, registre, projets_isoles):
    (projets_isoles / "Plein").mkdir(parents=True)
    (projets_isoles / "Plein" / "secret.txt").write_text("x")
    c, bearer = _appareil(app)
    r = _creer_par_commande(c, bearer, "Plein")
    assert not r["ok"] and "pas vide" in r["message"]


def test_creer_un_projet_exige_un_appareil_portant_missions(app, registre, projets_isoles):
    c, bearer = _appareil(app, ["chat"])
    r = _creer_par_commande(c, bearer, "Jardin")
    assert not r.get("ok")
    assert not (projets_isoles / "Jardin").exists()


def test_un_telephone_ne_cree_pas_de_projet_par_la_route_du_cockpit(app, registre, projets_isoles):
    """`POST /projects` accepte un chemin quelconque : un projet validé y
    ouvrirait l'écriture à l'agent. Le téléphone ne passe que par un nom."""
    c, bearer = _appareil(app)
    r = c.post("/api/v1/projects", headers=bearer,
               json={"name": "x", "root_path": str(projets_isoles / "x")})
    assert r.status_code == 403


def test_le_raccourci_travail_du_jarvis_ouvre_un_travail_de_la_factory():
    """Les puces « Mission » et « Autonome » du Jarvis ne correspondaient plus au Cockpit, dont le seul lieu de
    travail est la Factory : « Travail » passe par `/factory/travaux/depuis-phrase`, dans un projet validé."""
    routes, pilote = RoutesAvecProjets(), Pilote()
    sans = _executer(pilote.proposer(routes, "app", PORTEES, Interpretation("travail.create", {"objectif": "un script"})))
    assert not sans.ok and "projet" in sans.message
    r = _executer(pilote.proposer(routes, "app", PORTEES, Interpretation(
        "travail.create", {"objectif": "un script", "projet_id": "p-ok"})))
    assert "Factory" in r.proposition["libelle"] and "Jardin" in r.proposition["libelle"]
    p = pilote.prendre(r.proposition["id"], "app")
    res = _executer(pilote.executer(routes, "app", PORTEES, p.commande, p.arguments))
    assert res.ok
    assert ("POST", "/api/v1/factory/travaux/depuis-phrase",
            {"phrase": "un script", "projet_id": "p-ok", "demarrer": True}) in routes.appels
