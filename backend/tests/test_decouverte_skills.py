# -*- coding: utf-8 -*-
"""Skills candidates par fréquence de séquences d'outils (§9.3 Lot D, item 22).

## Ce que ces tests empêchent

Mesuré le 2026-10-01 : **aucune** séquence d'appels d'outils de l'agent
n'était gardée par Hermes OS. Le flux ACP traduisait `tool_call` en chips
pour le navigateur (G-43) puis les oubliait ; `audit_log.steps_executed`
ne recevait que des `rate_limit:*` et des `etiquette:*`. Une découverte de
Skills bâtie là-dessus n'aurait rien compté — et « aucune candidate »
aurait eu l'air d'une mesure.

Chaque test nomme l'exigence qu'il garde : la suite consignée au seul
point que missions et conversation traversent ; aucun aperçu d'argument
sur le disque ; un support en tours et en sources distinctes, pas en
apparitions ; les appels échoués et les répétitions triviales écartés ;
et aucune Skill retenue sans un humain dans la file d'Aegis.
"""
from __future__ import annotations

import asyncio
import json

import pytest

from backend.ral.adapters.hermes_agent_acp import HermesAgentACP, SessionAgent
from backend.security.aegis_engine import AegisDecision, Verdict
from backend.skills import decouverte as d


# ── Trames ACP ────────────────────────────────────────────────────────

def _debut(identifiant, titre):
    return {"jsonrpc": "2.0", "method": "session/update", "params": {"update": {
        "sessionUpdate": "tool_call", "toolCallId": identifiant,
        "title": titre, "kind": "read"}}}


def _fin(identifiant, statut="completed"):
    return {"jsonrpc": "2.0", "method": "session/update", "params": {"update": {
        "sessionUpdate": "tool_call_update", "toolCallId": identifiant,
        "status": statut}}}


def _texte(t="fait"):
    return {"jsonrpc": "2.0", "method": "session/update", "params": {"update": {
        "sessionUpdate": "agent_message_chunk",
        "content": {"type": "text", "text": t}}}}


class _Entree:
    def __init__(self, lignes):
        self._lignes = [json.dumps(o).encode() + b"\n" for o in lignes]

    async def readline(self):
        return self._lignes.pop(0) if self._lignes else b""


class _Sortie:
    def write(self, donnees):
        pass

    async def drain(self):
        return None


class _Proc:
    def __init__(self, lignes):
        self.stdout = _Entree(lignes)
        self.stdin = _Sortie()
        self.stderr = None
        self.returncode = None


def _session(lignes, tmp_path):
    s = SessionAgent(cwd=str(tmp_path), session_id="s-1", compteur=0)
    s.proc = _Proc(lignes)
    s.verrou = asyncio.Lock()
    return s


@pytest.fixture
def base(tmp_path, monkeypatch):
    """Une base Hermes OS à nous : la table vit dans `SQLITE_PATH`."""
    from backend.core.config import get_settings

    monkeypatch.setenv("SQLITE_PATH", str(tmp_path / "hermes.db"))
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


# ── La consignation, sur le chemin réel ───────────────────────────────

def test_un_tour_acp_consigne_sa_suite_d_outils(base, tmp_path):
    """L'incident : la suite passait par `_prompt` et rien ne la gardait."""
    session = _session([
        _debut("a", "read_file: notes/secret.txt"), _fin("a"),
        _debut("b", "patch: notes/secret.txt"), _fin("b", "failed"),
        _debut("c", "terminal"),
        _texte(),
        {"jsonrpc": "2.0", "id": 1, "result": {"stopReason": "end_turn"}},
    ], tmp_path)

    tour = asyncio.run(HermesAgentACP()._prompt(session, "go", 5.0))

    assert tour.abouti
    [obs] = d.lire_sequences()
    assert obs.appels == (("read_file", "completed"), ("patch", "failed"),
                          ("terminal", d.SANS_FIN))
    assert obs.abouti and obs.session_acp == "s-1"
    assert obs.workspace == str(tmp_path)


