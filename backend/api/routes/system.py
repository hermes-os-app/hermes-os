"""GET /system/status — hardware/process telemetry and runtime diagnostics."""

from __future__ import annotations

import asyncio

import shutil

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from backend.core.agent_registry import get_agent_registry
from backend.core.config import load_models_config
from backend.monitoring.gpu_monitor import get_gpu_monitor
from backend.integrations.omarchy.capabilities import capability_manifest
from backend.runtime.model_runtime_broker import ModelRuntimeBroker
from backend.runtime.service_control import ServiceAction, ServiceController, ServiceId

router = APIRouter()

_SERVICE_CONTROLLER = ServiceController()


def _model_runtime_broker(request: Request) -> ModelRuntimeBroker:
    """Return a broker backed by the app's single ResourceManager.

    The composition root owns hardware telemetry and reservations. Runtime
    planning must use that same state rather than creating a second monitor.
    """
    resource_manager = request.app.state.container.get("resource_manager")
    return ModelRuntimeBroker(resource_manager=resource_manager)


def _disk_usage() -> dict:
    # `shutil.disk_usage` reports the same totals on every platform (unlike
    # `os.statvfs`, absent on Windows) — same call `SystemMonitor` already
    # makes, read here directly rather than standing up that whole service
    # for one field. "." is the process cwd (repo root under `preview_start`
    # / systemd), the disk the workspace and models actually live on.
    try:
        usage = shutil.disk_usage(".")
    except OSError:
        return {"disponible": False}
    return {
        "disponible": True,
        "total_bytes": usage.total,
        "used_bytes": usage.total - usage.free,
        "free_bytes": usage.free,
    }


@router.get("/system/status")
async def system_status() -> dict:
    registry = get_agent_registry()
    models_config = load_models_config()
    snapshot = await get_gpu_monitor().snapshot()
    return {
        "enabled_agents": registry.list_enabled(),
        "configured_roles": sorted(models_config["roles"]),
        "disk": _disk_usage(),
        **snapshot.to_dict(),
    }


@router.get("/system/harnais")
def system_harnais() -> dict:
    """Return the state of the long-lived Hermes Agent harness."""
    from backend.execution.task_executor import _harnais_par_defaut
    from backend.ral.adapters.prerequis_harnais import verifier
    from backend.ral.adapters.sessions_de_mission import registre

    etat = verifier()
    sessions = registre()
    return {
        "actif": _harnais_par_defaut(),
        "pret": etat.pret,
        "explication": etat.explication(),
        "prerequis": {
            "agent_installe": etat.agent_installe,
            "backend_joignable": etat.backend_joignable,
            "mcp_declare": etat.mcp_declare,
        },
        "sessions_ouvertes": sessions.sessions_ouvertes(),
    }


@router.get("/system/puissance")
async def system_puissance() -> dict:
    """La puissance électrique mesurée, composant par composant
    (`runtime/resources/puissance.py`) : jamais un total inventé."""
    from backend.runtime.resources.puissance import mesurer

    return await asyncio.to_thread(mesurer)


