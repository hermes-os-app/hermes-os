"""Une boucle d'outils se voit, et ne coupe rien (§9.3 Lot E, item 27).

L'incident : une boucle d'outils est invisible dans le rapport de mission.
L'agent relance trente fois la même commande, le tour finit, la tâche
compte `5/5`, et seule la facture de temps le dit. Ces tests vérifient
qu'elle est repérée sur le **chemin réel** (le flux ACP de `_prompt`), et
— l'autre moitié, qui compte autant — que Hermes OS n'interrompt jamais
le tour : seul l'agent sait si relire un fichier est une impasse
(`test_hermes_agent_is_the_brain.py`).
"""

from __future__ import annotations

import ast
import asyncio
import json
from pathlib import Path

import pytest

from backend.agents import boucles_outils
from backend.agents.boucles_outils import (
    ALTERNANCE, ECHECS_IDENTIQUES, REPETITION, SEUIL_REPETITION, TOPIC, VigieBoucles)


def _appel(ident, titre="read_file: a.py", entree=None):
    return {"sessionUpdate": "tool_call", "toolCallId": ident, "title": titre,
            "rawInput": entree if entree is not None else {"path": "a.py"}}


def _echec(ident, texte):
    return {"sessionUpdate": "tool_call_update", "toolCallId": ident, "status": "failed",
            "content": [{"type": "content", "content": {"type": "text", "text": texte}}]}


# ── Le détecteur ─────────────────────────────────────────────────────


def test_le_meme_appel_repete_est_signale_au_seuil_et_une_seule_fois():
    vigie = VigieBoucles()
    alertes = []
    for i in range(SEUIL_REPETITION + 5):
        alertes += vigie.observer(_appel(f"t{i}"))
    assert [a.motif for a in alertes] == [REPETITION]
    assert alertes[0].nombre == SEUIL_REPETITION


def test_sous_le_seuil_rien_n_est_dit():
    vigie = VigieBoucles()
    assert not [a for i in range(SEUIL_REPETITION - 1)
                for a in vigie.observer(_appel(f"t{i}"))]


def test_deux_patchs_du_meme_fichier_ne_sont_pas_le_meme_appel():
    """Le titre ACP tronque l'aperçu : la signature porte les arguments."""
    vigie = VigieBoucles()
    alertes = []
    for i in range(6):
        alertes += vigie.observer(_appel(f"t{i}", "patch: a.py", {"diff": f"ligne {i}"}))
    assert alertes == []


def test_une_alternance_sans_progres_est_signalee():
    vigie = VigieBoucles()
    alertes = []
    for i in range(6):
        titre = "read_file: a.py" if i % 2 == 0 else "write_file: a.py"
        alertes += vigie.observer(_appel(f"t{i}", titre, {"x": i % 2}))
    assert [a.motif for a in alertes] == [ALTERNANCE]
    assert alertes[0].outils == ("read_file", "write_file")


def test_le_meme_echec_trois_fois_est_signale_meme_avec_un_pid_different():
    vigie = VigieBoucles()
    alertes = []
    for i in range(3):
        vigie.observer(_appel(f"t{i}", "terminal: make", {"cmd": f"make -j{i}"}))
        alertes += vigie.observer(_echec(f"t{i}", f"process {1000 + i} exited 2"))
    assert [a.motif for a in alertes] == [ECHECS_IDENTIQUES]


def test_une_entree_mal_formee_ne_casse_pas_l_observation():
    vigie = VigieBoucles()
    assert vigie.observer({"sessionUpdate": "tool_call", "rawInput": object()}) == []
    assert vigie.observer({"sessionUpdate": "tool_call_update", "status": "failed",
                           "content": "pas une liste"}) == []


# ── Le chemin réel : le flux ACP d'un tour ──────────────────────────


class _Entree:
    def __init__(self, lignes):
        self._lignes = [json.dumps(o).encode() + b"\n" for o in lignes]

    async def readline(self):
        return self._lignes.pop(0) if self._lignes else b""


class _Sortie:
    def __init__(self):
        self.ecrits: list[dict] = []

    def write(self, donnees):
        self.ecrits.append(json.loads(donnees.decode()))

    async def drain(self):
        return None


class _Proc:
    def __init__(self, lignes):
        self.stdout = _Entree(lignes)
        self.stdin = _Sortie()
        self.stderr = None
        self.returncode = None


