"""Les tests lents ne chargent plus de modèle sans tenir la carte (audit F10).

Le 23 décembre 2026, `pytest -m lent` a chargé le vrai Gyro sans réservation : 7 Gio des autres programmes sont partis en
mémoire compressée. Ces essais-ci ne lancent aucun moteur : si la garde cédait, ils échoueraient sur un programme absent."""
from __future__ import annotations

import asyncio
import json
import os
import socket
import subprocess

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend import diagnostic, essais_lents
from backend.runtime import planning_carte


@pytest.fixture(autouse=True)
def reservation(tmp_path, monkeypatch):
    fichier = tmp_path / "hermes-carte.json"
    monkeypatch.setattr(planning_carte, "FICHIER_DES_SESSIONS", fichier)
    monkeypatch.delenv(essais_lents.VARIABLE, raising=False)
    return fichier


# ── La garde de conftest.py ────────────────────────────────────────────

@pytest.mark.parametrize("commande", [
    ["/nonexistent/llama-server", "-m", "x.gguf"],
    ["nice", "-n", "10", "/nonexistent/llama-server"],
    ["bash", "/nonexistent/strata-gyro.sh", "8090", "131072"],
    "/nonexistent/ollama run x",
])
def test_lancer_un_moteur_est_refuse(commande):
    with pytest.raises(ConnectionRefusedError, match="hors reservation"):
        subprocess.run(commande, shell=isinstance(commande, str), check=False)


async def test_lancer_un_moteur_par_asyncio_est_refuse():
    with pytest.raises(ConnectionRefusedError, match="hors reservation"):
        await asyncio.create_subprocess_exec("/nonexistent/llama-server", "-m", "x.gguf")


def test_demarrer_un_service_de_modele_est_refuse():
    for enveloppe in ([], ["systemd-run", "--user", "--on-active=1s"]):
        with pytest.raises(ConnectionRefusedError, match="hors reservation"):
            subprocess.run([*enveloppe, "systemctl", "--user", "start", "hermes-os-unite-inexistante.service"], check=False)


def test_citer_un_moteur_ne_le_lance_pas():
    """La garde ne doit pas rougir un test qui cherche un processus ou lit une version."""
    assert subprocess.run(["echo", "llama-server"], capture_output=True, text=True, check=True).stdout == "llama-server\n"
    with pytest.raises(FileNotFoundError):
        subprocess.run(["/nonexistent/llama-server", "--version"], check=False)


def test_le_port_d_un_moteur_repond_comme_un_moteur_eteint():
    # 8097 : le seul de la liste qu'aucune socket systemd n'active, donc sans effet même si la garde cédait.
    with pytest.raises(ConnectionRefusedError, match="hors reservation"):
        socket.create_connection(("127.0.0.1", 8097), timeout=1)
    with socket.socket() as s:
        assert s.connect_ex(("127.0.0.1", 8097)) != 0


# ── Le droit d'un test ─────────────────────────────────────────────────

def test_sans_le_passage_aucun_test_n_a_la_carte():
    assert "python -m backend.essais_lents" in essais_lents.refus_pour_un_test()


def test_la_raison_du_refus_arrive_jusqu_au_test(monkeypatch):
    monkeypatch.setenv(essais_lents.VARIABLE, "la carte sert à : Studio")
    assert essais_lents.refus_pour_un_test() == "la carte sert à : Studio"


def test_un_numero_seul_ne_donne_pas_la_carte(monkeypatch, reservation):
    """La variable peut survivre au passage qui l'a posée : c'est la réservation sur le disque qui compte."""
    monkeypatch.setenv(essais_lents.VARIABLE, str(os.getpid()))
    assert "retirée" in essais_lents.refus_pour_un_test()
    reservation.write_text(json.dumps({"pid": os.getpid(), "travail": "tests"}))
    assert essais_lents.refus_pour_un_test() == ""


