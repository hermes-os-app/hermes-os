"""Les routes de ce que le chat fait à côté de la conversation : travaux de fond, aparté, corrections, document, preuve par l'image.

Un préfixe à part (`/assistant`) : sous `/conversation`, `/{session_id}` aurait pris « travaux » pour une conversation."""
from __future__ import annotations

import asyncio
import json
from datetime import datetime
from pathlib import Path
from typing import Any, AsyncIterator

from fastapi import APIRouter, Body, HTTPException
from fastapi.responses import FileResponse, StreamingResponse

from backend.conversation import corrections, document_vivant, relecture_nuit, reprise, travaux

router = APIRouter(prefix="/assistant", tags=["Assistant"])

CHAMPS = ("id", "genre", "session_id", "fille", "texte", "statut", "raison", "resultat", "essais", "essais_max", "minutes", "heure",
          "quoi", "cible", "puis", "prochain", "cree", "modifie")


def _vue(t: dict[str, Any]) -> dict[str, Any]:
    return {k: t[k] for k in CHAMPS if t.get(k) not in (None, "")}


def _session(session_id: str) -> Any:
    session = travaux._manager().get_session(session_id)
    if session is None:
        raise HTTPException(404, "conversation inconnue")
    return session


# ── Travaux ──────────────────────────────────────────────────────────────


@router.get("/travaux")
def lister(session_id: str = "") -> dict[str, Any]:
    vus = [_vue(t) for t in travaux.lister(session_id)][:40]
    attend = any(t["statut"] == "en_attente" for t in vus) and not travaux._carte_libre()
    return {"travaux": vus, "attend_la_carte": attend}


@router.post("/travaux")
def ouvrir(payload: dict = Body(...)) -> dict[str, Any]:
    try:
        return _vue(travaux.ouvrir(
            str(payload.get("genre") or ""), str(payload.get("session_id") or ""), str(payload.get("texte") or "")[:8000],
            minutes=payload.get("minutes"), heure=str(payload.get("heure") or ""), quoi=str(payload.get("quoi") or ""),
            cible=str(payload.get("cible") or "")[:2000], contient=str(payload.get("contient") or "")[:200],
            puis=str(payload.get("puis") or "")[:4000], role=str(payload.get("role") or ""), essais_max=payload.get("essais_max")))
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.post("/travaux/{ident}/arreter")
async def arreter(ident: str) -> dict[str, Any]:
    t = await travaux.arreter(ident)
    if t is None:
        raise HTTPException(404, "travail inconnu")
    return _vue(t)


@router.get("/en-cours")
def tout_ce_qui_tourne() -> dict[str, Any]:
    """Les réponses en train de s'écrire et les travaux à côté, dans toutes les conversations. L'écran y joint l'Atelier et le Studio,
    qu'il suit déjà : les relire ici ferait deux vérités."""
    from backend.conversation import tours
    from backend.conversation.ephemere import est_ephemere
    from backend.core.audit_log import redact

    lignes = []
    for t in tours.registre().tous_les_actifs():
        session = travaux._manager().get_session(t.session_id)
        titre = "Conversation éphémère" if est_ephemere(t.session_id) or session is None else travaux._titre(session)
        lignes.append({"tour_id": t.id, "session_id": t.session_id, "titre": titre, "debut": t.debut.isoformat(), "modele": t.modele, **redact(t.demande_ouverte)})
    return {"tours": lignes, "travaux": [_vue(t) for t in travaux.lister() if t["statut"] in ("en_cours", "en_attente", "planifie")]}


@router.get("/reprise")
async def ou_j_en_etais(session_id: str) -> dict[str, Any]:
    """Où l'opérateur en était, en une phrase et ce qui reste du plan."""
    return await reprise.ou_j_en_etais(_session(session_id))


