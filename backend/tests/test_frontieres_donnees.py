"""Qu'est-ce qui peut sortir ? — l'inventaire tenu à jour (§9.3 Lot C, item 13).

## L'incident que ce fichier empêche de refaire

A-1 (HOS-255) : deux replis détenaient un client OpenRouter et
l'appelaient sans passer par le pare-feu. Aucun test ne l'avait vu,
parce que chaque test vérifiait un chemin **connu**. Le garde-fou qui en
est né (`test_pare_feu_inevitable`) cherche la chaîne `openrouter.ai` :
il attrape ce fournisseur-là, pas le suivant.

Le suivant existait. Au premier passage de l'audit statique
(`backend/security/frontieres_donnees.py`), la recherche web de
l'Assistant envoyait la requête écrite par le modèle chez DuckDuckGo
sans examen — mesuré : une clé `sk-…` et `/home/<utilisateur>/Clients/…`
partaient telles quelles dans l'URL. Corrigé dans cette passe
(`web_search._filtrer`) ; ce fichier garde les deux faits.

## Comment lire un échec

`test_toute_sortie_non_prouvee_est_examinee` échoue quand une émission
réseau de `backend/` n'est ni loopback prouvé ni examinée par le
pare-feu, et que personne ne l'a regardée. Deux issues :

* elle part chez un tiers avec des données : la faire passer par
  `pare_feu.examiner` (comme `OpenRouterClient._filtrer` ou
  `web_search._filtrer`) ;
* elle est locale, ou ne transporte rien de l'utilisateur : l'ajouter à
  `EXAMINEES` **avec la raison écrite** — d'où vient la destination,
  qui l'appelle, ce qui part.
"""

from __future__ import annotations

import textwrap
from pathlib import Path

import httpx
import pytest

from backend.security.frontieres_donnees import Classe, auditer

RACINE = Path(__file__).resolve().parents[2]


# ═══ L'outil lui-même, sur des sources construites ════════════════════

def _auditer(tmp_path: Path, **fichiers: str):
    for nom, source in fichiers.items():
        chemin = tmp_path / "backend" / f"{nom}.py"
        chemin.parent.mkdir(parents=True, exist_ok=True)
        chemin.write_text(textwrap.dedent(source), encoding="utf-8")
    return {(s.fonction, s.puits): s for s in auditer(tmp_path)}


def test_un_client_renomme_et_range_dans_self_reste_visible(tmp_path):
    """La forme exacte d'A-1 : un client construit à un endroit, appelé
    ailleurs, sous un autre nom. Une recherche de chaîne ne le voit pas."""
    sorties = _auditer(tmp_path, repli="""
        from httpx import AsyncClient as C
        BASE = "https://api.fournisseur.example/v1"

        class Repli:
            def __init__(self):
                self._c = C(base_url=BASE)

            async def envoyer(self, messages):
                return await self._c.post("/chat", json=messages)
    """)
    s = sorties[("Repli.envoyer", "httpx.AsyncClient.post")]
    assert s.classe is Classe.CLOUD_SANS_PARE_FEU
    assert s.destination == "api.fournisseur.example"


def test_l_examen_par_le_pare_feu_est_reconnu_meme_indirect(tmp_path):
    sorties = _auditer(tmp_path, client="""
        import httpx

        class Client:
            def _filtrer(self, m):
                from backend.security import pare_feu
                return pare_feu.examiner(m).messages

            async def chat(self, m):
                m = self._filtrer(m)
                return await self._envoyer(m)

            async def _envoyer(self, m):
                async with httpx.AsyncClient() as c:
                    return await c.post("https://cloud.example/x", json=m)

            async def publique(self, m):
                async with httpx.AsyncClient() as c:
                    return await c.post("https://cloud.example/y", json=m)
    """)
    # Privée, appelée seulement depuis une méthode qui examine : couverte.
    assert sorties[("Client._envoyer", "httpx.AsyncClient.post")].classe is Classe.PARE_FEU
    # Publique : l'examen de ses voisines ne la couvre pas.
    assert sorties[("Client.publique", "httpx.AsyncClient.post")].classe is Classe.CLOUD_SANS_PARE_FEU


