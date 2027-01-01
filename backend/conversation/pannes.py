"""Une panne du chat dite à celui qui écrit, pas à celui qui a codé (2026-12-31).

Sur un PC sans modèle, « Bonjour » recevait « LlamaCppCatalogError: … GGUF not found at /home/… ». Seules les pannes qu'un utilisateur
peut réparer ont leur phrase ; les autres gardent leur nom exact, qui sert au diagnostic."""
from __future__ import annotations


def dire(exc: BaseException) -> str:
    from backend.runtime.llamacpp_catalog import LlamaCppCatalogError

    if isinstance(exc, LlamaCppCatalogError) and "GGUF not found" in str(exc):
        tag = str(exc).split("'")[1] if "'" in str(exc) else ""
        return (f"Le modèle de cette conversation n'est pas installé sur ce PC{f' ({tag})' if tag else ''}. "
                "Installe-le ou choisis-en un autre : Garde, Installation.")
    return f"{type(exc).__name__}: {exc}"
