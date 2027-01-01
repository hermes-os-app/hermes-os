"""§9.4 — fournisseurs cloud par Hermes Agent, clés API depuis l'interface.

## Le constat d'origine (2026-09-29)

OpenRouter était câblé — client, pare-feu, catalogue `:free`, quota,
repli — mais **inutilisable** : aucune clé configurable sans éditer un
fichier, `cloud_inference` refusé sec sous l'autonomie `high`, aucun
sélecteur ne proposant un modèle cloud, et une tâche de mission routée
au cloud partait en complétion nue, **sans Hermes Agent**.

Ce que ce fichier tient :

* une clé s'écrit là où l'agent la lit (`~/.hermes/.env`), jamais dans
  l'environnement de Hermes OS, et aucune route ne la rend ;
* le nom de variable écrit vient d'un catalogue fermé — sinon une page
  munie du jeton écrirait `HERMES_MANAGED_DIR` dans le fichier que l'agent
  charge en écrasant son environnement ;
* une clé changée prend effet sans redémarrage, y compris dans les
  processus d'agent déjà ouverts ;
* un tour cloud attend l'accord de l'opérateur dans le flux ; refusé, il
  repasse en local et le dit ; accordé, il part par une session d'agent à
  part, sur le fournisseur, sans bail ni llama-server ;
* un modèle cloud que l'agent refuse ne dégrade pas en silence vers le
  modèle local de la session, sous l'étiquette du cloud ;
* un payant reste fermé tant qu'aucun plafond de dépense n'existe.
"""
from __future__ import annotations

import asyncio
import json
import os
import stat
from types import SimpleNamespace

import httpx
import pytest

from backend.security import cles_api

CLE = "sk-or-v1-" + "a1b2c3d4" * 8


@pytest.fixture
def foyer(tmp_path, monkeypatch):
    """Un `HERMES_HOME` jetable, avec ce que le vrai contient déjà."""
    dossier = tmp_path / "hermes"
    dossier.mkdir()
    (dossier / ".env").write_text("HERMES_OS_API_TOKEN=jeton-local\n# commentaire\n",
                                  encoding="utf-8")
    monkeypatch.setenv("HERMES_HOME", str(dossier))
    monkeypatch.setattr(cles_api, "chemin_etat", lambda: tmp_path / "cles_api.json")
    monkeypatch.setattr(cles_api, "apres_changement", lambda: None)
    from backend.core.config import get_settings

    monkeypatch.setattr(get_settings(), "openrouter_api_key", "", raising=False)
    return dossier


# ═══ Le magasin ═══════════════════════════════════════════════════════

