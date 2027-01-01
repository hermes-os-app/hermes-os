"""Le relais d'inférence de Hermes Agent (2026-10-01).

Deux incidents mesurés le même jour, que ces tests empêchent de revenir :

- par Hermes Agent, les réglages de raisonnement du Model Picker
  n'atteignaient jamais le modèle — l'agent ne connaît que sa propre
  configuration, et ACP n'a rien pour la changer par tour ;
- les requêtes que l'agent lance hors de tout tour (titre de session, revue
  de mémoire) partaient sans bail : 38 titres le 2026-10-01, dont 11
  échoués sur « Loading model » parce que le serveur basculait sous eux.
"""
from __future__ import annotations

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
import yaml

from backend.connectors.llamacpp_client import champs_de_raisonnement
from backend.runtime import execution_lease as el
from backend.runtime import relais_agent

RACINE = Path(__file__).resolve().parents[2]


@pytest.fixture(autouse=True)
def _propre():
    relais_agent.reset_pour_tests()
    yield
    relais_agent.reset_pour_tests()


def _requete_de_l_agent() -> dict:
    return {"model": "ornith", "stream": True,
            "messages": [{"role": "user", "content": "salut"}],
            "tools": [{"type": "function", "function": {"name": "f"}}],
            "temperature": 0.6,
            # Le réglage propre de l'agent (`agent.reasoning_overrides`).
            "reasoning_effort": "none",
            "chat_template_kwargs": {"enable_thinking": False, "autre": 1}}


def test_le_reglage_du_routeur_remplace_celui_de_l_agent_et_rien_d_autre():
    reglage = {"think": True, "reasoning_effort": "high", "reasoning_budget_tokens": 2048}
    corps = relais_agent.appliquer_reglage(_requete_de_l_agent(), reglage)

    # Exactement les champs du chemin direct : un seul encodage du réglage.
    attendus = champs_de_raisonnement(**reglage)
    assert corps["reasoning_effort"] == attendus["reasoning_effort"]
    assert corps["reasoning_budget_tokens"] == 2048
    assert corps["reasoning_budget_message"] == attendus["reasoning_budget_message"]
    assert corps["chat_template_kwargs"] == {"enable_thinking": True, "autre": 1}
    # La requête de l'agent, intacte pour le reste.
    origine = _requete_de_l_agent()
    for cle in ("model", "messages", "tools", "temperature", "stream"):
        assert corps[cle] == origine[cle]


def test_un_reglage_qui_coupe_la_reflexion_retire_l_effort_de_l_agent():
    corps = relais_agent.appliquer_reglage(
        {**_requete_de_l_agent(), "reasoning_effort": "high"},
        {"think": False, "reasoning_effort": None, "reasoning_budget_tokens": None})
    assert "reasoning_effort" not in corps
    assert corps["chat_template_kwargs"]["enable_thinking"] is False


def test_sans_reglage_la_requete_passe_telle_quelle():
    """Les missions : aucun réglage posé, l'agent garde le sien."""
    assert relais_agent.appliquer_reglage(_requete_de_l_agent(), None) == _requete_de_l_agent()


def test_le_reglage_vient_de_la_decision_comme_au_chemin_direct():
    decision = SimpleNamespace(thinking=True, reasoning_effort="low",
                               reasoning_budget_tokens=None)
    assert relais_agent.reglage_de(decision) == {
        "think": True, "reasoning_effort": "low", "reasoning_budget_tokens": None}


def test_le_registre_de_sessions_n_efface_pas_le_tour_pose_par_le_chat():
    """Le chat pose bail et réglage ; le registre rappelle `pendant_le_tour`
    avec le bail porté, absent pour le chat. Il ne doit rien effacer."""
    with relais_agent.pendant_le_tour("conversation:c", "bail-chat", {"think": True}):
        with relais_agent.pendant_le_tour("conversation:c", None):
            session = relais_agent._par_cle["conversation:c"]
            assert session.bail == "bail-chat"
            assert session.reglage == {"think": True}
    assert relais_agent._par_cle["conversation:c"].bail is None


def test_le_jeton_est_propre_a_la_session_et_stable():
    a = relais_agent.point_d_acces("conversation:a")
    assert a == relais_agent.point_d_acces("conversation:a")
    assert a != relais_agent.point_d_acces("conversation:b")
    assert a.startswith("http://127.0.0.1:") and relais_agent.PREFIXE in a