def test_un_parametre_n_est_jamais_loopback_par_defaut(tmp_path):
    """Conservateur dans un seul sens : un défaut local ne prouve pas ce
    que passera l'appelant."""
    sorties = _auditer(tmp_path, local="""
        import os
        import requests

        URL = "http://127.0.0.1:11434"

        def constante():
            return requests.get(f"{URL}/api/ps")

        def reglage():
            hote = os.environ.get("HOTE", "127.0.0.1")
            return requests.get(f"http://{hote}:8000/health")

        def parametre(url="http://127.0.0.1:1"):
            return requests.get(url)

        def piege():
            # `127.0.0.1` suivi d'un inconnu peut être `127.0.0.1.ailleurs`.
            suite = os.environ["SUITE"]
            return requests.get("http://127.0.0.1" + suite)
    """)
    assert sorties[("constante", "requests.get")].classe is Classe.LOOPBACK
    assert sorties[("reglage", "requests.get")].classe is Classe.LOOPBACK
    assert "env HOTE" in sorties[("reglage", "requests.get")].indice
    assert sorties[("parametre", "requests.get")].classe is Classe.INDETERMINE
    assert sorties[("piege", "requests.get")].classe is Classe.INDETERMINE


def test_les_sorties_sans_bibliotheque_http_sont_inventoriees(tmp_path):
    """Un SDK sans `base_url`, une fonction émettrice rangée dans une
    variable, un `git push` : trois façons de sortir qu'une recherche de
    `httpx` ne trouve pas. La seconde est celle du client MCP, absent du
    premier inventaire."""
    sorties = _auditer(tmp_path, divers="""
        import subprocess
        import urllib.request
        from openai import OpenAI

        def sdk(p):
            return OpenAI().chat.completions.create(messages=p)

        class Mcp:
            def __init__(self, opener=None):
                self._opener = opener or urllib.request.urlopen

        def publier(depot):
            args = ["push", "origin"]
            subprocess.run(["git", *args], cwd=depot)

        def telecharger():
            subprocess.run(["curl", "-d", "@secret", "https://x.example"])
    """)
    sdk = sorties[("sdk", "openai.OpenAI.create")]
    assert sdk.classe is Classe.CLOUD_SANS_PARE_FEU
    assert sdk.destination == "api.openai.com"
    assert ("Mcp.__init__", "référence à urllib.request.urlopen") in sorties
    assert ("publier", "sous-processus (git push)") in sorties
    assert ("telecharger", "sous-processus (curl)") in sorties


def test_un_gestionnaire_de_paquets_lance_par_la_primitive_est_inventorie(tmp_path):
    """Trouvé en livrant l'acquisition des dépendances : l'audit ne
    reconnaissait que `subprocess.*` comme lanceur, et ignorait `pip` et
    `npm`. Un `pip download` passé par `executer_groupe` — la primitive que
    le dépôt impose — sortait vers PyPI sans figurer à l'inventaire."""
    sorties = _auditer(tmp_path, paquets="""
        import sys
        from backend.security.sous_processus import executer_groupe

        def roues():
            executer_groupe([sys.executable, "-m", *["pip", "download", "x"]])

        def archives():
            executer_groupe(["npm", "ci", "--ignore-scripts"])
    """)
    assert ("roues", "sous-processus (pip)") in sorties
    assert ("archives", "sous-processus (npm)") in sorties


def test_une_constante_importee_d_un_autre_module_est_resolue(tmp_path):
    sorties = _auditer(
        tmp_path,
        __init__="",
        constantes='DEFAULT_BASE_URL = "https://openrouter.ai/api/v1"\n',
        catalogue="""
            import httpx
            from backend.constantes import DEFAULT_BASE_URL

            def lire():
                return httpx.get(f"{DEFAULT_BASE_URL}/models")
        """)
    s = sorties[("lire", "httpx.get")]
    assert s.classe is Classe.CLOUD_SANS_PARE_FEU
    assert s.destination == "openrouter.ai"


# ═══ Le dépôt réel ════════════════════════════════════════════════════