class TestLeMagasinDeCles:
    def test_la_cle_va_dans_le_env_de_l_agent_en_0600_sans_rien_perdre(self, foyer):
        cles_api.enregistrer("openrouter", CLE)

        contenu = (foyer / ".env").read_text(encoding="utf-8")
        assert "HERMES_OS_API_TOKEN=jeton-local" in contenu
        assert "# commentaire" in contenu
        assert f"OPENROUTER_API_KEY={CLE}" in contenu
        assert stat.S_IMODE(os.stat(foyer / ".env").st_mode) == 0o600

    def test_jamais_dans_l_environnement_de_hermes_os(self, foyer):
        """Hérité par chaque sous-processus du backend : la leçon des
        harnais de banc (§9.3)."""
        cles_api.enregistrer("openrouter", CLE)
        assert CLE not in os.environ.values()

    def test_une_seconde_saisie_remplace_sans_doublon(self, foyer):
        cles_api.enregistrer("openrouter", CLE)
        cles_api.enregistrer("openrouter", CLE.replace("a1", "f9"))

        lignes = (foyer / ".env").read_text(encoding="utf-8").splitlines()
        assert sum(l.startswith("OPENROUTER_API_KEY=") for l in lignes) == 1
        assert cles_api.valeur("openrouter") == CLE.replace("a1", "f9")

    @pytest.mark.parametrize("valeur", [
        f"{CLE}\nHERMES_MANAGED_DIR=/tmp/rien",   # une variable de plus
        "abc def ghij",                           # espace
        f"{CLE} # x",                             # commentaire dotenv
        "court",
    ])
    def test_une_valeur_qui_n_est_pas_une_cle_n_ecrit_rien(self, foyer, valeur):
        avant = (foyer / ".env").read_text(encoding="utf-8")
        with pytest.raises(cles_api.CleRefusee):
            cles_api.enregistrer("openrouter", valeur)
        assert (foyer / ".env").read_text(encoding="utf-8") == avant

    def test_un_service_hors_catalogue_ne_choisit_pas_sa_variable(self, foyer):
        with pytest.raises(KeyError):
            cles_api.enregistrer("HERMES_MANAGED_DIR", CLE)

    def test_retirer_enleve_la_ligne_et_garde_le_reste(self, foyer):
        cles_api.enregistrer("deepseek", CLE)
        cles_api.retirer("deepseek")

        contenu = (foyer / ".env").read_text(encoding="utf-8")
        assert "DEEPSEEK_API_KEY" not in contenu
        assert "HERMES_OS_API_TOKEN=jeton-local" in contenu
        assert cles_api.etat("deepseek")["configuree"] is False

    def test_l_etat_ne_porte_jamais_la_cle(self, foyer):
        cles_api.enregistrer("openrouter", CLE)
        assert CLE not in json.dumps(cles_api.etats())
        assert CLE not in (foyer.parent / "cles_api.json").read_text(encoding="utf-8")

    def test_un_verdict_porte_sur_la_cle_verifiee_pas_sur_la_suivante(self, foyer):
        """Le fichier édité à la main après une vérification : le verdict
        « valide » ne vaut plus pour la clé en place."""
        cles_api.enregistrer("openrouter", CLE)
        transport = httpx.MockTransport(lambda r: httpx.Response(200, json={}))
        asyncio.run(cles_api.verifier("openrouter", transport=transport))
        assert cles_api.etat("openrouter")["verdict"] == "valide"

        (foyer / ".env").write_text(f"OPENROUTER_API_KEY={CLE.replace('a1', '77')}\n",
                                    encoding="utf-8")
        assert cles_api.etat("openrouter")["verdict"] == "non_verifiee"


class TestLaVerification:
    def _verifier(self, service, statut):
        vus: list[httpx.Request] = []

        def repondre(requete):
            vus.append(requete)
            return httpx.Response(statut, json={})

        etat = asyncio.run(cles_api.verifier(service, transport=httpx.MockTransport(repondre)))
        return etat, vus

    def test_acceptee_refusee_injoignable(self, foyer):
        cles_api.enregistrer("openrouter", CLE)
        assert self._verifier("openrouter", 200)[0]["verdict"] == "valide"
        assert self._verifier("openrouter", 401)[0]["verdict"] == "invalide"
        # Un fournisseur en panne ne dit rien de la clé : la dire invalide
        # pousserait l'opérateur à en changer pour rien.
        assert self._verifier("openrouter", 503)[0]["verdict"] == "injoignable"

    def test_seule_la_cle_part_vers_l_url_fixe_du_fournisseur(self, foyer):
        cles_api.enregistrer("anthropic", CLE)
        _, vus = self._verifier("anthropic", 200)
        assert len(vus) == 1
        assert str(vus[0].url) == "https://api.anthropic.com/v1/models"
        assert vus[0].method == "GET" and not vus[0].content
        assert vus[0].headers["x-api-key"] == CLE


class TestLesRoutes:
    def test_ecriture_seule(self, foyer, monkeypatch):
        from fastapi import FastAPI
        from fastapi.testclient import TestClient

        from backend.security import routes_cles

        async def verifier(ident, **_):
            return cles_api.etat(ident)

        monkeypatch.setattr(cles_api, "verifier", verifier)
        app = FastAPI()
        app.include_router(routes_cles.router)
        client = TestClient(app)

        reponse = client.put("/cles/openrouter", json={"cle": CLE})
        assert reponse.status_code == 200
        assert CLE not in reponse.text
        assert reponse.json()["configuree"] is True
        assert CLE not in client.get("/cles").text
        assert client.put("/cles/PYTHONPATH", json={"cle": CLE}).status_code == 404
        assert client.put("/cles/openrouter", json={"cle": "a b"}).status_code == 422
        assert client.delete("/cles/openrouter").json()["configuree"] is False


# ═══ Prise en compte sans redémarrage ═════════════════════════════════

