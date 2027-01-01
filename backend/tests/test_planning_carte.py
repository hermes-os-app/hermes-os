"""Audit E5 (2026-12-23) : la carte promise au Studio pour la soirée était reprise par l'Atelier ou un banc, et les
sessions Claude qui la tenaient n'apparaissaient nulle part."""
from __future__ import annotations

import asyncio
import json
import os
import subprocess
import time
from datetime import datetime
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.runtime import planning_carte as pc
from backend.runtime.execution_lease import BailOccupe, get_execution_scheduler


@pytest.fixture(autouse=True)
def _etat_a_part(tmp_path, monkeypatch):
    monkeypatch.setattr(pc, "_fichier", lambda: tmp_path / "carte.json")
    monkeypatch.setattr(pc, "FICHIER_DES_SESSIONS", tmp_path / "hermes-carte.json")
    monkeypatch.setattr(pc, "SONDE_S", 0.02)


def _reserver_maintenant(duree_s: float = 3600.0) -> None:
    pc._fichier().write_text(json.dumps({"debut": time.time() - 60, "fin": time.time() + duree_s}))


def _demander(source: str, **k):
    return get_execution_scheduler().accorder(source=source, model="m", num_ctx=4096, attente_s=0,
                                              **{"runtime_id": "llamacpp", **k})


# ── la règle, au point unique ──────────────────────────────────────────

@pytest.mark.parametrize("source", sorted(pc.SOURCES_DE_FOND) + ["implicite:banc_reconnu"])
def test_un_travail_de_fond_ne_prend_pas_une_carte_promise(source):
    _reserver_maintenant()
    with pytest.raises(BailOccupe, match="réservée au Studio jusqu'à"):
        _demander(source)
    assert get_execution_scheduler().etat()["refus"][0]["source"] == source


@pytest.mark.parametrize("source", ["assistant:harnais", "jarvis_voix", "routines_agent", "mission", "studio", "maj"])
def test_le_chat_jarvis_le_briefing_et_le_studio_ne_subissent_pas_la_reservation(source):
    _reserver_maintenant()
    get_execution_scheduler().liberer(_demander(source))


def test_un_modele_distant_n_est_pas_concerne_par_la_carte():
    _reserver_maintenant()
    get_execution_scheduler().liberer(_demander("qualification", runtime_id="openrouter"))


def test_une_reservation_passee_ou_abimee_ne_bloque_personne():
    pc._fichier().write_text(json.dumps({"debut": time.time() - 7200, "fin": time.time() - 3600}))
    get_execution_scheduler().liberer(_demander("qualification"))
    pc._fichier().write_text("{abîmé")
    get_execution_scheduler().liberer(_demander("qualification"))


async def test_l_atelier_attend_avant_de_creer_sa_mission(monkeypatch):
    """Créée d'abord, elle tiendrait la seule place d'exécution pendant toute la réservation, et son délai courrait."""
    from backend.factory import execution

    _reserver_maintenant()
    lancees = []

    async def mission(self, *a, **k):
        lancees.append(1)
        return SimpleNamespace(raison_blocage="")

    monkeypatch.setattr(execution.ExecuteurParMission, "_une_mission", mission)
    monkeypatch.setattr(execution, "delai_du_role", lambda d: 60)
    demande = SimpleNamespace(titre="[construction] site", portee_session="s", travail_id="fact_1", taches=[],
                              role=SimpleNamespace(id="construction"))
    tache = asyncio.create_task(execution.ExecuteurParMission().executer(demande))
    await asyncio.sleep(0.1)
    assert not lancees
    assert "L'Atelier ([construction] site) attend" in pc.planning()["attente"][0]
    pc.liberer()
    await asyncio.wait_for(tache, 2)
    assert lancees and pc.planning()["attente"] == []


async def test_annuler_une_campagne_qui_patiente_la_rend_tout_de_suite():
    _reserver_maintenant()
    annule = asyncio.Event()
    tache = asyncio.create_task(pc.laisser_passer("Une campagne", arret=annule.is_set))
    await asyncio.sleep(0.05)
    annule.set()
    assert await asyncio.wait_for(tache, 1) > 0
    assert pc._patients == {}


# ── les heures ─────────────────────────────────────────────────────────

@pytest.mark.parametrize("ici, debut, fin, attendu", [
    ("2026-12-23 15:00", "20:00", "23:30", ("2026-12-23 20:00", "2026-12-23 23:30")),
    ("2026-12-23 23:45", "20:00", "23:30", ("2026-12-24 20:00", "2026-12-24 23:30")),
    ("2026-12-23 21:00", "20:00", "02:00", ("2026-12-23 20:00", "2026-12-24 02:00")),
    ("2026-12-24 01:00", "20:00", "02:00", ("2026-12-23 20:00", "2026-12-24 02:00")),
])
def test_une_plage_se_place_sur_le_bon_jour(ici, debut, fin, attendu):
    r = pc.reserver(debut, fin, datetime.fromisoformat(ici).timestamp())
    assert (r["debut"], r["fin"]) == tuple(datetime.fromisoformat(x).timestamp() for x in attendu)


