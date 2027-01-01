"""Un tour long qui produit n'est pas un tour mort ; un historique trop
lourd se compresse avant la tâche suivante.

Incident du 2026-10-07 (objectif « site vitrine Hermes OS », run 5) : la
session ACP partagée de la mission portait ~44 000 jetons ; après la bascule
ornith (196k) → 27B (64k), le premier appel en servait 49 789. Le 27B
générait encore index.html, à 17 tok/s, quand le budget de 900 s du tour a
expiré. Hermes OS a rendu le bail sans annuler le tour : la reprise a choisi
un autre modèle et arrêté llama-server sous l'agent, en pleine écriture.
Et rien, pendant ces quinze minutes, ne disait que le modèle avançait.
"""
from __future__ import annotations

import asyncio
import json
import time

import pytest

from backend.ral.adapters import hermes_agent_acp as acp
from backend.ral.adapters import sessions_de_mission as sdm


class _Sortie:
    def __init__(self) -> None:
        self.file: asyncio.Queue = asyncio.Queue()

    async def readline(self) -> bytes:
        return await self.file.get()


class _Proc:
    def __init__(self) -> None:
        self.returncode = None
        self.stdin = self
        self.stdout = _Sortie()
        self.ecrits: list[str] = []

    def write(self, data: bytes) -> None:
        self.ecrits.append(data.decode())

    async def drain(self) -> None:
        return None


def _client():
    c = acp.HermesAgentACP()
    s = acp.SessionAgent()
    s.session_id = "sess-1"
    s.proc = _Proc()
    s.verrou = asyncio.Lock()
    c._session = s  # noqa: SLF001
    return c, s


async def _repondre_apres(s, attente: float) -> None:
    await asyncio.sleep(attente)
    await s.proc.stdout.file.put((json.dumps({"jsonrpc": "2.0", "id": 1, "result": {}}) + "\n").encode())


# ── Le délai suit l'activité du modèle, pas l'horloge seule ───────────

@pytest.mark.asyncio
async def test_un_modele_qui_produit_encore_voit_son_delai_prolonge() -> None:
    c, s = _client()
    asyncio.create_task(_repondre_apres(s, 0.4))
    recu = await c._echanger(s, "session/prompt", {}, 0.2, [],  # noqa: SLF001
                             activite=time.monotonic)
    assert recu["id"] == 1


@pytest.mark.asyncio
async def test_un_silence_expire_au_delai(monkeypatch) -> None:
    monkeypatch.setattr(acp, "SILENCE_TOLERE_S", 0.1)
    c, s = _client()
    debut = time.monotonic()
    with pytest.raises(asyncio.TimeoutError, match="silence"):
        await c._echanger(s, "session/prompt", {}, 0.2, [],  # noqa: SLF001
                          activite=lambda: None)
    assert time.monotonic() - debut < 0.5


@pytest.mark.asyncio
async def test_la_prolongation_a_un_plafond() -> None:
    # Un modèle qui produit pour toujours sans jamais conclure n'est pas
    # attendu pour toujours : PLAFOND_PROLONGATION × le délai, pas plus.
    c, s = _client()
    debut = time.monotonic()
    with pytest.raises(asyncio.TimeoutError):
        await c._echanger(s, "session/prompt", {}, 0.2, [],  # noqa: SLF001
                          activite=time.monotonic)
    duree = time.monotonic() - debut
    assert 0.2 * acp.PLAFOND_PROLONGATION - 0.05 <= duree < 0.2 * acp.PLAFOND_PROLONGATION + 0.3


@pytest.mark.asyncio
async def test_un_tour_expire_est_annule_chez_l_agent(monkeypatch) -> None:
    monkeypatch.setattr(acp, "SILENCE_TOLERE_S", 0.0)
    c, s = _client()
    tour = await c._prompt(s, "écris index.html", 0.1)  # noqa: SLF001
    assert tour.erreur and "TimeoutError" in tour.erreur
    annulations = [json.loads(e) for e in s.proc.ecrits if "session/cancel" in e]
    assert annulations and annulations[0]["params"]["sessionId"] == "sess-1"


# ── Compression avant la tâche ────────────────────────────────────────