#: Chaque émission que l'audit ne sait pas prouver locale ni examinée,
#: regardée à la main le 2026-09-30, avec son verdict et sa raison.
#: Clé : (fichier, fonction émettrice) — pas la ligne, qui bouge.
EXAMINEES: dict[tuple[str, str], str] = {
    # ── Atelier, tickets GitHub (2026-12-24) ──
    ("backend/factory/tickets.py", "lister"):
        "`gh issue list` en lecture seule sur le dépôt `origin` du projet, à la demande de l'opérateur : ne part que le "
        "nom de ce dépôt, que GitHub héberge déjà. Ni code, ni conversation, ni donnée de mission",
    # ── Relier un téléphone sans compte (2026-12-31) ──
    ("backend/mobile/liaison.py", "_relais_proche.delai"):
        "Mesure du relais le plus proche : une connexion TCP ouverte puis fermée vers les relais publics que livre iroh, sans un octet "
        "envoyé. Seulement quand l'opérateur a ouvert la liaison ; ensuite, ce qui passe est chiffré de bout en bout vers son téléphone",
    ("backend/mobile/envoi.py", "adresse_locale"):
        "Prise UDP jamais utilisée : `connect` fait dire au système par quelle adresse il passerait, aucun paquet ne part. L'adresse visée "
        "est réservée à la documentation (RFC 5737)",
    # ── Jarvis mobile, quotidien (2026-11-04) ──
    ("backend/jarvis/meteo.py", "previsions"):
        "Open-Meteo, adresses fixes : ne part que le nom de la ville réglée par l'opérateur dans Options, et ses "
        "coordonnées publiques. Ni conversation, ni carnet, ni donnée de mission",
    ("backend/quotidien/prix.py", "_travailler"):
        "Prix des courses (2026-12-30) : trois adresses fixes, Open Prices, Open Food Facts et FranceAgriMer. Partent un nom d'aliment de la "
        "liste, sa catégorie ou un code-barres, avec un agent générique ; ni compte, ni lieu. `prix_en_ligne` coupe tout.",
    ("backend/quotidien/prix.py", "photo"):
        "Photo d'un produit déjà relevé (2026-12-30) : adresse exigée sous images.openfoodfacts.org, sans redirection ; seul le code-barres part.",
    ("backend/quotidien/courriels_suivi.py", "Connexion._poster.connect"):
        "Désabonnement en un clic, RFC 8058 (2026-12-30), sous accord de l'opérateur à chaque fois : l'adresse `https` que l'expéditeur a mise dans "
        "l'en-tête d'un mail signé, vérifiée publique puis jointe telle quelle, sans redirection. Le corps est la constante de la norme, "
        "`List-Unsubscribe=One-Click` : rien de la boîte, d'une conversation ni d'une mission ne part.",
    ("backend/quotidien/agendas.py", "_demander"):
        "l'agenda que l'opérateur a relié, à l'adresse et avec les accès qu'il a saisis (https exigé, redirection jamais suivie en "
        "écriture). Partent ses rendez-vous donnés à Hermes, seulement s'il a coché leur dépôt. Ni conversation, ni mission",
    ("backend/quotidien/maison_connectee.py", "_appeler"):
        "le Home Assistant de l'opérateur, à l'adresse qu'il a saisie : ne partent que son jeton et le geste demandé",
    ("backend/jarvis/pages.py", "lire"):
        "GET sans corps d'une page publique que l'opérateur a demandée (lien cité, partagé ou touché) ; `_publique` "
        "refuse toute adresse interne à chaque redirection. Le site apprend l'adresse lue, comme avec un navigateur ; "
        "aucun contenu de conversation ne part",
    # ── Factory v4, phase 5 (2026-11-14) ──
    ("backend/factory/apercu.py", "relayer"):
        "Socket Unix local monté depuis l'hôte (`--network none` côté conteneur) : relaie la requête de l'opérateur, "
        "venue du Cockpit derrière son jeton, vers l'app livrée qui tourne sans réseau sur cette machine. Rien ne sort "
        "de la machine ; jeton, cookie et Authorization sont retirés avant de relayer",
    # ── Factory v2 (2026-10-30) ──
    ("backend/factory/atelier.py", "<module>"):
        "aucune sortie de l'hôte : le « npm » repéré est l'argv des tests (`npm test`), lancé par `docker run "
        "--network none`. L'installation passe par le réseau interne `hermes-os-egress` et son proxy à liste blanche "
        "(`runtime/proxy_sortie.py`), jamais par le réseau de l'hôte",
    ("backend/factory/vivacite.py", "sonde"):
        "loopback : lecture de `/slots` de llama-server (`127.0.0.1:8090`) pour savoir si le modèle décode ; ne "
        "transmet rien (GET sans corps), l'amont est une boucle locale",
    ("backend/mobile/porte_complete.py", "PorteComplete._http"):
        "loopback : relais vers le Cockpit (`127.0.0.1:3000`) pour un appareil apparié à qui l'opérateur a accordé la "
        "portée `complet` ; l'amont est une boucle locale, rien ne sort de la machine par ce client",
    # ── Hermes Mobile, couche de commandes (§9.3b, 2026-10-08) ──
    ("backend/mobile/routes.py", "ce_qui_attend.lire"):
        "aucune sortie : même `httpx.ASGITransport(app=request.app)` que `appel_pour`, en mémoire dans le même processus. "
        "Les chemins lus sont écrits dans `backend/mobile/attente.py`, aucun ne vient de l'appareil (2026-12-23)",
    ("backend/activites.py", "activites.lire"):
        "aucune sortie : même `httpx.ASGITransport(app=request.app)`, en mémoire. Les chemins sont écrits dans le module (2026-12-31)",
    ("backend/installation/agent.py", "_lire"):
        "une réception, pas un envoi : le script officiel de Hermes Agent, adresse fixe et commit épinglé, aucun corps ni "
        "paramètre ; son empreinte est vérifiée avant usage (2026-12-31)",
    ("backend/mobile/routes.py", "appel_pour.appel"):
        "aucune sortie : `httpx.ASGITransport(app=request.app)` rappelle "
        "l'application dans le même processus, en mémoire — `hermes-interne` "
        "n'est jamais résolu ni contacté. Seules des routes de /api/v1 sont "
        "visées, avec le jeton de l'appareil (ou, pour une décision Aegis, "
        "le jeton d'API avec une portée forcée à `action`)",
    ("backend/jarvis/cerveau.py", "Cerveau._http"):
        "loopback : `/v1/chat/completions` du rédacteur, à l'adresse de son `LlamaServerManager`, sous bail ; "
        "le coffre et la conversation restent sur la machine",
    ("backend/voice/jarvis_direct.py", "Direct._voir"): (
        "loopback : `/v1/chat/completions` du serveur voix (même adresse que `/v1/realtime`, 127.0.0.1:8091) ; une image "
        "ne passe pas par le temps réel"),
    ("backend/voice/jarvis_direct.py", "SessionRealtime.ouvrir"):
        "loopback : `/v1/realtime` du serveur voix (`llamacpp_host`:`llamacpp_voix_port`, 127.0.0.1:8091) ; l'adresse "
        "vient du `LlamaServerManager`, jamais du téléphone",
    # ── Publication d'un site livré (2026-10-07) ──
    ("backend/embeddings/carte.py", "_port_libre"):
        "loopback : connect_ex vers 127.0.0.1:8180-8198 pour relever un port libre avant d'y servir l'embedding sur "
        "la carte (2026-11-13) ; rien n'est émis",
    ("backend/runs/publication.py", "_port_libre"):
        "loopback : bind sur 127.0.0.1:0 pour trouver un port libre, rien "
        "n'est émis",
    ("backend/runs/publication.py", "publier"):
        "tiers, voulu et visible : `cloudflared` publie une copie filtrée du "
        "site (pages, styles, scripts, images, polices — jamais `.hermes/` "
        "ni les notes) sur une URL trycloudflare.com, au clic de "
        "l'opérateur après confirmation. Aucun prompt ni donnée de modèle",
    # ── Cloud, sans prompt : lectures de catalogue et de quota ──
    # Le pare-feu filtre des messages ; ces appels n'en portent aucun.
    ("backend/model_intelligence/cloud_catalog.py", "lister_modeles_publics"):
        "cloud, légitime : GET /models public d'OpenRouter, sans clé ni "
        "donnée utilisateur (tarifs pour runs/economies)",
    ("backend/model_intelligence/cloud_catalog.py", "CloudModelCatalog.refresh"):
        "cloud, légitime : GET /models (base_url par défaut "
        "DEFAULT_BASE_URL) — la clé API part en en-tête, aucun message",
    ("backend/model_intelligence/cloud_catalog.py",
     "CloudModelCatalog._fetch_quota_remaining"):
        "cloud, légitime : GET /key, lecture du quota restant ; aucun message",
    ("backend/security/cles_api.py", "verifier"):
        "cloud, légitime (§9.4) : un GET authentifié vers l'URL fixe du "
        "catalogue fermé `SERVICES` (jamais fournie par le client) ; seule "
        "la clé part, en en-tête, chez le fournisseur qui l'a émise",
    ("backend/ral/adapters/openrouter.py", "RuntimeOpenRouter.modeles"):
        "cloud, légitime : GET /models via la fabrique _http ; aucun message. "
        "Les messages passent par `chat`, qui délègue à OpenRouterClient "
        "(pare-feu, test_pare_feu_inevitable G)",
    ("backend/ral/adapters/openrouter.py", "RuntimeOpenRouter.quota"):
        "cloud, légitime : GET /key, lecture du quota ; aucun message",
    ("backend/services/telegram.py", "_appeler"):
        "cloud, voulu par l'opérateur (2026-10-01) : hôte constant "
        "api.telegram.org. Deux appelants : `envoyer_briefing`, qui passe "
        "le texte par `pare_feu.examiner` avant l'appel (un secret : rien ne "
        "part ; caviardé : le texte seul, sans l'audio) — tests "
        "test_telegram_briefing ; et `lier`, getUpdates, qui n'envoie que "
        "le jeton du bot",

    # ── Loopback de fait : destination passée par l'appelant ──
    ("backend/runtime/relais_agent.py", "relayer"):
        "loopback : url = http://{settings.llamacpp_host}:{settings.llamacpp_port}"
        " — le llama-server géré, que l'agent appelait déjà en direct avant le "
        "relais (2026-10-01) ; aucune autre destination n'est construite",
    ("backend/runtime/relais_agent.py", "relayer._flux"):
        "loopback : la relance d'un appel coupé pour génération en boucle (2026-11-07) rejoue la même requête vers la "
        "même `url` que `relayer`, le llama-server géré ; aucune destination nouvelle",
    ("backend/connectors/ollama_client.py", "OllamaClient._chat_events"):
        "loopback : base_url = settings.ollama_api_url (inference_client), "
        "HermesAgentConfig.base_url (défaut localhost:11434) ou la "
        "constante 127.0.0.1:11434 (hermes_ollama)",
    ("backend/connectors/ollama_client.py", "OllamaClient._get_json_with_retry"):
        "loopback : même base_url que _chat_events",
    ("backend/connectors/ollama_client.py", "OllamaClient.unload_model"):
        "loopback : même base_url que _chat_events",
    ("backend/connectors/llamacpp_client.py", "LlamaCppClient._chat_events"):
        "loopback : base_url = LlamaServerManager.base_url, construit "
        "depuis settings.llamacpp_host (défaut 127.0.0.1)",
    ("backend/connectors/llamacpp_client.py", "LlamaCppClient.rerank"):
        "loopback : même base_url que _chat_events",
    ("backend/connectors/llamacpp_client.py", "LlamaCppClient.health"):
        "loopback : même base_url que _chat_events",
    ("backend/runtime/llamacpp_server.py", "LlamaServerManager._start_locked"):
        "loopback : propriété base_url = http://{settings.llamacpp_host}:…",
    ("backend/runtime/llamacpp_server.py", "LlamaServerManager._action_slot"):
        "loopback : même base_url que _start_locked ; ne transporte qu'un nom de fichier de slot (2026-11-12)",
    ("backend/runtime/contexte_de_base.py", "ContexteDeBase.poser"):
        "loopback : `manager.base_url`, la même que _start_locked ; relit à ce serveur les consignes qu'il va recevoir "
        "(2026-12-23)",
    ("backend/embeddings/client.py", "EmbeddingClient.disponible"):
        "loopback : les quatre constructeurs de production passent "
        "settings.embedding_service_host (défaut 127.0.0.1)",
    ("backend/embeddings/client.py", "EmbeddingClient.embed"):
        "loopback : même base_url que disponible",
    ("backend/memory/semantic.py", "OllamaEmbeddingFunction.__call__"):
        "local : base_url relue de la configuration de collection que Chroma "
        "persiste sur disque ; aucun code de production ne construit plus "
        "cette fonction (build_from_config seulement)",
    ("backend/model_intelligence/model_profiler.py", "ModelProfiler._sync_from_ollama"):
        "loopback : seul appelant, routes.py, passe get_settings().ollama_api_url",
    ("backend/runtime/model_runtime_broker.py", "ModelRuntimeBroker._ollama_ps"):
        "loopback : aucun des trois constructeurs ne passe ollama_url, "
        "défaut http://127.0.0.1:11434",
    ("backend/ral/adapters/prerequis_harnais.py", "_backend_joignable"):
        "loopback : url_sante par défaut http://127.0.0.1:{backend_port}/health",
    ("backend/studio/comfyui.py", "ComfyUI._lire"):
        "loopback : base par défaut http://127.0.0.1:8188 ; file_de_nuit.atelier "
        "passe le même défaut, les autres appelants rien",
    ("backend/studio/comfyui.py", "ComfyUI._poster"):
        "loopback : même base que _lire",
    ("backend/benchmark_suite/reconnues/second_llm.py", "_attendre"):
        "loopback : base = f'http://127.0.0.1:{port}' construit par second_llm()",
    ("backend/benchmark_suite/reconnues/second_llm.py", "generer"):
        "loopback : doc_qa passe la base rendue par second_llm()",

    # ── Qualification des modèles (2026-10-14) ──
    ("backend/benchmark_suite/qualif/executeurs.py", "ExecuteurAgent.compter_jetons"):
        "loopback : `base_url` du LlamaServerManager de production, "
        "http://{llamacpp_host}:{port} avec llamacpp_host = 127.0.0.1 ; "
        "seul le texte d'une consigne RULER part, vers /tokenize",
    ("backend/benchmark_suite/qualif/pilotes/pilote_agentdojo.py", "<module>"):
        "loopback : `base_url` = f'{manager.base_url}/v1' posé par "
        "adaptateurs/agentdojo.py, le llama-server de production sur "
        "127.0.0.1 ; clé 'EMPTY'. Les suites AgentDojo sont simulées en code, "
        "aucun outil n'atteint le réseau",
    ("backend/candidats/fiche.py", "_json"):
        "tiers, en lecture, sur geste de l'opérateur (adresse GitHub collée au catalogue) : l'API publique de GitHub, adresse fixe. "
        "Ne part que le nom du dépôt qu'il a collé, sans compte ni jeton",
    ("backend/candidats/fiche.py", "ouvrir"):
        "tiers, en lecture, sur geste de l'opérateur (« Essayer », poids affiché) : le fichier choisi chez Hugging Face ou GitHub, ou "
        "le lien qu'il a collé. `_adresse_publique` refuse toute adresse interne à chaque redirection. Rien ne part que la requête",
    ("backend/studio/magasin.py", "_tete_distante"):
        "tiers, en lecture, sur geste de l'opérateur (« Télécharger » au catalogue du Studio) : l'en-tête du fichier choisi, à l'adresse "
        "que Hugging Face ou Civitai annonce, jamais une adresse venue de l'écran. Rien ne part que la requête",
    ("backend/studio/magasin.py", "_telecharger"):
        "tiers, en lecture, même geste et même adresse que `_tete_distante`, après son contrôle : le fichier entier, licence acceptée "
        "et empreinte relue. Rien ne part que la requête",
    ("backend/candidats/essai.py", "_demander"):
        "loopback : `base` = f'http://127.0.0.1:{port}', posé par `mesurer`, le llama-server de l'essai",
    ("backend/candidats/essai.py", "_port_libre"):
        "loopback : lie 127.0.0.1 sur le port 0 pour en trouver un libre, puis le rend. Rien ne sort",
    ("backend/sites/mise_en_ligne.py", "nom_du_pc"):
        "aucune donnée : `tailscale status --json` lit le nom du PC auprès du service local",
    ("backend/sites/mise_en_ligne.py", "_router"):
        "ouvre une adresse vers le site copié, sur geste de l'opérateur et après l'accord d'Aegis (`deployment`, validation "
        "obligatoire, empreinte du contenu en discriminant). Ce qui devient visible a été filtré par `examiner`",
    ("backend/maj/strata.py", "derniere_release._lire"):
        "tiers, en lecture, sur geste de l'opérateur (« Vérifier » du centre de mises à jour) : `git ls-remote --tags` "
        "du dépôt public de Strata (constante DEPOT). Rien ne part que la requête",
    ("backend/maj/strata.py", "sources"):
        "tiers, en lecture, sur geste de l'opérateur (« Mettre à jour ») : `git clone --depth 1` du tag choisi depuis "
        "le dépôt public de Strata (constante DEPOT) ; la compilation qui suit n'a pas le réseau (bwrap --unshare-net)",
    ("backend/benchmark_suite/qualif/preparation.py", "preparer_depot"):
        "tiers, en lecture, sur geste explicite de l'opérateur : `git clone` "
        "de l'URL publique déclarée dans benchmarks.yaml (dépôt du "
        "benchmark), puis checkout du commit épinglé. Rien ne part que la "
        "requête ; environnement expurgé des secrets (`_env_sans_secrets`)",
    ("backend/benchmark_suite/qualif/preparation.py", "preparer_env"):
        "vers l'index PyPI par `uv pip install`, sur geste explicite de "
        "l'opérateur (« Préparer » un benchmark) : les paquets déclarés dans "
        "benchmarks.yaml, puis gelés (`paquets_geles`) et réinstallés à "
        "l'identique. Ce qui part : des noms de paquets publics, rien de "
        "l'utilisateur ; environnement expurgé (`_env_sans_secrets`). Révélé "
        "le 2026-10-14 quand le garde a appris à voir `pip` (lot 2)",

    # ── Destination choisie par un humain ──
    ("backend/tools/mcp/mcp_client.py", "MCPClient.__init__"):
        "destination choisie par l'opérateur (POST /mcp/connect, API "
        "derrière le jeton local depuis l'item 11), bornée depuis le "
        "2026-10-02 à MCP_CLIENT_ALLOWED_HOSTS (boucle locale par défaut, "
        "test_mcp_client_hotes_autorises). Aujourd'hui seule la "
        "poignée de main part (initialize, tools/list) : `call()` n'a aucun "
        "appelant de production. Le jour où il en aura un, ses arguments "
        "devront passer par le pare-feu — point ouvert, pas couvert ici",
    ("backend/tools/git_tools.py", "push"):
        "vers le remote git, par conception : gardé par Aegis (_check_write, "
        "validation humaine) et refusé sur branche protégée. Le pare-feu "
        "filtre des prompts, pas un dépôt que l'opérateur publie",
    ("backend/tools/git_tools.py", "_run_gh"):
        "vers GitHub, par conception : seul appelant create_pull_request, "
        "catégorie git_critical (validation humaine à tout niveau). Invisible "
        "jusqu'à l'item 18, faute de `gh` dans BINAIRES_RESEAU ; depuis une "
        "session étiquetée, retenu en plus par `_sortie_retenue`",
    # ── Acquisition des dépendances d'une mission (lot 2, P0) ──
    ("backend/tools/dependances.py", "_commande_pip"):
        "vers l'index de `config/dependances.yaml` (PyPI) et lui seul : "
        "`--isolated` ignore pip.conf et PIP_*, `--index-url` vient de la "
        "politique, jamais du lockfile (toute option y est refusée). Ce qui "
        "part : les noms et versions épinglés du projet, rien de "
        "l'utilisateur. Catégorie Aegis `acquisition_dependances` (seuil "
        "`high`), racine résolue par `authorized_root`",
    ("backend/tools/dependances.py", "_commande_npm"):
        "vers le registre de `config/dependances.yaml` (npmjs) et lui seul : "
        "registre imposé, `.npmrc` utilisateur et global remplacés par un "
        "fichier vide, le `.npmrc` du projet absent du dossier jetable, chaque "
        "`resolved` du lockfile vérifié hors-ligne avant le lancement. Ce "
        "qui part : les noms et versions du lockfile. Même catégorie Aegis",
    # ── Centre de mises à jour du Cockpit (2026-10-16) ──
    ("backend/maj/agent.py", "installer_dependances"):
        "`uv pip install -e .[all]` de Hermes Agent, dans son propre venv, "
        "vers l'index PyPI que l'agent déclare — sur clic explicite de "
        "l'opérateur, jamais pendant un bail, une campagne ou une exécution. "
        "Ce qui part : les noms et versions des dépendances de l'agent, rien "
        "de l'utilisateur",
    ("backend/maj/graphify.py", "_json"):
        "GET de deux URL constantes, `pypi.org/pypi/graphifyy/json` et `api.github.com/repos/obsidianmd/obsidian-releases/"
        "releases/latest` : dernières versions de Graphify et d'Obsidian, demandées chez l'auteur seulement. Rien d'autre ne part.",
    ("backend/maj/composants.py", "derniere_release_llamacpp._lire"):
        "GET de l'URL constante `api.github.com/repos/ggml-org/llama.cpp/"
        "releases/latest`, sans jeton ni corps : ce qui part est l'en-tête "
        "User-Agent `hermes-os`. Lecture des métadonnées publiques d'une "
        "release, au démarrage puis toutes les 24 h",
    ("backend/maj/exe.py", "_json"):
        "GET des versions publiées de Hermes OS (`api.github.com/repos/<dépôt>/releases`, puis la fiche jointe), le dépôt étant "
        "écrit dans `paquet.json` à la fabrication du `.exe`. Sans jeton ni corps : ce qui part est l'en-tête User-Agent `HermesOS`",
    ("backend/maj/exe.py", "telecharger"):
        "GET du `.exe` de cette même version, sur clic de l'opérateur, empreinte vérifiée avant tout lancement. Aucun corps",
    ("backend/maj/publication.py", "_construire"):
        "`npm ci` du cockpit à publier, vers le registre que `package-lock.json` fixe, sur clic confirmé de l'auteur. Ce qui part : "
        "les noms et versions des dépendances",
    ("backend/maj/publication.py", "preparer"):
        "`tailscale status`, puis `tailscale funnel` : ouvre à Internet le seul port de `serveur_versions.py`, une fois, en ligne de "
        "commande, à la demande de l'opérateur (2026-12-28). Aucune route n'y mène",
    ("backend/maj/serveur_versions.py", "main"):
        "Aucune sortie : la socket d'écoute que systemd tient déjà sur 127.0.0.1 et passe au programme (descripteur 3)",
    ("backend/maj/travailleur_hermes_os.py", "synchroniser"):
        "`pip install -r requirements.txt` et `npm ci` de Hermes OS lui-même, "
        "seulement si ces fichiers ont changé entre deux commits d'origin/main "
        "— le geste de `scripts/maj_git.py`, sur clic explicite. Ce qui part : "
        "les noms et versions des dépendances du dépôt",
}

