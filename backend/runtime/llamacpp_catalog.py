"""Resolves a Hermes OS model tag to a concrete llama-server profile.

Reads the additive `llamacpp:` top-level key in `config/models.yaml` —
deliberately a sibling of `roles:`, not a merge into it. `roles:` is
`backend/core/router.py`'s schema, exercised by its own tests; adding
llama.cpp-specific fields (gguf filename, KV cache types, measured context
ceiling) inside each role entry would have risked those tests and that
parser for no reason a separate key doesn't already solve.

Every `context`/`ctk`/`ctv` value in that section is a number from
`experiments/kv-cache-q8-hip-fix/` (real `llama-bench` runs on this RX
6800, zero CPU offload, `-r 3`), not a vendor claim — see that
experiment's `RAPPORT.md` and `results/raw.csv`.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from backend.core.config import get_settings, load_models_config


@dataclass(frozen=True)
class LlamaCppProfile:
    """One (model, KV types, context) combination llama-server can be
    asked to serve. Equality matters: `LlamaServerManager.ensure()` reloads
    only when the requested profile differs from the running one."""

    tag: str
    model_path: str
    ctk: str
    ctv: str
    context: int
    mmproj_path: str | None = None
    #: -1 : llama.cpp répartit lui-même les couches entre la carte et la RAM (`placement: auto`).
    gpu_layers: int = 999
    device: str = "ROCm0"
    flash_attn: str = "on"
    # G-46 (2/2), 2026-09-27: reranker (`--reranking`, batch flags measured
    # in experiments/specialises-cpu-vs-gpu/bench.py) and OCR need flags no
    # other role has ever needed. A named field per flag would grow forever
    # — this is the one escape hatch, catalog-driven like everything else
    # here, not a place to invent generic passthrough for its own sake.
    extra_args: tuple[str, ...] = ()
    # Slots simultanés de ce processus. `context` reste la fenêtre **d'un** slot : c'est elle qu'un bail, le routeur
    # et l'agent connaissent ; le pool (`context * slots`) n'existe que dans `LlamaServerManager`.
    slots: int = 1
    #: Pool KV commun, si les slots ne le remplissent pas tous ensemble. 0 : `slots × fenêtre`.
    pool: int = 0
    #: Script qui sert ce modèle à la place de `llama-server`, appelé `lanceur PORT FENETRE` (2026-11-12). Les fichiers
    #: Gyro de Qwen3.8-Flash-Next ne se chargent dans aucun llama.cpp officiel ; le moteur Strata les sert à 33 tok/s là où
    #: le fork qui les lit en donne 7. Le lanceur doit répondre comme llama-server sur `/health` et `/v1`, et s'arrêter sur
    #: SIGTERM : tout le reste (bail, admission, relais) reste celui de n'importe quel profil.
    lanceur: str | None = None
    #: Modèle accélérateur livré dans un fichier à part (`brouillon:` au catalogue, 2026-12-24) : le DFlash de Muse Glimmer.
    #: Un champ plutôt qu'un chemin dans `extra_args` : le tri du disque doit savoir que ce fichier sert, et à qui.
    brouillon_path: str | None = None
    #: Lots de plus de N jetons lus par rocBLAS (`lecture_gemm:`, correctif `packaging/omarchy/llama-lecture-gemm.patch`).
    #: Par modèle : rapide sur un dense de 3 bits ou moins, mais il faut 0,5 Gio de carte pour déplier les matrices.
    lecture_gemm: int | None = None
    #: Ce lanceur sait enregistrer et reprendre un contexte (`slots_disque:`, Strata 0.2.41 et Qwen4, 2026-12-26). Il reçoit
    #: alors le dossier par `HERMES_SLOTS_DISQUE`.
    slots_disque: bool = False


#: Les réglages d'échantillonnage du catalogue (`sampling:`) et le drapeau llama-server qui les porte.
_DRAPEAUX_ECHANTILLONNAGE = {
    "temperature": "--temp", "top_p": "--top-p", "top_k": "--top-k", "min_p": "--min-p",
    "repeat_penalty": "--repeat-penalty", "presence_penalty": "--presence-penalty",
}


def drapeaux_echantillonnage(sampling: dict | None, deja: tuple[str, ...] = ()) -> tuple[str, ...]:
    """Les valeurs d'échantillonnage de l'éditeur, en drapeaux de `llama-server`.

    Ce sont les **défauts du serveur** : une requête qui porte son propre `temperature`/`top_p` (une mission,
    un banc qui mesure à 0) l'emporte, ce que llama-server garantit. Sans cela, Hermes Agent — dont les requêtes
    `/v1` n'en portent aucune — tombait sur les défauts génériques de llama.cpp (0,8 / 40 / 0,95 / min_p 0,05),
    ou sur ceux du GGUF quand il en embarque. Un drapeau déjà présent dans `extra_args` (réglage explicite de
    l'opérateur) n'est jamais doublé. Une clé inconnue est ignorée : le catalogue ne doit pas empêcher de servir."""
    sorties: list[str] = []
    for cle, drapeau in _DRAPEAUX_ECHANTILLONNAGE.items():
        if (sampling or {}).get(cle) is None or drapeau in deja:
            continue
        sorties += [drapeau, str(sampling[cle])]
    return tuple(sorties)


class LlamaCppCatalogError(RuntimeError):
    """The requested tag has no usable llama.cpp catalog entry."""


#: Le moteur Strata en service : un lien vers le dossier de sa version, que la mise à jour déplace.
STRATA_ACTIF = Path.home() / ".local/share/hermes-os-strata/actif"
#: Ces lanceurs suivent d'abord leur propre lien quand il existe : une version peut servir Mistral et une autre ces modèles-là.
_LIENS_A_PART = {"strata-swift-heretic.sh": "actif-swift-heretic"}


def moteur_strata(lanceur: str) -> str:
    """Le dossier de la version de Strata qui sert ce lanceur, liens suivis : le même choix que le script."""
    lien = _LIENS_A_PART.get(Path(lanceur).name)
    a_part = STRATA_ACTIF.with_name(lien) if lien else STRATA_ACTIF
    return os.path.realpath(a_part if a_part.exists() else STRATA_ACTIF)


#: Un gabarit corrigé, à la place de celui du GGUF, quand celui-ci refuse ce que l'agent envoie à tous ses modèles.
GABARITS = Path(__file__).resolve().parents[2] / "config" / "gabarits"


def _lanceur(tag: str, entry: dict) -> str | None:
    """Le chemin absolu du lanceur d'une entrée, relatif au dépôt s'il ne l'est pas. Un lanceur absent est une erreur de
    catalogue au moment de servir, pas un repli silencieux sur llama-server, qui ne saurait pas lire le fichier."""
    if not entry.get("lanceur"):
        return None
    chemin = Path(str(entry["lanceur"])).expanduser()
    if not chemin.is_absolute():
        chemin = GABARITS.parents[1] / chemin
    if not chemin.is_file():
        raise LlamaCppCatalogError(f"{tag}: lanceur absent : {chemin}")
    return str(chemin)


def _catalog() -> dict:
    return (load_models_config() or {}).get("llamacpp", {}) or {}


def list_catalog_tags() -> list[str]:
    """Tags with a real, present-on-disk GGUF — what a caller may actually
    request. Entries marked `available: false` (GGUF not downloaded on
    this machine) are excluded rather than silently offered."""
    return sorted(tag for tag, entry in _catalog().items() if entry.get("available", True))


def tags_sur_le_disque() -> list[str]:
    """Les tags dont les fichiers sont vraiment là. `list_catalog_tags` lit une étiquette du dépôt, vraie sur la machine qui l'a
    écrite : sur un PC neuf, l'installation croyait chaque modèle présent et ne téléchargeait rien (Windows, 2026-12-27)."""
    dossier = get_settings().llamacpp_gguf_dir
    la = []
    for tag in list_catalog_tags():
        entry = _catalog()[tag]
        racine = Path(entry.get("gguf_dir") or dossier).expanduser()
        if entry.get("gguf") and all((racine / entry[c]).exists() for c in ("gguf", "mmproj", "brouillon") if entry.get(c)):
            la.append(tag)
    return la


def _plafond(entry: dict) -> int:
    return int(entry.get("context_max", entry["context"]))


def _plafond_natif(entry: dict) -> int:
    # Jamais sous le plafond mesuré : lfm2.5-8b déclare 128000 dans son GGUF
    # et sert 131072 depuis le sweep — borner au natif aurait rogné une
    # fenêtre que la machine tient déjà.
    natif = entry.get("context_native")
    return max(int(natif), _plafond(entry)) if natif else _plafond(entry)


def _fenetre_posee(tag: str, entry: dict) -> int | None:
    """La fenêtre que l'opérateur a fixée pour `tag`, bornée comme
    `resolve_profile` la borne — ou None s'il n'en a pas fixé."""
    from backend.runtime.llamacpp_overrides import get_override_store

    override = get_override_store().get(tag)
    if override is None or not override.num_ctx:
        return None
    return max(2048, min(int(override.num_ctx), _plafond_natif(entry)))


def context_ceiling(tag: str) -> int | None:
    """The largest context `resolve_profile` would serve `tag` at, or None
    when the tag has no llama.cpp entry — "not this catalog's model to
    answer for", never 0. Read from the same field `resolve_profile`
    clamps against, so a routing decision and the served profile cannot
    disagree on what fits (smoke test 2026-10-07: see
    `backend/runtime/capacite_contexte.py`). A window the operator fixed
    is the one `resolve_profile` serves whatever the caller asks, so it is
    also the ceiling here — a router believing in more would send a
    request the served profile cannot hold."""
    entry = _catalog().get(tag)
    if entry is None:
        return None
    return _fenetre_posee(tag, entry) or _plafond(entry)


def context_native_ceiling(tag: str) -> int | None:
    """Le `context_length` natif du GGUF (`gguf_dump.py`, métadonnées
    `<arch>.context_length`) — ce que l'architecture porte, pas ce qu'un
    sweep KV a montré tenir sous un couple `ctk`/`ctv` précis. Pour
    l'éditeur de contexte de l'onglet Personnalisation (2026-10-10) : un
    opérateur qui quantifie son cache KV peut dépasser `context_ceiling`
    (mesuré sous f16/f16 ou tel autre couple par défaut) sans dépasser ce
    que le modèle sait réellement servir — le relier à l'ancien plafond
    aurait refusé un réglage valide. Replie sur `context_max` pour un tag
    qui n'a pas encore ce champ : jamais plus permissif que ce que le
    catalogue déclare tant que personne n'a lu le natif."""
    entry = _catalog().get(tag)
    if entry is None:
        return None
    return _plafond_natif(entry)


def agent_context(tag: str) -> int | None:
    """The context to serve `tag` at when Hermes Agent drives it, when the
    catalog names one (`contexte_agent:`) — an operator decision per model,
    never a global rule: serving every model at its ceiling would grow the
    KV cache of the heavy ones past what admission can hold."""
    entry = _catalog().get(tag) or {}
    if entry:
        posee = _fenetre_posee(tag, entry)
        if posee:
            return posee
    valeur = entry.get("contexte_agent")
    return int(valeur) if valeur else None


def is_catalogued_unavailable(tag: str) -> bool:
    """True only for a tag the catalog names *and* marks `available: false`."""
    entry = _catalog().get(tag)
    return entry is not None and entry.get("available") is False


def resolve_profile(tag: str, num_ctx: int | None, *, fenetre_de_banc: bool = False) -> LlamaCppProfile:
    """Raises LlamaCppCatalogError rather than guessing — an unknown tag or
    a missing GGUF must fail the request, not silently serve something
    else (same principle as `vram_physique.py`'s `None` vs `0`).

    Un modèle est toujours chargé à la fenêtre maximale de son tag (`context_max`), quelle que soit
    celle que l'appelant demande (décision de l'opérateur, 2026-10-22). Rejeu fact_5fc1b42e3c38 :
    Saluki, tag 128k, chargé à 65 536 d'après une estimation de la tâche ; deux revues ont débordé
    la fenêtre en 7 messages et la compaction n'avait rien à résumer. Une fenêtre estimée finit
    toujours par être trop petite pour quelqu'un, et deux fenêtres pour un même tag sont deux
    profils, donc une bascule refusée sous bail. Seuls les bancs (`fenetre_de_banc`) mesurent une
    fenêtre précise ; une fenêtre posée par l'opérateur (override) l'emporte sur tout."""
    entry = _catalog().get(tag)
    if entry is None:
        raise LlamaCppCatalogError(
            f"{tag!r} has no llamacpp: entry in config/models.yaml. "
            f"Known tags: {list_catalog_tags()}"
        )
    if entry.get("available") is False:
        raise LlamaCppCatalogError(
            f"{tag!r} is catalogued but unavailable: "
            f"{entry.get('reason', 'no reason recorded')}"
        )

    # `~` admis : un pack Strata vit hors du dossier des GGUF (Inkling SQ-15, 2026-11-27).
    gguf_dir = Path(entry.get("gguf_dir") or get_settings().llamacpp_gguf_dir).expanduser()
    model_path = gguf_dir / entry["gguf"]
    if not model_path.exists():
        raise LlamaCppCatalogError(f"{tag!r}: GGUF not found at {model_path}")

    mmproj = entry.get("mmproj")
    mmproj_path = str(gguf_dir / mmproj) if mmproj else None
    brouillon = entry.get("brouillon")
    if brouillon and not (gguf_dir / brouillon).exists():
        raise LlamaCppCatalogError(f"{tag!r}: draft GGUF not found at {gguf_dir / brouillon}")

    ctk = str(entry.get("ctk", "f16"))
    ctv = str(entry.get("ctv", "f16"))
    extra_args = tuple(str(a) for a in entry.get("extra_args", []))
    if entry.get("gabarit"):
        extra_args += ("--chat-template-file", str(GABARITS / entry["gabarit"]))
    # Volet frontend (2026-09-26, étendu 2026-10-09 à num_ctx/extra_args) :
    # un override utilisateur (Runtime Center / onglet Personnalisation) se
    # pose au-dessus du catalogue benchmarké, jamais à sa place — c'est le
    # seul endroit qui l'applique, pour que `ModelLease`/`LlamaServerManager`
    # et l'affichage ne puissent jamais diverger sur ce qui sert réellement.
    #
    # La fenêtre posée par l'opérateur l'emporte sur celle que demande
    # l'appelant (2026-10-14). L'inverse valait jusque-là, et tous les
    # chemins réels passent un `num_ctx` — le broker celui du rôle, le
    # client llama.cpp son défaut, `servir()` celui du bail : l'override
    # ne s'appliquait donc qu'aux benchmarks, jamais à l'assistant, aux
    # missions ni à l'autonome. Il est borné au contexte natif du GGUF et
    # non au plafond mesuré — c'est l'opérateur qui a changé le couple KV
    # sous lequel ce plafond avait été mesuré. Une fenêtre qui ne tient pas
    # échoue au chargement, jamais en silence.
    from backend.runtime.llamacpp_overrides import get_override_store

    override = get_override_store().get(tag)
    if override is not None:
        ctk = override.ctk or ctk
        ctv = override.ctv or ctv
        if override.extra_args is not None:
            extra_args = override.extra_args

    extra_args += drapeaux_echantillonnage(entry.get("sampling"), extra_args)

    if override is not None and override.num_ctx:
        context = max(2048, min(int(override.num_ctx), _plafond_natif(entry)))
    elif num_ctx and fenetre_de_banc:
        context = max(2048, min(int(num_ctx), _plafond(entry)))
    else:
        context = _plafond(entry)

    appareil = str(entry.get("device") or getattr(get_settings(), "llamacpp_device", "") or "ROCm0")
    return LlamaCppProfile(
        tag=tag,
        model_path=str(model_path),
        ctk=ctk,
        ctv=ctv,
        context=context,
        mmproj_path=mmproj_path,
        # Sans appareil, demander des couches sur la carte n'a pas de sens.
        gpu_layers=0 if appareil == "none" else -1 if entry.get("placement") == "auto" else int(entry.get("gpu_layers", 999)),
        device=appareil,
        flash_attn=str(entry.get("flash_attn", "on")),
        extra_args=extra_args,
        slots=max(1, int(entry.get("slots", 1))),
        pool=int(entry.get("pool") or 0),
        lanceur=_lanceur(tag, entry),
        slots_disque=entry.get("slots_disque") is True,
        brouillon_path=str(gguf_dir / brouillon) if brouillon else None,
        lecture_gemm=int(entry["lecture_gemm"]) if entry.get("lecture_gemm") else None,
    )