@router.get("/system/models")
async def system_models() -> dict:
    """Return configured model roles crossed with live Ollama residency."""
    config = load_models_config()
    snapshot = await get_gpu_monitor().snapshot()
    loaded = {m.get("name", "") for m in snapshot.loaded_models}
    modeles_ollama = await _modeles_ollama()
    installes = None if modeles_ollama is None else {m.get("name", "") for m in modeles_ollama}

    def _is_loaded(tag: str) -> bool:
        return tag in loaded or f"{tag}:latest" in loaded

    llamacpp_catalog = config.get("llamacpp") or {}
    # Le rôle embedding n'est pas dans la rotation llama.cpp : il vit dans
    # son propre processus CPU (hermes-os-embedding.service, G-46). Le
    # chercher dans le catalogue de la rotation l'a fait déclarer « pas
    # installé — une requête de ce rôle échouera » dans la vue Flotte,
    # pendant que le service répondait (trouvé au tour des vues, 2026-09-28).
    # Sa vérité est le service, interrogé — pas un catalogue.
    embedding_sert = await asyncio.to_thread(_service_embedding_repond)
    roles = []
    tags_catalogues = set()
    for name, spec in (config.get("roles") or {}).items():
        tag = spec.get("model", "")
        tags_catalogues.add(tag)
        roles.append(
            {
                "role": name,
                "model": tag,
                "tier": spec.get("tier", ""),
                "vram_gb": spec.get("vram_gb"),
                "always_loaded": bool(spec.get("always_loaded")),
                "loaded": embedding_sert if name == "embedding" else _is_loaded(tag),
                # Un service à part tourne sur le processeur : il ne se décharge pas de la carte (l'écran le proposait).
                "processeur": bool(spec.get("resident_service")),
                "installe": (embedding_sert if name == "embedding"
                             else None if installes is None else _est_installe(tag, installes)),
                "description": (spec.get("description") or "").strip(),
                "benchmarked": True,
                # 2026-09-26 llama.cpp chantier §12 : les niveaux d'effort
                # que ce modèle accepte réellement (config/models.yaml,
                # `llamacpp: <tag>.reasoning_efforts`) — `None` (pas `[]`)
                # quand ce n'est pas déclaré, pour que le Model Picker sache
                # distinguer "aucun effort réglable" de "jamais vérifié".
                "reasoning_efforts": (llamacpp_catalog.get(tag) or {}).get("reasoning_efforts"),
                # Volet frontend (2026-09-26) : le budget n'est réglable que
                # si le rôle en déclare un par défaut — `None` distinct de
                # `0`, jamais une borne inventée. La borne réelle est le
                # propre num_ctx du rôle : un budget de raisonnement ne peut
                # pas dépasser la fenêtre qui doit aussi contenir le prompt
                # et la réponse.
                "reasoning_budget_tokens": spec.get("reasoning_budget_tokens"),
                "reasoning_budget_max": (
                    int(spec.get("num_ctx", 8192))
                    if spec.get("reasoning_budget_tokens") is not None else None
                ),
            }
        )

    for model in modeles_ollama or []:
        tag = model.get("name", "")
        if not tag or tag in tags_catalogues or tag.removesuffix(":latest") in tags_catalogues:
            continue
        if "completion" not in (model.get("capabilities") or []):
            continue
        roles.append(
            {
                "role": "",
                "model": tag,
                "tier": "",
                "vram_gb": None,
                "always_loaded": False,
                "loaded": _is_loaded(tag),
                "installe": True,
                "description": "Installé, hors catalogue — non benchmarké pour l'agentique.",
                "benchmarked": False,
                "reasoning_efforts": None,
                "reasoning_budget_tokens": None,
                "reasoning_budget_max": None,
            }
        )

    roles.sort(key=lambda r: (not r["always_loaded"], not r["loaded"], not r["benchmarked"], r["role"] or r["model"]))
    return {
        "models": _modeles_llamacpp(config, _is_loaded),
        "roles": roles,
        "loaded_count": len(loaded),
        "always_loaded_count": sum(1 for r in roles if r["always_loaded"]),
        "roles_sans_modele": sorted(r["role"] for r in roles if r["benchmarked"] and r["installe"] is False),
    }


@router.get("/system/model-runtime")
async def system_model_runtime(request: Request) -> dict:
    """Live local-model residency and resource-aware context policy."""
    return await _model_runtime_broker(request).status()


@router.get("/system/model-runtime/plan")
async def system_model_runtime_plan(
    request: Request,
    task_type: str,
    request_source: str = "frontend",
    requested_context: int | None = None,
    role: str | None = None,
) -> dict:
    """Explain which model/context Hermes would use for a task right now."""
    broker = _model_runtime_broker(request)
    live = await broker.status()
    loaded_models = [m["name"] for m in live["loaded_models"] if m.get("name")]
    resource_status = live.get("resource_manager") or {}
    gpu_status = resource_status.get("gpu") or {}
    available_vram_gb = None
    total = gpu_status.get("vram_total_bytes")
    free = gpu_status.get("vram_free_bytes")
    if isinstance(total, int) and total > 0 and isinstance(free, int) and free >= 0:
        available_vram_gb = free / (1024 ** 3)

    lease = broker.plan(
        task_type,
        request_source=request_source,
        loaded_models=loaded_models,
        available_vram_gb=available_vram_gb,
        requested_context=requested_context,
        role=role,
    )
    return lease.to_dict()


class ReflexionRequest(BaseModel):
    #: true/false fixe la réflexion du modèle ; null rend la main à la
    #: politique par type de tâche.
    active: bool | None = None


@router.post("/system/models/{tag}/reflexion")
async def system_model_reflexion(tag: str, body: ReflexionRequest) -> dict:
    """Active ou coupe la réflexion d'un modèle, partout et durablement
    (`backend/runtime/reflexion_par_modele.py`) — sans éditer de fichier.
    Refusé (422) sur un modèle dont le gabarit n'a pas d'interrupteur : le
    réglage n'y ferait rien."""
    from backend.runtime.llamacpp_catalog import list_catalog_tags
    from backend.runtime.reflexion_par_modele import (
        ReglageInvalideError, get_reflexion_par_modele,
    )

    if tag not in list_catalog_tags():
        raise HTTPException(404, f"{tag!r} n'est pas catalogué llama.cpp")
    try:
        actif = get_reflexion_par_modele().poser(tag, body.active)
    except ReglageInvalideError as exc:
        raise HTTPException(422, str(exc)) from exc
    return {"tag": tag, "reflexion": actif}