class TestLesSessionsOuvertesRelisentLeursCles:
    """L'agent lit `.env` au démarrage de son processus, jamais après : sans
    relance, une clé retirée restait en service jusqu'à la purge
    d'inactivité, une demi-heure plus tard."""

    def _registre(self, ouvertures):
        from backend.ral.adapters.hermes_agent_acp import Tour
        from backend.ral.adapters.sessions_de_mission import SessionsDeMission

        class _Client:
            point_d_acces = ""

            def disponible(self):
                return True, ""

            async def ouvrir(self, workspace, reprendre=""):
                ouvertures.append(reprendre)
                return SimpleNamespace(session_id="s-1", reprise=bool(reprendre))

            async def choisir_modele(self, modele):
                return True

            async def tour(self, texte, **_):
                return Tour(texte="ok", stop="end_turn")

            async def fermer(self):
                pass

        return SessionsDeMission(fabrique=_Client)

    def test_relancee_au_tour_suivant_en_reprenant_sa_session(self, tmp_path):
        ouvertures: list[str] = []
        registre = self._registre(ouvertures)

        async def scenario():
            await registre.tour("c", str(tmp_path), "un")
            await registre.tour("c", str(tmp_path), "deux")
            registre.recharger_au_prochain_tour()
            await registre.tour("c", str(tmp_path), "trois")
            await registre.tour("c", str(tmp_path), "quatre")

        asyncio.run(scenario())
        # Ouverte, relancée une seule fois — avec l'identifiant à reprendre.
        assert ouvertures == ["", "s-1"]

    def test_enregistrer_et_retirer_marquent_les_sessions(self, tmp_path, monkeypatch):
        dossier = tmp_path / "h"
        dossier.mkdir()
        monkeypatch.setenv("HERMES_HOME", str(dossier))
        monkeypatch.setattr(cles_api, "chemin_etat", lambda: tmp_path / "e.json")
        from backend.ral.adapters import sessions_de_mission

        appels: list[str] = []
        monkeypatch.setattr(sessions_de_mission, "registre", lambda: SimpleNamespace(
            recharger_au_prochain_tour=lambda: appels.append("sessions")))

        cles_api.enregistrer("openrouter", CLE)
        cles_api.retirer("openrouter")
        assert appels == ["sessions", "sessions"]


class TestLesReplisDirectsRestentEndormis:
    """Trouvé pendant la recette du 2026-10-09 : une première version faisait
    lire la clé de l'agent par `OpenRouterClient.from_settings()`. Dès une
    clé saisie, les replis de HOS-066C — chat et décomposeur vers OpenRouter
    sur panne locale — se seraient réveillés : sans Hermes Agent, sans
    accord, autorisés seuls à l'autonomie `full` de cette machine."""

    def test_une_cle_saisie_pour_l_agent_n_arme_pas_le_client_direct(self, foyer):
        from backend.connectors.openrouter_client import OpenRouterClient
        from backend.ral.adapters.openrouter import RuntimeOpenRouter

        cles_api.enregistrer("openrouter", CLE)
        assert OpenRouterClient.from_settings() is None
        assert RuntimeOpenRouter.depuis_la_configuration() is None


# ═══ Qui est ouvert ═══════════════════════════════════════════════════

class TestLOuverture:
    def test_sans_cle_ferme_et_dit_ou_la_poser(self, foyer):
        from backend.ral import cloud_par_agent

        with pytest.raises(cloud_par_agent.CloudFerme, match="Clés d'API"):
            cloud_par_agent.analyser("openrouter:qwen/qwen3-coder:free")

    def test_un_payant_reste_ferme_sans_plafond_de_depense(self, foyer):
        from backend.ral import cloud_par_agent

        cles_api.enregistrer("anthropic", CLE)
        with pytest.raises(cloud_par_agent.CloudFerme, match="plafond"):
            cloud_par_agent.analyser("anthropic:claude-sonnet-5")

    def test_openrouter_gratuit_seulement(self, foyer):
        from backend.ral import cloud_par_agent

        cles_api.enregistrer("openrouter", CLE)
        with pytest.raises(cloud_par_agent.CloudFerme, match="gratuit"):
            cloud_par_agent.analyser("openrouter:anthropic/claude-sonnet-5")
        modele = cloud_par_agent.analyser("openrouter:qwen/qwen3-coder:free")
        assert modele.pour_l_agent == "openrouter:qwen/qwen3-coder:free"

    def test_le_fournisseur_porte_le_nom_que_l_agent_connait(self):
        """`openai` est inconnu de l'agent : il l'appelle `openai-api`."""
        assert cles_api.service("openai").fournisseur_agent == "openai-api"

    def test_un_tag_local_a_deux_points_n_est_pas_un_modele_cloud(self):
        from backend.ral import cloud_par_agent

        assert not cloud_par_agent.est_cloud("qwen3.5:9b-128k")
        assert cloud_par_agent.est_cloud("openrouter:x/y:free")

    def test_chaque_demande_d_accord_est_unique(self, foyer):
        """Un accord donné en retard pour un tour déjà repassé en local ne
        doit pas être consommé par le tour suivant."""
        from backend.ral import cloud_par_agent

        cles_api.enregistrer("openrouter", CLE)
        modele = cloud_par_agent.analyser("openrouter:x/y:free")
        a = cloud_par_agent.demande_d_accord(modele, ou="conversation", quoi="t")
        b = cloud_par_agent.demande_d_accord(modele, ou="conversation", quoi="t")
        assert a.action_type == "envoi_cloud"
        assert dict(a.discriminants)["envoi"] != dict(b.discriminants)["envoi"]
        assert "SOUL.md" in a.description