class _ClientCompresse:
    def __init__(self) -> None:
        self.textes: list[str] = []

    async def tour(self, texte, delai=None, **_):
        self.textes.append(texte)
        return acp.Tour(texte="Context compressed: 48 → 12 messages", stop="end_turn")


class _Entree:
    def __init__(self) -> None:
        self.client = _ClientCompresse()


def _preparer(monkeypatch, pression: int, fenetre: int) -> list:
    from backend.conversation import harnais
    from backend.runtime import relais_agent

    publies: list = []
    monkeypatch.setattr(relais_agent, "pression_estimee", lambda cle: pression)
    monkeypatch.setattr(harnais, "fenetre_de", lambda modele: fenetre)
    monkeypatch.setattr(sdm, "_publier", lambda sujet, charge: publies.append((sujet, charge)))
    return publies


@pytest.mark.asyncio
async def test_un_historique_qui_depasse_la_moitie_de_la_fenetre_est_compresse(monkeypatch) -> None:
    publies = _preparer(monkeypatch, pression=49_789, fenetre=65_536)
    entree = _Entree()
    await sdm.SessionsDeMission._compresser_si_besoin(None, entree, "m1", "27b", None)  # type: ignore[arg-type]
    assert entree.client.textes == ["/compress"]
    charge = dict(publies)["agent.contexte.compresse"]
    assert charge["abouti"] is True and charge["pression_estimee"] == 49_789


@pytest.mark.asyncio
async def test_le_debut_de_la_compression_est_publie_avant_l_appel(monkeypatch) -> None:
    """L'opérateur du Cockpit jouait la compaction une fois finie : seul
    `agent.contexte.compresse` existait, publié à la réponse de `/compress`
    (jusqu'à 600 s plus tard). Le début doit précéder l'appel, sans quoi
    aucune animation ne peut durer toute la compaction."""
    publies = _preparer(monkeypatch, pression=49_789, fenetre=65_536)
    ordre: list[str] = []
    monkeypatch.setattr(sdm, "_publier", lambda sujet, charge: ordre.append(sujet))

    class _Client:
        async def tour(self, texte, **_):
            ordre.append("appel /compress")
            return acp.Tour(texte="Context compressed: 48 → 12 messages", stop="end_turn")

    class _E:
        client = _Client()

    await sdm.SessionsDeMission._compresser_si_besoin(None, _E(), "m1", "27b", None)  # type: ignore[arg-type]
    assert ordre == ["agent.contexte.compression_demarree", "appel /compress", "agent.contexte.compresse"]
    assert publies == []


@pytest.mark.asyncio
async def test_un_historique_leger_n_est_pas_compresse(monkeypatch) -> None:
    publies = _preparer(monkeypatch, pression=20_000, fenetre=65_536)
    entree = _Entree()
    await sdm.SessionsDeMission._compresser_si_besoin(None, entree, "m1", "27b", None)  # type: ignore[arg-type]
    assert entree.client.textes == [] and publies == []


# ── Progression visible pendant le tour ───────────────────────────────

def test_la_progression_se_publie_au_plus_une_fois_par_periode(monkeypatch) -> None:
    publies: list = []
    monkeypatch.setattr(sdm, "_publier", lambda sujet, charge: publies.append((sujet, charge)))
    p = sdm._Progression()  # noqa: SLF001
    p("pensee", "je réfléchis", None)
    assert publies == []
    p.derniere -= sdm.PERIODE_PROGRESSION_S
    p("reponse", "<!doctype html>", None)
    p("reponse", "<html>", None)
    assert len(publies) == 1
    sujet, charge = publies[0]
    assert sujet == "agent.progression"
    assert charge["pensee_car"] == len("je réfléchis") and charge["reponse_car"] == len("<!doctype html>")
    p("outil_debut", "", [{"name": "write_file"}])  # ignoré : ni pensée ni réponse
    assert len(publies) == 1


# ── La pression vient de la dernière requête relayée ──────────────────

def test_l_estimation_de_pression_compte_messages_et_outils() -> None:
    from backend.runtime import relais_agent

    corps = {"messages": [{"role": "user", "content": "x" * 3000}],
             "tools": [{"name": "t", "description": "y" * 300}], "temperature": 0.2}
    estime = relais_agent._estimer(corps)  # noqa: SLF001
    assert 1_100 <= estime <= 1_200


