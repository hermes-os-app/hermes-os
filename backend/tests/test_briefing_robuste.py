"""Le briefing du 2026-10-23 : 37 minutes sans issue, une routine suspendue sur un accord mort.

Incidents :
- le briefing déléguait sa veille à trois sous-agents qui se partageaient un llama-server à une seule
  requête (127 à 397 s par appel) ; le tour principal n'avait fait qu'un appel de modèle en 37 minutes et le
  délai de 45 minutes allait le tuer ; `last30days_research` échouait à chaque appel (Python 3.11 < 3.12) ;
- un briefing coupé ou en échec ne disait rien : l'opérateur l'a su en le demandant ;
- l'horaire du job est passé de 6 h à 5 h, l'empreinte a changé, le ticker l'a suspendu, et l'accord humain
  de 17 h 45 est mort inutilisé à 18 h (« recliquez dans les quinze minutes »).
"""
from __future__ import annotations

import asyncio
import inspect
import json
import threading
from pathlib import Path

import pytest
import yaml

from backend.ral.adapters import lanceur_agent


def _lire(dossier: str) -> dict:
    return yaml.safe_load((Path(dossier) / "config.yaml").read_text(encoding="utf-8"))


# ── Pas de sous-agents ni de last30days dans une routine ─────────────────


def test_une_routine_n_a_ni_sous_agents_ni_outil_de_recherche_externe():
    from backend.runtime import ticker_routines

    assert {"delegation", "research"} <= set(ticker_routines.TOOLSETS_ROUTINE)
    profil = _lire(lanceur_agent.profil_execution_cli(ticker_routines.TOOLSETS_ROUTINE))
    assert {"delegation", "research", "terminal", "code_execution"} <= set(profil["agent"]["disabled_toolsets"])


def test_le_profil_des_routines_ne_change_pas_celui_des_autres_lancements():
    plain = _lire(lanceur_agent.profil_execution_cli())
    assert "delegation" not in plain["agent"]["disabled_toolsets"]
    assert lanceur_agent.profil_execution_cli(("delegation",)) != lanceur_agent.profil_execution_cli()


def test_le_briefing_n_est_pas_presse_par_le_budget_de_l_atelier():
    """Le 2026-12-26, l'agent a reçu « conclus maintenant » (budget 1200 s) alors que le passage avait droit à 4500 s."""
    from backend.runtime import ticker_routines

    profil = _lire(lanceur_agent.profil_execution_cli(ticker_routines.TOOLSETS_ROUTINE, budget_s=ticker_routines.DELAI_BRIEFING_S))
    assert profil["agent"]["run_budget_seconds"] == int(ticker_routines.DELAI_BRIEFING_S)
    assert _lire(lanceur_agent.profil_execution_cli())["agent"]["run_budget_seconds"] == 1200
    assert "budget_s=delai" in inspect.getsource(ticker_routines.passer)


def test_le_passage_du_ticker_pose_le_profil_des_routines():
    """Le test précédent ne prouve rien si `passer` ne s'en sert pas."""
    from backend.runtime import ticker_routines

    assert "profil_execution_cli(\n                TOOLSETS_ROUTINE" in inspect.getsource(ticker_routines.passer)


# ── Un briefing qui n'aboutit pas le dit ─────────────────────────────────


@pytest.fixture
def depot(tmp_path, monkeypatch):
    from backend.services import briefing, telegram

    envois: list[str] = []
    monkeypatch.setattr(briefing, "_dossier", lambda: tmp_path)
    monkeypatch.setattr(briefing, "_notifier", lambda texte: True)
    monkeypatch.setattr(telegram, "envoyer", lambda texte, wav, **k: envois.append(texte) or {"envoye": True})
    return tmp_path, envois


def test_un_passage_coupe_au_delai_previent_l_operateur(depot):
    from backend.services import briefing

    tmp, envois = depot
    fiche = asyncio.run(briefing.signaler_echec(
        {"statut": "echec", "raison": "passage au-delà de 2700 s, tué", "duree_s": 2700.0}))
    assert "2700 s" in envois[0] and "n'a pas abouti" in envois[0]
    assert fiche["telegram"] == {"envoye": True}
    assert json.loads((tmp / "dernier.json").read_text(encoding="utf-8"))["echec"].startswith("passage")


