"""`/api/v1/mobile/*` — appariement, appareils, commandes (§9.3b).

Deux publics, que la garde sépare déjà :

* **l'opérateur**, avec le jeton d'API (le Cockpit, sur sa machine) :
  créer un code d'appariement, lister et révoquer les appareils. Aucune de
  ces routes n'est dans la matrice d'un appareil (`matrice.py`) ;
* **l'appareil**, avec son jeton `hmd_` : se décrire, se révoquer, et la
  couche de commandes.

`/pair` et `/auth` n'exigent aucun jeton — ce sont elles qui en donnent.
"""
from __future__ import annotations

import asyncio
import logging
import os
from typing import Any, Optional

import httpx
from fastapi import APIRouter, Body, HTTPException, Request

from backend.mobile import commandes, envoi, liaison
from backend.mobile.appareils import (
    PORTEES,
    PORTEES_DEFAUT,
    PORTEE_COMPLET,
    Appareil,
    ErreurAppariement,
    registre,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/mobile", tags=["mobile"])

#: La planification d'une mission attend le modèle orchestrateur, chargement
#: compris : 47 s mesurées le 2026-09-30. Une commande n'est pas une requête
#: de page, elle peut attendre.
DELAI_APPEL_S = 180.0


def _appareil(request: Request) -> Optional[Appareil]:
    return getattr(request.state, "hermes_appareil", None)


def _operateur(request: Request) -> None:
    """Les routes de gestion : jeton d'API seulement. La matrice les refuse
    déjà à un appareil ; on le redit ici, pour qu'une règle ajoutée par
    erreur à la matrice n'ouvre pas la gestion des appareils à un téléphone."""
    if _appareil(request) is not None:
        raise HTTPException(403, "réservé à l'opérateur, sur l'ordinateur")


def _publier(sujet: str, charge: dict[str, Any]) -> None:
    try:
        from backend.core.event_hub import get_event_hub

        get_event_hub().publish(sujet, charge)
    except Exception:  # noqa: BLE001 — l'événement accompagne, il ne décide pas
        logger.debug("publication %s impossible", sujet, exc_info=True)


def url_distante() -> str:
    """L'adresse HTTPS sous laquelle Tailscale sert la porte mobile —
    `https://<machine>.<tailnet>.ts.net`. Vide tant que l'opérateur ne l'a
    pas posée : le QR porte alors le seul code."""
    return os.environ.get("HERMES_MOBILE_URL", "").strip().rstrip("/")


# ── Opérateur ──────────────────────────────────────────────────────────

@router.post("/pairing")
async def creer_appariement(request: Request, payload: dict = Body(default={})) -> dict:
    _operateur(request)
    try:
        avec_envoi = bool(payload.get("envoyer")) and envoi.fichier() is not None
        # Installer l'application prend plus de cinq minutes à qui n'en a jamais installé hors du magasin.
        code = registre().creer_code(payload.get("scopes") or PORTEES_DEFAUT, **({"duree": envoi.DUREE_S} if avec_envoi else {}))
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    base = url_distante()
    # Le code va dans le fragment : un fragment ne part jamais au serveur,
    # donc dans aucun journal d'accès, Tailscale compris.
    lien = f"{base}/mobile/#pair={code['code']}" if base else ""
    directe, page = liaison.adresse_de_liaison(code["code"]), None
    if directe:
        liaison.liaison().annoncer(code["code"])
        if avec_envoi:
            page = await envoi.ouvrir()
        if page:
            # Dans le fragment : il ne part jamais sur le réseau, le code non plus.
            directe = f"{page}#{directe.split('?', 1)[1]}"
    return {**code, "pair_url": lien, "remote_url": base, "qr_svg": _qr(lien or code["code"]),
            "envoi": envoi.etat(), "liaison_url": directe, "liaison_qr_svg": _qr(directe) if directe else ""}


def _qr(texte: str) -> str:
    try:
        import io

        import segno

        qr = segno.make(texte, error="m")
        # Un SVG autonome, `xmlns` compris : le Cockpit l'affiche en
        # `<img src="data:…">`, et `svg_inline()` — fait pour être collé
        # dans du HTML — l'omet. Sans lui, le navigateur ne décode pas
        # l'image : un cadre blanc, aucun QR (opérateur, 2026-10-08).
        tampon = io.BytesIO()
        qr.save(tampon, kind="svg", xmldecl=False, svgns=True, nl=False,
                scale=6, dark="#0b0f14", light="#ffffff", border=2)
        return tampon.getvalue().decode("utf-8")
    except Exception:  # noqa: BLE001 — sans QR, le code se recopie à la main
        logger.warning("QR d'appariement non généré", exc_info=True)
        return ""


@router.get("/liaison")
async def etat_liaison(request: Request) -> dict:
    _operateur(request)
    return liaison.liaison().as_dict()


@router.get("/envoi")
async def etat_envoi(request: Request) -> dict:
    _operateur(request)
    return envoi.etat()


@router.post("/liaison")
async def regler_liaison(request: Request, payload: dict = Body(...)) -> dict:
    """Ouvrir ou couper la liaison sans compte. Elle sort vers les relais d'iroh : jamais ouverte sans ce geste."""
    _operateur(request)
    return await liaison.regler(bool(payload.get("active")))


@router.get("/devices")
async def lister_appareils(request: Request) -> dict:
    _operateur(request)
    from backend.mobile import essais

    return {"devices": [{**a.as_dict(), "essais": essais.de(a.id)} for a in registre().lister()],
            "remote_url": url_distante(), "scopes": list(PORTEES)}


@router.post("/devices/{appareil_id}/scopes")
async def regler_portee(appareil_id: str, request: Request, payload: dict = Body(...)) -> dict:
    """Accorder ou retirer une portée à un appareil déjà apparié. C'est ainsi que `complet` (le Cockpit entier,
    `porte_complete.py`) s'accorde : jamais d'office, jamais depuis le téléphone."""
    _operateur(request)
    portee = str(payload.get("scope") or "")
    try:
        appareil = registre().regler_portee(appareil_id, portee, bool(payload.get("granted")))
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    if appareil is None:
        raise HTTPException(404, "appareil inconnu ou révoqué")
    _publier("mobile.device.scope", {"device_id": appareil_id, "scope": portee,
                                     "granted": portee in appareil.portees})
    return {"device": appareil.as_dict()}


# ── Public : obtenir un jeton ──────────────────────────────────────────

@router.post("/pair")
async def apparier(payload: dict = Body(...)) -> dict:
    try:
        ident = registre().apparier(str(payload.get("code") or ""),
                                    str(payload.get("name") or ""))
    except ErreurAppariement as exc:
        raise HTTPException(401, str(exc)) from exc
    cle = str(payload.get("liaison") or "")
    if liaison.CLE_VALIDE.fullmatch(cle):
        registre().lier(ident.device_id, cle)
    appareil = registre().obtenir(ident.device_id)
    _publier("mobile.device.paired", {"device_id": ident.device_id,
                                      "name": appareil.nom if appareil else "",
                                      "scopes": list(ident.scopes)})
    logger.info("appareil apparié : %s (%s)", ident.device_id[:8],
                appareil.nom if appareil else "?")
    return ident.as_dict()


@router.post("/auth")
async def rafraichir(payload: dict = Body(...)) -> dict:
    try:
        return registre().rafraichir(str(payload.get("refresh_token") or "")).as_dict()
    except ErreurAppariement as exc:
        raise HTTPException(401, str(exc)) from exc


# ── Appareil ou opérateur ──────────────────────────────────────────────

@router.post("/notification/decision")
async def decider_depuis_la_notification(corps: dict = Body(...)) -> dict:
    """`{"cle", "accorder"}`. Sans jeton : la clé, tirée au sort pour cette demande et cet appareil, ne sert qu'une fois."""
    from backend.api.routes.security import ApprovalDecision, decide_approval
    from backend.mobile import accord_direct

    try:
        demande, appareil_id = accord_direct.depenser(str(corps.get("cle") or ""))
    except LookupError as exc:
        raise HTTPException(410, str(exc)) from exc
    appareil = registre().obtenir(appareil_id)
    if appareil is None or not appareil.actif or "approvals" not in appareil.portees:
        raise HTTPException(403, "ce téléphone n'a plus le droit de décider")
    accorde = corps.get("accorder") is True
    await decide_approval(demande, ApprovalDecision(approved=accorde, portee="action"))
    return {"accorde": accorde}


@router.post("/revoke")
async def revoquer(request: Request, payload: dict = Body(default={})) -> dict:
    appareil = _appareil(request)
    cible = str(payload.get("device_id") or (appareil.id if appareil else ""))
    if not cible:
        raise HTTPException(422, "device_id requis")
    if appareil is not None and cible != appareil.id:
        # Un téléphone se révoque lui-même, jamais un autre.
        raise HTTPException(403, "un appareil ne révoque que lui-même")
    if not registre().revoquer(cible):
        raise HTTPException(404, "appareil inconnu ou déjà révoqué")
    if cle := registre().cle_de_liaison(cible):
        liaison.liaison().couper(cle)
    _publier("mobile.device.revoked", {"device_id": cible,
                                       "by": "device" if appareil else "operator"})
    return {"revoked": True, "device_id": cible}


@router.post("/os/ticket")
async def billet_cockpit(request: Request) -> dict:
    """Le billet (60 s, un seul usage) qui ouvre le Cockpit entier sur la porte complète. La matrice ne le laisse
    passer qu'à un appareil titulaire de `complet` ; on le redit ici."""
    from backend.mobile import porte_complete

    appareil = _appareil(request)
    if appareil is None or PORTEE_COMPLET not in appareil.portees:
        raise HTTPException(403, "portée « complet » requise : l'opérateur l'accorde depuis Sécurité → Appareils")
    par_la_liaison = request.headers.get("host", "").lower() == liaison.HOTE_MOBILE
    base = f"http://{liaison.HOTE_COCKPIT}" if par_la_liaison else porte_complete.url_publique()
    if not base:
        raise HTTPException(503, "adresse du Cockpit à distance non posée (HERMES_MOBILE_OS_URL)")
    billet = porte_complete.sessions().emettre_billet(appareil.id)
    return {"url": f"{base}/_hermes/entree?t={billet}", "expires_in": int(porte_complete.DUREE_BILLET_S)}


@router.get("/me")
async def moi(request: Request) -> dict:
    appareil = _appareil(request)
    if appareil is None:
        raise HTTPException(403, "jeton d'appareil requis")
    return {"device": appareil.as_dict(),
            "commands": _catalogue(appareil.portees)}


# ── Ce qui attend l'opérateur ──────────────────────────────────────────

@router.get("/attente")
async def ce_qui_attend(request: Request) -> dict:
    """Une seule liste, triée par urgence (`attente.py`). Le Cockpit peut la lire aussi, avec le jeton d'API.

    Les lectures internes passent avec le jeton d'API et des chemins écrits dans le code : la matrice de l'appareil
    n'ouvre ainsi ni l'Atelier, ni la Mémoire, seulement ce résumé."""
    from backend.mobile import attente
    from backend.security.jeton_api import jeton

    appareil = _appareil(request)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=request.app), base_url="http://hermes-interne",
                                 timeout=20.0, headers={"X-Hermes-Token": jeton()}) as client:
        async def lire(chemin: str) -> Optional[Any]:
            try:
                reponse = await client.get(chemin)
                return reponse.json() if reponse.status_code == 200 else None
            except (httpx.HTTPError, ValueError):
                return None

        return await attente.relever(lire, complet=appareil is None or PORTEE_COMPLET in appareil.portees)