def test_le_run_lie_est_consigne_avec_le_tour(base, tmp_path):
    """Sans le Run, deux tours d'une même mission compteraient comme deux
    sources, et une boucle d'un seul Run passerait pour une recette."""
    from backend.runs.correlation import delier_run, lier_run

    session = _session([
        _debut("a", "read_file: x"), _fin("a"), _texte(),
        {"jsonrpc": "2.0", "id": 1, "result": {"stopReason": "end_turn"}},
    ], tmp_path)

    async def _dans_un_run():
        jeton = lier_run("run-42")
        try:
            return await HermesAgentACP()._prompt(session, "go", 5.0)
        finally:
            delier_run(jeton)

    asyncio.run(_dans_un_run())
    [obs] = d.lire_sequences()
    assert obs.run_id == "run-42" and obs.source == "run:run-42"


def test_un_tour_coupe_consigne_ses_outils_comme_non_abouti(base, tmp_path):
    """Les outils d'un tour coupé ont eu lieu : les taire mentirait sur ce
    que l'agent a fait ; les compter ferait d'un échec une recette."""
    session = _session([_debut("a", "read_file: x"), _fin("a")], tmp_path)

    tour = asyncio.run(HermesAgentACP()._prompt(session, "go", 5.0))

    assert tour.erreur
    [obs] = d.lire_sequences()
    assert obs.abouti is False


def test_un_tour_sans_outil_n_ecrit_rien(base, tmp_path):
    session = _session([_texte(), {"jsonrpc": "2.0", "id": 1,
                                   "result": {"stopReason": "end_turn"}}],
                       tmp_path)
    asyncio.run(HermesAgentACP()._prompt(session, "go", 5.0))
    assert d.lire_sequences() == []


def test_une_ecriture_en_echec_ne_casse_pas_le_tour(base, tmp_path, monkeypatch):
    def _plante(**_):
        raise OSError("disque plein")

    monkeypatch.setattr(d, "consigner", _plante)
    session = _session([
        _debut("a", "read_file: x"), _fin("a"), _texte("BON"),
        {"jsonrpc": "2.0", "id": 1, "result": {"stopReason": "end_turn"}},
    ], tmp_path)
    tour = asyncio.run(HermesAgentACP()._prompt(session, "go", 5.0))
    assert tour.abouti and tour.texte == "BON"


def test_aucun_apercu_d_argument_n_atteint_le_disque(base, tmp_path):
    """Le titre ACP est `nom: aperçu des arguments` (`build_tool_title`),
    et l'aperçu peut porter un chemin ou un secret. Seul le nom est gardé ;
    un titre sans nom lisible devient `?`, jamais le titre lui-même."""
    session = _session([
        _debut("a", "terminal: curl -H 'Authorization: Bearer sk-abcdef'"),
        _fin("a"),
        _debut("b", "Lire le fichier /home/x/.env"), _fin("b"),
        _texte(),
        {"jsonrpc": "2.0", "id": 1, "result": {"stopReason": "end_turn"}},
    ], tmp_path)
    asyncio.run(HermesAgentACP()._prompt(session, "go", 5.0))

    [obs] = d.lire_sequences()
    assert [n for n, _ in obs.appels] == ["terminal", d.INCONNU]
    import sqlite3

    brut = sqlite3.connect(str(tmp_path / "hermes.db")).execute(
        "select outils from sequences_outils").fetchone()[0]
    assert "Bearer" not in brut and ".env" not in brut


# ── La découverte ─────────────────────────────────────────────────────

def _obs(noms, source, *, abouti=True, statuts=None, ident=None):
    statuts = statuts or ["completed"] * len(noms)
    return d.SequenceObservee(
        id=ident or f"{source}-{'-'.join(noms)}-{id(noms)}",
        appels=tuple(zip(noms, statuts)), abouti=abouti, run_id=source,
        horodatage="2026-10-01T00:00:00")