def test_le_journal_nomme_compression_et_progression() -> None:
    from backend.runs.journal_execution import JOURNAL_EVENTS

    assert JOURNAL_EVENTS["contexte_compresse"] == "agent.contexte.compresse"
    assert JOURNAL_EVENTS["contexte_compression_demarree"] == "agent.contexte.compression_demarree"
    assert JOURNAL_EVENTS["progression"] == "agent.progression"


# ── L'exécuteur n'abandonne pas le tour avant que le tour ne le fasse ──
# Run 6 du 2026-10-07 : `_run_coro` cessait d'attendre à 900 s, deux
# secondes avant que la prolongation du tour ACP ne se déclenche, et sans
# arrêter la coroutine. Le bail rendu, la reprise a basculé llama-server
# sur lfm2.5 pendant que le 27B écrivait encore.

def test_l_attente_de_l_executeur_couvre_la_prolongation_du_tour() -> None:
    from backend.execution.task_executor import RealTaskExecutor

    e = RealTaskExecutor(timeout_s=180.0, agentic_timeout_s=900.0)
    # Run 8 : la compression d'avant-tâche se joue dans le même appel.
    assert e._attente_d_appel("hermes-agent", False) > (  # noqa: SLF001
        900.0 * acp.PLAFOND_PROLONGATION + sdm.DELAI_COMPRESSION_S)
    assert e._attente_d_appel("default", False) == 180.0  # noqa: SLF001
    assert e._attente_d_appel("default", True) == 900.0  # noqa: SLF001


def test_cesser_d_attendre_annule_la_coroutine() -> None:
    from backend.execution.task_executor import RealTaskExecutor

    e = RealTaskExecutor(timeout_s=180.0, agentic_timeout_s=900.0)
    annulee = []

    async def _longue():
        try:
            await asyncio.sleep(30)
        except asyncio.CancelledError:
            annulee.append(True)
            raise

    try:
        with pytest.raises(TimeoutError):
            e._run_coro(_longue(), 0.2)  # noqa: SLF001
        for _ in range(50):
            if annulee:
                break
            time.sleep(0.02)
        assert annulee == [True]
    finally:
        e.close()


@pytest.mark.asyncio
async def test_un_tour_annule_de_l_exterieur_est_annule_chez_l_agent() -> None:
    c, s = _client()
    tache = asyncio.create_task(c._prompt(s, "écris index.html", 900))  # noqa: SLF001
    await asyncio.sleep(0.1)
    tache.cancel()
    with pytest.raises(asyncio.CancelledError):
        await tache
    assert any("session/cancel" in e for e in s.proc.ecrits)


# ── La réflexion d'une tâche de mission a un budget ───────────────────
# Run 7 du 2026-10-07 : le relais ne recevait aucun réglage pour les
# missions — 14 000 caractères de réflexion dans un seul appel de la tâche
# d'analyse, quand le chat pose depuis toujours celui de son routage.

def test_le_27b_recoit_le_budget_du_role_agentique() -> None:
    from backend.core.config import load_models_config
    from backend.execution.reglages_executeur import _reglage_agentique

    role = load_models_config()["roles"]["code_agentic"]
    assert _reglage_agentique(role["model"]) == {
        "reasoning_effort": role["reasoning_effort"],
        "reasoning_budget_tokens": role["reasoning_budget_tokens"]}


def test_un_modele_sans_reglage_propre_recoit_celui_du_role_agentique() -> None:
    """Run Pong du 2026-10-07 : Ornith 9B, rôle `standard` sans budget,
    656 s et ~16 000 jetons de réflexion pour un fichier de 5 859 octets."""
    from backend.core.config import load_models_config
    from backend.execution.reglages_executeur import _reglage_agentique

    role = load_models_config()["roles"]["code_agentic"]
    assert _reglage_agentique("modele-sans-role") == {
        "reasoning_effort": None,   # le niveau d'un autre modèle : son gabarit peut le refuser (2026-12-28)
        "reasoning_budget_tokens": role["reasoning_budget_tokens"]}