@pytest.mark.parametrize("debut, fin", [("", "23:00"), ("20:00", "20:00"), ("08:00", "23:00"), ("25:00", "26:00")])
def test_une_plage_impossible_est_refusee(debut, fin):
    with pytest.raises(pc.ReservationRefusee):
        pc.reserver(debut, fin)


# ── la frise ───────────────────────────────────────────────────────────

def _ligne(d, usage):
    return next(l for l in d["lignes"] if l["usage"] == usage)


def test_une_session_claude_se_voit_tant_que_son_programme_vit():
    fini = subprocess.Popen(["true"])
    fini.wait()
    pc.FICHIER_DES_SESSIONS.write_text(json.dumps({"pid": os.getpid(), "travail": "banc de cuissons"}))
    d = pc.planning()
    assert "banc de cuissons" in _ligne(d, "claude")["phrase"] and "Sessions Claude" in d["phrase"]
    pc.FICHIER_DES_SESSIONS.write_text(json.dumps({"pid": fini.pid, "travail": "mort"}))
    assert pc.planning()["phrase"] == "La carte est libre."


def test_la_frise_dit_qui_tient_la_carte_et_qui_attend():
    import threading

    ordo = get_execution_scheduler()
    bail = ordo.accorder(source="mission", model="a", num_ctx=4096, runtime_id="llamacpp")
    fil = threading.Thread(target=lambda: ordo.liberer(ordo.accorder(source="assistant:harnais", model="b", num_ctx=4096,
                                                                     runtime_id="llamacpp", attente_s=5)))
    fil.start()
    try:
        fin = time.monotonic() + 2
        while not (d := pc.planning())["attente"] and time.monotonic() < fin:
            time.sleep(0.02)
        assert d["phrase"] == "La carte sert à : Missions et Atelier."
        assert d["attente"][0].startswith("Chat attend depuis") and "« Missions et Atelier »" in d["attente"][0]
        assert _ligne(d, "missions")["segments"][0]["fin"] is None  # une fin inconnue se dit, elle ne s'invente pas
    finally:
        ordo.liberer(bail)
        fil.join(5)
    assert pc.planning()["attente"] == []


def test_la_fin_de_la_file_ne_s_annonce_que_si_chaque_duree_est_connue(monkeypatch):
    from backend.studio import file_de_nuit as fn, rendus, routes

    maintenant = time.time()
    monkeypatch.setattr(rendus, "minutes_typiques", lambda: {"h3": 10.0})
    monkeypatch.setattr(fn, "echeance_du_briefing", lambda m: None)
    plans = [fn.Plan(identifiant="p1", consigne="", graphe={}, gabarit="h3", etat=fn.Etat.EN_COURS, debut=maintenant - 240),
             fn.Plan(identifiant="p2", consigne="", graphe={}, gabarit="h3")]
    monkeypatch.setattr(routes, "_file", fn.FileVivante(plans))
    monkeypatch.setattr(routes, "_nuit", SimpleNamespace(is_alive=lambda: True))
    assert pc._file_du_studio(maintenant)["fin"] == pytest.approx(maintenant + 16 * 60, abs=1)
    plans[1].gabarit = "jamais_rendu"
    routes._file = fn.FileVivante(plans)
    assert pc._file_du_studio(maintenant)["fin"] is None
    assert "1 rendu sans durée connue" in _ligne(pc.planning(maintenant), "studio")["phrase"]


def test_une_source_illisible_ne_ferme_pas_la_frise(monkeypatch):
    from backend.services import routines_agent

    monkeypatch.setattr(routines_agent, "routines_du_disque", lambda: (_ for _ in ()).throw(ValueError("abîmé")))
    assert _ligne(pc.planning(), "routines")["phrase"] == "Rien en cours, rien de prévu."


def test_reserver_et_rendre_depuis_l_ecran():
    app = FastAPI()
    app.include_router(pc.router)
    client = TestClient(app)
    d = client.post("/resources/carte/reservation", json={"debut": "20:00", "fin": "23:30"}).json()
    assert "Réservée de 20 h 00 à 23 h 30." in _ligne(d, "studio")["phrase"]
    refus = client.post("/resources/carte/reservation", json={"debut": "20:00", "fin": "20:00"})
    assert refus.status_code == 422 and "même heure" in refus.json()["detail"]
    assert client.delete("/resources/carte/reservation").json()["reservation"] is None