@router.get("/system/reglages-appris")
async def system_reglages_appris() -> dict:
    """§9.3 Lot D, item 21 : ce que la boucle diagnostic → banc a changé,
    les valeurs livrées, et les propositions ouvertes."""
    from backend.learning import boucle

    return boucle.etat()


@router.post("/system/reglages-appris/diagnostic")
async def system_reglages_appris_diagnostic() -> dict:
    """Une passe de diagnostic. Bloquante (Laya interrogée sur ~115
    messages, ~25 s) : hors de la boucle. Ne change rien — elle propose."""
    import asyncio

    from backend.learning import boucle

    return await asyncio.to_thread(boucle.diagnostiquer)


@router.post("/system/reglages-appris/{pid}/appliquer")
async def system_reglages_appris_appliquer(pid: str) -> dict:
    """Premier appel : `approbation_requise`, rien ne change. Après accord
    dans Gouvernance, le même appel applique et vérifie par le chemin réel."""
    import asyncio

    from backend.learning import boucle

    try:
        return await asyncio.to_thread(boucle.appliquer, pid)
    except boucle.PropositionRefusee as exc:
        raise HTTPException(409, str(exc)) from exc


@router.post("/system/reglages-appris/{pid}/retablir")
async def system_reglages_appris_retablir(pid: str) -> dict:
    from backend.learning import boucle

    try:
        return boucle.retablir(pid)
    except boucle.PropositionRefusee as exc:
        raise HTTPException(409, str(exc)) from exc


@router.get("/system/execution-leases")
async def system_execution_leases() -> dict:
    """§9.1 : les baux d'exécution — actifs, récents, refusés, et les
    chemins qui n'ont pas encore déclaré leur décision (`implicites`)."""
    from backend.runtime import relais_agent
    from backend.runtime.execution_lease import get_execution_scheduler

    # Le relais d'inférence de Hermes Agent : ses requêtes hors tour sont
    # des baux comme les autres, et ce qu'il a refusé se lit ici.
    return {**get_execution_scheduler().etat(), "relais_agent": relais_agent.etat()}


async def _appliquer_override_et_recharger(tag: str) -> dict:
    """Résout le profil de `tag` après override et, s'il est le processus
    llama-server résident et que rien ne le tient par bail, déclenche le
    vrai rechargement — partagé par chaque route d'override (KV, contexte,
    arguments) pour qu'aucune ne réécrive sa propre version de « §9.1 : ne
    jamais recharger un tag tenu par un bail vivant »."""
    from backend.runtime.llamacpp_catalog import LlamaCppCatalogError, resolve_profile
    from backend.runtime.llamacpp_server import (
        LlamaServerStartError, get_llamacpp_server_manager,
    )

    try:
        profile = resolve_profile(tag, None)
    except LlamaCppCatalogError as exc:
        raise HTTPException(409, str(exc)) from exc

    base = {
        "tag": tag, "ctk_applied": profile.ctk, "ctv_applied": profile.ctv,
        "context_applied": profile.context, "extra_args_applied": list(profile.extra_args),
    }

    manager = get_llamacpp_server_manager()
    resident = manager.current_profile
    is_resident = bool(resident and resident.tag == tag)
    if not is_resident:
        return {**base, "reload_triggered": False, "reloaded": False, "status": "en_attente"}

    # §9.1 : recharger le profil résident sous un bail vivant couperait
    # l'inférence qu'il porte. Le réglage est enregistré ; il s'appliquera
    # au prochain chargement, comme pour un modèle non résident.
    from backend.runtime.execution_lease import get_execution_scheduler

    tenants = get_execution_scheduler().tient(tag)
    if tenants:
        return {
            **base, "reload_triggered": False, "reloaded": False, "status": "en_attente",
            "raison": "tenu par " + ", ".join(b.source for b in tenants),
        }

    try:
        reloaded = await manager.ensure(profile)
    except LlamaServerStartError as exc:
        raise HTTPException(
            502, f"le rechargement llama-server a échoué : {exc}") from exc

    return {
        **base, "reload_triggered": True, "reloaded": reloaded,
        "status": "applique" if reloaded else "deja_applique",
    }


class KvOverrideRequest(BaseModel):
    ctk: str | None = None
    ctv: str | None = None