def test_une_suite_revue_dans_trois_tours_de_deux_sources_est_candidate():
    obs = [_obs(["web_search", "read_file", "write_file"], "r1"),
           _obs(["web_search", "read_file", "write_file"], "r1"),
           _obs(["todo", "web_search", "read_file", "write_file"], "r2")]
    [c] = d.decouvrir(obs)
    assert c.sequence == ("web_search", "read_file", "write_file")
    assert c.tours == 3 and c.sources == ("run:r1", "run:r2")
    assert len(c.preuves) == 3


def test_une_boucle_dans_un_seul_tour_n_est_pas_une_frequence():
    """Le support compte des tours : un tour qui rejoue vingt fois la même
    paire ne fait pas une candidate à lui seul (OpenJarvis comptait les
    apparitions)."""
    boucle = ["read_file", "patch"] * 20
    obs = [_obs(boucle, "r1"), _obs(["read_file", "patch"], "r2")]
    assert d.decouvrir(obs, longueur_max=2) == []


def test_une_suite_d_un_seul_run_n_est_pas_une_recette():
    obs = [_obs(["read_file", "patch"], "r1") for _ in range(5)]
    assert d.decouvrir(obs) == []
    assert d.decouvrir(obs, sources_min=1)[0].tours == 5


def test_un_meme_outil_repete_est_trivial():
    obs = [_obs(["read_file", "read_file"], f"r{i}") for i in range(4)]
    assert d.decouvrir(obs) == []


def test_un_appel_echoue_coupe_la_fenetre():
    obs = [_obs(["read_file", "patch"], f"r{i}",
                statuts=["completed", "failed"]) for i in range(4)]
    assert d.decouvrir(obs) == []


def test_un_nom_illisible_coupe_la_fenetre():
    obs = [_obs(["read_file", d.INCONNU, "patch"], f"r{i}") for i in range(4)]
    assert d.decouvrir(obs) == []


def test_seuls_les_tours_aboutis_comptent():
    obs = [_obs(["read_file", "patch"], f"r{i}", abouti=False)
           for i in range(4)]
    assert d.decouvrir(obs) == []


def test_une_sous_suite_de_meme_support_est_absorbee():
    obs = [_obs(["web_search", "read_file", "write_file"], f"r{i}")
           for i in range(3)]
    sequences = [c.sequence for c in d.decouvrir(obs)]
    assert sequences == [("web_search", "read_file", "write_file")]


def test_une_sous_suite_plus_soutenue_reste_candidate():
    obs = ([_obs(["web_search", "read_file", "write_file"], f"r{i}")
            for i in range(3)]
           + [_obs(["web_search", "read_file"], f"s{i}") for i in range(2)])
    par_seq = {c.sequence: c.tours for c in d.decouvrir(obs)}
    assert par_seq == {("web_search", "read_file", "write_file"): 3,
                       ("web_search", "read_file"): 5}


def test_une_conversation_sans_run_compte_par_session():
    """Sans Run, la source est la session : sinon toutes les conversations
    se confondraient en une seule source vide."""
    a = d.SequenceObservee(id="1", appels=(), abouti=True, session_acp="x")
    b = d.SequenceObservee(id="2", appels=(), abouti=True, session_acp="y")
    assert a.source != b.source


# ── La proposition, sous Aegis ────────────────────────────────────────

class _AegisFactice:
    def __init__(self, verdict):
        self.verdict = verdict
        self.vues = []

    def evaluate(self, action):
        self.vues.append(action)
        return AegisDecision(verdict=self.verdict, reason="r",
                             action_type=action.action_type)


def _peupler():
    for i in range(3):
        d.consigner(session_acp=f"s{i}", turn_id="", run_id=f"r{i}",
                    workspace="/w", abouti=True,
                    appels=[{"nom": "web_search", "statut": "completed"},
                            {"nom": "write_file", "statut": "completed"}])
    return d.cle_de(("web_search", "write_file"))