#: Les sorties cloud qui **doivent** rester examinées. Sans cette liste,
#: retirer l'appel au pare-feu les ferait passer en « cloud sans
#: pare-feu », donc rouge — sauf si quelqu'un les ajoute à EXAMINEES en
#: même temps. Celle-ci rend le retrait visible pour ce qu'il est.
EXAMINEES_PAR_LE_PARE_FEU = {
    ("backend/connectors/openrouter_client.py", "OpenRouterClient.chat_events"),
    ("backend/connectors/openrouter_client.py", "OpenRouterClient._post_with_retry"),
    ("backend/tools/connectors/web_search.py", "WebSearchConnector.search"),
    # §9.3 Lot D item 24 : l'URL d'import d'une Skill (dépôt, chemin, ref
    # écrits par qui détient le jeton d'API) passe par `importer._filtrer`.
    ("backend/skills/importer.py", "_telecharger"),
}


@pytest.fixture(scope="module")
def inventaire():
    return auditer(RACINE)


def test_toute_sortie_non_prouvee_est_examinee(inventaire):
    """Le garde-fou qui empêche de refaire A-1, pour tout fournisseur."""
    a_voir = sorted({s.cle for s in inventaire
                     if s.classe in (Classe.CLOUD_SANS_PARE_FEU, Classe.INDETERMINE)}
                    - set(EXAMINEES))
    details = [f"{s.fichier}:{s.ligne} {s.fonction} [{s.puits}] → "
               f"{s.destination} ({s.classe.value})"
               for s in inventaire if s.cle in a_voir]
    assert a_voir == [], (
        "nouvelle sortie réseau ni loopback prouvé ni examinée par le "
        f"pare-feu : {details}. Si elle envoie des données chez un tiers, "
        "faites-la passer par `pare_feu.examiner` (modèle : "
        "`web_search._filtrer`) ; sinon ajoutez-la à EXAMINEES avec la "
        "raison écrite. `python -m backend.security.frontieres_donnees` "
        "donne l'inventaire complet.")