@router.get("/system/model-runtime/kv-capabilities/{tag}")
async def system_model_runtime_kv_capabilities(tag: str) -> dict:
    """Real, backend-authoritative KV cache capabilities for a llama.cpp
    catalogued tag — never a hardcoded frontend list (2026-09-26, llama.cpp
    chantier, volet frontend). `ctk_applied`/`ctv_applied` already reflect
    any override on top of `config/models.yaml`'s benchmarked default:
    `resolve_profile()` is the one function that merges the two, read here
    the same way `ModelLease`/`LlamaServerManager` read it — never a second
    computation of "what's currently applied"."""
    from backend.runtime.llamacpp_catalog import (
        LlamaCppCatalogError, list_catalog_tags, resolve_profile,
    )
    from backend.runtime.llamacpp_overrides import KV_CACHE_TYPES
    from backend.runtime.llamacpp_server import get_llamacpp_server_manager

    if tag not in list_catalog_tags():
        raise HTTPException(404, f"{tag!r} n'est pas catalogué llama.cpp")
    try:
        profile = resolve_profile(tag, None)
    except LlamaCppCatalogError as exc:
        raise HTTPException(409, str(exc)) from exc

    resident = get_llamacpp_server_manager().current_profile
    is_resident = bool(resident and resident.tag == tag)
    return {
        "tag": tag,
        "ctk_options": list(KV_CACHE_TYPES),
        "ctv_options": list(KV_CACHE_TYPES),
        "ctk_applied": profile.ctk,
        "ctv_applied": profile.ctv,
        "context_max": profile.context,
        "resident": is_resident,
        # Le profil résident peut différer de `profile` ci-dessus si un
        # override vient d'être posé mais pas encore rechargé — distinct de
        # "resident", qui ne dit que "ce tag est le processus en cours".
        "resident_matches": bool(
            is_resident and resident.ctk == profile.ctk and resident.ctv == profile.ctv
        ),
    }


@router.post("/system/model-runtime/kv-override/{tag}")
async def system_model_runtime_kv_override(tag: str, body: KvOverrideRequest) -> dict:
    """Set a KV cache override for `tag` and, when it is the currently
    resident llama.cpp process, trigger the real reload synchronously —
    this route never claims "applied" without either having reloaded or
    explaining that reload is pending on next load. Backend-authoritative:
    `ctk`/`ctv` are validated against `KV_CACHE_TYPES` before anything is
    persisted, and the frontend cannot inject a value outside it (422).
    """
    from backend.runtime.llamacpp_catalog import list_catalog_tags
    from backend.runtime.llamacpp_overrides import (
        OverrideInvalideError, get_override_store,
    )

    if tag not in list_catalog_tags():
        raise HTTPException(404, f"{tag!r} n'est pas catalogué llama.cpp")
    if body.ctk is None and body.ctv is None:
        raise HTTPException(400, "ctk ou ctv requis")

    try:
        get_override_store().set(tag, ctk=body.ctk, ctv=body.ctv)
    except OverrideInvalideError as exc:
        raise HTTPException(422, str(exc)) from exc

    return await _appliquer_override_et_recharger(tag)


class ContextOverrideRequest(BaseModel):
    num_ctx: int | None = None
    #: Rend la fenêtre au catalogue benchmarké plutôt que de la fixer.
    clear: bool = False


@router.post("/system/model-runtime/context-override/{tag}")
async def system_model_runtime_context_override(
    tag: str, body: ContextOverrideRequest,
) -> dict:
    """Pose une fenêtre de contexte fixe pour `tag`, bornée au plafond
    *natif* du GGUF (`context_native_ceiling`), pas au plafond mesuré sous
    le couple KV par défaut : changer `ctk`/`ctv` peut faire tenir un
    contexte au-delà de ce qu'un sweep antérieur a validé pour un autre
    couple (2026-10-10, demande de l'opérateur). Même garde-fou de bail
    que le KV override (`_appliquer_override_et_recharger`) — un contexte
    qui ne tient pas sous le couple KV réellement appliqué échoue au
    rechargement (502), jamais silencieusement."""
    from backend.runtime.llamacpp_catalog import context_native_ceiling, list_catalog_tags
    from backend.runtime.llamacpp_overrides import (
        OverrideInvalideError, get_override_store,
    )

    if tag not in list_catalog_tags():
        raise HTTPException(404, f"{tag!r} n'est pas catalogué llama.cpp")

    if body.clear:
        get_override_store().set(tag, clear_num_ctx=True)
        return await _appliquer_override_et_recharger(tag)

    if body.num_ctx is None:
        raise HTTPException(400, "num_ctx requis (ou clear: true)")
    plafond = context_native_ceiling(tag)
    if plafond is not None and body.num_ctx > plafond:
        raise HTTPException(
            422, f"num_ctx={body.num_ctx} dépasse le plafond natif de {tag!r} ({plafond})")
    try:
        get_override_store().set(tag, num_ctx=body.num_ctx)
    except OverrideInvalideError as exc:
        raise HTTPException(422, str(exc)) from exc

    return await _appliquer_override_et_recharger(tag)