class TestClaudeSubscriptionDirectSDK:
    def test_modele_transmis_au_fournisseur_officiel(self, monkeypatch):
        from backend.ral import cloud_par_agent
        from backend.security import claude_subscription

        identifiant = "claude-sonnet-5-5[1m]"
        monkeypatch.setattr(
            claude_subscription, "etat",
            lambda **_: {"disponible": True, "connecte": True,
                         "plan": "Claude Pro", "raison": ""},
        )
        monkeypatch.setattr(
            claude_subscription, "modeles",
            lambda: [{"id": identifiant, "nom": "Sonnet 5.5",
                      "contexte": 1_000_000}],
        )

        choix = f"{claude_subscription.IDENTIFIANT}:{identifiant}"
        assert cloud_par_agent.est_cloud(choix)
        modele = cloud_par_agent.analyser(choix)
        assert modele.pour_l_agent == choix
        assert modele.service.payant is False

    def test_compte_non_connecte_reste_ferme(self, monkeypatch):
        from backend.ral import cloud_par_agent
        from backend.security import claude_subscription

        monkeypatch.setattr(
            claude_subscription, "etat",
            lambda **_: {"disponible": True, "connecte": False,
                         "plan": "", "raison": "Compte Claude non connecté."},
        )
        monkeypatch.setattr(
            claude_subscription, "modeles",
            lambda: [{"id": "claude-sonnet-5-5[1m]", "nom": "Sonnet 5.5",
                      "contexte": 1_000_000}],
        )

        choix = (
            f"{claude_subscription.IDENTIFIANT}:claude-sonnet-5-5[1m]"
        )
        with pytest.raises(cloud_par_agent.CloudFerme, match="non connecté"):
            cloud_par_agent.analyser(choix)

    def test_catalogue_prefixe_le_fournisseur(self, monkeypatch):
        from backend.ral import cloud_par_agent
        from backend.security import claude_subscription

        identifiant = "claude-sonnet-5-5[1m]"
        monkeypatch.setattr(
            claude_subscription, "etat",
            lambda **_: {"disponible": True, "connecte": True,
                         "plan": "Claude Pro", "raison": ""},
        )
        monkeypatch.setattr(
            claude_subscription, "modeles",
            lambda: [{"id": identifiant, "nom": "Sonnet 5.5",
                      "contexte": 1_000_000}],
        )
        # Évite tout accès au catalogue réseau d'un autre fournisseur.
        monkeypatch.setattr(
            "backend.security.cles_api.SERVICES", {}
        )

        service = claude_subscription.service_catalogue()
        assert service["ouvert"] is True
        assert service["modeles"][0]["id"] == (
            f"{claude_subscription.IDENTIFIANT}:{identifiant}"
        )
        catalogue = cloud_par_agent.catalogue()
        assert len(catalogue) == 1
        assert catalogue[0]["service"] == claude_subscription.IDENTIFIANT

# ═══ Le tour de conversation ══════════════════════════════════════════

