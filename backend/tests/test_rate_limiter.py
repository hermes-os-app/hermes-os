"""Limitation de débit par agent/outil — §9.3 Lot C, item 16.

Les incidents empêchés :

- **Boucle d'outils sans borne.** Avant, rien ne limitait les appels au
  serveur MCP : un agent pris dans une boucle pouvait relancer
  `analyze_image` ou `research_query` — chacun une inférence locale —
  aussi vite que le serveur répondait.
- **Le 429 comme instrument de mesure.** Avant, la vingt-et-unième requête
  OpenRouter d'une minute partait, se faisait refuser, et c'est ce refus
  qui faisait écarter le fournisseur. Une requête refusée a quand même
  quitté la machine.
- **Le seau qui laisse passer 40 requêtes dans une minute de 20.** D'où
  une fenêtre glissante et le test qui le vérifie.
"""
from __future__ import annotations

import threading

import httpx
import pytest

from backend.security.rate_limiter import LimiteurDeDebit, Regle


class Horloge:
    def __init__(self) -> None:
        self.t = 1000.0

    def __call__(self) -> float:
        return self.t


# ── La primitive ──────────────────────────────────────────────────────


def test_fenetre_glissante_jamais_plus_de_n_dans_toute_fenetre():
    """Un seau à jetons de capacité 20 rechargé à 20/min laisse passer 40
    requêtes en 60 s (20 d'un coup, 20 à mesure de la recharge) — le 429
    même qu'on voulait éviter chez OpenRouter."""
    h = Horloge()
    lim = LimiteurDeDebit(60.0, horloge=h)
    passes = []
    for i in range(120):  # une tentative toutes les 0,5 s pendant 60 s
        h.t = 1000.0 + i * 0.5
        if lim.essayer(Regle("k", 20)).autorise:
            passes.append(h.t)
    assert len(passes) == 20
    # Et la place revient exactement une fenêtre après le premier passage.
    h.t = passes[0] + 60.0
    assert lim.essayer(Regle("k", 20)).autorise


def test_refus_dit_quand_reessayer_et_ne_signale_que_le_premier():
    h = Horloge()
    lim = LimiteurDeDebit(60.0, horloge=h)
    assert lim.essayer(Regle("k", 1)).autorise
    h.t += 15
    d1 = lim.essayer(Regle("k", 1))
    d2 = lim.essayer(Regle("k", 1))
    assert not d1.autorise and d1.premier_refus and d1.refus_consecutifs == 1
    assert d1.reessayer_dans_s == pytest.approx(45.0)
    # Une boucle qui insiste ne produit pas une entrée d'audit par appel.
    assert not d2.premier_refus and d2.refus_consecutifs == 2
    h.t += 46
    assert lim.essayer(Regle("k", 1)).autorise
    h.t += 61
    lim.essayer(Regle("k", 1))
    assert lim.essayer(Regle("k", 1)).premier_refus  # nouvelle série


def test_un_refus_d_outil_ne_consomme_pas_la_place_de_la_session():
    """Sans l'atomicité, un outil saturé épuiserait la session entière à
    coups de refus, et l'agent perdrait aussi ses autres outils."""
    h = Horloge()
    lim = LimiteurDeDebit(60.0, horloge=h)
    for _ in range(2):
        assert lim.essayer(Regle("s:outil_a", 2), Regle("s", 5)).autorise
    for _ in range(10):
        assert not lim.essayer(Regle("s:outil_a", 2), Regle("s", 5)).autorise
    b = [lim.essayer(Regle("s:outil_b", 2), Regle("s", 5)) for _ in range(3)]
    assert [d.autorise for d in b] == [True, True, False]
    assert b[2].regle.cle == "s:outil_b"
    # 2 (a) + 2 (b) passés ; les douze refus n'ont rien consommé, la
    # session a donc encore une place, prise par c.
    assert lim.essayer(Regle("s:outil_c", 2), Regle("s", 5)).autorise
    d = lim.essayer(Regle("s:outil_d", 2), Regle("s", 5))
    assert not d.autorise and d.regle.cle == "s"


def test_limite_zero_desactive_la_regle():
    lim = LimiteurDeDebit(60.0, horloge=Horloge())
    assert all(lim.essayer(Regle("k", 0)).autorise for _ in range(1000))


def test_sur_depuis_plusieurs_threads():
    """FastMCP exécute les outils synchrones dans un pool de threads : une
    course entre lecture et ajout laisserait passer plus que la limite."""
    lim = LimiteurDeDebit(60.0)
    passes = []
    verrou = threading.Lock()

    def marteler():
        for _ in range(200):
            if lim.essayer(Regle("k", 100)).autorise:
                with verrou:
                    passes.append(1)

    fils = [threading.Thread(target=marteler) for _ in range(8)]
    for f in fils:
        f.start()
    for f in fils:
        f.join()
    assert len(passes) == 100


def test_les_sessions_disparues_sont_oubliees():
    """Une clé par session MCP, une session par processus d'agent : sans
    ménage, le dictionnaire grossirait pour toute la vie du backend."""
    h = Horloge()
    lim = LimiteurDeDebit(60.0, horloge=h)
    for i in range(500):
        lim.essayer(Regle(f"mcp:{i}", 10))
    assert lim.nombre_de_cles() == 500
    h.t += 61
    lim.essayer(Regle("mcp:neuve", 10))
    assert lim.nombre_de_cles() == 1