class ArgsOverrideRequest(BaseModel):
    extra_args: list[str] | None = None
    #: Rend les arguments au catalogue benchmarké plutôt que de les fixer.
    clear: bool = False


@router.post("/system/model-runtime/args-override/{tag}")
async def system_model_runtime_args_override(tag: str, body: ArgsOverrideRequest) -> dict:
    """Remplace les `extra_args` de `tag` par une liste posée côté UI —
    l'échappatoire de `LlamaCppProfile.extra_args` (MTP, flags spécialisés),
    jamais un booléen "MTP: on/off" générique : une tête de décodage
    spéculatif dépend de ce que le GGUF porte réellement, pas d'un
    interrupteur. Un argument invalide pour ce GGUF fait échouer le
    rechargement (502, jamais un succès tu) plutôt que de dégrader
    silencieusement vers le CPU."""
    from backend.runtime.llamacpp_catalog import list_catalog_tags

    if tag not in list_catalog_tags():
        raise HTTPException(404, f"{tag!r} n'est pas catalogué llama.cpp")

    from backend.runtime.llamacpp_overrides import get_override_store

    if body.clear:
        get_override_store().set(tag, clear_extra_args=True)
    else:
        if body.extra_args is None:
            raise HTTPException(400, "extra_args requis (ou clear: true)")
        get_override_store().set(tag, extra_args=tuple(str(a) for a in body.extra_args))

    return await _appliquer_override_et_recharger(tag)


class LabelRequest(BaseModel):
    #: Chaîne vide ou absente = retire l'alias, le tag technique s'affiche.
    label: str | None = None


@router.post("/system/model-runtime/label/{tag}")
async def system_model_runtime_label(tag: str, body: LabelRequest) -> dict:
    """Un alias d'affichage cosmétique, jamais un renommage du tag : le
    tag reste la clé dans `config/models.yaml`, les rôles, la base des
    benchmarks et les deux fichiers d'overrides — les toucher sans
    migration atomique casserait l'un des deux (voir l'enquête du
    2026-10-09). Aucun rechargement n'est déclenché : rien de ce que
    llama-server sert ne change."""
    from backend.runtime.llamacpp_catalog import list_catalog_tags
    from backend.runtime.llamacpp_overrides import get_override_store

    if tag not in list_catalog_tags():
        raise HTTPException(404, f"{tag!r} n'est pas catalogué llama.cpp")

    label = (body.label or "").strip() or None
    if label is None:
        get_override_store().set(tag, clear_label=True)
    else:
        get_override_store().set(tag, label=label)
    return {"tag": tag, "label": label}


@router.get("/system/roles")
async def system_roles() -> dict:
    """L'assignation modèle↔rôle effective (override appliqué) à côté du
    `model` par défaut que `config/models.yaml` déclare — pour que l'onglet
    Personnalisation affiche « hérité » contre « changé par l'opérateur »
    sans le deviner depuis une seule valeur."""
    from backend.core.config import roles_du_catalogue
    from backend.runtime.llamacpp_catalog import tags_sur_le_disque
    from backend.runtime.role_overrides import get_role_override_store, proposable

    config = load_models_config()
    catalogue = config.get("llamacpp") or {}
    roles_defaut = roles_du_catalogue()
    overrides = get_role_override_store().all()
    # Les fichiers présents, pas l'étiquette du dépôt : le Qwen4 de Windows était proposé ici, sans fichier (2026-12-27).
    disponibles = await asyncio.to_thread(tags_sur_le_disque)
    out = []
    for role, spec in (config.get("roles") or {}).items():
        defaut = roles_defaut.get(role) or {}
        out.append({
            "role": role,
            "tier": spec.get("tier"),
            "description": (spec.get("description") or "").strip(),
            "model": spec.get("model"),
            "model_defaut": defaut.get("model"),
            "override": role in overrides,
            "num_ctx": spec.get("num_ctx"),
            "reasoning_effort": spec.get("reasoning_effort"),
            # Ce que l'éditeur peut proposer, plutôt que de laisser
            # l'opérateur découvrir un refus 422 après coup.
            "reassignable": not defaut.get("resident_service"),
            "candidats": [tag for tag in disponibles
                          if proposable(role, defaut, tag, catalogue.get(tag) or {})],
        })
    return {"roles": out, "historique": get_role_override_store().historique()[:60]}


class RoleAssignmentRequest(BaseModel):
    model: str


class ModeleUniqueRequest(BaseModel):
    modele: str = ""


