"""§9.3 A-4 — τ²-bench airline et Terminal-Bench, lancés par leurs harnais.

Incidents empêchés :
- une panne de l'instrument notée comme un échec du modèle : simulateur
  d'utilisateur en erreur (τ²), harnais qui n'a jamais joint le modèle
  (Terminal-Bench, 0 jeton) — les deux sortent du dénominateur et se
  comptent (CLAUDE.md, « ni un échec sur parole ») ;
- le simulateur rendu aux LFM, qui confondent les rôles (mesuré le
  2026-09-29 sur le domaine `mock`) ;
- un Terminal-Bench qui viserait le démon Docker root au lieu du
  rootless de l'utilisateur ;
- une suite longue sans bail : τ² et Terminal-Bench appellent le `/v1`
  eux-mêmes, et un tour de chat basculerait llama-server (§9.1).
"""
from __future__ import annotations

import asyncio
import inspect
import json
from pathlib import Path

from backend.benchmark_suite.reconnues import SUITES, second_llm, tau2, terminal_bench


def _sim(reward: float, fin: str) -> dict:
    return {"simulations": [{
        "reward_info": {"reward": reward, "reward_breakdown": {"DB": reward}},
        "termination_reason": fin, "duration": 12.3,
        "messages": [{"role": "assistant", "content": "hi"},
                     {"role": "user", "content": "x"},
                     {"role": "assistant", "tool_calls": [{"name": "get_user_details"}]}]}]}


def test_tau2_lit_la_simulation(tmp_path: Path):
    f = tmp_path / "results.json"
    f.write_text(json.dumps(_sim(1.0, "user_stop")))
    s = tau2.lire_simulation(f)
    assert s["recompense"] == 1.0 and s["fin"] == "user_stop" and s["appels_outils"] == 1


def test_tau2_simulateur_en_panne_hors_du_pass1():
    rs = [{"recompense": 1.0, "fin": "user_stop"},
          {"recompense": 0.0, "fin": "user_error"},
          {"recompense": 0.0, "erreur_transport": True},
          {"recompense": 0.0, "fin": "max_steps"}]
    n = tau2.noter(rs)
    assert n["score"] == 50.0 and n["notees"] == 2
    assert n["echecs_simulateur"] == 1 and n["echecs_transport"] == 1


def test_tau2_simulateur_n_est_pas_un_lfm():
    assert "lfm" not in second_llm.SIMULATEUR.alias
    assert second_llm.JUGE.alias.startswith("lfm2.5-2.6b")


def test_tau2_commande_vise_les_deux_serveurs(tmp_path: Path):
    cmd = tau2.commande("airline", "7", "ornith", "http://127.0.0.1:8090/v1",
                        "sim", "http://127.0.0.1:8098/v1", tmp_path)
    assert cmd[cmd.index("--task-ids") + 1] == "7"
    agent = json.loads(cmd[cmd.index("--agent-llm-args") + 1])
    user = json.loads(cmd[cmd.index("--user-llm-args") + 1])
    assert agent["api_base"].endswith(":8090/v1") and user["api_base"].endswith(":8098/v1")
    assert agent["temperature"] == 0.0


def _essai(tmp_path: Path, resolu: bool, jetons: int, mode: str = "unset") -> Path:
    d = tmp_path / "run1"
    d.mkdir(parents=True)
    (d / "results.json").write_text(json.dumps({"results": [{
        "is_resolved": resolu, "failure_mode": mode,
        "total_input_tokens": jetons, "total_output_tokens": 0}]}))
    return tmp_path


def test_terminal_bench_zero_jeton_est_une_panne(tmp_path: Path):
    e = terminal_bench.lire_essai(_essai(tmp_path / "a", False, 0))
    assert e["infra"] is True
    e = terminal_bench.lire_essai(_essai(tmp_path / "b", False, 1200))
    assert e["infra"] is False and e["resolu"] is False
    e = terminal_bench.lire_essai(_essai(tmp_path / "c", False, 50, "agent_installation_failed"))
    assert e["infra"] is True


def test_terminal_bench_score_sur_les_seuls_essais_notes():
    n = terminal_bench.noter([{"resolu": True}, {"resolu": False},
                              {"erreur_transport": True}])
    assert n["score"] == 50.0 and n["echecs_transport"] == 1