def test_aucune_exception_perimee(inventaire):
    """Une exception dont la sortie a disparu, ou est devenue prouvable,
    doit partir : sinon elle couvrira silencieusement la prochaine
    fonction du même nom."""
    presentes = {s.cle for s in inventaire
                 if s.classe in (Classe.CLOUD_SANS_PARE_FEU, Classe.INDETERMINE)}
    perimees = sorted(set(EXAMINEES) - presentes)
    assert perimees == [], f"exceptions sans sortie correspondante : {perimees}"


def test_les_sorties_cloud_restent_examinees(inventaire):
    classes = {s.cle: s.classe for s in inventaire}
    for cle in EXAMINEES_PAR_LE_PARE_FEU:
        assert classes.get(cle) is Classe.PARE_FEU, (
            f"{cle} ne passe plus par le pare-feu (classé {classes.get(cle)})")


def test_l_inventaire_n_est_pas_vide(inventaire):
    """Un audit qui ne trouve rien est un audit cassé, pas un dépôt sûr :
    un changement d'import ou de parcours rendrait les trois tests
    précédents verts sans rien regarder."""
    par_classe = {c: sum(1 for s in inventaire if s.classe is c) for c in Classe}
    assert par_classe[Classe.LOOPBACK] >= 10, par_classe
    assert par_classe[Classe.PARE_FEU] >= 3, par_classe