@router.get("/system/modele-unique")
async def lire_modele_unique() -> dict:
    from backend.runtime import modele_unique

    return await asyncio.to_thread(modele_unique.vue)


@router.post("/system/modele-unique")
async def regler_modele_unique(demande: ModeleUniqueRequest) -> dict:
    """Le même modèle pour le chat, les missions et l'Atelier ; vide pour revenir aux choix par rôle."""
    from backend.runtime import modele_unique

    try:
        await asyncio.to_thread(modele_unique.regler, demande.modele.strip())
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return await asyncio.to_thread(modele_unique.vue)


@router.post("/system/roles/{role}")
async def system_role_assign(role: str, body: RoleAssignmentRequest) -> dict:
    """Affecte un tag llama.cpp disponible à `role` — un override posé
    au-dessus de `config/models.yaml`, jamais une réécriture du fichier
    (même principe que les overrides KV/contexte). Vaut tout de suite pour
    l'assistant, les missions et l'autonome : `load_models_config()` relit
    les réassignations à chaque accès à `roles` (`_ConfigModeles`)."""
    from backend.runtime.role_overrides import RoleIncompatibleError, RoleInconnuError, assigner

    try:
        assigner(role, body.model)
    except RoleInconnuError as exc:
        raise HTTPException(404, str(exc.args[0])) from exc
    except RoleIncompatibleError as exc:
        raise HTTPException(422, str(exc)) from exc
    return {"role": role, "model": body.model}


@router.delete("/system/roles/{role}")
async def system_role_unassign(role: str) -> dict:
    """Retire l'override : `role` revient au `model` que `config/models.yaml`
    déclare, tout de suite."""
    from backend.runtime.role_overrides import retablir

    efface = retablir(role)
    return {"role": role, "efface": efface}


def _modeles_llamacpp(config: dict, is_loaded) -> list[dict]:
    """One entry per llama.cpp model whose GGUF is on this disk — what the
    Model Picker can actually force (2026-09-26).

    The role list above answered "which roles exist", and marked a model
    installed from the backends' tag listing. It offered two models that
    were not on this machine (muse-glimmer, qwen3.6-35b) and hid three
    that were (catalogued tags with no role). A model is listed here only
    if its GGUF exists, with what it really accepts: window and VRAM as
    measured, KV as applied (override included), reasoning as its own
    template allows (see backend/tests/test_capacites_des_gabarits.py)."""
    from backend.runtime.llamacpp_catalog import (
        LlamaCppCatalogError, context_native_ceiling, resolve_profile)

    roles_par_tag: dict[str, list[str]] = {}
    for name, spec in (config.get("roles") or {}).items():
        roles_par_tag.setdefault(spec.get("model", ""), []).append(name)

    from backend.model_intelligence.agentic_probe import measured_success_for
    from backend.runtime.llamacpp_overrides import get_override_store
    from backend.runtime.reflexion_par_modele import reflexion_de

    out = []
    for tag, entry in (config.get("llamacpp") or {}).items():
        if entry.get("available") is False:
            continue
        try:
            profile = resolve_profile(tag, None)
        except LlamaCppCatalogError:
            continue  # GGUF absent from this machine
        thinking = entry.get("thinking_control") or "none"
        context_max = int(entry.get("context_max") or entry.get("context") or 0)
        override = get_override_store().get(tag)
        out.append({
            "tag": tag,
            "gguf": entry.get("gguf"),
            "roles": sorted(roles_par_tag.get(tag, [])),
            # Se sert-il des outils ? Mesuré sur ce fichier-ci (`agentic_probe`), `None` : jamais essayé.
            "outils": measured_success_for(tag),
            "loaded": is_loaded(tag),
            "context_max": context_max,
            # Le plafond que la route acceptera, pas le champ brut du GGUF.
            "context_native": context_native_ceiling(tag),
            "vram_gb": entry.get("vram_gb"),
            "vision": bool(entry.get("mmproj") or entry.get("images")),
            # Un modèle à usage propre (documents, Jarvis) ne se propose pas pour les rôles des autres.
            "reserve_a": entry.get("reserve_a"),
            "kv_default": {"ctk": entry.get("ctk", "f16"), "ctv": entry.get("ctv", "f16")},
            "kv_applied": {"ctk": profile.ctk, "ctv": profile.ctv},
            "thinking_control": thinking,
            "reasoning_efforts": entry.get("reasoning_efforts"),
            # A budget bounds a reasoning trace, so only where one exists;
            # the window has to hold prompt and answer too, never more.
            "reasoning_budget_max": context_max if thinking != "none" else None,
            # Le réglage durable de l'opérateur (2026-10-01) : true/false,
            # ou null = politique par type de tâche.
            "reflexion": reflexion_de(tag),
            "note": entry.get("note"),
            "vitesse": entry.get("vitesse"),
            # Onglet Personnalisation (2026-10-09) : ce qui est réellement
            # appliqué (profile.*, après override) à côté de ce que
            # l'opérateur a posé (override.*, pour pré-remplir les champs
            # d'édition sans deviner depuis le résultat).
            "num_ctx_applied": profile.context,
            "num_ctx_override": override.num_ctx if override else None,
            "extra_args_default": list(entry.get("extra_args") or []),
            "extra_args_applied": list(profile.extra_args),
            "extra_args_override": (
                list(override.extra_args) if override and override.extra_args is not None else None
            ),
            "label": override.label if override else None,
        })
    out.sort(key=lambda m: (not m["loaded"], not m["roles"], m["tag"]))
    return out


