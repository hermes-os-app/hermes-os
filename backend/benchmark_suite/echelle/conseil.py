"""Quel modèle conseiller pour un rôle, d'après les notes du banc. Le seul juge de l'Arsenal, du Foyer et du téléphone.

Avant le 2026-12-28, « T'attend » lisait l'ancien banc : il poussait Gyro 262k pour six rôles que le nouveau ne lui donnait pas.
Un conseil ne change jamais un rôle : l'opérateur seul le fait.
"""
from __future__ import annotations

import math
from typing import Any, Optional

#: Rôles que tient l'agent, dans une mission : un modèle jamais essayé avec ses outils peut y être refusé ou remplacé.
ROLES_AGENT = frozenset({"orchestrator", "code_agentic"})


def marge(a: dict[str, Any], b: dict[str, Any]) -> float:
    """Un écart plus petit que l'incertitude des deux notes ne classe personne."""
    return 1.5 * math.hypot(a.get("erreur") or 0, b.get("erreur") or 0)


def conseiller(role: str, titulaire: dict[str, Any], candidats: list[dict[str, Any]], *, service: bool = False,
               agent: Optional[dict[str, Optional[bool]]] = None) -> dict[str, Any]:
    """`etat` : "service" (processus à part), "a_mesurer" (le modèle en place n'a pas toutes ses notes), "mieux" ou "bien"."""
    agent = agent or {}
    if service:
        return {"etat": "service", "modele": None}
    notes = [c for c in candidats if c.get("note") is not None and not (role in ROLES_AGENT and agent.get(c["modele"]) is False)]
    tete = max(notes, key=lambda c: c["note"], default=None)
    if titulaire.get("note") is None:
        return {"etat": "a_mesurer", "modele": tete["modele"] if tete else None, "provisoire": True}
    devant = [c for c in notes if c["note"] - titulaire["note"] > marge(c, titulaire)]
    if not devant:
        return {"etat": "bien", "modele": None, "provisoire": bool(titulaire.get("a_remesurer"))}
    haut = max(devant, key=lambda c: c["note"])
    # À notes que rien ne sépare, le plus rapide : l'écart de note ne se verrait pas, l'attente si.
    choisi = max((c for c in devant if haut["note"] - c["note"] <= marge(haut, c)), key=lambda c: (c.get("vitesse") or 0, c["note"]))
    return {"etat": "mieux", "modele": choisi["modele"], "provisoire": bool(titulaire.get("a_remesurer") or choisi.get("a_remesurer")),
            "outils_jamais_essayes": role in ROLES_AGENT and agent.get(choisi["modele"]) is None}