class TestLeTourCloudDansLaConversation:
    def _preparer(self, monkeypatch, tmp_path, journal, *, verdict):
        from backend.connectors import llamacpp_client
        from backend.conversation.conversation_manager import ConversationManager
        from backend.conversation.conversation_store import SqliteConversationStore
        from backend.core import agent_registry
        from backend.core.config import get_settings
        from backend.memory.db import init_db, make_engine, make_session_factory
        from backend.ral.adapters.hermes_agent_acp import Tour
        import backend.ral.adapters.sessions_de_mission as sess
        from backend.security import annonce_accord
        from backend.security.aegis_engine import AegisDecision

        monkeypatch.setenv("LOCAL_INFERENCE_BACKEND", "llamacpp")
        get_settings.cache_clear()

        async def servir(self, model, num_ctx=None):
            journal.append(("servir", model))
            return "http://127.0.0.1:8090/v1"

        monkeypatch.setattr(llamacpp_client.LlamaCppClient, "servir", servir)

        class _Registre:
            async def tour(self, cle, workspace, texte, *, amorce="", modele="",
                           delai=0, au_fil_de_l_eau=None, exiger_modele=False):
                journal.append(("tour", cle, modele, exiger_modele))
                au_fil_de_l_eau("reponse", "voila")
                return Tour(texte="voila", stop="end_turn")

            def identifiant_de(self, cle):
                return ""

        monkeypatch.setattr(sess, "registre", lambda: _Registre())

        class _Porte:
            def __init__(self, aegis, annoncer, annule, **_):
                self._annoncer = annoncer

            def evaluate(self, action):
                journal.append(("accord", action.action_type))
                self._annoncer("approval_required", {"approval_id": "a-1",
                                                     "action": action.description})
                return AegisDecision(verdict=verdict, reason="décision de l'opérateur",
                                     action_type=action.action_type)

        monkeypatch.setattr(annonce_accord, "AegisQuiAttend", _Porte)
        # Importé avant le faux : un premier import pendant l'essai gardait ce registre vide, et `files_mkdir` tombait dans les
        # tests suivants (2026-12-28, visible seulement dans un autre ordre).
        import backend.mcp_server.server  # noqa: F401
        monkeypatch.setattr(agent_registry, "get_agent_registry",
                            lambda: SimpleNamespace(get=lambda nom: None))
        engine = make_engine(str(tmp_path / "conv.db"))
        init_db(engine)
        return ConversationManager(store=SqliteConversationStore(make_session_factory(engine)))

    def _jouer(self, mgr, tmp_path, cloud):
        from backend.conversation import chemin_du_tour, tour_par_l_agent

        session_id, model_messages, intent = mgr.begin_stream("", "salut")
        # Un vrai tag du catalogue : `_servir_sous_bail` ne met en service
        # que ce que llama-server sait servir.
        local = SimpleNamespace(model=chemin_du_tour._modele_du_role_standard(),
                                role="standard", tier="local",
                                num_ctx=32768, reason="routé", thinking=False,
                                reasoning_effort=None, reasoning_budget_tokens=None,
                                switch_cost_s=0.0, task_type="conversation")

        async def scenario():
            reponse = await tour_par_l_agent._repondre_par_le_harnais(
                mgr, session_id, "salut", intent, model_messages,
                project_id="p-1", project_root=str(tmp_path), decision=local, cloud=cloud)
            return reponse, [json.loads(l) async for l in reponse.body_iterator]

        return session_id, *asyncio.run(scenario())

    def _cloud(self, foyer):
        from backend.ral import cloud_par_agent

        cles_api.enregistrer("openrouter", CLE)
        return cloud_par_agent.analyser("openrouter:qwen/qwen3-coder:free")

    def test_accorde_il_part_par_une_session_a_part_sans_bail(self, monkeypatch, tmp_path, foyer):
        from backend.runtime.execution_lease import get_execution_scheduler
        from backend.security.aegis_engine import Verdict

        journal: list = []
        mgr = self._preparer(monkeypatch, tmp_path, journal, verdict=Verdict.ALLOW)
        session_id, reponse, lignes = self._jouer(mgr, tmp_path, self._cloud(foyer))

        assert [e[0] for e in journal] == ["accord", "tour"], "ni bail ni llama-server"
        _, cle, modele, exiger = journal[1]
        assert cle.endswith("|cloud")
        assert modele == "openrouter:qwen/qwen3-coder:free"
        assert exiger is True
        assert reponse.headers["X-Hermes-Model"] == "openrouter:qwen/qwen3-coder:free"
        assert any(l["kind"] == "approval_required" for l in lignes)
        assert any(l["kind"] == "content" for l in lignes)
        assert not any(b["source"] == "assistant:harnais"
                       for b in get_execution_scheduler().etat()["actifs"])
        dernier = mgr.get_session(session_id).messages[-1]
        assert dernier.metadata["cloud"] == "openrouter"

    def test_refuse_il_repasse_en_local_et_le_dit(self, monkeypatch, tmp_path, foyer):
        from backend.security.aegis_engine import Verdict

        journal: list = []
        mgr = self._preparer(monkeypatch, tmp_path, journal, verdict=Verdict.DENY)
        session_id, _, lignes = self._jouer(mgr, tmp_path, self._cloud(foyer))

        assert [e[0] for e in journal] == ["accord", "servir", "tour"]
        from backend.conversation import chemin_du_tour

        local = chemin_du_tour._modele_du_role_standard()
        _, cle, modele, exiger = journal[2]
        assert not cle.endswith("|cloud") and modele == local and exiger is False
        routage = next(l for l in lignes if l["kind"] == "routage")["routage"]
        assert routage["model"] == local
        assert "en local" in routage["reason"]
        assert "cloud" not in mgr.get_session(session_id).messages[-1].metadata

    def test_un_identifiant_dans_le_contexte_ne_part_pas(self, monkeypatch, tmp_path, foyer):
        from backend.security.aegis_engine import Verdict

        journal: list = []
        mgr = self._preparer(monkeypatch, tmp_path, journal, verdict=Verdict.ALLOW)
        from backend.conversation import tour_par_l_agent

        session_id, model_messages, intent = mgr.begin_stream(
            "", "ma clé est sk-abcdef0123456789abcdef0123456789abcdef0123456789")
        local = SimpleNamespace(model="ornith-9b", role="standard", tier="local",
                                num_ctx=32768, reason="routé", thinking=False,
                                reasoning_effort=None, reasoning_budget_tokens=None,
                                switch_cost_s=0.0, task_type="conversation")

        async def scenario():
            reponse = await tour_par_l_agent._repondre_par_le_harnais(
                mgr, session_id, "ma clé est sk-abcdef0123456789abcdef0123456789abcdef0123456789",
                intent, model_messages, project_id="p-1", project_root=str(tmp_path),
                decision=local, cloud=self._cloud(foyer))
            return [json.loads(l) async for l in reponse.body_iterator]

        lignes = asyncio.run(scenario())
        assert "tour" not in [e[0] for e in journal]
        assert "rien n'est parti au cloud" in next(l for l in lignes if l["kind"] == "error")["error"]