# ── Commandes ──────────────────────────────────────────────────────────

def _catalogue(portees: tuple[str, ...]) -> list[dict]:
    return [{"name": c.nom, "scope": c.portee, "mutating": c.mutante,
             "description": c.description, "example": c.exemple}
            for c in commandes.CATALOGUE.values() if c.portee in portees]


def _appel_pour(request: Request) -> commandes.Appel:
    from backend.security.jeton_api import jeton_presente

    return appel_pour(request.app, jeton_presente({k.lower(): v for k, v in request.headers.items()}))


def appel_pour(application: Any, jeton_appareil: str) -> commandes.Appel:
    """Rappeler l'application elle-même, middleware compris, avec le jeton
    de l'appareil : la garde rejuge chaque appel sur sa matrice."""
    from backend.security.jeton_api import jeton

    async def appel(methode: str, chemin: str, corps: Optional[dict]) -> tuple[int, Any]:
        transport = httpx.ASGITransport(app=application)
        async with httpx.AsyncClient(transport=transport, base_url="http://hermes-interne",
                                     timeout=DELAI_APPEL_S) as client:
            if methode == "PROJET":
                # Voir commandes.py : un projet neuf sous `~/Projects`, la même
                # implémentation que « Convertir en mission » de l'Assistant.
                # Pas de route HTTP : rien d'autre que cette commande
                # confirmée ne l'appelle, et une route sans appelant client
                # serait un produit qui n'existe pas (test_pas_de_backend_orphelin).
                # La portée `missions` est vérifiée par le pilote avant d'arriver ici.
                from backend.projects.espace import creer_espace, racine_des_projets

                espace = creer_espace(chemin, racine_des_projets(), "Créé depuis Hermes Mobile.")
                if espace.projet is None:
                    return 422, {"detail": espace.erreur}
                p = espace.projet
                return 200, {"projet_id": p.id, "nom": p.name, "chemin": p.root_path}
            if methode == "DECISION":
                # Voir commandes.py : la portée est forcée ici, pas lue du
                # client — un accord donné du téléphone vaut pour une action.
                reponse = await client.post(
                    f"/api/v1/security/approvals/{chemin}",
                    json={"approved": bool((corps or {}).get("approved")), "portee": "action"},
                    headers={"X-Hermes-Token": jeton()})
            else:
                reponse = await client.request(
                    methode, chemin, json=corps,
                    headers={"Authorization": f"Bearer {jeton_appareil}"})
        try:
            return reponse.status_code, reponse.json()
        except ValueError:
            return reponse.status_code, reponse.text
    return appel


