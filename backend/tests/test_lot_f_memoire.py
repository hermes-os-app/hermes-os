"""Lot F — la mémoire conforme à la politique de l'opérateur (2026-09-30).

Chaque test nomme l'écart qu'il ferme, relevé en lisant le code face à
`docs/utilisateur/politique-memoire.md` : aucune
route de modification, une suppression qui ne gardait aucune trace et
laissait les anciennes valeurs lisibles, aucun état obsolète, et une
mémoire de l'agent invisible depuis Hermes OS.
"""
from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from backend.memory import episodic, memoire_agent
from backend.memory.confiance import Origine, Provenance
from backend.memory.db import init_db, make_engine, make_session_factory


@pytest.fixture
def session(tmp_path):
    engine = make_engine(str(tmp_path / "m.db"))
    init_db(engine)
    with make_session_factory(engine)() as s:
        yield s


def _humaine(session, contenu, *, project_id=None, type_="preference"):
    return episodic.add_memory(session, type_=type_, content=contenu, project_id=project_id,
                               provenance=Provenance.depuis(Origine.HUMAIN, "test"))


class TestUneMemoireObsoleteNePiloteplusRien:
    """Politique §5 : gardée pour l'historique, jamais relue comme vraie."""

    def test_obsolete_et_expiree_sortent_du_chemin_agent_pas_de_la_console(self, session):
        vivante = _humaine(session, "réponses en français")
        obsolete = _humaine(session, "réponses en anglais")
        expiree = _humaine(session, "réponses en allemand")
        episodic.changer_etat(session, obsolete, "obsolete")
        expiree.valide_jusqu_a = datetime.now(UTC) - timedelta(days=1)
        session.commit()

        vues_agent = {e.id for e in episodic.search_pour_agent(session, "réponses")}
        assert vues_agent == {vivante.id}
        assert {e.id for e in episodic.list_memories(session)} == {
            vivante.id, obsolete.id, expiree.id}

    def test_un_etat_inconnu_est_refuse(self, session):
        with pytest.raises(episodic.EtatInconnu):
            episodic.changer_etat(session, _humaine(session, "x"), "perime")

    def test_la_lecture_par_l_agent_est_datee(self, session):
        entree = _humaine(session, "budget cloud nul")
        assert entree.utilise_le is None
        episodic.search_pour_agent(session, "budget cloud")
        session.refresh(entree)
        assert entree.utilise_le is not None


class TestLeProjetPrevaut:
    """Politique §3 : une règle posée pour un projet y prévaut sur la globale."""

    def test_a_pertinence_egale_le_projet_passe_devant(self, session):
        globale = _humaine(session, "tests pytest verbeux")
        projet = _humaine(session, "tests pytest silencieux", project_id="p1")
        # La globale est la plus fraîche : sans la règle, elle passerait
        # devant. `verifie_le` d'abord — une origine humaine le pose à la
        # création, et c'est lui que la fraîcheur lit en premier (la
        # première version de ce test ne décalait que `created_at` et
        # passait même sans la règle : trouvé par mutation).
        plus_tard = datetime.now(UTC) + timedelta(seconds=5)
        globale.created_at = globale.verifie_le = plus_tard
        session.commit()

        ordre = [e.id for e in episodic.search_pour_agent(session, "tests pytest", project_id="p1")]
        assert ordre == [projet.id, globale.id]


class TestUneModificationGardeLAncienneValeur:
    """Politique §11 : montrer l'ancienne et la nouvelle, et §8 : ne rien
    réécrire en place — l'historique dit ce qui a changé."""

    def test_nouvelle_entree_et_ancienne_en_historique(self, session):
        ancienne = _humaine(session, "courses au drive")
        avant, apres = episodic.modifier(
            session, ancienne, content="courses dans plusieurs magasins",
            provenance=Provenance.depuis(Origine.HUMAIN, "modification"))
        assert apres.id != avant.id
        assert avant.etat == "historique" and avant.remplace_par == apres.id
        assert avant.content == "courses au drive"
        assert apres.en_vigueur and apres.content == "courses dans plusieurs magasins"

    def test_rien_ne_change_est_refuse(self, session):
        with pytest.raises(ValueError):
            episodic.modifier(session, _humaine(session, "x"), content="x")

    def test_changer_les_seuls_tags_garde_une_copie_historique(self, session):
        entree = _humaine(session, "repas rapides")
        avant, apres = episodic.modifier(session, entree, tags=["semaine"])
        assert apres.id == entree.id and apres.tags == "semaine"
        assert avant.etat == "historique" and avant.tags == "" and avant.remplace_par == entree.id

    def test_la_chaine_se_relit(self, session):
        v1 = _humaine(session, "v1")
        _, v2 = episodic.modifier(session, v1, content="v2")
        _, v3 = episodic.modifier(session, v2, content="v3")
        assert {e.id for e in episodic.versions_precedentes(session, v3.id)} == {v1.id, v2.id}


