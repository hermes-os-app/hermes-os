"""Les routes du Studio assisté (2026-12-23) : conversation, contrôles, verdicts, publication, déclinaisons, réveil.

Deux familles, à ne pas confondre. La conversation, la proposition de légende et la traduction appellent le réécrivain,
donc prennent la carte par son bail : elles ne partent que sur un geste de l'opérateur. Tout le reste lit des fichiers ou
passe par ffmpeg, et reste disponible pendant un rendu.
"""
from __future__ import annotations

import os
import subprocess
import threading
from typing import Any

from fastapi import APIRouter, Body, HTTPException

from backend.studio import projets

router = APIRouter()


def _refus(e: Exception) -> dict[str, Any]:
    return {"success": False, "error": str(e)[:300]}


def _projet(brut: Any) -> str:
    """`-` ou vide : les rendus sans projet."""
    return "" if str(brut or "-") == "-" else projets.nom_valide(brut)


def _fichier(brut: Any, *genres: str) -> str:
    from backend.studio.routes import _GENRES, _dans_les_generations

    f = _dans_les_generations(str(brut or "")) if brut else ""
    return f if f and (not genres or _GENRES.get(os.path.splitext(f)[1].lower()) in genres) else ""


# ── La conversation ──────────────────────────────────────────────────────


@router.get("/chat/{projet}")
def conversation_lire(projet: str) -> dict[str, Any]:
    from backend.studio import conversation

    try:
        return {"messages": conversation.lire(_projet(projet))}
    except (OSError, ValueError) as e:
        raise HTTPException(status_code=404, detail=str(e)[:200]) from e