class _Hub:
    def __init__(self):
        self.publies: list[tuple[str, dict]] = []

    def publish(self, topic, charge):
        # Les appels d'outils réels sont publiés depuis le 2026-10-07
        # (`agent.tool.*`, testés dans test_vue_execution_fondations) :
        # ce double ne garde que ce que ce module affirme.
        if topic.startswith("agent.tool."):
            return
        self.publies.append((topic, charge))


@pytest.fixture
def hub(monkeypatch):
    h = _Hub()
    import backend.core.event_hub as module

    monkeypatch.setattr(module, "get_event_hub", lambda: h)
    boucles_outils.reset_pour_tests()
    yield h
    boucles_outils.reset_pour_tests()


def _maj(maj):
    return {"jsonrpc": "2.0", "method": "session/update", "params": {"update": maj}}


def _tour(session, appels, identifiant):
    from backend.ral.adapters.hermes_agent_acp import HermesAgentACP

    lignes = []
    for i in range(appels):
        lignes.append(_maj(_appel(f"tc-{identifiant}-{i}", "terminal: ls",
                                  {"command": "ls"})))
        lignes.append(_maj({"sessionUpdate": "tool_call_update",
                            "toolCallId": f"tc-{identifiant}-{i}", "status": "completed",
                            "content": [{"type": "content",
                                         "content": {"type": "text", "text": "a.py"}}]}))
    lignes.append({"jsonrpc": "2.0", "id": identifiant,
                   "result": {"stopReason": "end_turn"}})
    session.proc = _Proc(lignes)
    recus: list = []
    tour = asyncio.run(HermesAgentACP()._prompt(
        session, "liste", 5.0,
        au_fil_de_l_eau=lambda genre, fragment, outils=None: recus.append(genre)))
    return tour, recus


def _session(tmp_path):
    from backend.ral.adapters.hermes_agent_acp import SessionAgent

    session = SessionAgent(cwd=str(tmp_path), session_id="s-1", compteur=0)
    session.verrou = asyncio.Lock()
    return session


def test_une_boucle_dans_un_tour_est_publiee_et_le_tour_va_au_bout(hub, tmp_path):
    session = _session(tmp_path)

    tour, recus = _tour(session, 6, 1)

    assert [t for t, _ in hub.publies] == [TOPIC]
    charge = hub.publies[0][1]
    assert charge["motif"] == REPETITION and charge["session"] == "s-1"
    assert boucles_outils.journal()[0]["motif"] == REPETITION
    # Seulement : le tour finit comme l'agent l'a fini, chaque appel atteint
    # l'observateur, et rien d'autre que le prompt n'est parti vers l'agent
    # — ni `session/cancel`, ni réponse inventée.
    assert tour.stop == "end_turn" and not tour.erreur
    assert recus.count("outil_debut") == 6 and recus.count("outil_fin") == 6
    assert [m.get("method") for m in session.proc.stdin.ecrits] == ["session/prompt"]


def test_la_vigie_repart_a_zero_a_chaque_tour(hub, tmp_path):
    """Une mission enchaîne ses tâches sur la même session : relire le même
    fichier d'une tâche à l'autre est le travail, pas une boucle."""
    session = _session(tmp_path)
    for n in range(1, 4):
        _tour(session, SEUIL_REPETITION - 1, n)
    assert hub.publies == []


def test_le_detecteur_n_a_aucun_moyen_d_interrompre():
    """Garde d'arbre syntaxique : le module n'appelle ni l'annulation ACP
    ni rien qui tue un processus. Une vigie qui gagnerait ce pouvoir
    deviendrait la seconde boucle de décision que la règle interdit."""
    source = Path(boucles_outils.__file__).read_text(encoding="utf-8")
    appels = {n.func.attr if isinstance(n.func, ast.Attribute) else getattr(n.func, "id", "")
              for n in ast.walk(ast.parse(source)) if isinstance(n, ast.Call)}
    assert not appels & {"annuler", "cancel", "kill", "terminate", "tuer_groupe", "_echanger"}


def test_le_topic_passe_la_liste_blanche_de_l_event_hub():
    """L'EventHub jette en silence tout topic non déclaré : sans
    `BOUCLES_EVENTS` au catalogue, l'alerte n'aurait jamais quitté le
    backend — trouvé par la suite complète, pas en relisant."""
    from backend.core.bootstrap.event_wiring import collect_known_topics

    assert TOPIC in collect_known_topics()