@pytest.mark.parametrize("bilan, attendu", [
    ({"routines_verifiees": [{"executee": False}]}, "rien exécuté"),
    ({"routines_verifiees": [{"executee": True, "erreur": "HTTP 400: modèle invalide"}]}, "HTTP 400"),
    ({"code": 3}, "code 3"),
    ({}, "cause inconnue"),
])
def test_la_raison_de_l_echec_vient_du_bilan(bilan, attendu):
    from backend.services import briefing

    assert attendu in briefing._raison_de_l_echec(bilan)


def test_une_panne_de_telegram_n_arrete_pas_le_ticker(depot, monkeypatch):
    from backend.services import briefing, telegram

    def casse(texte, wav):
        raise OSError("réseau coupé")

    monkeypatch.setattr(telegram, "envoyer", casse)
    fiche = asyncio.run(briefing.signaler_echec({"statut": "echec", "raison": "x"}))
    assert fiche["telegram"]["envoye"] is False


def test_le_ticker_signale_un_briefing_en_echec_et_une_seule_fois():
    from backend.runtime import ticker_routines

    source = inspect.getsource(ticker_routines.un_tour)
    assert "signaler_echec" in source and "deja_dit" in source


# ── L'accord humain n'expire plus inutilisé ──────────────────────────────


def _demande(operation="approuver", statut="approved", job="b20a950bd50d"):
    return {"id": "x", "action_type": "routine_agent", "status": statut,
            "discriminants": json.dumps({"operation": operation, "id": job, "empreinte": "abc"})}


def test_l_accord_donne_a_approuver_reprend_la_routine_sans_reclic(monkeypatch):
    from backend.services import routines_agent

    appels: list[str] = []
    fait = threading.Event()

    def faux(job_id):
        appels.append(job_id)
        fait.set()
        return {"statut": "approuvee"}

    monkeypatch.setattr(routines_agent, "approuver", faux)
    assert routines_agent.apres_accord(_demande())["suite"] == "routine_reprise"
    assert fait.wait(5) and appels == ["b20a950bd50d"]


@pytest.mark.parametrize("demande, suite", [
    (_demande(statut="refused"), "aucune"),
    (_demande(statut="denied"), "aucune"),
    (_demande(operation="supprimer"), "trace"),
])
def test_un_refus_ou_une_autre_operation_ne_reprend_rien(monkeypatch, demande, suite):
    from backend.services import routines_agent

    monkeypatch.setattr(routines_agent, "approuver",
                        lambda job_id: pytest.fail("ne doit pas être appelée"))
    assert routines_agent.apres_accord(demande)["suite"] == suite


def test_la_decision_d_aegis_donne_suite_aux_routines(monkeypatch):
    from backend.runs import suite_des_accords
    from backend.services import routines_agent

    vues: list[dict] = []
    monkeypatch.setattr(routines_agent, "apres_accord", lambda d: vues.append(d) or {"suite": "routine_reprise"})
    r = suite_des_accords.apres_decision(_demande())
    assert r["suite"] == "routine_reprise" and vues[0]["id"] == "x"


# ── La consigne et la modification de la routine ─────────────────────────


def test_la_consigne_ne_promet_plus_ce_que_la_routine_n_a_pas():
    from backend.services import briefing

    c = briefing.CONSIGNE
    assert "pas de sous-agents" in c and "un seul appel d'outil" in c
    assert "le champ calls ne contient jamais plus d'une entrée" in c
    assert "pending" in c and "ne répète pas une nouvelle déjà donnée" in c
    assert "la semaine qui vient" in c  # citée comme formule à ne pas employer
    assert "last30days" not in c


def test_la_modification_passe_par_la_commande_d_edition_de_l_agent(monkeypatch):
    import subprocess

    from backend.services import routines_agent

    monkeypatch.setattr(routines_agent, "routines_du_disque", lambda: {"j1": {"id": "j1"}})
    vues: list[list[str]] = []

    def faux(commande, **kw):
        vues.append(commande)
        return subprocess.CompletedProcess(commande, 0, "", "")

    monkeypatch.setattr(subprocess, "run", faux)
    monkeypatch.setattr(routines_agent, "_tracer", lambda *a, **k: None)
    routines_agent.modifier("j1", consigne="nouvelle", continuite=True)
    assert vues[0][-4:] == ["j1", "--prompt", "nouvelle", "--continuity"] or (
        "--prompt" in vues[0] and "--continuity" in vues[0] and vues[0][5:7] == ["edit", "j1"])