@router.post("/chat/{projet}")
def conversation_envoyer(projet: str, payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """Un message de l'opérateur, une réponse et des actions **proposées**. Rien n'est appliqué ici."""
    from backend.studio import conversation

    try:
        return {"success": True, **conversation.envoyer(_projet(projet), str(payload.get("texte") or ""), bloc=str(payload.get("bloc") or ""))}
    except (OSError, ValueError) as e:
        return _refus(e)


@router.post("/chat/{projet}/action")
def conversation_marquer(projet: str, payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    from backend.studio import conversation

    try:
        return {"success": True, "action": conversation.marquer(_projet(projet), str(payload.get("message") or ""),
                                                                str(payload.get("action") or ""), str(payload.get("etat") or ""))}
    except (OSError, ValueError) as e:
        return _refus(e)


@router.post("/chat/{projet}/clear")
def conversation_effacer(projet: str) -> dict[str, Any]:
    from backend.studio import conversation

    try:
        conversation.effacer(_projet(projet))
        return {"success": True}
    except (OSError, ValueError) as e:
        return _refus(e)


@router.get("/fiche/{projet}")
def fiche_du_projet(projet: str, cherche: str = "") -> dict[str, Any]:
    """La fiche d'un projet en texte, pour l'agent du chat principal (`actions_du_chat`)."""
    from backend.studio import actions_du_chat

    try:
        return actions_du_chat.fiche(_projet(projet), cherche[:300])
    except (OSError, ValueError) as e:
        raise HTTPException(status_code=404, detail=str(e)[:200]) from e


@router.post("/fiche/{projet}/actions")
def agir_sur_le_projet(projet: str, payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    from backend.studio import actions_du_chat

    try:
        return {"success": True, **actions_du_chat.agir(_projet(projet), str(payload.get("demande") or ""), payload.get("actions") or [])}
    except (OSError, ValueError) as e:
        return _refus(e)


# ── Avant et après un rendu ──────────────────────────────────────────────


@router.post("/method")
def methode_controler(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """La check-list de l'opérateur, cochée d'après la fiche, et ce que ses verdicts ont appris. Rien n'est bloqué."""
    from backend.studio import methode, verdicts

    workflow, consigne = str(payload.get("gabarit") or ""), str(payload.get("consigne") or "")[:40000]
    parametres = payload.get("parametres") if isinstance(payload.get("parametres"), dict) else {}
    n = payload.get("references")
    try:
        projet = _projet(payload.get("projet"))
        return {"success": True,
                "regles": methode.controler(workflow, consigne, parametres, n_references=int(n) if n is not None else None,
                                            anime=methode.projet_anime(projet), genre=str(payload.get("genre") or "")),
                "appris": verdicts.ce_qui_marche(workflow, consigne, parametres, projet)}
    except (OSError, TypeError, ValueError) as e:
        return {**_refus(e), "regles": [], "appris": None}


@router.get("/verdict")
def verdict_lire(chemin: str) -> dict[str, Any]:
    """Le verdict écrit d'un rendu, sans fabriquer sa planche : une fiche ouverte le montre tout de suite."""
    from backend.studio import controle

    f = _fichier(chemin, "video", "image")
    return {"success": True, **controle.lire(f)} if f else {"success": False, "error": "rendu introuvable sous les générations"}


@router.get("/defects")
def defauts_lire(chemin: str, avant: str = "", apres: str = "", nom_avant: str = "", nom_apres: str = "") -> dict[str, Any]:
    """Les instants à regarder d'un rendu : toute l'image, toute la durée. Des avertissements, jamais un verdict.

    `avant` et `apres` : les rendus des plans voisins, pour comparer la lumière au raccord.
    """
    from backend.studio import defauts

    video = _fichier(chemin, "video")
    if not video:
        return {"success": False, "error": "vidéo introuvable sous les générations"}
    try:
        r = defauts.analyser(video)
        raccords = []
        if v := _fichier(avant, "video"):
            raccords.append(defauts.raccord(v, video, nom_avant[:60]))
        if v := _fichier(apres, "video"):
            raccords.append(defauts.raccord(video, v, nom_apres[:60], suivant=True))
        return {"success": True, **r, "defauts": [*r["defauts"], *defauts.montrer(video, [x for x in raccords if x], r["duree_s"])]}
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as e:
        return _refus(e)


@router.post("/thumbs/prepare")
def vignettes_preparer(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """Fabriquer en fond les vignettes qui manquent à un projet, avant que l'écran ne les demande une à une."""
    from backend.studio import vignettes

    try:
        manquantes = [f for f in vignettes.du_projet(_projet(payload.get("projet"))) if not os.path.isfile(vignettes.chemin_de(f))]
    except (OSError, ValueError) as e:
        return _refus(e)
    if manquantes:
        threading.Thread(target=vignettes.preparer, args=(manquantes,), name="vignettes", daemon=True).start()
    return {"success": True, "manquantes": len(manquantes)}


# ── Le matin ─────────────────────────────────────────────────────────────


@router.get("/morning")
def reveil_lire(depuis: float = 0, projet: str = "") -> dict[str, Any]:
    """Ce que la nuit a rendu, ce qui a échoué et pourquoi. `texte` se dit tel quel dans un briefing."""
    from backend.studio import reveil

    try:
        r = reveil.resumer(depuis or None, _projet(projet) if projet else None)
        return {"success": True, **r, "texte": reveil.texte(r)}
    except (OSError, ValueError) as e:
        return _refus(e)


@router.get("/morning/sheet")
def reveil_planche(depuis: float = 0, projet: str = "") -> dict[str, Any]:
    from backend.studio import reveil

    try:
        chemin = reveil.planche(reveil.resumer(depuis or None, _projet(projet) if projet else None))
    except (OSError, ValueError, subprocess.SubprocessError) as e:
        return _refus(e)
    return {"success": bool(chemin), "planche": chemin, "error": "" if chemin else "aucune image cette nuit"}


# ── Publier (préparer seulement) ─────────────────────────────────────────


@router.get("/publication/exports")
def publication_exports(projet: str = "") -> dict[str, Any]:
    from backend.studio import publication

    try:
        return {"exports": publication.exports(_projet(projet))}
    except (OSError, ValueError) as e:
        raise HTTPException(status_code=404, detail=str(e)[:200]) from e


@router.get("/publication")
def publication_lire(chemin: str) -> dict[str, Any]:
    from backend.studio import publication

    video = _fichier(chemin, "video")
    return {"success": True, **publication.lire(video)} if video else {"success": False, "error": "film introuvable"}


@router.post("/publication")
def publication_preparer(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """Écrit le paquet à côté du film. **Ne publie rien** : la mise en ligne reste le geste de l'opérateur."""
    from backend.studio import publication

    video = _fichier(payload.get("chemin"), "video")
    if not video:
        return {"success": False, "error": "film introuvable"}
    try:
        return {"success": True, **publication.preparer(video, payload)}
    except (OSError, TypeError, ValueError, subprocess.SubprocessError) as e:
        return _refus(e)


@router.post("/publication/send")
def publication_envoyer(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """Le paquet sur le téléphone de l'opérateur (Telegram du briefing). Ce n'est pas une publication."""
    from backend.studio import publication

    video = _fichier(payload.get("chemin"), "video")
    if not video:
        return {"success": False, "error": "film introuvable"}
    try:
        envois = publication.envoyer(video)
    except (OSError, ValueError) as e:
        return _refus(e)
    rates = [f"{e['quoi']} : {e.get('raison') or 'refusé'}" for e in envois if not e.get("envoye")]
    return {"success": not rates, "envois": envois, "error": " ; ".join(rates)}


@router.post("/publication/propose")
def publication_proposer(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    from backend.studio import conversation, publication

    try:
        return {"success": True, **publication.proposer(_projet(payload.get("projet")), str(payload.get("langue") or "fr"))}
    except ValueError as e:
        return _refus(e)
    except Exception as e:  # noqa: BLE001 - la carte prise ou le modèle absent se disent à l'écran
        return {"success": False, "error": conversation._raison(e)}


# ── Raccords, accroches, résultats (2026-12-26) ──────────────────────────


@router.get("/fidelity")
def fidelite_lire(chemin: str) -> dict[str, Any]:
    from backend.studio import fidelite

    video = _fichier(chemin, "video", "image")
    return {"success": True, **fidelite.lire(video)} if video else {"success": False, "error": "rendu introuvable"}


@router.post("/fidelity")
def fidelite_comparer(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """Compare un plan à la planche de ses personnages. Signale des écarts, n'écrit aucun verdict."""
    from backend.studio import conversation, fidelite

    video = _fichier(payload.get("chemin"), "video", "image")
    if not video:
        return {"success": False, "error": "rendu introuvable"}
    try:
        return {"success": True, **fidelite.comparer(_projet(payload.get("projet")), video)}
    except ValueError as e:
        return _refus(e)
    except Exception as e:  # noqa: BLE001 - la carte prise ou le modèle absent se disent à l'écran
        return {"success": False, "error": conversation._raison(e)}


@router.post("/hooks")
def accroches_proposer(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    from backend.studio import accroches, conversation

    try:
        return {"success": True, **accroches.proposer(payload.get("texte") or "", payload.get("premiere") or "")}
    except ValueError as e:
        return _refus(e)
    except Exception as e:  # noqa: BLE001 - idem
        return {"success": False, "error": conversation._raison(e)}


@router.get("/results")
def resultats_lire() -> dict[str, Any]:
    from backend.studio import resultats

    return resultats.lire()


@router.post("/results")
def resultats_importer(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """Le fichier exporté de YouTube Studio ou de TikTok, déposé par l'opérateur. Rien ne sort de la machine."""
    import base64

    from backend.studio import resultats

    try:
        return {"success": True, **resultats.importer(base64.b64decode(str(payload.get("contenu") or ""), validate=True),
                                                      str(payload.get("source") or "youtube"))}
    except (OSError, ValueError) as e:
        return _refus(e)


# ── Décliner un film ─────────────────────────────────────────────────────


@router.post("/decline/study")
def decliner_etudier(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """Où poser le cadre de chaque plan dans l'autre format, et ce qu'il en garde."""
    from backend.studio import declinaison

    videos = [_fichier(c, "video") for c in (payload.get("plans") or [])[:200]]
    if not videos or not all(videos):
        return {"success": False, "error": "un plan du montage est introuvable"}
    try:
        return {"success": True, "plans": declinaison.etudier(videos, str(payload.get("format") or ""))}
    except (OSError, ValueError, subprocess.SubprocessError) as e:
        return _refus(e)


@router.post("/decline/frame")
def decliner_recadrer(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """Recadrer les plans, au processeur. Les originaux ne bougent pas ; les copies vont dans `montage/` du projet."""
    from backend.studio import declinaison

    plans = [{**p, "chemin": _fichier(p.get("chemin"), "video")} for p in (payload.get("plans") or [])[:200] if isinstance(p, dict)]
    if not plans or not all(p["chemin"] for p in plans):
        return {"success": False, "error": "un plan du montage est introuvable"}
    try:
        return {"success": True, "chemins": declinaison.recadrer_tous(plans, str(payload.get("format") or ""), _projet(payload.get("projet")))}
    except (OSError, TypeError, ValueError, subprocess.SubprocessError) as e:
        return _refus(e)


@router.post("/decline/translate")
def decliner_traduire(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    from backend.studio import conversation, declinaison, narration

    langue = str(payload.get("langue") or "en")
    try:
        r = declinaison.traduire([str(x) for x in (payload.get("lignes") or [])[:200]], langue)
        return {"success": True, **r, "voix": declinaison.voix_soeur(str(payload.get("voix") or ""), langue, narration.voix_connues())}
    except ValueError as e:
        return _refus(e)
    except Exception as e:  # noqa: BLE001 - la carte prise ou le modèle absent se disent à l'écran
        return {"success": False, "error": conversation._raison(e)}


__all__ = ["router"]