# ── relayer ────────────────────────────────────────────────────────────

class _Ordo:
    def __init__(self, refus: bool = False) -> None:
        self.refus = refus
        self.accordes: list[dict] = []
        self.liberes: list = []

    async def accorder_async(self, **kw):
        if self.refus:
            raise el.BailRefuse("llama-server tenu par mission")
        self.accordes.append(kw)
        return SimpleNamespace(lease_id="b1", **{k: kw[k] for k in ("model", "source")})

    def liberer(self, bail):
        self.liberes.append(bail)


@pytest.fixture
def amont(monkeypatch):
    recues: list[dict] = []

    def _gerer(requete: httpx.Request) -> httpx.Response:
        recues.append(json.loads(requete.content or b"{}"))
        return httpx.Response(200, stream=httpx.ByteStream(b"data: {}\n\ndata: [DONE]\n\n"),
                              headers={"content-type": "text/event-stream"})

    vrai = httpx.AsyncClient

    def _client(*a, **kw):
        kw["transport"] = httpx.MockTransport(_gerer)
        return vrai(*a, **kw)

    monkeypatch.setattr(httpx, "AsyncClient", _client)
    return recues


def _relayer(jeton: str, corps: dict, hote: str = "127.0.0.1"):
    async def _tout():
        reponse = await relais_agent.relayer(
            jeton, "v1/chat/completions", "POST",
            {"content-type": "application/json"}, json.dumps(corps).encode(), hote)
        morceaux = []
        if hasattr(reponse, "body_iterator"):
            async for m in reponse.body_iterator:
                morceaux.append(m)
        return reponse, morceaux
    return asyncio.run(_tout())


def _jeton(cle: str) -> str:
    return relais_agent.point_d_acces(cle).split(relais_agent.PREFIXE)[1].split("/")[0]


def test_dans_un_tour_le_reglage_atteint_llama_server(amont, monkeypatch):
    ordo = _Ordo()
    monkeypatch.setattr(el, "get_execution_scheduler", lambda: ordo)
    jeton = _jeton("conversation:c")
    with relais_agent.pendant_le_tour("conversation:c", "bail-du-tour",
                                      {"think": True, "reasoning_effort": "high"}):
        reponse, _ = _relayer(jeton, _requete_de_l_agent())

    assert reponse.status_code == 200
    assert amont[0]["reasoning_effort"] == "high"
    assert amont[0]["chat_template_kwargs"]["enable_thinking"] is True
    # Le bail du tour suffit : pas un second.
    assert ordo.accordes == []


def test_hors_tour_la_requete_prend_un_bail_et_le_rend(amont, monkeypatch):
    ordo = _Ordo()
    servis: list = []

    async def _servir(bail, modele, fenetre=0):
        servis.append(modele)

    monkeypatch.setattr(el, "get_execution_scheduler", lambda: ordo)
    monkeypatch.setattr(relais_agent, "servir_sous_bail", _servir)
    monkeypatch.setattr(relais_agent, "_contexte_hors_tour", lambda m: 65536)

    reponse, _ = _relayer(_jeton("conversation:c"), _requete_de_l_agent())

    assert reponse.status_code == 200
    assert [a["source"] for a in ordo.accordes] == ["relais_agent:hors_tour"]
    assert ordo.accordes[0]["num_ctx"] == 65536
    assert servis == ["ornith"]
    assert len(ordo.liberes) == 1, "bail hors tour jamais rendu"
    # Hors tour, aucun réglage imposé : la requête de l'agent, telle quelle.
    assert amont[0]["reasoning_effort"] == "none"
    assert relais_agent.etat()["compteurs"]["hors_tour"] == 1


def test_hors_tour_un_serveur_tenu_refuse_au_lieu_de_basculer(amont, monkeypatch):
    """Le défaut mesuré : la requête d'arrière-plan basculait le serveur
    sous le tour d'un autre. Refusée, elle ne touche pas llama-server."""
    monkeypatch.setattr(el, "get_execution_scheduler", lambda: _Ordo(refus=True))
    monkeypatch.setattr(relais_agent, "_contexte_hors_tour", lambda m: 65536)

    reponse, _ = _relayer(_jeton("conversation:c"), _requete_de_l_agent())

    assert reponse.status_code == 503
    assert amont == []
    assert relais_agent.etat()["compteurs"]["hors_tour_refusees"] == 1