def test_modifier_une_routine_inconnue_ou_sans_changement_est_refuse(monkeypatch):
    from backend.services import routines_agent

    monkeypatch.setattr(routines_agent, "routines_du_disque", lambda: {"j1": {"id": "j1"}})
    with pytest.raises(routines_agent.RoutineRefusee):
        routines_agent.modifier("absente", consigne="x")
    with pytest.raises(routines_agent.RoutineRefusee):
        routines_agent.modifier("j1")


def test_tout_evenement_de_routine_est_declare():
    """`agent.routine.modifiee` sortait avec « not in EVENT_TYPES; delivering anyway » (2026-10-23) : aucun
    événement de routine n'avait jamais été déclaré, donc aucun abonné filtrant par type ne les voyait."""
    from backend.core.event_topics import BASELINE_TOPICS
    from backend.services.routines_agent import ROUTINES_EVENTS

    assert set(ROUTINES_EVENTS.values()) <= BASELINE_TOPICS


# ── Lancer maintenant, et pas d'alerte sur un tick qui n'avait rien d'échu ─


def test_lancer_maintenant_passe_par_le_ticker_pas_par_cron_run(monkeypatch):
    """`hermes cron run` du 2026-10-23 a exécuté le briefing dans le processus de l'appelant, hors relais et hors
    bail, et le prompt est parti chez OpenRouter. `declencher` ne fait qu'échoir la routine."""
    import subprocess

    from backend.services import routines_agent

    job = {"id": "j1"}
    monkeypatch.setattr(routines_agent, "routines_du_disque", lambda: {"j1": job})
    monkeypatch.setattr(routines_agent, "statut", lambda j, r=None: routines_agent.APPROUVEE)
    monkeypatch.setattr(routines_agent, "_tracer", lambda *a, **k: None)
    vues: list[list[str]] = []

    def faux(commande, **kw):
        vues.append(commande)
        return subprocess.CompletedProcess(commande, 0, "", "")

    monkeypatch.setattr(subprocess, "run", faux)
    assert routines_agent.declencher("j1")["statut"] == "declenchee"
    assert vues[0][1] == "-c" and "trigger_job" in vues[0][2] and vues[0][-1] == "j1"
    assert "run" not in vues[0] and "tick" not in vues[0]


def test_on_ne_lance_pas_maintenant_une_routine_non_approuvee(monkeypatch):
    from backend.services import routines_agent

    monkeypatch.setattr(routines_agent, "routines_du_disque", lambda: {"j1": {"id": "j1"}})
    monkeypatch.setattr(routines_agent, "statut", lambda j, r=None: routines_agent.MODIFIEE)
    with pytest.raises(routines_agent.RoutineRefusee):
        routines_agent.declencher("j1")
    with pytest.raises(routines_agent.RoutineRefusee):
        routines_agent.declencher("absente")


def test_le_geste_lancer_est_expose():
    from backend.api.routes import bridge

    assert '"lancer": routines_agent.declencher' in inspect.getsource(bridge.geste_routine)


def test_un_tick_sans_routine_echue_ne_declenche_pas_d_alerte():
    from backend.runtime import ticker_routines

    source = inspect.getsource(ticker_routines.un_tour)
    assert "pas_due" in source and 'bilan.get("code") == 0' in source


def test_une_routine_n_a_ni_vision_ni_navigateur_ni_voix():
    """GPT-OSS 20B appelait `vision_analyze` sans argument en boucle (2026-10-23) : un briefing n'en a pas l'usage."""
    from backend.runtime import ticker_routines

    assert {"vision", "browser", "tts", "clarify"} <= set(ticker_routines.TOOLSETS_ROUTINE)


# ── Hermes Agent 0.22 : les routines tournent dans un gateway, que Hermes OS tient pour le passage ─