def _exiger_appareil(request: Request) -> Appareil:
    appareil = _appareil(request)
    if appareil is None:
        raise HTTPException(403, "les commandes mobiles exigent un jeton d'appareil")
    return appareil


@router.post("/commands/interpret")
async def interpreter(request: Request, payload: dict = Body(...)) -> dict:
    """Une phrase (`text`) ou une commande nommée (`command`, `arguments`)
    → un résultat (lecture) ou une proposition à confirmer (modification).
    `{"command": null}` : rien de reconnu, la phrase va à la conversation."""
    appareil = _exiger_appareil(request)
    if payload.get("command"):
        nom = str(payload["command"])
        if nom not in commandes.CATALOGUE:
            raise HTTPException(422, f"commande inconnue : {nom}")
        interpretation = commandes.Interpretation(nom, dict(payload.get("arguments") or {}))
    else:
        interpretation = commandes.interpreter(str(payload.get("text") or ""))
        if interpretation is None:
            return {"command": None}
    resultat = await commandes.pilote().proposer(
        _appel_pour(request), appareil.id, appareil.portees, interpretation)
    if resultat.proposition is None:
        _tracer(appareil, resultat)
    return {"command": interpretation.commande, **resultat.as_dict()}


@router.post("/commands/execute")
async def executer(request: Request, payload: dict = Body(...)) -> dict:
    """Une proposition confirmée (`proposition_id`). Les lectures passent
    par `interpret` ; une modification n'a pas d'autre entrée que celle-ci,
    après confirmation."""
    appareil = _exiger_appareil(request)
    try:
        proposition = commandes.pilote().prendre(str(payload.get("proposition_id") or ""),
                                                 appareil.id)
    except commandes.ErreurCommande as exc:
        raise HTTPException(409, str(exc)) from exc
    resultat = await commandes.pilote().executer(
        _appel_pour(request), appareil.id, appareil.portees,
        proposition.commande, proposition.arguments)
    _tracer(appareil, resultat, proposition.arguments)
    return {"command": proposition.commande, **resultat.as_dict()}


