"""Le tour de conversation a son propre cycle de vie (2026-10-14).

Incidents que ces tests empêchent :

- une déconnexion du client arrêtait le chemin direct au `yield` suivant :
  changer de conversation pendant une réponse valait annulation, sans que
  personne l'ait demandée ;
- revenir sur une conversation qui générait ne montrait rien, faute
  d'identifiant de tour et de reprise ;
- le chemin direct n'avait aucune annulation côté serveur ;
- un redémarrage du backend perdait la réponse partielle et laissait la
  session « en traitement ».
"""
from __future__ import annotations

import asyncio
import json

import pytest

from backend.conversation import tours as tours_mod
from backend.core.config import get_settings


@pytest.fixture(autouse=True)
def base_isolee(tmp_path, monkeypatch):
    monkeypatch.setenv("SQLITE_PATH", str(tmp_path / "hermes.db"))
    get_settings.cache_clear()
    tours_mod.reset_pour_tests()
    monkeypatch.setattr(tours_mod, "PERIODE_S", 0.05)
    yield
    tours_mod.reset_pour_tests()
    get_settings.cache_clear()


def _l(evt: dict) -> str:
    return json.dumps(evt) + "\n"


def _flux(textes, *, pas=0.02, journal=None, sonde=None, usage=None):
    """Un générateur NDJSON comme ceux de `routes.py`, qui note dans
    `journal` ce que son `finally` a vu — c'est là que vivent l'historique
    et l'audit."""
    journal = journal if journal is not None else {}

    async def gen():
        recu = []
        try:
            if sonde:
                yield _l(sonde)
            for t in textes:
                await asyncio.sleep(pas)
                recu.append(t)
                yield _l({"kind": "content", "text": t})
            if usage:
                yield _l({"kind": "usage", "appel": usage})
            yield _l({"kind": "done", "message_index": 3})
        finally:
            journal["finally"] = "".join(recu)
    return gen()


async def _lire(tour, depuis=0, n=None):
    out = []
    async for e in tour.abonner(depuis):
        out.append(e)
        if n is not None and len(out) >= n:
            break
    return out


async def _attendre_fin(tour, delai=5.0):
    await asyncio.wait_for(asyncio.shield(tour.tache), delai)


async def test_une_deconnexion_n_annule_pas_le_tour():
    journal: dict = {}
    reg = tours_mod.registre()
    tour = reg.servir("s1", _flux(list("abcdef"), journal=journal), {}, 0.0)

    premiers = await _lire(tour, n=3)          # le client part après 3 événements
    assert [e["kind"] for e in premiers][:1] == ["tour"]

    await _attendre_fin(tour)
    assert journal["finally"] == "abcdef"      # la génération est allée au bout
    assert tour.statut == "termine"
    assert reg.actif("s1") is None


async def test_la_reprise_au_curseur_ne_duplique_ni_ne_perd_rien():
    reg = tours_mod.registre()
    tour = reg.servir("s1", _flux(list("abcdefgh")), {}, 0.0)

    a = await _lire(tour, n=4)
    curseur = a[-1]["seq"]
    b = await _lire(tour, depuis=curseur)

    seqs = [e["seq"] for e in a + b]
    assert seqs == list(range(1, len(seqs) + 1))
    texte = "".join(e.get("text", "") for e in a + b if e["kind"] == "content")
    assert texte == "abcdefgh"
    assert b[-1]["kind"] == "tour_fin"


async def test_l_annulation_est_reelle_et_idempotente():
    journal: dict = {}
    reg = tours_mod.registre()
    tour = reg.servir("s1", _flux(list("abcdefghij"), pas=0.2, journal=journal), {}, 0.0)
    await asyncio.sleep(0.5)

    statut = await reg.annuler(tour)
    assert statut == "annule"
    # La réponse partielle est passée par le `finally` du générateur : elle
    # devient de l'historique, pas un trou.
    assert 0 < len(journal["finally"]) < 10
    assert await reg.annuler(tour) == "annule"
    fin = [e for e in tour.evenements if e["kind"] == "tour_fin"]
    assert len(fin) == 1 and fin[0]["statut"] == "annule"


async def test_un_seul_tour_actif_par_conversation():
    reg = tours_mod.registre()
    tour = reg.servir("s1", _flux(list("abc"), pas=0.2), {}, 0.0)
    with pytest.raises(tours_mod.TourOccupe):
        reg.reserver("s1")
    reg.reserver("s2")                         # une autre conversation, libre
    with pytest.raises(tours_mod.TourOccupe):  # réservée : le second envoi attend
        reg.reserver("s2")
    reg.liberer("s2")
    await reg.annuler(tour)
    reg.reserver("s1")