def test_le_passage_tient_son_propre_gateway_sous_le_meme_environnement():
    """0.22 : `cron tick` sans gateway prêt refuse les routines d'agent (« the gateway is not running, so agent
    jobs cannot fire ») et les confie au gateway. Essai du 2026-10-23 : le briefing n'est pas parti. Le gateway
    du passage reçoit l'environnement du tick (relais, bail, profil) ; le tick tourne dedans."""
    from backend.runtime import ticker_routines

    source = inspect.getsource(ticker_routines.passer)
    assert "gateway_du_passage(env, journal_gw)" in source
    assert source.index("gateway_du_passage(env") < source.index("create_subprocess_exec(\n                    *commande")
    assert "texte_gw" in source and "GatewayIndisponible" in source


def test_un_gateway_deja_vivant_n_est_jamais_reutilise(monkeypatch, tmp_path):
    """Il tournerait avec son propre environnement : ni relais d'inférence ni bail (§9.1)."""
    from backend.runtime import ticker_routines

    async def etat(env, home):
        return "ready"

    monkeypatch.setattr(ticker_routines, "_etat_gateway", etat)

    async def essai():
        async with ticker_routines.gateway_du_passage({"HERMES_HOME": str(tmp_path)}, tmp_path / "gw.log"):
            pytest.fail("ne doit pas démarrer")

    with pytest.raises(ticker_routines.GatewayIndisponible, match="déjà là"):
        asyncio.run(essai())


def test_un_gateway_qui_ne_vient_pas_est_arrete_et_dit(monkeypatch, tmp_path):
    from backend.runtime import ticker_routines

    etats = iter(["absent"])

    async def etat(env, home):
        return next(etats, "starting")

    monkeypatch.setattr(ticker_routines, "_etat_gateway", etat)
    monkeypatch.setattr(ticker_routines, "GATEWAY_PRET_S", 0.5)
    monkeypatch.setattr(ticker_routines, "GATEWAY_ARRET_S", 2.0)
    lances: list[tuple] = []

    class Faux:
        pid = 0
        returncode = None

        async def wait(self):
            self.returncode = 0

    async def cree(*args, **kw):
        lances.append(args)
        return Faux()

    monkeypatch.setattr(asyncio, "create_subprocess_exec", cree)

    async def essai():
        async with ticker_routines.gateway_du_passage({"HERMES_HOME": str(tmp_path)}, tmp_path / "gw.log"):
            pytest.fail("jamais prêt")

    with pytest.raises(ticker_routines.GatewayIndisponible, match="pas prêt"):
        asyncio.run(essai())
    assert lances and lances[0][1:6] == ("-m", "hermes_cli.main", "gateway", "run", "--quiet")


def _disque(monkeypatch, etats):
    """`routines_du_disque` rend successivement ces états du job `j1`."""
    from backend.services import routines_agent

    suite = iter(etats)
    dernier = {}

    def lire():
        nonlocal dernier
        dernier = next(suite, dernier)
        return {"j1": dernier}

    monkeypatch.setattr(routines_agent, "routines_du_disque", lire)


def test_le_gateway_n_est_pas_arrete_tant_que_la_routine_court(monkeypatch):
    """2026-10-23 : le gateway a pris le briefing 2 s après son démarrage, le tick a rendu « No jobs due » en
    code 0, et l'arrêt du gateway à ce moment a tué la routine en cours."""
    import time as _t

    from backend.runtime import ticker_routines as tr

    debut = _t.time()
    iso_avant = "2020-01-01T00:00:00+00:00"
    iso_apres = _t.strftime("%Y-%m-%dT%H:%M:%S+00:00", _t.gmtime(debut + 5))
    monkeypatch.setattr(tr, "_terminee", lambda job, d: job.get("last_run_at") == "fini")
    _disque(monkeypatch, [{"fire_claim": {"at": "x"}, "last_run_at": iso_avant},
                          {"fire_claim": {"at": "x"}, "last_run_at": iso_avant},
                          {"fire_claim": None, "last_run_at": "fini"}])
    appels: list[int] = []
    vrai = asyncio.sleep

    async def vite(_):
        appels.append(1)
        await vrai(0)

    monkeypatch.setattr(asyncio, "sleep", vite)
    asyncio.run(tr.attendre_les_routines([{"id": "j1"}], debut, 30.0, type("G", (), {"returncode": None})()))
    assert len(appels) >= 2, "elle a rendu la main alors que la routine courait encore"
    assert iso_apres  # (horodatage de référence des autres cas)