# ═══ Le défaut trouvé : la recherche web sortait sans examen ═════════

CLE = "sk-abcdef0123456789abcdef0123456789abcdef0123456789"


def _duckduckgo(monkeypatch):
    envoyees: list[httpx.URL] = []
    vrai = httpx.AsyncClient

    def repondre(requete: httpx.Request) -> httpx.Response:
        envoyees.append(requete.url)
        return httpx.Response(200, text="")

    monkeypatch.setattr(
        "backend.tools.connectors.web_search.httpx.AsyncClient",
        lambda **kw: vrai(transport=httpx.MockTransport(repondre), **kw))
    return envoyees


@pytest.mark.asyncio
async def test_une_requete_contenant_un_secret_ne_part_pas(monkeypatch):
    from backend.tools.connectors.web_search import (
        RechercheRefusee,
        WebSearchConnector,
    )

    envoyees = _duckduckgo(monkeypatch)
    with pytest.raises(RechercheRefusee, match="pare-feu"):
        await WebSearchConnector().search(f"erreur {CLE} au démarrage")
    assert envoyees == [], "la requête est partie chez DuckDuckGo"


@pytest.mark.asyncio
async def test_un_chemin_personnel_part_caviarde(monkeypatch):
    from backend.tools.connectors.web_search import WebSearchConnector

    envoyees = _duckduckgo(monkeypatch)
    await WebSearchConnector().search("pytest échoue dans /home/alice/Clients/Acme/app")
    assert len(envoyees) == 1
    q = envoyees[0].params["q"]
    assert "alice" not in q
    assert "<WORKSPACE>/Clients/Acme/app" in q


@pytest.mark.asyncio
async def test_le_refus_remonte_au_chat_sans_rien_envoyer(monkeypatch):
    """Le chemin réel : l'outil du chat rapporte le refus au modèle au lieu
    de lever dans le flux, comme pour toute panne du connecteur."""
    from backend.conversation import outils_du_tour
    from backend.tools.connectors.web_search import WebSearchConnector

    envoyees = _duckduckgo(monkeypatch)
    monkeypatch.setattr(outils_du_tour, "_web_search_authorized", lambda: True)
    monkeypatch.setattr(outils_du_tour, "_get_web_search_connector",
                        lambda: WebSearchConnector())
    texte = await outils_du_tour._execute_web_search("web_search", {"query": CLE})
    assert "RechercheRefusee" in texte and "pare-feu" in texte
    assert envoyees == []