def test_terminal_bench_agent_de_reference_et_docker_rootless(tmp_path: Path):
    cmd = terminal_bench.commande("hello-world", "ornith", "http://127.0.0.1:8090/v1", tmp_path)
    assert cmd[cmd.index("--agent") + 1] == "terminus-2"
    assert "api_base=http://127.0.0.1:8090/v1" in cmd
    assert terminal_bench.DOCKER_HOST.startswith("unix:///run/user/")


def test_les_quatre_suites_sont_inscrites():
    assert set(SUITES) == {"toolcall15", "doc_qa", "tau2_airline", "terminal_bench"}


def test_la_suite_entiere_tourne_sous_un_bail():
    from backend.benchmark_suite.engine import BenchmarkEngine

    src = inspect.getsource(BenchmarkEngine._reconnue_et_liberer)
    assert "sous_bail(" in src and src.index("sous_bail(") < src.index("SUITES[suite]")


def test_sans_llama_server_gere_tau2_refuse():
    class _Client:  # pas de `servir`
        pass

    try:
        asyncio.run(tau2.executer(_Client(), "m", num_ctx=8192))
    except RuntimeError as exc:
        assert "servir" in str(exc) or "tau2 absent" in str(exc)
    else:
        raise AssertionError("τ² a démarré sans llama-server géré")


def test_les_taches_jouees_sont_ecrites_a_mesure(tmp_path):
    """Une suite de plusieurs heures ne perd pas ce qu'elle a mesuré."""
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    from backend.benchmark_suite.reconnues.store import SuitesReconnuesStore, SuiteReconnueRow

    moteur = create_engine(f"sqlite:///{tmp_path / 'r.db'}")
    SuiteReconnueRow.metadata.create_all(moteur)
    store = SuitesReconnuesStore(sessionmaker(moteur))
    rid = store.creer(suite="tau2_airline", model="m", config={})
    store.progresser(rid, [{"scenario": "airline-0", "statut": "pass"}])
    lu = store.lire(rid)
    assert lu["status"] == "running" and len(lu["resultat"]["resultats"]) == 1
    store.terminer(rid, status="completed", resultat={"resultats": [], "complet": True})
    store.progresser(rid, [{"scenario": "tard"}])  # après la fin : ignoré
    assert store.lire(rid)["resultat"]["complet"] is True


def test_le_client_du_banc_sait_servir(monkeypatch):
    """Premier run réel de τ² (2026-09-29) : `failed — ce client n'expose pas
    servir`. Le moteur construit un `LocalInferenceClient`, pas un
    `LlamaCppClient` : la délégation manquait."""
    from backend.connectors import inference_client as ic

    class _Llama:
        async def servir(self, model, num_ctx=None):
            return f"http://127.0.0.1:8090/v1#{model}:{num_ctx}"

    c = ic.LocalInferenceClient(object(), timeout=1.0, llamacpp_client=_Llama())
    monkeypatch.setattr(c, "_catalogued", lambda m: m == "ornith")
    assert asyncio.run(c.servir("ornith", 65536)) == "http://127.0.0.1:8090/v1#ornith:65536"
    try:
        asyncio.run(c.servir("absent"))
    except LookupError:
        pass
    else:
        raise AssertionError("un modèle hors catalogue a reçu un endpoint")


def test_tau2_borne_lui_meme_et_garde_la_trace(tmp_path: Path):
    """Premier run réel : 4 tâches sur 20 tuées de l'extérieur à 30 min,
    sans trace, et sorties du score comme « transport » — un pass^1 gonflé."""
    cmd = tau2.commande("airline", "1", "m", "b", "u", "ub", tmp_path)
    assert int(cmd[cmd.index("--timeout") + 1]) == tau2.TAU2_TIMEOUT_S
    assert tau2.TACHE_MAX_S > tau2.TAU2_TIMEOUT_S
    n = tau2.noter([{"recompense": 1.0, "fin": "user_stop"},
                    {"recompense": 0.0, "fin": "timeout"}])
    assert n["score"] == 50.0 and n["notees"] == 2


def test_harnais_de_banc_sans_secret(monkeypatch):
    """τ² et Terminal-Bench font tourner de vrais agents LLM : le premier jet
    leur passait `os.environ` entier, clé OpenRouter comprise."""
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-canari")
    monkeypatch.setenv("HERMES_SECRET_QUELCONQUE", "canari")
    env = second_llm.environnement_minimal(TAU2_DATA_DIR="/d")
    assert "canari" not in json.dumps(env) and env["TAU2_DATA_DIR"] == "/d"
    assert "PATH" in env
    for module in (tau2, terminal_bench):
        assert "os.environ," not in inspect.getsource(module.jouer)