def test_une_routine_jamais_reclamee_ne_fait_pas_attendre_le_delai_entier(monkeypatch):
    from backend.runtime import ticker_routines as tr

    monkeypatch.setattr(tr, "ATTENTE_RECLAMATION_S", 0.0)
    monkeypatch.setattr(tr, "_terminee", lambda job, d: False)
    _disque(monkeypatch, [{"fire_claim": None, "last_run_at": "x"}])
    import time as _t

    debut = _t.monotonic()
    asyncio.run(tr.attendre_les_routines([{"id": "j1"}], _t.time(), 3600.0,
                                         type("G", (), {"returncode": None})()))
    assert _t.monotonic() - debut < 5


def test_un_gateway_mort_pendant_le_passage_est_dit(monkeypatch):
    from backend.runtime import ticker_routines as tr

    _disque(monkeypatch, [{"fire_claim": {"at": "x"}, "last_run_at": "x"}])
    with pytest.raises(tr.GatewayIndisponible, match="pendant le passage"):
        asyncio.run(tr.attendre_les_routines([{"id": "j1"}], 0.0, 30.0, type("G", (), {"returncode": 1})()))


def _registre(tmp_path, monkeypatch, lignes):
    """Un `cron/executions.db` minimal : (id, job_id, statut, réclamée_le)."""
    import sqlite3

    from backend.services import routines_agent

    (tmp_path / "cron").mkdir()
    con = sqlite3.connect(tmp_path / "cron" / "executions.db")
    con.execute("create table executions (id text, job_id text, status text, claimed_at text)")
    con.executemany("insert into executions values (?,?,?,?)", lignes)
    con.commit()
    con.close()
    monkeypatch.setattr(routines_agent, "_hermes_home", lambda: tmp_path)


def test_une_execution_morte_soldee_au_demarrage_n_est_pas_la_fin_du_passage(tmp_path, monkeypatch):
    """2026-10-23 10 h 34 : le gateway a soldé l'exécution tuée du passage précédent (`last_run_at` avancé,
    « interrupted ») ; le passage s'est cru fini 9 s après son début, sans rien avoir lancé. Et 11 h 10 : le
    briefing fini, `last_dispatch` n'avait pas bougé (lancement manuel) et le passage attendait encore."""
    import time as _t

    from backend.runtime import ticker_routines as tr

    debut = _t.time()
    avant = _t.strftime("%Y-%m-%dT%H:%M:%S+00:00", _t.gmtime(debut - 600))
    apres = _t.strftime("%Y-%m-%dT%H:%M:%S+00:00", _t.gmtime(debut + 3))
    job = {"id": "j1", "fire_claim": None}
    _registre(tmp_path, monkeypatch, [("a", "j1", "failed", avant)])  # le mort d'avant : réclamé avant le début
    assert tr._terminee(job, debut) is False

    (tmp_path / "cron" / "executions.db").unlink()
    _registre_bis = [("a", "j1", "failed", avant), ("b", "j1", "running", apres)]
    import sqlite3

    con = sqlite3.connect(tmp_path / "cron" / "executions.db")
    con.execute("create table executions (id text, job_id text, status text, claimed_at text)")
    con.executemany("insert into executions values (?,?,?,?)", _registre_bis)
    con.commit()
    con.close()
    assert tr._terminee(job, debut) is False, "en cours"
    con = sqlite3.connect(tmp_path / "cron" / "executions.db")
    con.execute("update executions set status = 'completed' where id = 'b'")
    con.commit()
    con.close()
    assert tr._terminee(job, debut) is True
    assert tr._terminee({**job, "fire_claim": {"at": "x"}}, debut) is False


def test_les_crochets_du_profil_des_routines_portent_leur_pythonpath():
    """Dans le gateway de Hermes Agent 0.22 l'environnement des crochets est épuré : `PYTHONPATH` n'arrive plus,
    `python -m config.hooks.garde_workspace` échouait (« No module named 'config' »), fermé par défaut, et le
    briefing du 2026-10-23 n'a pu ni lire un fichier ni appeler un outil de Hermes OS."""
    from backend.runtime import ticker_routines

    profil = _lire(lanceur_agent.profil_execution_cli(
        ticker_routines.TOOLSETS_ROUTINE, pythonpath_crochets="/racine du depot"))
    commandes = [h["command"] for ev in profil["hooks"].values() for h in ev]
    assert commandes and all(c.startswith("env PYTHONPATH='/racine du depot' python -m config.hooks.")
                             for c in commandes)
    sans = _lire(lanceur_agent.profil_execution_cli(ticker_routines.TOOLSETS_ROUTINE))
    assert all(h["command"].startswith("python -m config.hooks.")
               for ev in sans["hooks"].values() for h in ev), "le profil sans option ne change pas"