def test_sans_approbation_rien_n_est_retenu(base, monkeypatch):
    cle = _peupler()
    faux = _AegisFactice(Verdict.REQUIRE_HUMAN_VALIDATION)
    monkeypatch.setattr(d, "_aegis", lambda: faux)
    r = d.proposer(cle)
    assert r["statut"] == d.APPROBATION_REQUISE
    assert not d._chemin_retenues().exists()
    [action] = faux.vues
    assert action.action_type == "skill_candidate"
    assert action.discriminants == (("sequence", "web_search>write_file"),)


def test_une_cle_inventee_n_atteint_pas_aegis(base, monkeypatch):
    """La séquence est recalculée côté serveur : l'agent, qui a le jeton
    d'API, ne peut pas faire approuver une recette que personne n'a vue."""
    _peupler()
    faux = _AegisFactice(Verdict.ALLOW)
    monkeypatch.setattr(d, "_aegis", lambda: faux)
    assert d.proposer("deadbeefdeadbeef")["statut"] == d.REFUSEE
    assert faux.vues == []


def test_un_allow_retient_sans_rien_ecrire_chez_l_agent(base, monkeypatch,
                                                         tmp_path):
    """Même approuvée, la candidate reste chez Hermes OS : les Skills
    appartiennent à l'agent (HOS-274), et aucune méthode du runtime ne
    sait en créer une."""
    foyer = tmp_path / "agent"
    (foyer / "skills").mkdir(parents=True)
    monkeypatch.setenv("HERMES_HOME", str(foyer))
    cle = _peupler()
    monkeypatch.setattr(d, "_aegis", lambda: _AegisFactice(Verdict.ALLOW))

    r = d.proposer(cle)

    assert r["statut"] == d.RETENUE
    assert "web_search" in r["brouillon"]
    assert cle in json.loads(d._chemin_retenues().read_text())
    assert list((foyer / "skills").iterdir()) == []


def test_skill_candidate_exige_toujours_un_humain_avec_le_vrai_aegis(
        base, monkeypatch, fake_ollama_client, models_config):
    """Aegis réel, `config/security.yaml` réel : demande -> file -> accord
    -> reprise -> retenue ; et l'accord ne sert qu'une fois."""
    from backend.agents.aegis import AegisAgent
    from backend.core.message_bus import get_message_bus
    from backend.core.router import ModelRouter

    get_message_bus.cache_clear()
    aegis = AegisAgent(fake_ollama_client, ModelRouter(models_config),
                       models_config)
    monkeypatch.setattr(d, "_aegis", lambda: aegis)
    cle = _peupler()
    try:
        assert d.proposer(cle)["statut"] == d.APPROBATION_REQUISE
        [attente] = [x for x in aegis.list_approvals(status="pending")
                     if x["action_type"] == "skill_candidate"]
        aegis.decide_approval(attente["id"], approved=True)
        assert d.proposer(cle)["statut"] == d.RETENUE
        assert d.proposer(cle)["statut"] == d.APPROBATION_REQUISE
    finally:
        get_message_bus.cache_clear()


# ── Les routes ────────────────────────────────────────────────────────

def test_la_route_rend_les_candidates_et_leur_base(base):
    from backend.skills import routes

    cle = _peupler()
    r = asyncio.run(routes.candidates_de_skills(
        longueur_max=5, tours_min=3, sources_min=2, limite=50))
    assert r["base"]["tours_consignes"] == 3
    assert [c["cle"] for c in r["candidates"]] == [cle]


def test_la_route_proposer_ne_transmet_que_la_cle(monkeypatch):
    from backend.skills import routes

    vus = []
    monkeypatch.setattr(d, "proposer", lambda cle: vus.append(cle) or {})
    asyncio.run(routes.proposer_une_candidate(
        {"cle": "abc", "sequence": ["x", "y"]}))
    assert vus == ["abc"]


def test_les_routes_sont_montees_avant_le_fourre_tout():
    """`GET /skills/{skill_id}` avalerait `/skills/candidates` s'il était
    déclaré avant."""
    from backend.skills import routes

    chemins = [r.path for r in routes.router.routes]
    assert chemins.index("/skills/candidates") < chemins.index("/skills/{skill_id}")