class TestCarteTenue:
    """La fixture, sans rien lancer : seul le droit est posé ici, la réservation vient de `passer`."""

    @pytest.fixture(scope="class", autouse=True)
    def droit(self):
        with pytest.MonkeyPatch.context() as mp:
            mp.setattr(essais_lents, "refus_pour_un_test", lambda: "")
            yield

    def test_le_moteur_d_un_test_a_son_propre_port(self, droit, carte_tenue):
        """`LlamaServerManager` tue le processus qui tient son port : sur 8090, c'est l'agent de Jarvis."""
        from backend.core.config import Settings, get_settings
        from backend.runtime.llamacpp_server import get_llamacpp_server_manager

        port = get_settings().llamacpp_port
        assert port != Settings.model_fields["llamacpp_port"].default
        assert get_llamacpp_server_manager().base_url.endswith(f":{port}")


def test_la_garde_se_referme_apres_un_test_qui_tenait_la_carte():
    with pytest.raises(ConnectionRefusedError, match="hors reservation"):
        subprocess.run(["/nonexistent/llama-server", "-m", "x.gguf"], check=False)


# ── Qui tient la carte ─────────────────────────────────────────────────

LIBRE = {"attente": [], "lignes": [{"nom": "Studio", "segments": [{"genre": "prevu"}]}]}


@pytest.fixture
def carte_libre(monkeypatch):
    from backend.studio import arbitrage

    monkeypatch.setattr(essais_lents, "_planning_du_backend", lambda: LIBRE)
    monkeypatch.setattr(arbitrage, "vram_libre_octets", lambda: 15 * 2**30)


def test_carte_libre(carte_libre):
    assert essais_lents.refus_de_la_carte() == ""


def test_le_backend_arrete_ne_tient_rien(carte_libre, monkeypatch):
    monkeypatch.setattr(essais_lents, "_planning_du_backend", lambda: None)
    assert essais_lents.refus_de_la_carte() == ""


def test_un_backend_muet_vaut_un_refus(carte_libre, monkeypatch):
    def muet():
        raise TimeoutError("sans réponse")

    monkeypatch.setattr(essais_lents, "_planning_du_backend", muet)
    assert "n'a pas dit qui tient la carte" in essais_lents.refus_de_la_carte()


@pytest.mark.parametrize("planning, attendu", [
    ({"attente": [], "lignes": [{"nom": "Studio", "segments": [{"genre": "en_cours"}]}]}, "Studio"),
    ({"attente": ["Chat attend"], "lignes": []}, "attend déjà"),
])
def test_un_occupant_ou_une_attente_valent_un_refus(carte_libre, monkeypatch, planning, attendu):
    monkeypatch.setattr(essais_lents, "_planning_du_backend", lambda: planning)
    assert attendu in essais_lents.refus_de_la_carte()


def test_une_session_claude_garde_la_carte(carte_libre, reservation):
    reservation.write_text(json.dumps({"pid": os.getpid(), "travail": "rendu"}))
    assert "rendu" in essais_lents.refus_de_la_carte()


@pytest.mark.parametrize("libre, attendu", [(2 * 2**30, "2.0 Gio"), (0, "mesurée")])
def test_la_memoire_de_la_carte_a_le_dernier_mot(carte_libre, monkeypatch, libre, attendu):
    """Jarvis garde trois modèles chargés sans bail : le planning le croit absent, la mesure non."""
    from backend.studio import arbitrage

    monkeypatch.setattr(arbitrage, "vram_libre_octets", lambda: libre)
    assert attendu in essais_lents.refus_de_la_carte()


def test_la_reservation_du_studio_passe_avant(carte_libre, monkeypatch):
    monkeypatch.setattr(planning_carte, "reservation_active", lambda *_a: {"debut": 0.0, "fin": 9e9})
    assert "réservée au Studio" in essais_lents.refus_de_la_carte()


# ── Le passage ─────────────────────────────────────────────────────────

JUNIT = """<testsuites><testsuite>
<testcase classname="tests.integration.test_x.TestReel" name="test_a"/>
<testcase classname="tests.integration.test_x" name="test_b"><failure message="assert 1 == 2">trace</failure></testcase>
<testcase classname="tests.integration.test_x" name="test_c"><skipped message="la carte sert à : Studio"/></testcase>
</testsuite></testsuites>"""


@pytest.fixture
def pytest_factice(monkeypatch):
    vus = {}

    def lancer(commande, *, cwd, env, timeout):
        vus.update(commande=commande, env=env, tenue=essais_lents._tenant())
        junit = next(c for c in commande if c.startswith("--junitxml=")).partition("=")[2]
        with open(junit, "w", encoding="utf-8") as f:
            f.write(JUNIT)
        return subprocess.CompletedProcess(commande, 1)

    monkeypatch.setattr(essais_lents, "executer_groupe", lancer)
    return vus