def test_le_passage_pose_la_racine_du_depot_devant_les_crochets():
    from backend.runtime import ticker_routines

    assert "pythonpath_crochets=" in inspect.getsource(ticker_routines.passer)


def test_le_passage_suspend_le_pont_et_le_rend(monkeypatch, tmp_path):
    """Incident évité du 2026-10-23 : le cockpit avait ouvert le gateway du pont (`gateway.lock` à son nom), et
    Hermes Agent 0.22 aurait refusé celui du briefing de 05 h. Le passage suspend le pont, puis le rend, même
    quand son gateway ne démarre pas."""
    import asyncio

    from backend.api.routes.bridge import pont
    from backend.runtime import ticker_routines

    vus = []

    async def _etat(env, home):
        vus.append(pont().suspendu())
        return "running"  # un gateway étranger : refusé

    monkeypatch.setattr(ticker_routines, "_etat_gateway", _etat)

    async def _passage():
        async with ticker_routines.gateway_du_passage({"HERMES_HOME": str(tmp_path)}, tmp_path / "j.log"):
            pass

    with pytest.raises(ticker_routines.GatewayIndisponible):
        asyncio.run(_passage())
    assert vus == ["passage de routine en cours"]
    assert pont().suspendu() is None


def _faux_gateway(tmp_path, argv):
    """Un vrai processus, pour que le signal et la disparition soient réels."""
    import json
    import subprocess
    import sys
    import time
    from pathlib import Path

    proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)", *argv])
    # `Popen` rend la main pendant l'`exec`, avant que `/proc/<pid>/cmdline` soit rempli : rouge une fois sous charge (2026-12-27).
    fin = time.monotonic() + 5
    while b"--idle-exit" not in Path(f"/proc/{proc.pid}/cmdline").read_bytes() and "--idle-exit" in argv and time.monotonic() < fin:
        time.sleep(0.01)
    (tmp_path / "gateway.lock").write_text(json.dumps({"pid": proc.pid}))
    return proc


def test_le_gateway_oublie_d_une_sonde_ne_prive_plus_du_briefing(tmp_path):
    """2026-11-05 : le gateway `--idle-exit` d'une sonde de la veille, jamais retiré car une routine planifiée compte
    comme du travail, a pris le briefing de 5 h hors bail et fait refuser celui du passage."""
    from backend.runtime import ticker_routines

    proc = _faux_gateway(tmp_path, ["gateway", "run", "--idle-exit"])
    assert asyncio.run(ticker_routines.retirer_gateway_automatique(str(tmp_path), lambda: [])) is True
    assert proc.wait(timeout=5) != 0


def test_un_gateway_en_service_pour_un_agent_n_est_pas_arrete(tmp_path):
    from backend.runtime import ticker_routines

    proc = _faux_gateway(tmp_path, ["gateway", "run", "--idle-exit"])
    agent = [["/venv/bin/python", "/agent/cli.py", "--query", "x"]]
    try:
        assert asyncio.run(ticker_routines.retirer_gateway_automatique(str(tmp_path), lambda: agent)) is False
        assert proc.poll() is None
    finally:
        proc.kill()
        proc.wait()


def test_un_agent_relance_sous_l_interpreteur_du_magasin_garde_son_gateway(tmp_path):
    """Hermes Agent 0.22.7 : `cli.py` se relance en `python -I -c "… sys.argv = […] …"`, et le 2026-11-05 le ticker a
    coupé le gateway d'une sonde en plein tour : `exit 130` sur deux modèles, sans rien de commun."""
    from backend.runtime import ticker_routines

    proc = _faux_gateway(tmp_path, ["gateway", "run", "--idle-exit"])
    code = ("import sys, runpy; sys.path.insert(0, '/agent'); "
            "sys.argv = ['/agent/cli.py', '--query', 'x', '--model', 'm']; runpy.run_path('/agent/cli.py')")
    agent = [["/magasin/bin/python3", "-I", "-c", code]]
    try:
        assert asyncio.run(ticker_routines.retirer_gateway_automatique(str(tmp_path), lambda: agent)) is False
        assert proc.poll() is None
    finally:
        proc.kill()
        proc.wait()