async def test_les_sondes_internes_ne_sortent_jamais_et_les_metriques_sont_finales():
    reg = tours_mod.registre()
    tour = reg.servir("s1", _flux(
        list("ab"), sonde={"kind": "_sonde_tour", "fenetre": 8192, "estimation_prompt": 100},
        usage={"entree": 120, "sortie": 30, "generation_ms": 500.0, "source": "llamacpp"}),
        {"X-Hermes-Model": "m", "X-Hermes-Runtime": "direct"}, 0.0)
    await _attendre_fin(tour)

    kinds = [e["kind"] for e in tour.evenements]
    assert not any(k.startswith("_") for k in kinds)
    done = next(e for e in tour.evenements if e["kind"] == "done")
    m = done["metriques"]
    assert m["fenetre"] == 8192
    assert m["sortie"] == {"valeur": 30, "nature": "mesuree", "source": "runtime"}
    assert m["debit_generation"]["valeur"] == 60.0
    assert m["debit_generation"]["nature"] == "mesuree"
    # Occupation = un appel (entrée + sortie), jamais une somme.
    assert m["contexte"]["valeur"] == 150


async def test_la_question_suivante_part_de_l_occupation_de_la_precedente(monkeypatch):
    """La jauge du chat se vidait à chaque question, le temps que le premier appel finisse (2026-12-26)."""
    from backend.runtime import relais_agent

    monkeypatch.setattr(relais_agent, "prompt_en_cours", lambda cle: 0)
    reg = tours_mod.registre()
    sonde = {"kind": "_sonde_relais", "cle": "c", "fenetre": 8192}
    un = reg.servir("s1", _flux(["a"], sonde=sonde, usage={"entree": 4000, "sortie": 96}), {}, 0.0)
    await _attendre_fin(un)
    deux = reg.servir("s1", _flux(["b"] * 20, sonde=sonde), {}, 0.0)
    vif = deux.metriques.instantane()
    assert (vif["contexte"]["valeur"], vif["fenetre"]) == (4096, 8192)
    monkeypatch.setattr(relais_agent, "prompt_en_cours", lambda cle: 4200)
    deux.cle_relais = "c"
    reg._lire_relais(deux)
    assert deux.metriques.instantane()["contexte"]["valeur"] == 4200
    await _attendre_fin(deux)
    autre = reg.servir("s2", _flux(["c"]), {}, 0.0)
    assert autre.metriques.precedente is None
    await _attendre_fin(autre)


async def test_le_flux_se_rejoue_depuis_la_base_apres_eviction():
    reg = tours_mod.registre()
    tour = reg.servir("s1", _flux(list("abc")), {}, 0.0)
    await _attendre_fin(tour)
    tours_mod.reset_pour_tests()               # mémoire perdue, base intacte

    reg2 = tours_mod.registre()
    assert reg2.lire(tour.id)["statut"] == "termine"
    rejeu = reg2.rejouer_base(tour.id, 2)
    assert all(e["seq"] > 2 for e in rejeu)
    assert rejeu[-1]["kind"] == "tour_fin"
    assert "metriques" not in {e["kind"] for e in rejeu}   # transitoires, non rejoués


async def test_un_redemarrage_pose_interrompu_et_garde_la_reponse_partielle():
    reg = tours_mod.registre()
    bloque = asyncio.Event()

    async def gen():
        yield _l({"kind": "content", "text": "Bonjour "})
        yield _l({"kind": "content", "text": "à toi"})
        await bloque.wait()                    # le processus « meurt » ici

    tour = reg.servir("s1", gen(), {"X-Hermes-Runtime": "hermes-agent-acp"}, 0.0)
    await asyncio.sleep(0.3)                   # au moins une écriture groupée
    tour.tache.cancel()                        # simule la perte du processus
    try:
        await tour.tache
    except BaseException:
        pass
    # Ce que la base contiendrait si le processus était mort avant `_clore`.
    with tours_mod._session_db() as s:
        from sqlalchemy import update
        s.execute(update(tours_mod.TourRow).where(tours_mod.TourRow.id == tour.id)
                  .values(statut="en_cours"))
        s.execute(tours_mod.TourEvenementRow.__table__.delete().where(
            tours_mod.TourEvenementRow.tour_id == tour.id,
            tours_mod.TourEvenementRow.kind == "tour_fin"))
        s.commit()
    tours_mod.reset_pour_tests()

    clos: list = []
    interrompus = tours_mod.registre().reconcilier(lambda sid, t, meta: clos.append((sid, t, meta)))

    assert interrompus == [tour.id]
    assert clos[0][0] == "s1" and clos[0][1] == "Bonjour à toi"
    assert clos[0][2]["interrompu"] is True
    assert tours_mod.registre().lire(tour.id)["statut"] == "interrompu"
    assert tours_mod.registre().rejouer_base(tour.id, 0)[-1]["statut"] == "interrompu"