def _service_embedding_repond() -> bool:
    from backend.core.config import get_settings
    from backend.embeddings.client import EmbeddingClient

    settings = get_settings()
    return EmbeddingClient(
        f"http://{settings.embedding_service_host}:{settings.embedding_service_port}"
    ).disponible()


def _est_installe(tag: str, installes: set) -> bool:
    return tag in installes or f"{tag}:latest" in installes


async def _modeles_ollama() -> list[dict] | None:
    """Malgré son nom historique, interroge maintenant les deux backends
    locaux (llama.cpp primaire, Ollama en repli — voir
    build_inference_client) : un rôle peut pointer sur un tag de l'un ou
    l'autre catalogue."""
    from backend.connectors.inference_client import build_inference_client
    from backend.core.config import get_settings

    client = build_inference_client(get_settings(), timeout=10.0)
    try:
        return await client.list_local_models()
    except Exception:
        return None
    finally:
        try:
            await client.aclose()
        except Exception:
            pass


@router.get("/system/integrations/omarchy/health")
def system_omarchy_health() -> dict:
    """L'état Omarchy *vivant*, avec le statut du runtime.

    2026-09-27 : cette route servait l'instantané pris au démarrage, sans
    le champ `runtime` que le frontend valide (OmarchyHealthSchema) — la
    vue System › Omarchy affichait « Invalid response shape » en
    permanence. La version complète existait dans le routeur Omarchy
    (`/omarchy/health`), exclue du montage pour éviter un doublon."""
    from backend.integrations.omarchy.http import _health_payload

    return _health_payload()


@router.get("/system/integrations/omarchy/capabilities")
def system_omarchy_capabilities() -> dict:
    return {"capabilities": list(capability_manifest())}


@router.get("/system/disks")
def system_disks() -> dict:
    """Les disques physiques et leur occupation mesurée — celle d'une
    partition non montée reste inconnue, jamais estimée (Cockpit,
    2026-09-27)."""
    from backend.monitoring.disques import lister_disques

    return {"disques": lister_disques()}


@router.get("/system/specialized-model-capabilities")
def system_specialized_model_capabilities() -> dict:
    """STT/TTS/vision/embedding/OCR/reranker/VAD/wakeword — measured, not
    declared (HOS-2026-09-26, mega-prompt §4). Distinct from
    `/system/integrations/omarchy/capabilities`, which reports Omarchy CLI
    tool availability, not model capabilities."""
    from backend.capabilities.registry import capability_report

    return {"capabilities": {k: v.to_dict() for k, v in capability_report().items()}}


@router.post("/system/integrations/obsidian/import")
def system_obsidian_import(request: Request) -> dict:
    """Adapter, never a source of truth (PR #10g) — reflects a configured
    vault's notes into the same KnowledgeGraph `/memory/graph` already
    serves, and returns 409 rather than guessing when OBSIDIAN_VAULT_PATH
    is unset (most installs have no vault configured)."""
    from backend.integrations.obsidian.importer import (
        ObsidianVaultNotConfiguredError, import_vault, vault_path,
    )

    vault = vault_path()
    if vault is None:
        raise HTTPException(409, "OBSIDIAN_VAULT_PATH is not configured")

    memory_manager = request.app.state.container.get("memory_manager")
    from backend.core.agent_registry import get_agent_registry

    echo = get_agent_registry().get("echo")
    try:
        summary = import_vault(
            vault, memory_manager.graph,
            indexer=lambda doc_id, texte, meta: echo.index_document(doc_id, texte, meta),
            synchro=echo.synchro, supprimer=echo.supprimer_document)
    except ObsidianVaultNotConfiguredError as exc:
        raise HTTPException(409, str(exc)) from exc
    return {
        "notes_imported": summary.notes_imported,
        "links_resolved": summary.links_resolved,
        "links_unresolved": summary.links_unresolved,
        "notes_indexed": summary.notes_indexed,
        "notes_not_indexed": summary.notes_not_indexed,
        "notes_unchanged": summary.notes_unchanged,
        "notes_removed": summary.notes_removed,
        "interrupted": summary.interrupted,
    }


