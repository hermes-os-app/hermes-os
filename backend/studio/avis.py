"""Ce qu'il vaut mieux savoir avant de lancer un plan (2026-12-16).

Au test Icare, deux rendus sont partis pour rien ou à côté : une caméra Blender plus courte que son plan, et un correcteur
de visages qui n'a rien changé en 11 min. Les deux se savaient d'avance, en lisant les fichiers choisis.
"""
from __future__ import annotations

from typing import Any

from backend.studio import reglages


def _s(secondes: float) -> str:
    return f"{secondes:.1f} s".replace(".", ",")


def camera(p: dict[str, Any]) -> list[dict[str, str]]:
    reference = reglages.duree_media(p.get("reference_video") or "")
    if not reference:
        return []
    defaut = next(r.defaut for r in reglages.REGLAGES["h3_brouillon"] if r.nom == "secondes")
    images = reglages.images_h3(p.get("secondes") or defaut)
    plan = images / 24
    if abs(reference - plan) < 0.25:
        return []
    durees = f"La vidéo de référence dure {_s(reference)}, le plan {_s(plan)}"
    if p.get("caler_reference_video") is not False and not p.get("video_pleine_taille") and reglages.calage_reference(reference, images):
        rapport = reference / plan
        sens = f"ralenti à {rapport * 100:.0f} %" if rapport < 1 else f"accéléré à {rapport * 100:.0f} %"
        return [{"niveau": "info", "texte": f"{durees} : son mouvement sera {sens} de sa vitesse pour couvrir tout le plan."}]
    suite = ("après sa fin, seule la consigne guide la caméra" if reference < plan else "sa fin sera ignorée")
    return [{"niveau": "attention", "texte": f"{durees} : {suite}. Donne-leur la même durée."}]


def visages(p: dict[str, Any]) -> list[dict[str, str]]:
    from backend.studio.visages import reperer, rien_a_corriger

    v = reperer(p)
    if not v:
        return []
    rien = rien_a_corriger(p)
    if rien:
        return [{"niveau": "attention", "texte": rien[0].upper() + rien[1:]}]
    texte = f"Visage présent sur {v['avec_visage']} des {v['images']} images regardées, {v['mini']} à {v['maxi']} px de haut."
    return [{"niveau": "info", "texte": texte + " S'il est déjà net, la correction changera peu de chose."}]


def donner(workflow: str, parametres: dict[str, Any]) -> list[dict[str, str]]:
    if workflow == "h3_brouillon":
        return camera(parametres)
    if workflow == "h3_visages":
        return visages(parametres)
    return []
