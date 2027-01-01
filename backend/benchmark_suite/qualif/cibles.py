"""Les modèles qualifiables de cette machine, et leur type.

Le type vient de ce que le runtime **sert**, jamais du nom : un projecteur
vision (`mmproj`) fait un modèle vision, `--reranking` un reranker, le
rôle `ocr` du catalogue un OCR. Un classifieur natif (GLiNER2) est trouvé
sur le disque, pas déclaré.
"""
from __future__ import annotations

from typing import Any, Optional

from backend.benchmark_suite.qualif.modele import ModeleCible, TypeModele

#: Rôles de config/models.yaml dont le modèle n'est pas un génératif
#: conversationnel — leur type se lit sur l'affectation, faute de mieux
#: dans le catalogue llama.cpp.
_ROLES_SPECIAUX = {"ocr": TypeModele.OCR, "reranker": TypeModele.RERANKER,
                   "embedding": TypeModele.EMBEDDING}


def type_llamacpp(tag: str, entree: dict[str, Any], roles: dict[str, Any]) -> TypeModele:
    for role, t in _ROLES_SPECIAUX.items():
        r = roles.get(role)
        if (r.get("model") if isinstance(r, dict) else r) == tag:
            return t
    args = [str(a) for a in (entree.get("extra_args") or [])]
    if "--reranking" in args:
        return TypeModele.RERANKER
    if "--embedding" in args or "--embeddings" in args:
        return TypeModele.EMBEDDING
    return TypeModele.GENERATIF_VISION if entree.get("mmproj") else TypeModele.GENERATIF


def modeles() -> list[ModeleCible]:
    from backend.benchmark_suite.qualif.executeurs import classifieurs_installes
    from backend.core.config import load_models_config

    cfg = load_models_config() or {}
    roles = cfg.get("roles") or {}
    sortie = []
    for tag, e in sorted((cfg.get("llamacpp") or {}).items()):
        if not e.get("available", True):
            continue
        sortie.append(ModeleCible(tag=tag, type=type_llamacpp(tag, e, roles), runtime={
            "moteur": "llama.cpp", "contexte": e.get("context"), "contexte_max": e.get("context_max"),
            "ctk": e.get("ctk"), "ctv": e.get("ctv"), "vram_gb": e.get("vram_gb"),
            "mmproj": bool(e.get("mmproj")), "images": bool(e.get("images")), "vitesse": e.get("vitesse")}))
    for c in classifieurs_installes():
        sortie.append(ModeleCible(tag=c["model"], type=TypeModele.CLASSIFIEUR,
                                  runtime={"moteur": "gliner2", "chemin": c["chemin"]}))
    return sortie


def cible(tag: str) -> Optional[ModeleCible]:
    return next((m for m in modeles() if m.tag == tag), None)


def contexte_servi(tag: str) -> Optional[int]:
    """La fenêtre que le catalogue sert pour ce tag — celle des rôles."""
    try:
        from backend.runtime.llamacpp_catalog import resolve_profile

        return int(resolve_profile(tag, None).context)
    except Exception:  # noqa: BLE001
        return None