def test_un_jeton_inconnu_ou_un_client_distant_est_refuse(amont):
    relais_agent.point_d_acces("conversation:c")
    assert _relayer("faux", _requete_de_l_agent())[0].status_code == 404
    assert _relayer(_jeton("conversation:c"), _requete_de_l_agent(),
                    hote="192.168.1.20")[0].status_code == 403
    assert amont == []


def test_la_garde_du_jeton_d_api_n_exempte_que_le_relais():
    from backend.security.jeton_api import GardeJeton

    passes: list[str] = []

    async def _app(scope, receive, send):
        passes.append(scope["path"])

    async def _envoyer(_message):
        pass

    garde = GardeJeton(_app, source=lambda: "secret")
    for chemin in ("/api/v1/relais-agent/x/v1/chat/completions",
                   "/api/v1/relais-agentx/v1", "/api/v1/conversation/stream"):
        asyncio.run(garde({"type": "http", "path": chemin, "method": "POST",
                           "headers": []}, None, _envoyer))
    assert passes == ["/api/v1/relais-agent/x/v1/chat/completions"]


def test_la_session_d_agent_est_lancee_sur_le_relais(monkeypatch):
    from backend.ral.adapters import sessions_de_mission as sdm

    vus: list[str] = []

    class _Client:
        async def ouvrir(self, cwd, *, reprendre=""):
            vus.append(getattr(self, "point_d_acces", ""))
            return SimpleNamespace(session_id="s-1")

    registre = sdm.SessionsDeMission(fabrique=_Client)
    asyncio.run(registre._ouvrir("conversation:c", "/tmp"))
    assert vus == [relais_agent.point_d_acces("conversation:c")]


def test_le_profil_gouverne_coupe_le_titre_par_modele():
    """3 inférences par session pour un titre que Hermes OS n'affiche pas."""
    profil = yaml.safe_load(
        (RACINE / "config" / "hermes-agent-managed" / "config.yaml").read_text())
    assert profil["auxiliary"]["title_generation"]["model_upgrade_enabled"] is False


def test_le_profil_gouverne_coupe_la_revue_d_arriere_plan():
    """Run 8 du 2026-10-07 : 36 min de revue sur le 27B, en parallèle de la
    mission qui attendait le même llama-server."""
    profil = yaml.safe_load(
        (RACINE / "config" / "hermes-agent-managed" / "config.yaml").read_text())
    assert profil["auxiliary"]["background_review"]["enabled"] is False


def test_la_compaction_de_l_agent_se_voit_au_relais_et_reste_hors_du_contexte():
    """Incident 2026-10-08 : l'agent a compacté 147 796 jetons pendant
    4 min 36 ; le chat affichait « génère » et rien ne le disait ensuite.
    L'appel de résumé passe par le relais : il y est reconnu à la marque du
    résumeur — vérifiée contre le code installé de l'agent — et compté à
    part, pour ne fausser ni le contexte courant ni le débit."""
    from pathlib import Path

    from backend.conversation.metriques_tour import MetriquesTour
    from backend.runtime import relais_agent

    # La 1.1.2 a rangé ses résumés dans `agent/compaction/` : la phrase doit exister, son fichier peut changer.
    agent = Path.home() / ".hermes/hermes-agent/agent"
    if agent.is_dir():
        assert any(relais_agent.MARQUE_COMPACTION in f.read_text(encoding="utf-8") for f in agent.rglob("*.py"))
    corps = {"messages": [{"role": "user", "content": [
        {"type": "text", "text": relais_agent.MARQUE_COMPACTION + ". Treat the turns…"}]}]}
    assert relais_agent.est_compaction(corps)
    assert not relais_agent.est_compaction({"messages": [{"role": "user", "content": "Résume ce texte."}]})

    m = MetriquesTour(fenetre=196608)
    m.ajouter_appel({"t": 1.0, "entree": 50000, "sortie": 300})
    m.ajouter_appel({"t": 2.0, "entree": 147796, "sortie": 4100, "nature": "compaction", "duree_s": 276.0})
    f = m.final()
    assert f["contexte"]["valeur"] == 50300 and f["appels_modele"] == 1
    assert f["compactions"] == [{"entree": 147796, "sortie": 4100, "duree_s": 276.0}]


# ── une image pendant un tour : conversation du 1er novembre ──

