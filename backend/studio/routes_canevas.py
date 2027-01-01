"""Les routes du Studio en canevas (2026-12-16) : tableau des plans, corbeille, caméra Blender, propositions, départ de nuit.

À part de `routes.py`, qui porte la file et la carte : rien ici n'occupe ComfyUI. Les refus se rendent en
`{"success": false, "error": …}` comme ailleurs dans le Studio, pour que l'écran montre la raison à sa place.
"""
from __future__ import annotations

import os
from typing import Any

from fastapi import APIRouter, Body, HTTPException

from backend.studio import projets

router = APIRouter()


def _refus(e: Exception) -> dict[str, Any]:
    return {"success": False, "error": str(e)[:300]}


# ── Le catalogue de modèles ──────────────────────────────────────────────


def _magasin(geste: Any) -> dict[str, Any]:
    from backend.studio import magasin

    try:
        return {"success": True, **geste(magasin)}
    except magasin.MagasinRefuse as e:
        return {**_refus(e), "compte": isinstance(e, magasin.CompteDemande)}


@router.get("/catalogue")
def catalogue_lire() -> dict[str, Any]:
    return _magasin(lambda m: m.vue())


@router.get("/catalogue/chercher")
def catalogue_chercher(famille: str, genre: str = "lora", q: str = "", source: str = "hub") -> dict[str, Any]:
    return _magasin(lambda m: {"trouves": m.chercher(famille, genre, q[:80], source)})


@router.get("/catalogue/fichiers")
def catalogue_fichiers(famille: str, genre: str, source: str, id: str) -> dict[str, Any]:  # noqa: A002 - le nom de l'API
    return _magasin(lambda m: {"fichiers": [{k: f[k] for k in ("nom", "octets", "version")} for f in m.fichiers(famille, genre, source, id)]})