# ═══ La session d'agent ═══════════════════════════════════════════════

class TestUnModeleCloudRefuseParLAgent:
    def test_ne_degrade_pas_en_silence_vers_le_modele_local(self, tmp_path):
        """`choisir_modele` rend False plutôt que de lever : pour un modèle
        local, une dégradation acceptable. Pour le cloud, le tour partirait
        sur le modèle d'ouverture de la session — local — sous l'étiquette
        du fournisseur."""
        from backend.ral.adapters.sessions_de_mission import SessionsDeMission

        tours: list[str] = []

        class _Client:
            point_d_acces = ""

            def disponible(self):
                return True, ""

            async def ouvrir(self, workspace, reprendre=""):
                return SimpleNamespace(session_id="s", reprise=False)

            async def choisir_modele(self, modele):
                return False

            async def tour(self, texte, **_):
                tours.append(texte)

            async def fermer(self):
                pass

        registre = SessionsDeMission(fabrique=_Client)
        with pytest.raises(RuntimeError, match="refusé le modèle"):
            asyncio.run(registre.tour("c|cloud", str(tmp_path), "x",
                                      modele="openrouter:x/y:free", exiger_modele=True))
        assert tours == []


# ═══ La tâche de mission ══════════════════════════════════════════════

class TestLaTacheDeMissionRouteeAuCloud:
    def _executeur(self):
        from backend.execution.task_executor import RealTaskExecutor

        return RealTaskExecutor(cloud_par_l_agent=True, harnais_actif=True)

    def test_refusee_elle_leve_pour_le_repli_local(self, monkeypatch, foyer):
        from backend.core import agent_registry
        from backend.execution.task_executor import RuntimeUnavailableError
        from backend.security import annonce_accord
        from backend.security.aegis_engine import AegisDecision, Verdict

        cles_api.enregistrer("openrouter", CLE)

        class _Porte:
            def __init__(self, *a, **k):
                pass

            def evaluate(self, action):
                return AegisDecision(verdict=Verdict.DENY, reason="refusée",
                                     action_type=action.action_type)

        monkeypatch.setattr(annonce_accord, "AegisQuiAttend", _Porte)
        monkeypatch.setattr(agent_registry, "get_agent_registry",
                            lambda: SimpleNamespace(get=lambda nom: None))
        ex = self._executeur()
        harnais_appele: list = []

        async def _par_le_harnais(*a, **k):
            harnais_appele.append(k)

        monkeypatch.setattr(ex, "_par_le_harnais", _par_le_harnais)
        chat = ex._cloud_par_l_agent_pour(SimpleNamespace(task_id="t-1", mission_id="m"), None)
        with pytest.raises(RuntimeUnavailableError, match="non accordé"):
            asyncio.run(chat(messages=[{"role": "user", "content": "x"}],
                             model="qwen/qwen3-coder:free"))
        assert harnais_appele == []

    def test_accordee_elle_part_par_l_agent_sur_le_fournisseur(self, monkeypatch, foyer, tmp_path):
        from backend.core import agent_registry
        from backend.ral.adapters.hermes_agent_acp import Tour
        import backend.ral.adapters.sessions_de_mission as sess
        from backend.ral.adapters import prerequis_harnais
        from backend.security import annonce_accord
        from backend.security.aegis_engine import AegisDecision, Verdict

        cles_api.enregistrer("openrouter", CLE)

        class _Porte:
            def __init__(self, *a, **k):
                pass

            def evaluate(self, action):
                return AegisDecision(verdict=Verdict.ALLOW, reason="ok",
                                     action_type=action.action_type)

        tours: list = []

        class _Registre:
            async def disponible_pour(self, cle):
                return True, ""

            def doit_repartir_a_neuf(self, cle):
                return False

            def objectif_transmis(self, cle, e):
                return False

            def noter_objectif(self, cle, e):
                pass

            def noter(self, cle, abouti):
                return 0

            def tours_de(self, cle):
                return 1

            async def tour(self, cle, workspace, texte, *, amorce="", modele="", delai=0,
                           reglage=None, exiger_modele=False):
                tours.append((cle, modele, reglage, exiger_modele))
                return Tour(texte="fait", stop="end_turn")

        monkeypatch.setattr(annonce_accord, "AegisQuiAttend", _Porte)
        monkeypatch.setattr(agent_registry, "get_agent_registry",
                            lambda: SimpleNamespace(get=lambda nom: None))
        monkeypatch.setattr(sess, "registre", lambda: _Registre())
        monkeypatch.setattr(prerequis_harnais, "verifier",
                            lambda **_: SimpleNamespace(pret=True))
        ex = self._executeur()
        monkeypatch.setattr(ex, "_scratch_workspace", lambda t: str(tmp_path))
        chat = ex._cloud_par_l_agent_pour(SimpleNamespace(task_id="t-1", mission_id="m-1"), None)
        reponse = asyncio.run(chat(messages=[{"role": "user", "content": "fais"}],
                                   model="qwen/qwen3-coder:free"))

        assert reponse.content == "fait"
        (cle, modele, reglage, exiger), = tours
        assert cle.endswith("|cloud")
        assert modele == "openrouter:qwen/qwen3-coder:free"
        assert reglage is None and exiger is True


