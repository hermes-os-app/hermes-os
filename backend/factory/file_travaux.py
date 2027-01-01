"""H4 (Factory v4) : un seul travail déroulé à la fois ; les autres attendent dans une file ordonnée.

Deux travaux ensemble se disputaient la carte (un constructeur 27B tient presque toute la VRAM) et le second évinçait le
modèle du premier en plein rôle. La file vit dans les travaux eux-mêmes (`changements.file`) : elle survit à un
redémarrage et se lit sans état caché.

Ordre : origine d'abord (Jarvis, puis l'opérateur, puis un banc automatique, puis un travail programmé), puis le rang donné à la main dans
l'interface, puis l'ordre d'arrivée.
"""
from __future__ import annotations

import time
from typing import Any, Iterable, Optional

PRIORITE = {"jarvis": 0, "operateur": 1, "banc": 2, "programme": 3}


def origine_valide(origine: str) -> str:
    return origine if origine in PRIORITE else "operateur"


def entree(origine: str, maintenant: Optional[float] = None) -> dict[str, Any]:
    return {"origine": origine_valide(origine), "entree_le": time.time() if maintenant is None else maintenant,
            "rang": None}


def _cle(t: dict[str, Any]) -> tuple:
    f = (t.get("changements") or {}).get("file") or {}
    rang = f.get("rang")
    return (PRIORITE.get(f.get("origine"), 1), rang if rang is not None else 10**9, float(f.get("entree_le") or 0))


def en_attente(travaux: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    return sorted((t for t in travaux if (t.get("changements") or {}).get("file")), key=_cle)


def reordonner(travaux: list[dict[str, Any]], ordre: list[str]) -> dict[str, int]:
    """Les rangs à écrire. Seuls les travaux en attente sont rangés ; la priorité d'origine reste au-dessus."""
    ids = {t["id"] for t in en_attente(travaux)}
    return {tid: i for i, tid in enumerate(x for x in ordre if x in ids)}