# ── Le carnet de Jarvis et l'onglet Options : consultables sans ouvrir le micro ──────

@router.get("/jarvis/carnet")
async def carnet_jarvis(request: Request) -> dict:
    from backend.jarvis.carnet import carnet
    from backend.jarvis.reglages import combinaisons

    _exiger_appareil(request)
    return {**carnet().public(), "combinaisons": combinaisons()}


@router.put("/jarvis/options")
async def options_jarvis(request: Request, payload: dict = Body(...)) -> dict:
    from backend.jarvis.carnet import carnet

    _exiger_appareil(request)
    try:
        return carnet().regler(payload)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.put("/jarvis/carnet/{ident}")
async def corriger_carnet(ident: str, request: Request, payload: dict = Body(...)) -> dict:
    from backend.jarvis.carnet import carnet

    _exiger_appareil(request)
    texte = str(payload.get("texte") or "").strip()
    if not texte or not carnet().corriger(ident, texte):
        raise HTTPException(404, "entrée inconnue ou texte vide")
    return {"ok": True}


@router.delete("/jarvis/carnet/{ident}")
async def effacer_carnet(ident: str, request: Request) -> dict:
    from backend.jarvis.carnet import carnet

    _exiger_appareil(request)
    if not carnet().retirer(ident):
        raise HTTPException(404, "entrée inconnue")
    return {"ok": True}


