"""Central configuration loading: .env via pydantic-settings, plus the
models.yaml / agents.yaml catalogues. Nothing else in the codebase should
read os.environ or parse these YAML files directly.
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml
from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# backend/core/config.py -> backend/core -> backend -> repo root.
_PROJECT_ROOT = Path(__file__).resolve().parents[2]


def _etat(*parties: str) -> Path:
    """Un chemin sous la racine d'état, résolue hors du dépôt (HOS-215).

    Importé tardivement : `etat` ne dépend de rien, mais le faire ici
    garde `config` importable même si la racine n'est pas encore créée —
    un test qui n'écrit rien ne doit pas créer de dossier chez l'usager.
    """
    from backend.core.etat import racine

    return racine().joinpath(*parties)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # Deliberately NOT named OLLAMA_HOST: that name is Ollama's own env var
    # for the *server's* bind address (format "host:port", no scheme — e.g.
    # set by the Windows installer or by anyone exposing Ollama on the
    # LAN). If both this app and Ollama read OLLAMA_HOST, whichever the OS
    # environment has set for Ollama silently wins over .env (env vars
    # outrank .env files in pydantic-settings), and the app tries to
    # connect to a schemeless address. OLLAMA_API_URL avoids the collision.
    ollama_api_url: str = "http://127.0.0.1:11434"

    @field_validator("ollama_api_url")
    @classmethod
    def _ollama_api_url_must_have_scheme(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError(
                "OLLAMA_API_URL is empty. Check your .env file — this "
                "usually means the OLLAMA_API_URL=http://127.0.0.1:11434 "
                "line got lost or corrupted while editing (e.g. saved with "
                "the wrong encoding). Compare against .env.example."
            )
        if not (value.startswith("http://") or value.startswith("https://")):
            raise ValueError(
                f"OLLAMA_API_URL={value!r} is missing 'http://' or "
                "'https://'. It should look like "
                "OLLAMA_API_URL=http://127.0.0.1:11434"
            )
        return value

    # ── OPENROUTER (HOS-066C) ───────────────────────────────────────
    # Empty (the default) keeps Hermes 100% local — cloud escalation is only
    # wired at bootstrap when this is set (see service_registry.py's
    # _wire_cloud_escalation). Only OpenRouter's free (":free", zero-priced)
    # models are ever used — see backend/model_intelligence/cloud_catalog.py.
    openrouter_api_key: str = ""
    # Requests held back from the automatic escalation path, out of
    # OpenRouter's shared daily free-tier quota (50, or 1000 with >=$10
    # lifetime account credit) — a safety margin so a burst of low-value
    # tasks can't silently exhaust the day's budget. 0 uses the full quota.
    openrouter_daily_reserve: int = 5
    # §9.3 Lot C item 16 : requêtes par fenêtre glissante de 60 s, retenues
    # **avant** l'envoi (backend/security/rate_limiter.py). 20, parce que
    # c'est le plafond du pool gratuit d'OpenRouter, « toujours » selon sa
    # documentation (OpenRouterQuotaExhaustedError) : la vingt-et-unième
    # partait, se faisait refuser en 429 et comptait quand même. 0 désactive.
    openrouter_requests_per_minute: int = 20

    # ── Débit des outils MCP (§9.3 Lot C item 16) ───────────────────
    # Appels par fenêtre glissante de 60 s. Ordre de grandeur mesuré le
    # 2026-09-30 sur ~/.hermes/state.db (21 sessions de Hermes Agent, 117
    # appels d'outils) : pointe de 14 appels/min pour une session tous
    # outils confondus, 5/min pour un même outil dans une session, 18/min
    # toutes sessions confondues ; au plus 3 appels par tour de modèle.
    # Les plafonds laissent un facteur 8 à 13 au-dessus de ces pointes :
    # une mission légitime ne les touche pas, une boucle qui rappelle le
    # même outil à chaque tour (un tour de 0,4 s, le plus court mesuré,
    # ferait ~150 appels/min) les touche en moins d'une minute. Mesure
    # modeste — un seul appel MCP observé, le serveur n'étant branché sur
    # l'agent que depuis ce jour — d'où la marge. 0 désactive une règle.
    mcp_rate_limit_per_tool: int = 60
    mcp_rate_limit_per_session: int = 120
    # Deux sessions à plein plafond : deux tâches de mission en parallèle
    # (ce que 16 Go de VRAM portent au mieux) plus un tour de chat.
    mcp_rate_limit_global: int = 240

    # ── llama.cpp local backend (Ollama -> llama.cpp migration) ──────────
    #
    # "llamacpp" by default: Ollama is not installed on this machine (no
    # binary on PATH, nothing listening on :11434, confirmed by hand before
    # picking this default) — defaulting to "ollama" here would make every
    # production call site in task_executor.py fail closed on this exact
    # checkout. "ollama" stays selectable (LOCAL_INFERENCE_BACKEND=ollama)
    # for a machine that does run it — see build_inference_client().
    local_inference_backend: str = "llamacpp"
    # Whether a model absent from the llama.cpp catalog (config/models.yaml's
    # `llamacpp:` section — no entry, or `available: false`) or a
    # llama-server that fails to start may fall back to Ollama instead of
    # failing the call. True by default: this is what "llama.cpp primary,
    # Ollama fallback" means. A deployment with no Ollama installed simply
    # never has a fallback candidate — LocalInferenceClient tries it, gets
    # a connection error, and raises the llama.cpp failure, not a fabricated
    # Ollama one (see inference_client.py's LocalInferenceClient).
    ollama_fallback: bool = True
    llamacpp_binary: str = "/usr/bin/llama-server"
    # L'appareil passé à `-dev` quand le catalogue n'en nomme pas un : `ROCm0`, `CUDA0`, `Vulkan0`, ou `none` pour le
    # processeur seul. « ROCm0 » était écrit en dur dans `resolve_profile` : sur une carte NVIDIA, llama-server aurait
    # refusé de démarrer. Écrit dans `.env` par l'installateur, après vérification (`backend/runtime/moteur.py`).
    llamacpp_device: str = "ROCm0"
    # RAM laissée au PC quand une mission ou l'Atelier charge un modèle qui tient ses experts en RAM
    # (`_check_ram_admission`). 6 Gio depuis le 2026-10-31 ; réglable depuis le 2026-12-29, parce qu'un PC où rien
    # d'autre ne tourne se contente de moins et que les autres PC n'ont pas à en hériter.
    reserve_ram_gio: float = Field(default=6.0, ge=0)
    llamacpp_host: str = "127.0.0.1"
    llamacpp_port: int = 8090
    # Le serveur d'Omni pour Jarvis mobile, hors de la rotation du 8090
    # (`get_llamacpp_voix_manager`).
    llamacpp_voix_port: int = 8091
    # Le rédacteur de Jarvis (`get_llamacpp_cerveau_manager`), hors de la même rotation.
    llamacpp_cerveau_port: int = 8092
    # Where the downloaded GGUF library actually lives on this machine —
    # see config/models.yaml's `llamacpp:` section for the per-tag filenames
    # resolved under this directory.
    llamacpp_gguf_dir: str = str(Path.home() / "AI" / "Models" / "GGUF")

    # ── Embedding, CPU-resident, its own port (2026-09-27, G-46) ─────────
    #
    # Deliberately NOT part of the port-8090 rotation: `LlamaServerManager`
    # holds exactly one model at a time there, evicting whatever the
    # mission/chat role needs on every request. A memory search issued
    # while a mission is running would either wait behind a full model
    # swap or evict the mission's model mid-task. Measured
    # (experiments/specialises-cpu-vs-gpu/RAPPORT.md, 2026-09-27): CPU
    # embedding of one query costs ~0.1-0.4s and 0 GiB of VRAM, so a
    # second, always-up, CPU-only llama-server is strictly cheaper than
    # either alternative. `hermes-os-embedding.service` starts it;
    # backend/embeddings/client.py is its only caller.
    embedding_service_host: str = "127.0.0.1"
    embedding_service_port: int = 8095

    # Résumé des anciens tours de conversation, CPU résident, son propre
    # port (2026-09-28) — même raison que l'embedding : ne jamais évincer
    # le modèle GPU pour un travail de fond. Voir
    # backend/conversation/resume_fond.py.
    resume_service_host: str = "127.0.0.1"
    resume_service_port: int = 8096
    # Deux usages d'un même service, deux réglages (2026-12-23). Il avait été retiré entier le 2026-10-31 parce qu'il
    # tenait ~2,7 Gio de RAM ; il dort maintenant derrière sa socket et ne coûte rien au repos.
    #
    # Résumé des anciens tours (chemin direct seulement) : toujours coupé. LFM3-1.7B garde tout à 4 000 jetons mais perd
    # 12 à 42 % des faits à 8 000 (experiments/resume-lfm3), et le chat passe par Hermes Agent, qui compacte lui-même.
    resume_actif: bool = False
    # Souvenirs tirés du chat : actifs. Aucun faux fait sur 46 messages de contrôle, 1,3 s par message sur le
    # processeur ; tout arrive en quarantaine. `EXTRACTION_FAITS_ACTIVE=0` dans `.env` les coupe.
    extraction_faits_active: bool = True

    ollama_keep_alive: str = "10m"
    # Floor applied whenever a caller doesn't pass num_ctx explicitly (see
    # backend/connectors/ollama_client.py DEFAULT_NUM_CTX). Ollama's own
    # default (4096, sometimes 2048 per-Modelfile) silently truncates
    # longer prompts from the front — confirmed via scripts/validation/
    # bench_context.py's needle-in-a-haystack probe.
    ollama_num_ctx: int = 8192

    backend_host: str = "127.0.0.1"
    backend_port: int = 8000
    secret_key: str = "change_me_with_a_random_256bit_key"

    # ── L'état vit hors du dépôt (HOS-215) ───────────────────────────
    #
    # Ces chemins valaient « ./data/... », donc **dans le répertoire de
    # l'application**. Mesuré le 2026-09-02 : 18 Mo de base, 8,2 de bus
    # d'événements, 2,2 d'instantanés. `.gitignore` les protégeait de
    # git, rien ne les protégeait d'une mise à jour — et une mise à jour
    # remplace le répertoire, donc effaçait la capacité de reprise
    # elle-même.
    #
    # `backend/core/etat.py` résout une racine unique hors du dépôt et
    # refuse toute racine qui y retomberait. Les valeurs par défaut sont
    # calculées, pas écrites : une constante « ./data » réintroduirait le
    # défaut pour quiconque n'a pas de `.env`.
    # Index Granite r2 (768 dimensions) depuis le 2026-11-14 ; `db/chroma` portait celui de Qwen3-Embedding-4B, retiré.
    chroma_path: str = Field(default_factory=lambda: str(_etat("db", "granite-r2", "chroma")))
    sqlite_path: str = Field(default_factory=lambda: str(_etat("db", "hermes.db")))
    # `workflows_dir` NE bouge pas : ces fichiers sont **suivis par git**
    # — `data/workflows/new-app.yaml`, `full-code-review.yaml`. C'est du
    # contenu livré avec l'application, pas de l'état de l'utilisateur.
    #
    # Le déplacer a fait passer `/workflows` de deux entrées à zéro, et
    # un test l'a dit tout de suite : « no workflows shipped — this test
    # would pass vacuously ». La distinction n'est pas « où c'était
    # rangé » mais **qui l'a écrit** : ce que git suit appartient à
    # l'application et se remplace à chaque mise à jour ; ce que
    # l'utilisateur produit doit lui survivre.
    workflows_dir: str = "./data/workflows"
    # A-5 : `save_workflow()`/`delete_workflow()` (POST/DELETE /workflows)
    # écrivaient directement dans `workflows_dir` ci-dessus — le dossier
    # livré, suivi par git — au lieu du principe que ce fichier vient de
    # justifier. `delete_workflow` pouvait donc `unlink()` un exemple
    # livré, et une mise à jour effaçait tout workflow créé par
    # l'utilisateur puisqu'il vivait hors de `preserve_set()`. C'est ici,
    # sous la racine d'état, que `backend/workflows/loader.py` écrit et
    # supprime désormais ; `workflows_dir` reste lecture seule pour lui.
    user_workflows_dir: str = Field(default_factory=lambda: str(_etat("workflows")))
    # Snapshots (§19.3). snapshot_keep bounds the directory, since §3.7
    # budgets only ~2-5 GB for logs and snapshots together. Il n'y a plus
    # d'instantané « tous les N pas » : `StepCounter`, qui devait le
    # porter, n'a jamais eu d'appelant (A-24) et a été retiré le
    # 2026-10-02 ; les reprises de mission passent par
    # `backend/checkpoints/`, qui prend son instantané au bon moment.
    logs_dir: str = Field(default_factory=lambda: str(_etat("logs")))
    snapshot_dir: str = Field(default_factory=lambda: str(_etat("snapshots")))
    snapshot_keep: int = 20
    # Hôtes que le client MCP sortant (`POST /mcp/connect`) a le droit de
    # joindre, séparés par des virgules (2026-10-02). Avant, il joignait
    # n'importe quel hôte, adresses de métadonnées comprises : la seule
    # barrière était le jeton d'API. Défaut sûr, la boucle locale ; un
    # serveur MCP sur le réseau s'ajoute ici, en connaissance de cause.
    # `*` lève la restriction, et se lit comme tel dans `.env`.
    mcp_client_allowed_hosts: str = "localhost,127.0.0.1,::1"
    # Max workflow nodes executed concurrently (§6: parallélisation).
    # Bounded, and deliberately small: workflow nodes call LLM-backed
    # tools, so an unbounded fan-out would ask Ollama to hold several
    # models at once and thrash a 16 GB VRAM budget — turning a
    # parallelism win into a swapping loss. Set to 1 for the previous
    # strictly-sequential behaviour.
    workflow_max_parallel: int = 4
    # Repli, plus décision (R-3).
    #
    # Ce nombre décidait de la concurrence des missions. Il ne décrivait
    # pourtant aucune capacité : mesuré sur cette carte de 15,98 Gio avec
    # l'empreinte relevée du rôle `reasoning` — 13,68 Gio,
    # `config/models.yaml` — il en tient **une**, pas deux. Le graphe en
    # lançait deux ; la seconde occupait un fil, brûlait son attente
    # d'admission, puis échouait le nœud.
    #
    # `GraphExecutor` demande désormais la borne à `ResourceManager`
    # (`places_disponibles`), qui est la seule autorité de capacité depuis
    # A-15. Cette valeur ne sert plus que lorsqu'aucune source de capacité
    # n'est câblée — un `GraphExecutor` construit nu, dans un test.
    #
    # La relever ne relève donc plus la concurrence réelle. Pour cela, il
    # faut de la VRAM libre, ou des modèles plus légers dans
    # `config/models.yaml`.
    mission_max_parallel_tasks: int = 2

    # Tours d'inférence-plus-outils qu'un *nœud de mission* peut consommer
    # avant qu'on force une réponse finale sans outils (HOS-118).
    #
    # Valait 3, en dur, aligné sur `agents/base_agent.py`. Ce chiffre est
    # juste pour un tour de conversation : il empêche un modèle qui redemande
    # des outils sans jamais répondre de bloquer le chat.
    #
    # Il est faux pour une tâche de mission. Lire quatre fichiers, en écrire
    # deux, lancer les tests et corriger, c'est déjà six ou sept tours : au
    # quatrième, l'exécuteur coupait et forçait une réponse sans outils. La
    # tâche ne pouvait donc pas *finir* — elle rapportait ce qu'elle avait pu.
    #
    # 12 n'est pas une mesure, c'est une marge : assez pour un aller-retour
    # écriture/vérification/correction, assez bas pour qu'une boucle folle
    # coûte des minutes et non des heures. À corriger dès qu'on aura mesuré
    # combien de tours une vraie tâche consomme.
    mission_max_tool_rounds: int = 12

    # Hard whitelist Aegis enforces for every file_read/file_write/git_*
    # action (§17.1) — AegisEngine._is_within_whitelist() denies everything
    # when this is empty, which is the *safe* failure mode for an unknown
    # deployment but a silent trap for this one: with no ALLOWED_PATHS in
    # .env, /files and /git/* 403 even against Hermes's own repository,
    # breaking the OhMyPi pipelines that operate on it. Defaulting
    # to the project's own root fixes that self-hosted case out of the box;
    # anyone who sets ALLOWED_PATHS in .env still fully overrides this
    # (pydantic-settings: env var beats class default), so a deployment
    # that intentionally wants a narrower or different whitelist is
    # unaffected.
    allowed_paths: str = str(_PROJECT_ROOT)
    max_file_size_mb: int = 50

    telegram_bot_token: str = ""
    telegram_chat_id: str = ""

    gpu_vram_total_gb: float = 16.0
    gpu_alert_temp_c: float = 85.0
    gpu_critical_temp_c: float = 90.0
    gpu_vram_warning_pct: float = 85.0

    skill_auto_validate_threshold: float = 0.95
    skill_min_confidence: float = 0.30
    reflection_enabled: bool = False
    ebbinghaus_decay_enabled: bool = False

    models_config_path: str = "./config/models.yaml"
    agents_config_path: str = "./config/agents.yaml"
    security_config_path: str = "./config/security.yaml"

    @property
    def allowed_paths_list(self) -> list[str]:
        return [p.strip() for p in self.allowed_paths.split(",") if p.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()


def _load_yaml(path: str) -> dict[str, Any]:
    file_path = Path(path)
    if not file_path.exists():
        raise FileNotFoundError(
            f"Config file not found: {file_path}. "
            "Check MODELS_CONFIG_PATH / AGENTS_CONFIG_PATH in your .env."
        )
    with file_path.open("r", encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


class _ConfigModeles(dict):
    """`config/models.yaml` dont la clé `roles` porte, à chaque lecture,
    les réassignations de l'opérateur (onglet Personnalisation,
    `backend/runtime/role_overrides.py`).

    À la lecture plutôt qu'au chargement : le routeur, le registre d'agents
    et le planificateur de missions gardent l'objet reçu au démarrage, et
    plus de vingt modules lisent `["roles"][…]["model"]` sans passer par le
    routeur. Une copie figée au démarrage aurait laissé l'usage réel sur
    l'ancien modèle jusqu'au redémarrage suivant."""

    def __getitem__(self, cle):
        valeur = super().__getitem__(cle)
        if cle == "llamacpp" and valeur:
            from backend.candidats.emploi import fiches

            # Ceux que l'utilisateur a ajoutés depuis le catalogue ; le dépôt garde le dernier mot sur ses propres noms.
            return {**fiches(), **valeur}
        if cle == "roles" and valeur:
            from backend.runtime.reglages_modele import completer_roles
            from backend.runtime.role_overrides import apply_role_overrides

            catalogue = self.get("llamacpp") or {}
            return completer_roles(apply_role_overrides(valeur, catalogue), catalogue)
        return valeur

    def get(self, cle, defaut=None):
        return self[cle] if cle in self else defaut


@lru_cache
def load_models_config() -> dict[str, Any]:
    return _ConfigModeles(_load_yaml(get_settings().models_config_path))


def roles_du_catalogue() -> dict[str, Any]:
    """La section `roles:` telle que le fichier la déclare, sans
    réassignation — pour afficher « hérité » à côté de « changé »."""
    return dict.get(load_models_config(), "roles") or {}


@lru_cache
def load_agents_config() -> dict[str, Any]:
    return _load_yaml(get_settings().agents_config_path)


@lru_cache
def load_security_config() -> dict[str, Any]:
    return _load_yaml(get_settings().security_config_path)


def reasoning_config_for_model(model: str, models_config: dict | None = None) -> tuple[str | None, int | None]:
    """The `reasoning_effort`/`reasoning_budget_tokens` a `roles:` entry
    declares for `model`, or `(None, None)` when no role names it or none
    of them set these fields.

    Deliberately in `config.py`, not `core/router.py`, even though
    `ModelRouter` needs the exact same two fields for its own
    `RoutingDecision` (see there): `backend/tests/test_autorite_unique_de_
    routage.py::test_aucun_routeur_de_role_n_est_appele_depuis_l_executeur`
    and `test_repli_agentique.py::test_l_executeur_ne_consulte_aucun_
    routeur` both fail the build the moment `task_executor.py` imports
    anything from `core.router` at all — a raw AST guard, on the module,
    not the symbol, because two routers agreeing on the same request is
    exactly the defect HOS-243 exists to keep closed. This function reads
    config, decides nothing (`AdaptiveRouter`/`arbitrer` still own the
    model choice on the mission path) — but it still could not live next
    to `ModelRouter` and stay callable from `task_executor.py`.
    """
    config = models_config or load_models_config()
    for role in (config.get("roles") or {}).values():
        if role.get("model") == model:
            return role.get("reasoning_effort"), role.get("reasoning_budget_tokens")
    return None, None