def test_une_image_se_reconnait_dans_le_dernier_message():
    corps = {"messages": [{"role": "user", "content": [
        {"type": "text", "text": "lis"},
        {"type": "image_url", "image_url": {"url": "data:image/png;base64,QUJD"}},
        {"type": "image_url", "image_url": {"url": "https://exemple.org/a.png"}}]}]}
    assert relais_agent._image_demandee(corps) == (["QUJD"], "lis")


def test_un_texte_seul_ne_touche_pas_au_bail_du_tour():
    assert relais_agent._image_demandee({"messages": [{"role": "user", "content": "bonjour"}]}) == ([], "")


def test_le_tour_ne_cede_pas_tant_qu_une_requete_est_en_vol(monkeypatch):
    from types import SimpleNamespace

    from backend.runtime import execution_lease

    bail = SimpleNamespace(source=relais_agent.SOURCE_DU_CHAT)
    monkeypatch.setattr(execution_lease, "get_execution_scheduler",
                        lambda: SimpleNamespace(llama_server_tenu=lambda: bail))
    relais_agent._en_vol.clear()
    assert relais_agent.tour_en_attente_d_outil() is bail
    relais_agent._en_vol["c"] = 1
    assert relais_agent.tour_en_attente_d_outil() is None
    relais_agent._en_vol.clear()
    bail.source = "mission"
    assert relais_agent.tour_en_attente_d_outil() is None


def test_la_lecture_d_une_image_rend_une_reponse_openai():
    """`JSONResponse` n'était importé que dans `relayer` : le modèle d'image avait répondu,
    et l'outil de l'agent recevait une erreur 500."""
    assert json.loads(relais_agent._reponse_openai("m", "vu", False).body)["choices"][0]["message"]["content"] == "vu"
    assert b"[DONE]" in relais_agent._reponse_openai("m", "vu", True).body


def test_la_relecture_du_prompt_se_voit_et_ne_va_pas_a_l_agent():
    """1er novembre : 604 s avant le premier jeton, à relire le contexte, sans un signe à l'écran."""
    progres = {"choices": [], "prompt_progress": {"total": 80000, "cache": 0, "processed": 20000, "time_ms": 1}}
    morceau = b"data: " + json.dumps(progres).encode() + b"\n\n"
    assert relais_agent._garder_la_progression("c", morceau).strip() == b""
    assert relais_agent.relecture_en_cours("c") == (20000, 80000)

    jeton = b'data: {"choices":[{"delta":{"content":"a"}}]}\n\n'
    assert relais_agent._garder_la_progression("c", jeton) == jeton
    assert relais_agent.relecture_en_cours("c") is None


def test_la_taille_du_prompt_reste_connue_apres_la_relecture():
    """La jauge retombait dès le premier jeton écrit : la relecture finie, plus rien ne disait ce que porte l'appel."""
    morceau = b'data: {"choices":[],"prompt_progress":{"total":80000,"processed":80000}}\n\n'
    relais_agent._garder_la_progression("p", morceau)
    relais_agent._garder_la_progression("p", b'data: {"choices":[{"delta":{"content":"a"}}]}\n\n')
    assert relais_agent.relecture_en_cours("p") is None and relais_agent.prompt_en_cours("p") == 80000
    relais_agent._garder_la_progression("titre", morceau, principal=False)
    assert relais_agent.prompt_en_cours("titre") == 0


def test_un_jeton_colle_a_la_progression_n_est_pas_perdu():
    fragment = {"choices": [{"delta": {"content": "a"}}], "prompt_progress": {"total": 2, "processed": 2}}
    sortie = relais_agent._garder_la_progression("c", b"data: " + json.dumps(fragment).encode() + b"\n\n")
    assert b'"content": "a"' in sortie and b"prompt_progress" not in sortie


def _amont_tombe(monkeypatch, pannes: int) -> list:
    """Un llama-server qui refuse `pannes` connexions, puis répond."""
    essais: list = []

    def _gerer(requete: httpx.Request) -> httpx.Response:
        essais.append(requete)
        if len(essais) <= pannes:
            raise httpx.ConnectError("All connection attempts failed", request=requete)
        return httpx.Response(200, stream=httpx.ByteStream(b"data: {}\n\ndata: [DONE]\n\n"),
                              headers={"content-type": "text/event-stream"})

    vrai = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient",
                        lambda *a, **kw: vrai(*a, **{**kw, "transport": httpx.MockTransport(_gerer)}))
    return essais