@router.post("/jarvis/erreur")
async def signaler_une_erreur(request: Request, payload: dict = Body(...)) -> dict:
    """« Mauvaise réponse » : la phrase et ce qui était attendu. Elle corrige l'aiguilleur au tour suivant."""
    from backend.jarvis import erreurs

    _exiger_appareil(request)
    try:
        e = await asyncio.to_thread(erreurs.noter, str(payload.get("question") or ""), str(payload.get("reponse") or ""),
                                    str(payload.get("attendu") or ""), str(payload.get("precision") or ""))
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    return {"ok": True, "id": e["id"]}


@router.post("/jarvis/hors-ligne")
async def recevoir_hors_ligne(request: Request, payload: dict = Body(...)) -> dict:
    """Ce que le téléphone a noté PC éteint. Chaque phrase porte un identifiant : la redonner ne la range pas deux fois."""
    from backend.jarvis import hors_ligne

    _exiger_appareil(request)
    entrees = payload.get("entrees")
    if not isinstance(entrees, list):
        raise HTTPException(422, "entrees : une liste est attendue")
    return {"faits": await hors_ligne.recevoir([e for e in entrees if isinstance(e, dict)])}


@router.post("/jarvis/page")
async def lire_page(request: Request, payload: dict = Body(...)) -> dict:
    """La lecture dans Jarvis, le micro coupé (partage vers Jarvis, écran du web de secours)."""
    from backend.jarvis import pages

    _exiger_appareil(request)
    try:
        p = await pages.lire(str(payload.get("url") or ""))
    except pages.PageRefusee as exc:
        raise HTTPException(422, str(exc)) from exc
    return {"url": p.url, "titre": p.titre, "texte": p.texte[:20000]}


def _tracer(appareil: Appareil, resultat: commandes.Resultat,
            arguments: Optional[dict] = None) -> None:
    logger.info("commande mobile %s (%s) : %s — %s", resultat.commande, appareil.id[:8],
                "ok" if resultat.ok else "refus", resultat.message)
    _publier("mobile.command.executed", {
        "device_id": appareil.id, "device_name": appareil.nom,
        "command": resultat.commande, "arguments": arguments or {},
        "ok": resultat.ok, "message": resultat.message})


# ── Notifications Web Push (§9.3b) ──────────────────────────────────────
# Accords, mission terminée, erreur : voir backend/mobile/notifications.py
# pour ce qui déclenche un envoi. Les trois routes exigent un jeton
# d'appareil comme `/me` — un appareil gère son propre abonnement, jamais
# celui d'un autre.

@router.get("/push/public-key")
async def push_cle_publique(request: Request) -> dict:
    _exiger_appareil(request)
    from backend.mobile.notifications import cle_publique

    return {"cle": cle_publique()}


@router.post("/push/subscribe")
async def push_abonner(request: Request, payload: dict = Body(...)) -> dict:
    appareil = _exiger_appareil(request)
    cles = payload.get("keys") or {}
    endpoint, p256dh, auth = payload.get("endpoint"), cles.get("p256dh"), cles.get("auth")
    if not (endpoint and p256dh and auth):
        raise HTTPException(422, "abonnement incomplet (endpoint, keys.p256dh, keys.auth)")
    registre().enregistrer_push(appareil.id, str(endpoint), str(p256dh), str(auth))
    return {"ok": True}


@router.post("/push/essai")
async def push_essai(request: Request) -> dict:
    """Une notification dans quinze secondes, à ce téléphone seul : le temps de verrouiller l'écran."""
    import asyncio

    from backend.mobile import essais, notifications

    appareil = _exiger_appareil(request)
    envoyeur = notifications._notificateur
    if envoyeur is None:
        raise HTTPException(503, "les notifications ne sont pas démarrées sur le PC")
    asyncio.get_running_loop().call_later(essais.DELAI_NOTIFICATION_S, envoyeur.diffuser, "", "Essai de Hermes",
                                          "Touche-moi pour valider l'essai.", "essais", appareil.id)
    return {"ok": True, "dans_s": essais.DELAI_NOTIFICATION_S}


@router.get("/essais")
async def lire_essais(request: Request) -> dict:
    from backend.mobile import essais

    return {"essais": essais.de(_exiger_appareil(request).id)}


@router.post("/essais")
async def enregistrer_essais(request: Request, payload: dict = Body(...)) -> dict:
    from backend.mobile import essais

    return {"essais": essais.enregistrer(_exiger_appareil(request).id, payload.get("resultats"))}


@router.post("/push/unsubscribe")
async def push_desabonner(request: Request) -> dict:
    appareil = _exiger_appareil(request)
    registre().retirer_push(appareil.id)
    return {"ok": True}