# ── par HTTP ─────────────────────────────────────────────────────────

@pytest.fixture
def client(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from backend.connectors.ollama_client import OllamaClient, StreamChunk
    from backend.core.agent_registry import get_agent_registry
    from backend.main import create_app

    async def lent(self, model, messages, **kwargs):
        for t in ("un ", "deux ", "trois ", "quatre"):
            await asyncio.sleep(0.05)
            yield StreamChunk("content", t)

    async def rien(self):
        return []

    monkeypatch.setenv("LOGS_DIR", str(tmp_path / "logs"))
    monkeypatch.setattr(OllamaClient, "chat_events", lent)
    monkeypatch.setattr(OllamaClient, "list_running_models", rien)
    monkeypatch.setattr(OllamaClient, "list_local_models", rien)
    get_agent_registry.cache_clear()
    with TestClient(create_app()) as c:
        yield c
    get_agent_registry.cache_clear()


def _lignes(r):
    return [json.loads(l) for l in r.text.splitlines() if l.strip()]


def test_le_flux_http_annonce_son_tour_et_se_reprend(client):
    r = client.post("/api/v1/conversation/stream", json={"message": "salut", "harnais": False})
    evts = _lignes(r)
    assert evts[0]["kind"] == "tour"
    tid, sid = evts[0]["tour_id"], evts[0]["session_id"]
    assert r.headers["x-hermes-tour"] == tid
    assert evts[-1]["kind"] == "tour_fin" and evts[-1]["statut"] == "termine"

    reprise = _lignes(client.get(f"/api/v1/conversation/{sid}/tours/{tid}/flux?depuis=2"))
    assert [e["seq"] for e in reprise if e["kind"] != "metriques"] == [
        e["seq"] for e in evts if e["seq"] > 2 and e["kind"] != "metriques"]

    liste = client.get(f"/api/v1/conversation/{sid}/tours").json()
    assert liste["tours"][0]["tour_id"] == tid and liste["actif"] is None
    assert liste["tours"][0]["metriques"]["duree_tour_s"]["nature"] == "mesuree"


def test_un_tour_ne_se_lit_pas_depuis_une_autre_conversation(client):
    r = client.post("/api/v1/conversation/stream", json={"message": "salut", "harnais": False})
    tid = _lignes(r)[0]["tour_id"]
    autre = client.post("/api/v1/conversation/start").json()["session_id"]

    assert client.get(f"/api/v1/conversation/{autre}/tours/{tid}/flux").status_code == 404
    assert client.post(f"/api/v1/conversation/{autre}/tours/{tid}/annuler").status_code == 404


def test_annuler_un_tour_fini_ne_touche_a_rien(client):
    r = client.post("/api/v1/conversation/stream", json={"message": "salut", "harnais": False})
    tour = _lignes(r)[0]
    rep = client.post(f"/api/v1/conversation/{tour['session_id']}/tours/{tour['tour_id']}/annuler").json()
    assert rep == {"success": True, "tour_id": tour["tour_id"], "statut_tour": "termine", "deja_fini": True}


@pytest.mark.parametrize("discret, avis", [(True, 0), (False, 1)])
async def test_une_question_que_hermes_os_se_pose_n_annonce_pas_de_reponse(monkeypatch, discret, avis):
    """Installation neuve du 2027-01-01 à 1 h 09 : l'essai de nuit affichait « Réponse prête : après 2 min de travail » à quelqu'un
    qui n'avait encore rien demandé."""
    from fastapi.responses import StreamingResponse

    from backend.conversation import routes
    from backend.core import event_hub

    async def brut(_payload):
        return StreamingResponse(_flux(["391"]), headers={"x-hermes-session": "s1"})

    emis = []
    monkeypatch.setattr(routes, "_stream_message_brut", brut)
    monkeypatch.setattr(tours_mod, "DUREE_A_SIGNALER_S", 0.0)
    monkeypatch.setattr(event_hub, "get_event_hub", lambda: type("H", (), {"publish": lambda self, sujet, charge: emis.append(sujet)})())
    reponse = await routes.stream_message({"session_id": "s1", "message": "17 × 23 ?", "discret": discret})
    await _attendre_fin(tours_mod.registre().tour(reponse.headers["x-hermes-tour"]))
    assert emis.count("chat.reponse.prete") == avis