def test_le_topic_de_refus_est_dans_la_liste_blanche():
    from backend.core.bootstrap.event_wiring import collect_known_topics

    assert "security.rate_limited" in collect_known_topics()


# ── Le chemin réel MCP : l'app assemblée, une vraie session ───────────


async def test_mcp_la_boucle_d_outils_est_refusee_sur_le_chemin_reel(monkeypatch, tmp_path):
    """Par `create_app()` et une session MCP streamable-HTTP, comme Hermes
    Agent : le quatrième `files_mkdir` d'une minute est refusé **sans être
    exécuté** — vérifié sur le disque, pas d'après le texte du refus —,
    l'agent reçoit un résultat `isError` qui dit quand réessayer, un autre
    outil de la même session passe encore, et le refus est audité."""
    from backend.tests.conftest import open_mcp_session

    monkeypatch.setenv("MCP_RATE_LIMIT_PER_TOOL", "3")
    monkeypatch.setenv("MCP_RATE_LIMIT_PER_SESSION", "100")
    publies = []
    import backend.core.event_hub as hub_mod

    class HubEspion:
        def publish(self, topic, charge):
            publies.append((topic, charge))

        def ajouter_observateur(self, observateur): ...

        def retirer_observateur(self, observateur): ...

    # Le module, pas la classe : `signaler_refus` résout `get_event_hub`
    # à l'appel, et une classe patchée ne voit pas un hub construit par
    # un test précédent sous une autre identité de classe.
    monkeypatch.setattr(hub_mod, "get_event_hub", lambda: HubEspion())

    async with open_mcp_session(monkeypatch, tmp_path) as session:
        racine = tmp_path / "allowed"
        resultats = []
        for i in range(4):
            r = await session.call_tool("files_mkdir", {"path": str(racine / f"d{i}")})
            resultats.append(r)
        assert [r.isError for r in resultats] == [False, False, False, True]
        assert [(racine / f"d{i}").is_dir() for i in range(4)] == [True, True, True, False]
        texte = resultats[3].content[0].text
        assert "limite de débit" in texte and "files_mkdir" in texte and "réessayer" in texte

        # La règle est par outil : la session garde ses autres outils.
        autre = await session.call_tool("memory_known_types", {})
        assert not autre.isError

    refus = [c for t, c in publies if t == "security.rate_limited"]
    assert len(refus) == 1
    assert refus[0]["surface"] == "mcp" and refus[0]["outil"] == "files_mkdir"
    assert refus[0]["session"] and refus[0]["session"] != "sans-session"

    from backend.core import audit_log

    with audit_log.open_session() as s:
        lignes = audit_log.list_records(s, result="rate_limited")
    assert len(lignes) == 1 and lignes[0].request == "mcp:files_mkdir"


# ── Le chemin réel OpenRouter : avant l'envoi, partagé par le processus ──


def _transport_compteur():
    vues = []

    def repondre(requete: httpx.Request) -> httpx.Response:
        vues.append(requete)
        return httpx.Response(200, json={
            "choices": [{"message": {"content": "ok"}}],
            "usage": {"prompt_tokens": 1, "completion_tokens": 1},
        })

    return httpx.MockTransport(repondre), vues


async def test_openrouter_la_requete_de_trop_ne_part_pas(monkeypatch):
    """Par l'adaptateur RAL, qui construit un `OpenRouterClient` **neuf à
    chaque appel** : un limiteur par instance n'aurait jamais rien refusé
    sur ce chemin. Le troisième appel est refusé avant l'envoi — le
    transport ne l'a jamais vu —, traduit en `QuotaEpuise` comme un 429,
    et classé QUOTA par la taxonomie, si bien que le courtier écarte le
    fournisseur comme il le ferait après le vrai refus."""
    from backend.core.config import get_settings
    from backend.ral.adapters.openrouter import RuntimeOpenRouter
    from backend.ral.fournisseurs import QuotaEpuise
    from backend.runs.registre import Cause
    from backend.runs.taxonomie import classer

    monkeypatch.setenv("OPENROUTER_REQUESTS_PER_MINUTE", "2")
    get_settings.cache_clear()
    transport, vues = _transport_compteur()
    runtime = RuntimeOpenRouter("cle-de-test", transport=transport)
    msgs = [{"role": "user", "content": "bonjour"}]

    await runtime.chat(msgs, model="m:free")
    await runtime.chat(msgs, model="m:free")
    with pytest.raises(QuotaEpuise) as exc:
        await runtime.chat(msgs, model="m:free")
    assert len(vues) == 2
    assert classer(str(exc.value)).cause == Cause.QUOTA


async def test_openrouter_flux_aussi_retenu_et_cle_jamais_en_clair(monkeypatch):
    from backend.connectors.openrouter_client import (
        OpenRouterClient, OpenRouterRateLimitedError)

    transport, vues = _transport_compteur()
    client = OpenRouterClient("sk-or-secret-123", transport=transport,
                              requests_per_minute=1)
    await client.chat([{"role": "user", "content": "a"}], model="m")
    with pytest.raises(OpenRouterRateLimitedError) as exc:
        async for _ in client.chat_events("m", [{"role": "user", "content": "b"}]):
            pass
    assert len(vues) == 1
    assert "sk-or-secret-123" not in str(exc.value)
    await client.aclose()