def test_le_reglage_atteint_le_relais_pendant_le_tour() -> None:
    from backend.runtime import relais_agent

    vus: list = []

    class _Client:
        session_id = "s-1"
        reprise = False

        def disponible(self):
            return True, ""

        async def ouvrir(self, cwd, *, reprendre=""):
            return True

        async def changer_de_modele(self, modele):
            return True

        async def tour(self, texte, **_):
            vus.append(relais_agent._par_cle["m-regl"].reglage)  # noqa: SLF001
            return acp.Tour(texte="fait", stop="end_turn")

        async def fermer(self):
            return None

    relais_agent.reset_pour_tests()
    registre = sdm.SessionsDeMission(fabrique=_Client)
    reglage = {"reasoning_effort": "medium", "reasoning_budget_tokens": 1800}
    asyncio.run(registre.tour("m-regl", "/ws", "tâche", reglage=reglage))
    assert vus == [reglage]
    relais_agent.reset_pour_tests()


@pytest.mark.asyncio
async def test_la_compression_porte_le_budget_de_reflexion(monkeypatch) -> None:
    """Run 8 du 2026-10-07 : 7 000 jetons de réflexion pour résumer
    12 700 caractères — le tour de compression n'avait aucun réglage."""
    from backend.conversation import harnais
    from backend.runtime import relais_agent

    relais_agent.reset_pour_tests()
    monkeypatch.setattr(relais_agent, "pression_estimee", lambda cle: 49_789)
    monkeypatch.setattr(harnais, "fenetre_de", lambda modele: 65_536)
    monkeypatch.setattr(sdm, "_publier", lambda *a: None)
    vus: list = []

    class _Client:
        async def tour(self, texte, **_):
            vus.append(relais_agent._par_cle["m-c"].reglage)  # noqa: SLF001
            return acp.Tour(texte="Context compressed: 8 -> 3 messages", stop="end_turn")

    class _E:
        client = _Client()

    reglage = {"reasoning_effort": "medium", "reasoning_budget_tokens": 1800}
    await sdm.SessionsDeMission._compresser_si_besoin(None, _E(), "m-c", "27b", None, reglage)  # type: ignore[arg-type]
    assert vus == [reglage]
    relais_agent.reset_pour_tests()


@pytest.mark.asyncio
async def test_une_session_a_60_pourcent_n_est_pas_compressee(monkeypatch) -> None:
    """Run 8 du 2026-10-07 : à 39 197 / 65 536, compresser a coûté 315 s
    et rendu ~36 400 jetons pour ~29 700 reçus."""
    publies = _preparer(monkeypatch, pression=39_197, fenetre=65_536)
    entree = _Entree()
    await sdm.SessionsDeMission._compresser_si_besoin(None, entree, "m1", "27b", None)  # type: ignore[arg-type]
    assert entree.client.textes == [] and publies == []


# ── Les jetons d'un tour sont comptés, pas estimés ─────────────────────
# Run 8 du 2026-10-07 : « 3 691 jetons d'entrée » pour une tâche dont le
# contexte avait atteint 50 000 — une estimation présentée sans être dite.

def test_le_relais_lit_le_usage_du_dernier_fragment() -> None:
    from backend.runtime import relais_agent

    relais_agent.reset_pour_tests()
    flux = (b'data: {"choices":[{"delta":{"content":"x"}}]}\n\n'
            b'data: {"choices":[],"usage":{"prompt_tokens":41000,"completion_tokens":812,'
            b'"total_tokens":41812},"timings":{"predicted_n":812}}\n\ndata: [DONE]\n\n')
    relais_agent._compter("m-j", flux)  # noqa: SLF001
    relais_agent._compter("m-j", b'{"usage":{"prompt_tokens":100,"completion_tokens":5}}')  # noqa: SLF001
    relais_agent._compter("m-j", b'data: {"choices":[]}\n\n')  # noqa: SLF001 — sans usage : rien
    assert relais_agent.consommation("m-j") == (41_100, 817, 2)
    relais_agent.reset_pour_tests()


def test_un_tour_mesure_passe_en_jetons_rapportes() -> None:
    from backend.execution.objectif_et_mesure import _mesure_du_tour

    assert _mesure_du_tour((100, 5, 1), (41_100, 817, 3)) == {
        "prompt_tokens": 41_000, "completion_tokens": 812, "appels_modele": 2}
    assert _mesure_du_tour((7, 7, 7), (7, 7, 7)) == {}  # rien vu : l'estimation reste dite