class TestClaudeSubscriptionMission:
    """Le modèle Claude doit rester intact jusqu'à la session ACP."""

    def test_modele_claude_pro_est_transmis_a_la_session_acp(
        self, monkeypatch, tmp_path
    ):
        from backend.core import agent_registry
        from backend.ral.adapters.hermes_agent_acp import Tour
        import backend.ral.adapters.sessions_de_mission as sess
        from backend.ral.adapters import prerequis_harnais
        from backend.security import annonce_accord, claude_subscription
        from backend.security.aegis_engine import AegisDecision, Verdict

        fournisseur = claude_subscription.IDENTIFIANT
        identifiant = "claude-sonnet-5-5[1m]"
        modele_complet = f"{fournisseur}:{identifiant}"

        monkeypatch.setattr(
            claude_subscription,
            "etat",
            lambda rafraichir=False: {
                "disponible": True,
                "connecte": True,
                "plan": "Claude Pro",
                "raison": "Connecté pour le test.",
            },
        )
        monkeypatch.setattr(
            claude_subscription,
            "modeles",
            lambda: [{
                "id": identifiant,
                "nom": "Sonnet 5.5",
                "contexte": 1_000_000,
            }],
        )

        class _Porte:
            def __init__(self, *a, **k):
                pass

            def evaluate(self, action):
                return AegisDecision(
                    verdict=Verdict.ALLOW,
                    reason="accord simulé",
                    action_type=action.action_type,
                )

        tours = []

        class _Registre:
            async def disponible_pour(self, cle):
                return True, ""

            def doit_repartir_a_neuf(self, cle):
                return False

            def objectif_transmis(self, cle, empreinte):
                return False

            def noter_objectif(self, cle, empreinte):
                pass

            def noter(self, cle, abouti):
                return 0

            def tours_de(self, cle):
                return 1

            async def tour(
                self, cle, workspace, texte, *, amorce="", modele="",
                delai=0, reglage=None, exiger_modele=False
            ):
                tours.append((cle, modele, reglage, exiger_modele))
                return Tour(texte="fait", stop="end_turn")

        monkeypatch.setattr(annonce_accord, "AegisQuiAttend", _Porte)
        monkeypatch.setattr(
            agent_registry, "get_agent_registry",
            lambda: SimpleNamespace(get=lambda nom: None),
        )
        monkeypatch.setattr(sess, "registre", lambda: _Registre())
        monkeypatch.setattr(
            prerequis_harnais, "verifier",
            lambda **_: SimpleNamespace(pret=True),
        )

        from backend.execution.task_executor import RealTaskExecutor

        executeur = RealTaskExecutor(
            cloud_par_l_agent=True,
            harnais_actif=True,
        )
        monkeypatch.setattr(
            executeur, "_scratch_workspace", lambda task: str(tmp_path)
        )
        chat = executeur._cloud_par_l_agent_pour(
            SimpleNamespace(task_id="t-claude", mission_id="m-claude"),
            None,
        )

        reponse = asyncio.run(chat(
            messages=[{"role": "user", "content": "fais"}],
            model=modele_complet,
        ))

        assert reponse.content == "fait"
        (cle, modele, reglage, exiger_modele), = tours
        assert cle.endswith("|cloud")
        assert modele == modele_complet
        assert reglage is None
        assert exiger_modele is True

    def test_modele_claude_deconnecte_est_refuse(self, monkeypatch):
        from backend.ral import cloud_par_agent
        from backend.security import claude_subscription

        identifiant = "claude-sonnet-5-5[1m]"
        monkeypatch.setattr(
            claude_subscription,
            "etat",
            lambda rafraichir=False: {
                "disponible": True,
                "connecte": False,
                "plan": "Claude Pro",
                "raison": "Claude Pro déconnecté pour le test.",
            },
        )
        monkeypatch.setattr(
            claude_subscription,
            "modeles",
            lambda: [{"id": identifiant, "nom": "Sonnet 5.5", "contexte": 1_000_000}],
        )

        with pytest.raises(cloud_par_agent.CloudFerme, match="déconnecté"):
            cloud_par_agent.analyser(
                f"{claude_subscription.IDENTIFIANT}:{identifiant}"
            )


class TestLAccordNeSeContournePasParLAutonomie:
    """Incident de la recette du 2026-10-09 : le consentement portait sur
    `cloud_inference`, dont le seuil est `high`. L'autonomie réelle de la
    machine était `full` (surcharge de l'opérateur) : Aegis a rendu ALLOW,
    et le premier tour cloud est parti chez OpenRouter sans qu'aucune carte
    d'accord ne s'affiche. Le profil dit « accord explicite à chaque fois,
    même gratuit »."""

    @pytest.mark.parametrize("niveau", ["low", "medium", "high", "full"])
    def test_envoi_cloud_attend_l_operateur_a_tout_niveau(self, niveau):
        from backend.core.config import load_security_config
        from backend.ral.cloud_par_agent import CATEGORIE_AEGIS
        from backend.security.aegis_engine import ActionRequest, AegisEngine, Verdict
        from backend.security.permission_matrix import PermissionMatrix

        matrice = PermissionMatrix(load_security_config())
        matrice.autonomy_level = niveau
        decision = AegisEngine(matrice, []).evaluate(ActionRequest(
            action_type=CATEGORIE_AEGIS, description="tour cloud"))
        assert decision.verdict is Verdict.REQUIRE_HUMAN_VALIDATION
