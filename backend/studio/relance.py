"""Remettre dans la file un plan échoué, depuis ce que le journal garde de lui (2026-12-16)."""
from __future__ import annotations

import re
from typing import Any

RELANCABLES = {"echoue", "abandonne"}


def _neuf(nom: str, pris: set[str]) -> str:
    base = re.sub(r"_r\d+$", "", nom)
    return next(n for i in range(2, 1000) if (n := f"{base}_r{i}") not in pris)


def a_relancer(identifiant: str, plans: list[dict[str, Any]], graphes: dict[str, Any]) -> list[dict[str, Any]]:
    """Le plan et ceux qui l'attendaient, décrits comme à la soumission, sous des noms neufs.

    Un nom neuf : la file qui tourne refuse deux plans homonymes. Un morceau du correcteur de visages relance la
    correction entière, que la soumission redécoupe : ses voisins lisent sa sortie par un nom qui changerait.
    """
    par_nom = {p.get("identifiant"): p for p in plans}
    cible = par_nom.get(identifiant)
    if not cible or cible.get("etat") not in RELANCABLES:
        raise ValueError(f"« {identifiant} » n'est pas un plan échoué de la dernière file")
    groupe = [cible]
    for p in plans:
        attend = p.get("depend_de") in {g["identifiant"] for g in groupe}
        # L'agrandissement d'une continuation est ajouté par la soumission elle-même : le reprendre le ferait deux fois.
        d_office = bool((p.get("parametres") or {}).get("continuation_de"))
        if attend and not d_office and p not in groupe and p.get("etat") in RELANCABLES:
            groupe.append(p)

    pris = set(par_nom)
    noms: dict[str, str] = {}
    sortie = []
    for p in groupe:
        q = dict(p.get("parametres") or {})
        ancien = p["identifiant"]
        if q.get("visages_de"):
            ancien = q["visages_de"]
            q = {k: v for k, v in q.items() if not k.startswith("visages_") and k not in ("debut_image", "images_max")}
            q["video"] = p["parametres"].get("visages_source") or q.get("video")
            q["prefixe"] = re.sub(r"_\d{8}_m\d+$", "", str(q.get("prefixe") or ""))
        nouveau = _neuf(ancien, pris)
        pris.add(nouveau)
        noms[p["identifiant"]] = nouveau
        if isinstance(q.get("prefixe"), str):
            q["prefixe"] = re.sub(re.escape(ancien) + "$", nouveau, q["prefixe"])
        brut = {"identifiant": nouveau, "consigne": p.get("consigne") or "", "parametres": q,
                "minutes": p.get("minutes") or 0, "minutes_prevues": p.get("minutes_prevues") or 0,
                "envoyer": bool(p.get("envoyer"))}
        if p.get("gabarit"):
            brut["gabarit"] = p["gabarit"]
        else:
            brut["graphe"] = graphes.get(p["identifiant"])
        if p.get("depend_de"):
            brut["depend_de"] = noms.get(p["depend_de"], p["depend_de"])
        sortie.append(brut)
    return sortie