def test_une_commande_qui_cite_seulement_le_nom_ne_protege_pas_le_gateway():
    from backend.runtime import ticker_routines

    assert ticker_routines._agent_en_cours(lambda: [["bash", "-c", "grep -- --query cli.py"]]) is False


def test_un_gateway_lance_a_la_main_n_est_jamais_arrete(tmp_path):
    """Sans `--idle-exit`, c'est un programme de l'opérateur : on le dit, on ne le tue pas (2026-10-02)."""
    from backend.runtime import ticker_routines

    proc = _faux_gateway(tmp_path, ["gateway", "run"])
    try:
        assert asyncio.run(ticker_routines.retirer_gateway_automatique(str(tmp_path), lambda: [])) is False
        assert proc.poll() is None
    finally:
        proc.kill()
        proc.wait()


def test_le_passage_retire_le_gateway_oublie_au_lieu_de_renoncer(monkeypatch, tmp_path):
    from backend.runtime import ticker_routines

    etats = ["ready", "absent"]

    async def etat(env, home):
        return etats.pop(0) if etats else "ready"

    retires = []

    async def retirer(home):
        retires.append(home)
        return True

    monkeypatch.setattr(ticker_routines, "_etat_gateway", etat)
    monkeypatch.setattr(ticker_routines, "retirer_gateway_automatique", retirer)

    async def essai():
        async with ticker_routines._gateway_seul(
                type("C", (), {
                    "python_exe": "/bin/sleep", "agent_root": str(tmp_path)})(),
                {"HERMES_HOME": str(tmp_path)}, str(tmp_path), tmp_path / "gw.log"):
            pass

    asyncio.run(essai())
    assert retires == [str(tmp_path)]


def test_une_routine_due_ou_imminente_est_proche(monkeypatch):
    from backend.services import routines_agent

    monkeypatch.setattr(routines_agent, "routines_du_disque", lambda: {
        "a": {"enabled": True, "state": "scheduled", "next_run_at": "2026-11-06T05:00:00+01:00"}})
    cinq_h = 1793937600.0
    assert routines_agent.routine_proche(180, cinq_h - 170)
    assert routines_agent.routine_proche(180, cinq_h + 30)
    assert not routines_agent.routine_proche(180, cinq_h - 3600)


def test_le_briefing_annonce_le_jour_et_le_lendemain():
    """Le 2026-11-05 : il parlait d'hier et d'aujourd'hui ; un anniversaire d'hier ne prévient plus de rien."""
    from backend.services.briefing import CONSIGNE

    assert "anniversaires du jour et du lendemain" in CONSIGNE
    assert "de la veille" not in CONSIGNE
    # Le même jour, relancé : la nouvelle consigne disait bien « lendemain », et le modèle a recopié « hier ni aujourd'hui »
    # depuis sa réponse précédente, que la continuité lui fournit.
    assert "jamais « hier »" in CONSIGNE


def test_chaque_minute_fait_place_avant_de_regarder_ce_qui_est_du():
    from backend.runtime import ticker_routines

    source = inspect.getsource(ticker_routines.un_tour)
    assert source.index("faire_place_aux_routines") < source.index("faire_respecter")


# ── Un briefing arrêté avant d'être rédigé (2026-12-30) ──────────────────

_ARRETE = "Je dois préparer le briefing quotidien. Commençons par system_status."