@router.post("/catalogue/recevoir")
def catalogue_recevoir(corps: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """`accord` : la licence de la famille, acceptée à l'écran par la personne."""
    s = {k: str(corps.get(k) or "") for k in ("famille", "genre", "source", "id", "nom")}
    accord = corps.get("accord") is True
    if not s["nom"]:
        return _magasin(lambda m: m.completer(s["famille"], accord))
    # `deja` : la personne l'a téléchargé elle-même, la page de l'auteur demandant un compte.
    return _magasin(lambda m: (m.ranger if corps.get("deja") is True else m.recevoir)(s["famille"], s["genre"], s["source"], s["id"], s["nom"], accord))


@router.post("/catalogue/retirer")
def catalogue_retirer(corps: dict[str, Any] = Body(...)) -> dict[str, Any]:
    return _magasin(lambda m: m.retirer(str(corps.get("rel") or "")))


# ── Le tableau d'un projet ───────────────────────────────────────────────


@router.get("/board/{projet}")
def tableau_lire(projet: str) -> dict[str, Any]:
    from backend.studio import tableau

    try:
        return tableau.lire(projet)
    except (tableau.TableauInvalide, projets.ProjetInvalide) as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    except (OSError, ValueError) as e:
        # Un tableau illisible rendu vide serait écrasé à la première retouche.
        raise HTTPException(status_code=500, detail=f"tableau illisible : {str(e)[:120]}") from e


@router.put("/board/{projet}")
def tableau_ecrire(projet: str, payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    from backend.studio import tableau

    try:
        return tableau.ecrire(projet, payload.get("tableau"), int(payload.get("revision") or 0))
    except (OSError, ValueError) as e:
        return _refus(e)


@router.post("/board/{projet}/arrange")
def tableau_ranger(projet: str) -> dict[str, Any]:
    """Placer sur le tableau les rendus du projet qui n'y sont pas, chacun derrière ce dont il part."""
    from backend.studio import tableau

    try:
        return {"success": True, **tableau.ranger(projet)}
    except (OSError, ValueError) as e:
        return _refus(e)


# ── Les rushes : renommer, jeter, reprendre ──────────────────────────────


@router.post("/outputs/rename")
def rush_renommer(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    try:
        return {"success": True, "chemin": projets.renommer_rush(str(payload.get("chemin") or ""), payload.get("nom"))}
    except (OSError, ValueError) as e:
        return _refus(e)


def _attendus_par_la_file() -> list[str]:
    """Les rendus dont un plan encore en file doit repartir."""
    from backend.studio import routes

    plans = list(routes._file.plans) if routes._file is not None and routes._nuit is not None and routes._nuit.is_alive() else []
    voulus = {p.depend_de for p in plans if p.depend_de and p.etat.value in ("en_attente", "en_cours")}
    return [f for p in plans if p.identifiant in voulus for f in p.fichiers]


@router.post("/outputs/trash")
def rushes_jeter(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """Écarter des rushes ; chacun se reprend pendant 30 jours. Un refus n'empêche pas les autres."""
    from backend.studio import corbeille

    occupes, jetons, refus = _attendus_par_la_file(), [], []
    for chemin in [str(c) for c in payload.get("chemins") or []][:2000]:
        try:
            jetons.append(corbeille.jeter(chemin, occupes))
        except (OSError, ValueError) as e:
            refus.append(str(e)[:200])
    return {"success": bool(jetons) or not refus, "jetons": jetons, "refus": refus, "error": " ; ".join(refus[:3])}


@router.get("/trash")
def corbeille_lister() -> dict[str, Any]:
    from backend.studio import corbeille

    elements = corbeille.lister()
    return {"elements": elements, "octets": sum(e["octets"] for e in elements), "jours": corbeille.JOURS}


@router.post("/trash/restore")
def corbeille_reprendre(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    from backend.studio import corbeille

    repris, refus = [], []
    for j in [str(x) for x in payload.get("jetons") or []]:
        try:
            repris.append(corbeille.reprendre(j))
        except (OSError, ValueError) as e:
            refus.append(str(e)[:200])
    return {"success": not refus, "repris": repris, "error": " ; ".join(refus[:3])}


@router.post("/trash/empty")
def corbeille_vider(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """Suppression définitive des éléments nommés ; sans liste, rien n'est supprimé."""
    from backend.studio import corbeille

    jetons = [str(x) for x in payload.get("jetons") or []]
    if not jetons:
        return {"success": False, "error": "il faut nommer ce qui part"}
    try:
        return {"success": True, "octets": corbeille.vider(jetons)}
    except (OSError, ValueError) as e:
        return _refus(e)


# ── La caméra guidée par Blender ─────────────────────────────────────────


@router.get("/camera")
def camera_catalogue(projet: str = "") -> dict[str, Any]:
    from backend.studio import camera

    try:
        return {"disponible": bool(camera.blender()), "lieux": camera.lieux(projet),
                "mouvements": [{"id": k, **m} for k, m in camera.MOUVEMENTS.items()]}
    except projets.ProjetInvalide as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


@router.post("/camera/preview")
def camera_apercu(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    from backend.studio import camera

    try:
        return {"success": True, **camera.apercu(payload)}
    except (OSError, ValueError) as e:
        return _refus(e)


@router.post("/camera/render")
def camera_rendre(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    from backend.studio import camera

    try:
        return {"success": True, **camera.rendre(payload)}
    except (OSError, ValueError) as e:
        return _refus(e)


# ── Le montage : propositions et fichiers de publication ─────────────────


@router.post("/montage/durations")
def montage_durees(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """La durée réelle de chaque plan ou son, en secondes ; 0 s'il est introuvable ou illisible."""
    from backend.studio.montage import duree_s
    from backend.studio.routes import _dans_les_generations

    chemins = [str(c) for c in payload.get("chemins") or []][:400]
    return {"durees": {c: (duree_s(a) if (a := _dans_les_generations(c)) else 0.0) for c in chemins}}


@router.post("/montage/propose")
def montage_proposer(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """Ce qui améliorerait ce montage, mesuré sur ses plans, sa voix et sa musique. Rien n'est appliqué."""
    from backend.studio import propositions
    from backend.studio.routes import _dans_les_generations

    plans = [_dans_les_generations(str(p)) for p in payload.get("plans") or []]
    if not plans or not all(plans):
        return {"success": False, "error": "un plan du montage est introuvable"}
    coupes = [(float(c.get("debut_s") or 0), float(c.get("fin_s") or 0)) if isinstance(c, dict) else None
              for c in payload.get("coupes") or []]
    repliques = [{**r, "chemin": c} for r in payload.get("repliques") or []
                 if isinstance(r, dict) and (c := _dans_les_generations(str(r.get("chemin") or "")))]
    try:
        return {"success": True, "propositions": propositions.proposer(
            plans, coupes=coupes, fondus=payload.get("fondus") or [], repliques=repliques,
            voix=_dans_les_generations(str(payload.get("voix") or "")) if payload.get("voix") else "",
            musique=_dans_les_generations(str(payload.get("musique") or "")) if payload.get("musique") else "",
            noms=[str(n) for n in payload.get("noms") or []])}
    except (OSError, ValueError, RuntimeError) as e:
        return _refus(e)


@router.post("/montage/publish")
def montage_publier(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """À côté d'un montage exporté : sa couverture (l'image choisie) et sa légende, prêtes à coller."""
    import subprocess

    from backend.studio.relecteur import ffmpeg
    from backend.studio.routes import _dans_les_generations

    video = _dans_les_generations(str(payload.get("chemin") or ""))
    if not video or not video.lower().endswith(".mp4"):
        return {"success": False, "error": "montage introuvable"}
    base, sortie = os.path.splitext(video)[0], {"success": True}
    legende = str(payload.get("legende") or "").strip()
    if legende:
        with open(base + ".txt", "w", encoding="utf-8") as f:
            f.write(legende + "\n")
        sortie["legende"] = base + ".txt"
    if payload.get("couverture_s") is not None:
        cible = base + "_couverture.jpg"
        subprocess.run([ffmpeg() or "ffmpeg", "-v", "error", "-y", "-ss", f"{max(0.0, float(payload['couverture_s'])):.3f}", "-i", video,
                        "-frames:v", "1", "-q:v", "2", cible], capture_output=True, timeout=60)
        if not os.path.isfile(cible):
            return {"success": False, "error": "la couverture n'a pas pu être tirée de cet instant"}
        sortie["couverture"] = cible
    return sortie


# ── Le départ de nuit ────────────────────────────────────────────────────


@router.get("/night/schedule")
def depart_lire() -> dict[str, Any]:
    from backend.studio import programme

    d = programme.lire()
    return {"prevu": None if not d else {"a": d["a"], "erreur": d.get("erreur") or "",
                                         "plans": [str(p.get("identifiant") or "") for p in d.get("plans") or []]}}


@router.post("/night/schedule")
def depart_programmer(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    from backend.studio import programme

    plans = payload.get("plans")
    try:
        return {"success": True, **programme.programmer(plans if isinstance(plans, list) else [], float(payload.get("a") or 0))}
    except (OSError, ValueError) as e:
        return _refus(e)


@router.post("/night/schedule/cancel")
def depart_annuler() -> dict[str, Any]:
    from backend.studio import programme

    return {"success": True, "plans": programme.annuler()}


__all__ = ["router"]