def test_m4_un_serveur_tombe_pendant_le_tour_est_relance_sous_son_bail(monkeypatch):
    """2026-11-06 : deux plantages GPU, 5 min 30 de 503 à chaque fois, personne ne relançait llama-server."""
    essais, servis = _amont_tombe(monkeypatch, 1), []

    async def _servir(bail, modele, fenetre=0):
        servis.append((bail, modele))

    monkeypatch.setattr(relais_agent, "servir_sous_bail", _servir)
    with relais_agent.pendant_le_tour("conversation:c", "bail-chat"):
        reponse, _ = _relayer(_jeton("conversation:c"), _requete_de_l_agent())

    assert reponse.status_code == 200 and len(essais) == 2
    assert servis == [("bail-chat", "ornith")]
    assert relais_agent.etat()["compteurs"]["serveur_relance"] == 1


@pytest.mark.parametrize("outils", [True, False])
def test_la_jauge_suit_l_appel_de_la_conversation_pas_les_annexes(monkeypatch, outils):
    """Le relais entier, de la requête au compte final : ce que la jauge lit au milieu, puis à la fin."""
    vus: list[int] = []

    class _Flux(httpx.AsyncByteStream):
        async def __aiter__(self):
            yield b'data: {"choices":[],"prompt_progress":{"total":32500,"processed":32500}}\n\n'
            vus.append(relais_agent.prompt_en_cours("conversation:c"))
            yield b'data: {"choices":[{"delta":{"content":"a"}}]}\n\n'
            vus.append(relais_agent.prompt_en_cours("conversation:c"))
            yield b'data: {"choices":[],"usage":{"prompt_tokens":32500,"completion_tokens":400}}\n\ndata: [DONE]\n\n'

    vrai = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda *a, **kw: vrai(*a, **{**kw, "transport": httpx.MockTransport(
        lambda r: httpx.Response(200, stream=_Flux(), headers={"content-type": "text/event-stream"}))}))
    corps = {**_requete_de_l_agent(), "stream": True, "tools": [{"type": "function"}] if outils else []}
    with relais_agent.pendant_le_tour("conversation:c", "bail-chat"):
        _relayer(_jeton("conversation:c"), corps)
    assert vus == ([32500, 32500] if outils else [0, 0])
    assert relais_agent.prompt_en_cours("conversation:c") == 0
    assert bool(relais_agent.appels_depuis("conversation:c", 0)[-1].get("annexe")) is not outils


def test_m4_un_serveur_qui_ne_revient_pas_rend_503_a_l_agent(monkeypatch):
    essais = _amont_tombe(monkeypatch, 5)

    async def _servir(bail, modele, fenetre=0):
        return None

    monkeypatch.setattr(relais_agent, "servir_sous_bail", _servir)
    with relais_agent.pendant_le_tour("conversation:c", "bail-chat"):
        reponse, _ = _relayer(_jeton("conversation:c"), _requete_de_l_agent())

    assert reponse.status_code == 503 and len(essais) == 2


def test_m3_le_raisonnement_d_un_role_de_la_factory_est_borne(amont, monkeypatch):
    """2026-11-06 : 23 min de raisonnement en boucle sur TEST_DESIGNER, et m3 construite sans tests d'acceptation."""
    with relais_agent.pendant_le_tour("travail:fact_x:CADRAGE", "bail", {"think": True}):
        _relayer(_jeton("travail:fact_x:CADRAGE"), _requete_de_l_agent())
    # Depuis le 2026-11-11 la borne dépend du rôle (`backend/factory/conduite.py`, valeurs dans test_factory_conduite.py) ;
    # la constante reste le plafond qu'aucun rôle ne dépasse.
    assert 0 < amont[0]["reasoning_budget_tokens"] <= relais_agent.RAISONNEMENT_MAX_FACTORY
    assert amont[0]["chat_template_kwargs"]["enable_thinking"] is True


def test_m3_la_sortie_d_un_appel_de_la_factory_est_bornee(amont, monkeypatch):
    """2026-11-07 : Tiel a généré 44 786 jetons d'un seul appel, 39 min sans une écriture ; le budget de raisonnement n'y pouvait rien."""
    with relais_agent.pendant_le_tour("travail:fact_x:FACTORY_BUILDER", "bail", {"think": True}):
        _relayer(_jeton("travail:fact_x:FACTORY_BUILDER"), {**_requete_de_l_agent(), "max_tokens": 65536})
        _relayer(_jeton("travail:fact_x:FACTORY_BUILDER"), {**_requete_de_l_agent(), "max_tokens": 900})
        _relayer(_jeton("travail:fact_x:FACTORY_BUILDER"), _requete_de_l_agent())
    assert [c["max_tokens"] for c in amont] == [relais_agent.SORTIE_MAX_FACTORY, 900, relais_agent.SORTIE_MAX_FACTORY]