@pytest.fixture
def ticker_du_matin(monkeypatch, tmp_path):
    """Le vrai `un_tour` et le vrai `verifier` : seuls l'agent et la voix sont remplacés."""
    from types import SimpleNamespace

    from backend.runtime import ticker_routines as t
    from backend.services import briefing, routines_agent

    monde = SimpleNamespace(rendus=[], declenchees=[], preparees=[], passages=0)
    sortie = tmp_path / "sortie.md"

    async def rien():
        return None

    async def passer(dues):
        sortie.write_text(f"## Response\n{monde.rendus[monde.passages]}", encoding="utf-8")
        monde.passages += 1
        verifiees = t.verifier(dues, 0.0)
        return {"a": 1.0, "code": 0, "routines": ["j1"], "routines_verifiees": verifiees,
                "statut": "passee" if all(v.get("aboutie", True) for v in verifiees) else "echec"}

    async def preparer(job_id, arret=None):
        monde.preparees.append(arret)

    monkeypatch.setattr(t, "surveiller_tickers_tiers", lambda: [])
    monkeypatch.setattr(t, "faire_place_aux_routines", rien)
    monkeypatch.setattr(t, "ceder_a_la_factory", lambda: False)
    monkeypatch.setattr(t, "passer", passer)
    monkeypatch.setattr(t, "derniere_sortie", lambda j: sortie)
    monkeypatch.setattr(routines_agent, "faire_respecter", lambda: [{"id": "j1", "last_run_at": None}])
    monkeypatch.setattr(routines_agent, "routines_du_disque", lambda: {"j1": {"last_run_at": "2026-12-30T05:08:00"}})
    monkeypatch.setattr(routines_agent, "genre_de", lambda j: briefing.GENRE)
    monkeypatch.setattr(routines_agent, "declencher", monde.declenchees.append)
    monkeypatch.setattr(routines_agent, "_tracer", lambda *a, **k: None)
    monkeypatch.setattr(briefing, "preparer", preparer)
    monde.tour = lambda: asyncio.run(t.un_tour())
    return monde


def test_un_briefing_non_redige_repart_une_fois_et_seul_le_bon_est_dit(ticker_du_matin):
    """Mistral a écrit son appel d'outil en texte : la phrase d'annonce allait être lue et envoyée à 5 h."""
    ticker_du_matin.rendus = [_ARRETE, "mot " * 900]
    bilan = ticker_du_matin.tour()
    assert ticker_du_matin.declenchees == ["j1"] and ticker_du_matin.preparees == [None]
    assert bilan["statut"] == "passee" and bilan["relance"] is True


def test_deux_arrets_de_suite_se_disent_sans_troisieme_essai(ticker_du_matin):
    ticker_du_matin.rendus = [_ARRETE, _ARRETE]
    assert ticker_du_matin.tour()["statut"] == "echec"
    assert ticker_du_matin.passages == 2 and "avant d'écrire" in ticker_du_matin.preparees[0]


def test_un_briefing_redige_n_est_jamais_relance(ticker_du_matin):
    ticker_du_matin.rendus = ["mot " * 316]
    ticker_du_matin.tour()
    assert ticker_du_matin.declenchees == [] and ticker_du_matin.preparees == [None]


def test_une_relance_refusee_laisse_dire_l_echec(ticker_du_matin, monkeypatch):
    """La consigne changée entre-temps retire l'accord : `declencher` refuse, et rien ne contourne ce refus."""
    from backend.services import routines_agent

    def refuser(job_id):
        raise routines_agent.RoutineRefusee("non approuvée")

    monkeypatch.setattr(routines_agent, "declencher", refuser)
    ticker_du_matin.rendus = [_ARRETE]
    assert ticker_du_matin.tour()["statut"] == "echec"
    assert ticker_du_matin.passages == 1 and "avant d'écrire" in ticker_du_matin.preparees[0]


@pytest.mark.parametrize("debut", ["Voici le briefing quotidien :\n\n---\n\n", "Voici le briefing :\n\n",
                                   "J'ai toutes les informations.\n\nJe rédige maintenant.\n\n---\n\n"])
def test_la_phrase_d_annonce_n_est_pas_lue(debut):
    """Essai du 2026-12-30 : la consigne l'interdit, le modèle l'écrit quand même."""
    from backend.services import briefing

    corps = "Ce qui compte aujourd'hui : " + "mot " * 200 + "\n\nCôté famille, rien."
    assert briefing.sans_annonce(debut + corps) == corps
    assert briefing.sans_annonce(corps) == corps


def test_rien_n_est_coupe_quand_il_ne_resterait_pas_un_briefing():
    from backend.services import briefing

    for texte in ("Bonjour. Deux missions hier.", "Voici le briefing :", "mot " * 300 + "\n\n---\n\nCôté famille, rien.", ""):
        assert briefing.sans_annonce(texte) == texte