def test_un_passage_tient_la_carte_puis_la_rend(carte_libre, pytest_factice, reservation, monkeypatch):
    monkeypatch.setenv("CHROMA_PATH", "/vraie/memoire")
    assert essais_lents.main([]) == 1
    assert pytest_factice["tenue"] == os.getpid()
    assert pytest_factice["env"][essais_lents.VARIABLE] == str(os.getpid())
    assert "CHROMA_PATH" not in pytest_factice["env"], "un test écrirait dans la vraie mémoire"
    assert not reservation.exists()
    r = essais_lents.resultat()
    assert (r["reussis"], r["carte"], r["interrompu"]) == (1, "", "")
    assert r["echecs"] == [{"nom": "test_x : test_b", "raison": "assert 1 == 2"}]
    assert r["sautes"][0]["raison"] == "la carte sert à : Studio"
    assert diagnostic._essais_lents()[0].statut == diagnostic.ECHEC


def test_carte_prise_les_autres_tests_passent_quand_meme(carte_libre, pytest_factice, reservation):
    """Et la réservation d'une autre session n'est ni écrasée ni retirée."""
    autre = json.dumps({"pid": os.getppid(), "travail": "rendu"})
    reservation.write_text(autre)
    r = essais_lents.passer([])
    assert "rendu" in r["carte"] and pytest_factice["env"][essais_lents.VARIABLE] == r["carte"]
    assert r["reussis"] == 1
    assert reservation.read_text() == autre


def test_un_passage_filtre_ne_remplace_pas_le_resultat_de_la_semaine(carte_libre, pytest_factice):
    avant = essais_lents.resultat()
    essais_lents.main(["-k", "embedding"])
    assert pytest_factice["commande"][-2:] == ["-k", "embedding"]
    assert essais_lents.resultat() == avant


def test_un_passage_trop_long_est_dit_et_rend_la_carte(carte_libre, reservation, monkeypatch):
    def trop_long(commande, *, cwd, env, timeout):
        raise subprocess.TimeoutExpired(commande, timeout)

    monkeypatch.setattr(essais_lents, "executer_groupe", trop_long)
    r = essais_lents.passer([])
    assert "60 minutes" in r["interrompu"] and not reservation.exists()


def test_la_garde_programme_le_passage(monkeypatch):
    appels = []
    monkeypatch.setattr(diagnostic, "_systemctl", lambda *a: appels.append(a) or "enabled")
    app = FastAPI()
    app.include_router(essais_lents.router)
    client = TestClient(app)
    assert client.get("/essais-lents").json()["programme"] is True
    client.put("/essais-lents/reglages", json={"programme": False})
    assert ("disable", "--now", essais_lents.MINUTEUR) in appels


# ── Les doublures ──────────────────────────────────────────────────────

def test_le_faux_planificateur_passe_par_la_vraie_lecture_du_decoupage():
    """S'il rendait autre chose que ce que le prompt demande, le découpage retomberait sur les mots-clés sans le dire."""
    from types import SimpleNamespace

    from backend.core.config import load_models_config
    from backend.core.router import ModelRouter
    from backend.mission.planner.planner_models import PlanningRequest
    from backend.mission.planner.task_decomposer import TaskDecomposer
    from tests.support.fake_inference import sans_modele

    config = load_models_config()
    decoupeur = TaskDecomposer(ollama_client=object(), router=ModelRouter(config), models_config=config)
    executeur = SimpleNamespace(_chat=None)
    services = {"execution_engine": SimpleNamespace(_task_executor=executeur),
                "mission_planner": SimpleNamespace(_decomposer=decoupeur)}
    vrai = decoupeur._ollama
    try:
        with sans_modele(SimpleNamespace(get=services.__getitem__)):
            taches, methode = decoupeur.decompose_with_method(PlanningRequest(user_request="Analyse the module"))
    finally:
        decoupeur._ollama = None
        decoupeur.close()
    assert methode == "llm"
    assert taches[1].depends_on == [taches[0].task_id]
    assert executeur._chat is None and vrai is not None