class TestLesRoutesDeLOperateur:
    def test_l_apercu_n_ecrit_rien(self, client):
        cree = client.post("/memory", json={"type": "preference", "content": "tutoiement"}).json()
        r = client.patch(f"/memory/{cree['id']}", json={"content": "vouvoiement", "apercu": True})
        assert r.status_code == 200
        corps = r.json()
        assert corps["ecrit"] is False
        assert corps["ancienne"]["content"] == "tutoiement"
        assert corps["nouvelle"]["content"] == "vouvoiement"
        assert [e["content"] for e in client.get("/memory").json()] == ["tutoiement"]

    def test_la_modification_ecrit_et_montre_les_deux(self, client):
        cree = client.post("/memory", json={"type": "preference", "content": "tutoiement"}).json()
        corps = client.patch(f"/memory/{cree['id']}", json={"content": "tutoiement détendu"}).json()
        assert corps["ecrit"] is True
        assert corps["ancienne"]["etat"] == "historique"
        etats = {e["content"]: e["etat"] for e in client.get("/memory").json()}
        assert etats == {"tutoiement": "historique", "tutoiement détendu": "actif"}

    def test_oublier_emporte_les_versions_et_laisse_une_trace_sans_contenu(self, client):
        from backend.core import audit_log

        cree = client.post("/memory", json={"type": "info_personnelle",
                                            "content": "adresse secrète 12 rue X"}).json()
        nouvelle = client.patch(f"/memory/{cree['id']}",
                                json={"content": "adresse secrète 14 rue Y"}).json()["nouvelle"]
        r = client.delete(f"/memory/{nouvelle['id']}")
        assert r.status_code == 200
        assert r.headers["X-Hermes-Oubli-Versions"] == "2"
        assert client.get("/memory").json() == []

        with audit_log.open_session() as s:
            traces = [t for t in audit_log.list_records(s) if t.request == "memoire.oubli"]
        assert traces, "l'oubli doit laisser une trace"
        assert "rue" not in str(audit_log.to_dict(traces[0]))

    def test_marquer_obsolete_par_la_route(self, client):
        cree = client.post("/memory", json={"type": "rule", "content": "r"}).json()
        r = client.post(f"/memory/{cree['id']}/etat", json={"etat": "obsolete"})
        assert r.status_code == 200 and r.json()["etat"] == "obsolete"
        assert r.json()["en_vigueur"] is False
        assert client.post(f"/memory/{cree['id']}/etat", json={"etat": "zzz"}).status_code == 422

    def test_verifier_date_une_memoire_humaine(self, client):
        cree = client.post("/memory", json={"type": "rule", "content": "r"}).json()
        r = client.post(f"/memory/{cree['id']}/verifier", json={"par": "operateur"})
        assert r.status_code == 200 and r.json()["verifie_le"]
        assert client.post(f"/memory/{cree['id']}/verifier", json={"par": " "}).status_code == 422


class TestLaQuarantaineNeSeContournePasParLaVerification:
    def test_verifier_une_memoire_d_agent_est_refuse(self, tmp_path, monkeypatch):
        from backend.agents.echo import EchoAgent

        engine = make_engine(str(tmp_path / "e.db"))
        init_db(engine)
        echo = EchoAgent.__new__(EchoAgent)
        echo._session_factory = make_session_factory(engine)
        with echo._session_factory() as s:
            entree = episodic.add_memory(s, type_="preference", content="x",
                                         provenance=Provenance.depuis(Origine.AGENT, "mcp"))
        with pytest.raises(PermissionError):
            echo.verifier(entree.id, par="operateur")


class TestLaMemoireDeLAgentEstVisible:
    """Politique §10 : « qu'est-ce que tu sais sur moi ? » sans la moitié
    tenue par Hermes Agent n'est pas une réponse complète."""

    def test_les_entrees_separees_par_le_paragraphe(self, tmp_path):
        (tmp_path / "USER.md").write_text("Aime le batch cooking\n§\nTravaille la nuit\n",
                                          encoding="utf-8")
        vue = memoire_agent.lire(tmp_path)
        assert [e["texte"] for e in vue["cibles"]["utilisateur"]["entrees"]] == [
            "Aime le batch cooking", "Travaille la nuit"]
        assert vue["cibles"]["memoire"]["present"] is False