def test_le_raisonnement_du_chat_reste_libre(amont):
    with relais_agent.pendant_le_tour("conversation:c", "bail", {"think": True}):
        _relayer(_jeton("conversation:c"), _requete_de_l_agent())
    assert "reasoning_budget_tokens" not in amont[0]


def _sse(**delta) -> bytes:
    import json as _json
    return b"data: " + _json.dumps({"choices": [{"index": 0, "delta": delta}]}).encode() + b"\n\n"


def test_m4_une_generation_en_boucle_est_coupee():
    """Banc du 2026-11-07 : 22 000 jetons de « ////// » en 29 min, MTP accepté à 4,5 %."""
    from backend.runtime.relais_agent import DetecteurDeBoucle

    d = DetecteurDeBoucle()
    flux = b"".join(_sse(reasoning_content="////////") for _ in range(500))
    assert any(d.lire(flux[i:i + 97]) for i in range(0, len(flux), 97)) and set(d.motif) == {"/"}


def test_du_code_ordinaire_n_est_pas_une_boucle():
    from pathlib import Path
    from backend.runtime.relais_agent import DetecteurDeBoucle

    d = DetecteurDeBoucle()
    code = Path(__file__).read_text()[:20000]
    assert not any(d.lire(_sse(content=code[i:i + 50])) for i in range(0, len(code), 50))


def test_m4_une_boucle_d_un_caractere_par_jeton_est_coupee_avant_2000_jetons():
    from backend.runtime.relais_agent import DetecteurDeBoucle

    d = DetecteurDeBoucle()
    n = next(i for i in range(5000) if d.lire(_sse(reasoning_content="/")))
    assert n < 2000


def test_m11_un_serveur_degenere_est_redemarre_avant_la_relance(monkeypatch):
    """m11 du 2026-11-13 : une instance de Saluki ne rendait que « //// », même à « Dis bonjour ». Les relances repartaient
    sur le même serveur cassé : 4 revues perdues et le travail bloqué en `verdict_invalide`. Une instance neuve répondait."""
    journal: list[str] = []
    appels = {"n": 0}

    def _gerer(requete: httpx.Request) -> httpx.Response:
        appels["n"] += 1
        if appels["n"] == 1:  # le serveur dégénéré
            corps = b"".join(_sse(reasoning_content="/") for _ in range(1500))
        else:  # après le redémarrage
            corps = _sse(content="VERDICT: PASS") + b"data: [DONE]\n\n"
        journal.append(f"appel {appels['n']}")
        return httpx.Response(200, stream=httpx.ByteStream(corps), headers={"content-type": "text/event-stream"})

    vrai = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda *a, **kw: vrai(*a, **{**kw, "transport": httpx.MockTransport(_gerer)}))
    monkeypatch.setattr(relais_agent, "_garder_la_requete_en_boucle", lambda *a: None)

    class _Serveur:
        async def stop(self, oublier_le_slot=False):
            journal.append("arrêt en oubliant le slot" if oublier_le_slot else "arrêt")

    async def servir(bail, modele, fenetre=0):
        journal.append(f"sert {modele} sous {bail}")

    from backend.runtime import llamacpp_server
    monkeypatch.setattr(llamacpp_server, "get_llamacpp_server_manager", lambda: _Serveur())
    monkeypatch.setattr(relais_agent, "servir_sous_bail", servir)
    ordo = _Ordo()
    ordo.voix_demandee = lambda: False
    monkeypatch.setattr(el, "get_execution_scheduler", lambda: ordo)

    jeton = _jeton("travail:fact_m11:CODE_REVIEW")
    with relais_agent.pendant_le_tour("travail:fact_m11:CODE_REVIEW", "bail-du-tour", None):
        _, morceaux = _relayer(jeton, {**_requete_de_l_agent(), "model": "saluki", "stream": True})

    # Boucle de Tiel du 2026-11-15 : un arrêt ordinaire aurait sauvé le slot empoisonné, que le chargement restaure.
    assert journal == ["appel 1", "arrêt en oubliant le slot", "sert saluki sous bail-du-tour", "appel 2"]
    assert b"VERDICT: PASS" in b"".join(morceaux)