@router.post("/system/runtime-services/all/{action}")
async def system_runtime_services_action_all(action: ServiceAction) -> dict:
    """Apply one lifecycle action to the complete fixed service stack."""
    results = await _SERVICE_CONTROLLER.action_all(action)
    return {
        "ok": all(result.ok for result in results),
        "action": action.value,
        "services": [result.to_dict() for result in results],
    }


@router.get("/system/runtime-services")
async def system_runtime_services() -> dict:
    states = await _SERVICE_CONTROLLER.status_all()
    return {"services": [state.to_dict() for state in states]}


@router.post("/system/runtime-services/{service_id}/{action}")
async def system_runtime_service_action(service_id: ServiceId, action: ServiceAction) -> dict:
    result = await _SERVICE_CONTROLLER.action(service_id, action)
    return {"ok": result.ok, "service": result.to_dict()}


@router.get("/system/diagnostic-mission")
async def system_diagnostic_mission(projet: str = "") -> dict:
    """Avant une mission : la machine peut-elle la porter ? Lecture seule —
    aucune sonde n'installe, ne démarre ni ne modifie rien
    (`backend/mission/diagnostic.py`)."""
    from backend.mission.diagnostic import diagnostiquer

    return await asyncio.to_thread(diagnostiquer, projet)


# ── Commandes de Hermes Agent exposées par Hermes OS (services/outils_agent.py) ──


class ArretUrgence(BaseModel):
    engager: bool
    raison: str = ""


@router.get("/system/agent/sauvegarde")
async def agent_sauvegarde_etat() -> dict:
    from backend.services import outils_agent

    return {"derniere": outils_agent.derniere_sauvegarde(), "due": outils_agent.sauvegarde_due()}


@router.post("/system/agent/sauvegarde")
async def agent_sauvegarde(rapide: bool = False) -> dict:
    """`hermes backup` (zip de `~/.hermes` hors code). Le zip est vérifié sur le disque."""
    from backend.services import outils_agent

    return await asyncio.to_thread(outils_agent.sauvegarder, rapide=rapide)


@router.get("/system/agent/echecs-outils")
async def agent_echecs_outils(jours: int = 7) -> dict:
    """Quels outils l'agent rate, avec quel modèle. Sa base est lue, jamais écrite."""
    from backend.services import echecs_outils

    return await asyncio.to_thread(echecs_outils.tableau, jours)


@router.get("/system/agent/depart")
async def agent_depart() -> dict:
    """Ce que le modèle lit avant le premier mot de l'opérateur : des titres et des tailles, jamais le texte."""
    from backend.skills import competences_chat

    return await asyncio.to_thread(competences_chat.bilan)


class CompetencesARanger(BaseModel):
    noms: list[str] = Field(min_length=1, max_length=200)
    rangee: bool


@router.post("/system/agent/depart/competences")
async def agent_ranger_competences(payload: CompetencesARanger) -> dict:
    """Pour le chat seulement, à la prochaine conversation. Réversible."""
    from backend.skills import competences_chat

    return {"rangees": await asyncio.to_thread(competences_chat.ranger, payload.noms, payload.rangee)}


@router.post("/system/agent/audit-securite")
async def agent_audit_securite() -> dict:
    """`hermes security audit` : contacte osv.dev. À la demande seulement."""
    from backend.services import outils_agent

    return await asyncio.to_thread(outils_agent.audit_securite)


@router.get("/system/agent/arret-urgence")
async def agent_arret_urgence_etat() -> dict:
    from backend.services import outils_agent

    return outils_agent.etat_arret_urgence()


@router.post("/system/agent/arret-urgence")
async def agent_arret_urgence(corps: ArretUrgence) -> dict:
    """`hermes pause` / `resume` : retient les nouveaux travaux de l'agent (cron, nouveaux tours)."""
    from backend.services import outils_agent

    return await asyncio.to_thread(outils_agent.arret_urgence, corps.engager, corps.raison)


@router.get("/system/agent/approbations-suggerees")
async def agent_approbations_suggerees() -> dict:
    """`hermes approvals suggest` : lecture seule, rien n'est appliqué."""
    from backend.services import outils_agent

    return await asyncio.to_thread(outils_agent.suggestions_approbations)


@router.get("/system/agent/recette-projet")
async def agent_recette_projet(chemin: str) -> dict:
    """`hermes verify --detect-only` : comment un projet se construit, se teste et se lance."""
    from backend.services import outils_agent

    return await asyncio.to_thread(outils_agent.recette_projet, chemin)