@router.post("/resumer")
async def resumer_un_cote(payload: dict = Body(...)) -> dict[str, str]:
    """Une nouvelle conversation où ce qui précède (`avant`) ou suit (`apres`) un message tient en un résumé. L'original reste."""
    ident = str(payload.get("session_id") or "")
    _session(ident)
    try:
        return {"session_id": await reprise.resumer_dans_une_autre(travaux._manager(), ident, int(payload.get("garder") or 0), str(payload.get("sens") or ""))}
    except (TypeError, ValueError) as exc:
        raise HTTPException(400, str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(503, str(exc)) from exc


@router.get("/absence")
def absence(depuis: float) -> dict[str, Any]:
    """`depuis` : secondes depuis 1970, la dernière visite telle que l'écran l'a notée."""
    return travaux.absence(depuis)


# ── À côté ───────────────────────────────────────────────────────────────


#: Le petit modèle lit ~200 jetons par seconde : au-delà, la première phrase se ferait attendre plus de dix secondes.
FIL_DE_L_APARTE = 6000
ECHANGES_DE_L_APARTE = 12


@router.post("/aparte")
async def aparte(payload: dict = Body(...)) -> StreamingResponse:
    """La discussion d'à côté : le petit modèle du processeur y répond, le grand continue ce qu'il fait. Rien n'est enregistré, l'écran
    remet les échanges à chaque question. Une ligne JSON par morceau : `texte`, puis `fini`, ou `erreur`."""
    from backend.conversation import resume_fond

    question = str(payload.get("question") or "").strip()[:4000]
    if not question:
        raise HTTPException(422, "écris ta question")
    fil = ""
    if ident := str(payload.get("session_id") or ""):
        fil = "\n\n".join(f"{'Lui' if m.role.value == 'user' else 'Hermes'} : {m.content}" for m in _session(ident).messages)[-FIL_DE_L_APARTE:]
    consigne = (f"Tu es Hermes. Nous sommes le {datetime.now():%d/%m/%Y}. Tu réponds en français, en tutoyant, brièvement, à des questions posées en "
                "passant. Réponds directement avec ce que tu sais. Si tu n'es pas sûr d'un fait, dis-le. Tu n'as ici ni internet, ni fichiers, ni "
                "outils : pour une action, dis de la demander dans la conversation principale.")
    if fil:
        consigne += ("\n\nVoici la fin de sa conversation principale, pour comprendre de quoi il parle. Ne t'en sers que si la question s'y "
                     f"rapporte.\n[Conversation principale]\n{fil}\n[Fin]")
    echanges = [{"role": "user" if e.get("role") == "user" else "assistant", "content": str(e.get("content") or "")[:4000]}
                for e in (payload.get("echanges") or [])[-ECHANGES_DE_L_APARTE:] if isinstance(e, dict) and e.get("content")]

    async def lignes() -> AsyncIterator[str]:
        def dire(**v: Any) -> str:
            return json.dumps(v, ensure_ascii=False) + "\n"

        dit = False
        try:
            async for morceau in resume_fond.au_fil([{"role": "system", "content": consigne}, *echanges, {"role": "user", "content": question}]):
                dit = True
                yield dire(texte=morceau)
        except Exception as exc:  # noqa: BLE001 — l'écran propose alors le grand modèle
            yield dire(erreur=f"le petit modèle ne répond pas ({type(exc).__name__})")
            return
        yield dire(fini=True) if dit else dire(erreur="le petit modèle n'a rien répondu")

    return StreamingResponse(lignes(), media_type="application/x-ndjson")


@router.post("/detacher")
def detacher(payload: dict = Body(...)) -> dict[str, Any]:
    """Un sujet qui dévie part dans sa propre conversation, avec le seul échange qui l'a ouvert."""
    session = _session(str(payload.get("session_id") or ""))
    try:
        jusqua = int(payload.get("jusqua"))
    except (TypeError, ValueError) as exc:
        raise HTTPException(422, "jusqua : un nombre de messages") from exc
    if not 0 < jusqua <= len(session.messages):
        raise HTTPException(422, "message hors de la conversation")
    depuis = next((i for i in range(jusqua - 1, -1, -1) if session.messages[i].role.value == "user"), jusqua - 1)
    neuve = travaux._manager().brancher(session.session_id, jusqua, depuis=depuis)
    return {"session_id": neuve.session_id, "messages": len(neuve.messages)}


# ── Corrections ──────────────────────────────────────────────────────────


@router.get("/corrections")
def lister_corrections(session_id: str = "") -> dict[str, Any]:
    projet = _session(session_id).context.active_project_id or "" if session_id else None
    return {"corrections": corrections.lister(projet), "propositions": relecture_nuit.propositions()}


@router.post("/corrections/propositions/{ident}")
def repondre_a_une_proposition(ident: str, payload: dict = Body(...)) -> dict[str, Any]:
    """Ce que la relecture de la nuit propose de retenir : il valide, corrige ou écarte."""
    try:
        if not relecture_nuit.repondre(ident, bool(payload.get("accepter")), str(payload.get("texte") or "")):
            raise HTTPException(404, "cette proposition n'existe plus")
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    return {"ok": True}


@router.post("/corrections")
def retenir(payload: dict = Body(...)) -> dict[str, Any]:
    projet = ""
    if payload.get("portee") == "projet":
        projet = _session(str(payload.get("session_id") or "")).context.active_project_id or ""
        if not projet:
            raise HTTPException(422, "cette conversation n'est liée à aucun projet")
    try:
        return corrections.retenir(str(payload.get("texte") or ""), projet_id=projet)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.delete("/corrections/{ident}")
def oublier(ident: str) -> dict[str, Any]:
    if not corrections.oublier(ident):
        raise HTTPException(404, "correction inconnue")
    return {"ok": True}


# ── Document vivant ──────────────────────────────────────────────────────


@router.get("/document/{session_id}")
def lire_document(session_id: str) -> dict[str, Any]:
    _session(session_id)
    return document_vivant.lire(session_id)


@router.put("/document/{session_id}")
def ecrire_document(session_id: str, payload: dict = Body(...)) -> dict[str, Any]:
    _session(session_id)
    try:
        return document_vivant.ecrire(session_id, str(payload.get("contenu") or ""), str(payload.get("version") or ""))
    except document_vivant.VersionPerimee as exc:
        raise HTTPException(409, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


# ── Preuve par l'image ───────────────────────────────────────────────────


def _rendu(session_id: str) -> tuple[Any, Path]:
    from backend.mission.site_statique import DOSSIER_RENDU
    from backend.projects.store import authorized_root

    session = _session(session_id)
    projet = session.context.active_project_id
    racine = authorized_root(projet) if projet else None
    if not racine:
        raise HTTPException(409, "aucun projet autorisé lié à cette conversation")
    return session, Path(racine) / DOSSIER_RENDU


@router.post("/preuve/{session_id}")
async def photographier(session_id: str, payload: dict = Body(default_factory=dict)) -> dict[str, Any]:
    """Les pages que la conversation a touchées, ouvertes et photographiées telles qu'elles sont sur le disque."""
    import time

    from backend.mission import site_statique

    session, dossier = _rendu(session_id)
    fichiers = [str(f) for m in session.messages for cle in ("crees", "modifies")
                for f in ((m.metadata or {}).get("livraison") or {}).get(cle) or []]
    res = await asyncio.to_thread(site_statique.capturer, str(dossier.parents[len(Path(site_statique.DOSSIER_RENDU).parts) - 1]), fichiers)
    if res is None:
        raise HTTPException(422, "cette conversation n'a touché aucune page web")
    if not res.get("ran"):
        raise HTTPException(503, f"capture impossible : {res.get('reason', '')}"[:300])
    a = int(time.time())
    return {"captures": [{"nom": Path(c["fichier"]).name, "vue": c["vue"], "page": c["page"], "a": a} for c in res["captures"]]}


@router.get("/preuve/{session_id}/{nom}")
def image(session_id: str, nom: str) -> FileResponse:
    _, dossier = _rendu(session_id)
    fichier = (dossier / nom).resolve()
    if fichier.parent != dossier.resolve() or fichier.suffix != ".png" or not fichier.is_file():
        raise HTTPException(404, "capture inconnue")
    return FileResponse(fichier, media_type="image/png")
