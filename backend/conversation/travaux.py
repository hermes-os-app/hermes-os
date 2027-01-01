"""Ce que le chat fait sans qu'on le regarde (2026-12-24, demande de l'opérateur) : un travail de fond, un objectif tenu jusqu'au
bout, une demande répétée, une surveillance, une relecture indépendante.

Tout repose sur un fait déjà vrai depuis `tours.py` : un tour vit dans le backend, pas dans la page. Ici, on en ouvre un sans page. Il
passe par la même porte que l'écran (`stream_message`), donc par le même agent, le même bail et le même Aegis ; Hermes OS ne raisonne
pas à sa place, il décide seulement *quand* reposer une question.

Un seul tour de fond à la fois, et jamais pendant qu'une conversation répond ou qu'un banc tient la carte : l'opérateur passe devant.
Une surveillance, elle, ne coûte rien à la carte : elle regarde un fichier, une page, un travail, et ne réveille l'agent que si on l'a
demandé.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import threading
import time
import uuid
from datetime import datetime, timedelta
from typing import Any, Optional

logger = logging.getLogger("hermes_os.conversation.travaux")

GENRES = ("fond", "objectif", "repete", "surveille", "relecture")
SURVEILLABLES = ("travail", "fichier", "page", "carte", "conversation")
OUVERTS = ("en_attente", "en_cours", "planifie")
PERIODE_S = 15.0
ACTIFS_MAX = 12
TOURS_OBJECTIF_MAX = 8
CADENCE_MIN = 5
#: Une surveillance ou une répétition oubliée ne tourne pas pour toujours.
VIE_MAX_JOURS = 30
GARDES_MAX = 200
CONTEXTE_MAX = 4000
EVENEMENT = "chat.travail.fini"

_verrou = threading.RLock()
_horloge: Optional[asyncio.Task] = None
_tour: Optional[asyncio.Task] = None
_reveil: Optional[asyncio.Event] = None


# ── Le cahier ────────────────────────────────────────────────────────────


def _fichier():
    from backend.core import etat

    return etat.chemin("conversation", "travaux.json")


def _lire() -> list[dict[str, Any]]:
    try:
        return json.loads(_fichier().read_text(encoding="utf-8"))
    except FileNotFoundError:
        return []
    except (OSError, ValueError):
        logger.exception("travaux du chat illisibles, conservés de côté")
        _fichier().replace(_fichier().with_suffix(f".{int(time.time())}.illisible"))
        return []


def _ecrire(lignes: list[dict[str, Any]]) -> None:
    ouverts = [t for t in lignes if t["statut"] in OUVERTS]
    finis = sorted((t for t in lignes if t["statut"] not in OUVERTS), key=lambda t: t["modifie"])[-GARDES_MAX:]
    f = _fichier()
    provisoire = f.with_suffix(".tmp")
    provisoire.write_text(json.dumps(finis + ouverts, ensure_ascii=False, indent=1), encoding="utf-8")
    provisoire.replace(f)


def lister(session_id: str = "") -> list[dict[str, Any]]:
    with _verrou:
        return sorted((t for t in _lire() if not session_id or session_id in (t["session_id"], t["fille"])),
                      key=lambda t: t["cree"], reverse=True)


def trouver(ident: str) -> Optional[dict[str, Any]]:
    return next((t for t in lister() if t["id"] == ident), None)


def modifier(ident: str, **champs: Any) -> Optional[dict[str, Any]]:
    with _verrou:
        lignes = _lire()
        for t in lignes:
            if t["id"] == ident:
                t.update(champs, modifie=time.time())
                _ecrire(lignes)
                return t
    return None


# ── Ouvrir ───────────────────────────────────────────────────────────────


def _manager() -> Any:
    from backend.conversation.routes import _get_manager

    return _get_manager()


def prochaine_heure(heure: str, maintenant: Optional[datetime] = None) -> float:
    m = re.fullmatch(r"([01]?\d|2[0-3])[:h]([0-5]\d)", heure.strip())
    if not m:
        raise ValueError("l'heure s'écrit HH:MM")
    maintenant = maintenant or datetime.now()
    due = maintenant.replace(hour=int(m[1]), minute=int(m[2]), second=0, microsecond=0)
    return (due if due > maintenant else due + timedelta(days=1)).timestamp()


def _fille(session: Any, titre: str) -> str:
    """Une conversation à part, dans le même projet : le fil de l'opérateur ne se remplit pas d'un travail qu'il n'a pas suivi."""
    mgr = _manager()
    neuve = mgr.create_session(session.user_id)
    neuve.context.active_project_id = session.context.active_project_id
    neuve.metadata["branche_de"] = session.metadata.get("branche_de") or session.session_id
    neuve.metadata["travail_de_fond"] = True
    mgr._persist(neuve)
    mgr.annoter_session(neuve.session_id, titre=titre[:110])
    return neuve.session_id


def _dernier_echange(session: Any) -> str:
    fin = [f"{'Opérateur' if m.role.value == 'user' else 'Toi'} : {m.content.strip()}" for m in session.messages[-2:]]
    return "\n\n".join(fin)[-CONTEXTE_MAX:]


def ouvrir(genre: str, session_id: str, texte: str = "", *, minutes: Any = None, heure: str = "", quoi: str = "", cible: str = "",
           contient: str = "", puis: str = "", role: str = "", essais_max: Any = None, discret: bool = False) -> dict[str, Any]:
    texte = " ".join(texte.split()) if genre == "surveille" else texte.strip()
    if genre not in GENRES:
        raise ValueError(f"genre inconnu : {genre}")
    if genre not in ("surveille", "relecture") and not texte:
        raise ValueError("dis ce qu'il faut faire")
    session = _manager().get_session(session_id)
    if session is None:
        raise LookupError("conversation inconnue")
    if session.metadata.get("travail_de_fond"):
        raise ValueError("cette conversation est déjà un travail de fond : elle n'en ouvre pas d'autre")
    if sum(t["statut"] in OUVERTS for t in lister()) >= ACTIFS_MAX:
        raise ValueError(f"{ACTIFS_MAX} travaux sont déjà ouverts : arrêtes-en un d'abord")
    if genre == "objectif" and any(t["genre"] == "objectif" and t["statut"] in OUVERTS for t in lister(session_id)):
        raise ValueError("cette conversation tient déjà un objectif")

    t: dict[str, Any] = {
        "id": f"suite_{uuid.uuid4().hex[:12]}", "genre": genre, "session_id": session_id, "fille": "", "texte": texte,
        "statut": "en_attente", "role": role, "cree": time.time(), "modifie": time.time(), "essais": 0, "resultat": "", "raison": "",
        "prochain": None, "discret": discret}
    if genre == "repete":
        if heure:
            t.update(heure=heure.strip(), prochain=prochaine_heure(heure))
        else:
            t.update(minutes=_minutes(minutes), prochain=time.time())
        t.update(statut="planifie", fille=_fille(session, f"Répété · {texte}"))
    elif genre == "surveille":
        t.update(statut="planifie", prochain=time.time(), **_a_surveiller(quoi, cible, contient), puis=puis.strip())
        t["texte"] = texte or _dire_surveillance(t)
    elif genre == "objectif":
        t.update(fille=session_id, essais_max=max(1, min(int(essais_max or TOURS_OBJECTIF_MAX), TOURS_OBJECTIF_MAX)), verifie=False)
    elif genre == "relecture":
        t.update(texte=_a_relire(session), fille=_fille(session, "Relecture · " + _titre(session)))
    else:
        avant = _dernier_echange(session)
        t.update(fille=_fille(session, f"En fond · {texte}"),
                 avant=f"[Contexte : la fin de la conversation d'où vient cette demande]\n{avant}\n[Fin du contexte]\n\n" if avant else "")
    with _verrou:
        _ecrire([*_lire(), t])
    reveiller()
    return t


def _minutes(brut: Any) -> int:
    try:
        n = int(brut)
    except (TypeError, ValueError) as exc:
        raise ValueError("dis toutes les combien de minutes, ou à quelle heure") from exc
    if n < CADENCE_MIN:
        raise ValueError(f"au plus toutes les {CADENCE_MIN} minutes")
    return n


def _titre(session: Any) -> str:
    from backend.conversation.conversation_store import derive_title

    return derive_title(session.messages)[:80] or "conversation"  # sans les pièces jointes, comme dans la liste (2026-12-28)


# ── Une relecture qui ne croit personne ──────────────────────────────────


def _a_relire(session: Any) -> str:
    reponse = next((i for i in range(len(session.messages) - 1, -1, -1) if session.messages[i].role.value == "hermes"), None)
    if reponse is None:
        raise ValueError("il n'y a pas encore de réponse à relire")
    m = session.messages[reponse]
    demande = next((x.content for x in reversed(session.messages[:reponse]) if x.role.value == "user"), "")
    livraison = (m.metadata or {}).get("livraison") or {}
    fichiers = [str(f) for cle in ("crees", "modifies") for f in livraison.get(cle) or []]
    return (
        "Relis ce travail comme si quelqu'un d'autre l'avait fait. Ne le crois pas sur parole : ouvre les fichiers, vérifie les faits, "
        "lance les tests quand il y en a. Ne modifie rien.\n\n"
        f"La demande :\n{demande[:CONTEXTE_MAX]}\n\nLa réponse à juger :\n{m.content[:2 * CONTEXTE_MAX]}\n\n"
        + (f"Les fichiers touchés : {', '.join(fichiers[:40])}\n\n" if fichiers else "")
        + "Rends au plus cinq constats, du plus grave au moins grave. Pour chacun : ce qui ne va pas, où, et la preuve que tu as lue. "
        "Si tout tient, écris « Rien à corriger » et dis ce que tu as vérifié.")


# ── Un objectif ──────────────────────────────────────────────────────────

_VERDICT = re.compile(r"OBJECTIF\s+(ATTEINT|EN COURS|BLOQU[ÉE])", re.I)


def verdict(reponse: str) -> str:
    """Le dernier que l'agent a écrit. Rien : il n'a pas conclu, donc il continue."""
    trouves = _VERDICT.findall(reponse or "")
    if not trouves:
        return "en_cours"
    dernier = trouves[-1].upper()
    return "atteint" if dernier == "ATTEINT" else "en_cours" if dernier == "EN COURS" else "bloque"


def _message(t: dict[str, Any]) -> str:
    if t["genre"] == "objectif":
        regle = ("Finis ta réponse par une seule de ces lignes : « OBJECTIF ATTEINT » et la preuve, « OBJECTIF EN COURS » et le prochain "
                 "pas, ou « OBJECTIF BLOQUÉ » et ce qu'il te manque de ma part.")
        if t["essais"] == 0:
            return f"Objectif à tenir jusqu'au bout : {t['texte']}\n\nTravaille par étapes vérifiables. {regle}"
        if t.get("a_verifier"):
            return (f"Tu dis l'objectif atteint : « {t['texte']} ». Vérifie-le maintenant sans croire ta réponse : rouvre les fichiers, "
                    f"relance ce qui se lance, compare à l'objectif mot à mot. Corrige ce qui manque. {regle}")
        return f"Continue vers l'objectif : {t['texte']} (tour {t['essais'] + 1} sur {t['essais_max']}). {regle}"
    return f"{t.get('avant') or ''}{t['texte']}"


# ── Une surveillance ─────────────────────────────────────────────────────


def _a_surveiller(quoi: str, cible: str, contient: str) -> dict[str, Any]:
    if quoi not in SURVEILLABLES:
        raise ValueError(f"à surveiller, au choix : {', '.join(SURVEILLABLES)}")
    cible = cible.strip()
    if quoi != "carte" and not cible:
        raise ValueError({"travail": "donne l'identifiant du travail (fact_…)", "fichier": "donne le chemin du fichier",
                          "page": "donne l'adresse de la page", "conversation": "donne l'identifiant de la conversation"}[quoi])
    if quoi == "fichier":
        cible = os.path.abspath(os.path.expanduser(cible))
    return {"quoi": quoi, "cible": cible, "contient": contient.strip(), "etat": None}


def _dire_surveillance(t: dict[str, Any]) -> str:
    return {"travail": f"la fin du travail {t['cible']}", "fichier": f"un changement de {t['cible']}",
            "page": f"« {t['contient']} » sur {t['cible']}" if t["contient"] else f"un changement de {t['cible']}",
            "carte": "la carte graphique libre", "conversation": f"la fin de la réponse dans {t['cible']}"}[t["quoi"]]


async def _regarder(t: dict[str, Any]) -> tuple[bool, Any, str]:
    """`(arrivé, nouvel état, ce qu'on a vu)`. Aucun modèle, aucune place sur la carte."""
    quoi, cible, avant = t["quoi"], t["cible"], t.get("etat")
    if quoi == "travail":
        from backend.factory.etats import TERMINAUX, Etat
        from backend.factory.service import orchestrateur

        actuel = (await asyncio.to_thread(orchestrateur().store.lire, cible))["statut"]
        arrete = actuel in ("BLOCKED", "PAUSED", "WAITING_APPROVAL") or Etat(actuel) in TERMINAUX
        return arrete, actuel, f"statut {actuel}"
    if quoi == "fichier":
        # Date et taille seulement : le contenu se lit par Aegis, jamais ici.
        try:
            s = await asyncio.to_thread(os.stat, cible)
            actuel = [int(s.st_mtime), s.st_size]
        except OSError:
            actuel = []
        return avant is not None and actuel != avant, actuel, "fichier absent" if not actuel else f"{actuel[1]} octets"
    if quoi == "page":
        import hashlib

        from backend.jarvis import pages

        page = await pages.lire(cible)
        if t["contient"]:
            present = t["contient"].lower() in page.texte.lower()
            return present, None, f"« {t['contient']} » trouvé" if present else "pas encore"
        actuel = hashlib.sha256(page.texte.encode()).hexdigest()
        return avant is not None and actuel != avant, actuel, page.titre
    if quoi == "conversation":
        from backend.conversation import tours

        return tours.registre().actif(cible) is None, None, "réponse finie"
    libre = _carte_libre()
    # Deux relevés de suite : entre deux bancs, la carte n'est libre que quelques secondes.
    vus = (int(avant or 0) + 1) if libre else 0
    return vus >= 2, vus, "carte libre"


def _carte_libre() -> bool:
    from backend.runtime import planning_carte

    return planning_carte.session_claude() is None and planning_carte.reservation_active() is None


# ── Le moteur ────────────────────────────────────────────────────────────


def reveiller() -> None:
    if _reveil is not None:
        _reveil.set()


def _place_pour_un_tour() -> bool:
    from backend.conversation import tours

    if any(t.statut == "en_cours" for t in tours.registre()._tours.values()):
        return False
    return _carte_libre()


async def _jouer(t: dict[str, Any]) -> None:
    from backend.conversation import tours
    from backend.conversation.routes import stream_message

    message = _message(t)
    reponse = await stream_message({"session_id": t["fille"], "message": message, **({"role": t["role"]} if t["role"] else {})})
    tid = reponse.headers.get("x-hermes-tour")
    tour = tours.registre().tour(tid) if tid else None
    if tour is None:
        if getattr(reponse, "status_code", 200) == 409:
            modifier(t["id"], statut="planifie" if t["genre"] == "repete" else "en_attente", prochain=time.time() + 60)
            return
        _clore(t, "echec", "", "la conversation n'a pas démarré")
        return
    tour.discret = True
    modifier(t["id"], tour_id=tid)
    async for _ in tour.abonner(0):
        pass
    session = _manager().get_session(t["fille"])
    texte = session.messages[-1].content if session and session.messages and session.messages[-1].role.value == "hermes" else ""
    _apres_le_tour(t["id"], tour.statut, texte, str(getattr(tour, "raison_fin", "") or ""))


def _apres_le_tour(ident: str, statut: str, texte: str, raison: str = "") -> None:
    t = trouver(ident)
    if t is None or t["statut"] == "arrete":
        return
    t = modifier(ident, essais=t["essais"] + 1, resultat=texte[-6000:], avant="") or t
    if statut == "annule":
        # Il a arrêté la réponse : relancer aussitôt irait contre lui.
        modifier(ident, statut="arrete", raison="réponse arrêtée par l'opérateur")
    elif t["genre"] == "repete":
        suite = prochaine_heure(t["heure"]) if t.get("heure") else time.time() + t["minutes"] * 60
        modifier(ident, statut="planifie", prochain=suite, raison="" if statut == "termine" else (raison or statut))
        _prevenir(t, "fini" if statut == "termine" else "echec")
    elif statut != "termine" or not texte.strip():
        _clore(t, "echec", texte, raison or ("réponse vide" if statut == "termine" else statut))
    elif t["genre"] == "objectif":
        dit = verdict(texte)
        if dit == "atteint" and t.get("a_verifier"):
            _clore(t, "fini", texte, "vérifié par un tour de contrôle")
        elif dit == "bloque":
            _clore(t, "echec", texte, "l'agent attend quelque chose de toi")
        elif t["essais"] >= t["essais_max"]:
            _clore(t, "echec", texte, "dit atteint, contrôle non fait" if dit == "atteint" else f"pas atteint en {t['essais_max']} tours")
        else:
            modifier(ident, statut="en_attente", a_verifier=dit == "atteint")
    else:
        _clore(t, "fini", texte)


def _clore(t: dict[str, Any], statut: str, texte: str, raison: str = "") -> None:
    modifier(t["id"], statut=statut, resultat=texte[-6000:], raison=raison)
    _prevenir({**t, "resultat": texte, "raison": raison}, statut)


def _prevenir(t: dict[str, Any], statut: str) -> None:
    if t.get("discret"):
        return  # l'amélioration de nuit attend le matin pour en parler
    try:
        from backend.core.event_hub import get_event_hub

        get_event_hub().publish(EVENEMENT, {
            "travail_id": t["id"], "genre": t["genre"], "statut": statut, "session_id": t["fille"] or t["session_id"],
            "origine": t["session_id"], "titre": (t["texte"] if t["genre"] != "relecture" else "Relecture")[:120],
            "detail": (t.get("raison") or t.get("resultat") or "")[:160]})
    except Exception:  # noqa: BLE001 — un avis ne casse pas la clôture
        logger.debug("fin de travail non signalée", exc_info=True)


async def passer(maintenant: Optional[float] = None) -> None:
    """Un passage : les surveillances dues, puis au plus un tour."""
    global _tour
    maintenant = maintenant or time.time()
    for t in lister():
        if t["statut"] == "planifie" and maintenant - t["cree"] > VIE_MAX_JOURS * 86400:
            modifier(t["id"], statut="arrete", raison=f"arrêté après {VIE_MAX_JOURS} jours")
        elif t["genre"] == "surveille" and t["statut"] == "planifie" and (t["prochain"] or 0) <= maintenant:
            await _surveiller(t, maintenant)
    if _tour is not None and not _tour.done():
        return
    dus = [t for t in reversed(lister()) if (t["statut"] == "en_attente" or (t["genre"] == "repete" and t["statut"] == "planifie"))
           and (t["prochain"] or 0) <= maintenant]
    if not dus or not _place_pour_un_tour():
        return
    t = modifier(dus[0]["id"], statut="en_cours")
    if t:
        _tour = asyncio.get_running_loop().create_task(_jouer_sans_casser(t), name=f"travail-chat:{t['id']}")


async def _jouer_sans_casser(t: dict[str, Any]) -> None:
    try:
        await _jouer(t)
    except asyncio.CancelledError:
        raise
    except Exception as exc:  # noqa: BLE001 — dit à l'opérateur
        logger.warning("travail de fond %s en échec", t["id"], exc_info=True)
        _clore(t, "echec", "", f"{type(exc).__name__} : {exc}"[:300])
    finally:
        reveiller()


async def _surveiller(t: dict[str, Any], maintenant: float) -> None:
    pas = CADENCE_MIN * 60 if t["quoi"] == "page" else 60
    try:
        arrive, etat, vu = await _regarder(t)
    except Exception as exc:  # noqa: BLE001 — une page en panne se retente ; elle ne se tait pas
        rates = int(t.get("rates") or 0) + 1
        if rates >= 5:
            _clore(t, "echec", "", f"impossible à surveiller : {exc}"[:300])
        else:
            modifier(t["id"], rates=rates, prochain=maintenant + pas, raison=str(exc)[:300])
        return
    if not arrive:
        modifier(t["id"], etat=etat, prochain=maintenant + pas, rates=0, raison="")
        return
    _clore(t, "fini", vu)
    if t.get("puis"):
        try:
            ouvrir("fond", t["session_id"], f"{t['puis']}\n\n[Ce que tu attendais est arrivé : {t['texte']} ({vu}).]")
        except (ValueError, LookupError) as exc:
            modifier(t["id"], raison=f"suite non lancée : {exc}")


async def arreter(ident: str) -> Optional[dict[str, Any]]:
    t = trouver(ident)
    if t is None:
        return None
    if t["statut"] not in OUVERTS:
        return t
    modifier(ident, statut="arrete", raison="arrêté par l'opérateur")
    if t["statut"] == "en_cours" and t["fille"]:
        from backend.conversation.routes import handle_cancel

        await handle_cancel(t["fille"])
    return trouver(ident)


async def _tourner() -> None:
    global _reveil
    _reveil = asyncio.Event()
    while True:
        try:
            await passer()
        except Exception:  # noqa: BLE001
            logger.warning("passage des travaux du chat en échec", exc_info=True)
        try:
            await asyncio.wait_for(_reveil.wait(), PERIODE_S)
        except TimeoutError:
            pass
        _reveil.clear()


def demarrer() -> None:
    """Un tour coupé par l'arrêt du backend est dit, pas rejoué : il a pu écrire la moitié de ce qu'il devait."""
    global _horloge
    for t in lister():
        if t["statut"] == "en_cours":
            if t["genre"] == "repete":
                modifier(t["id"], statut="planifie", raison="interrompu par un redémarrage")
            else:
                modifier(t["id"], statut="echec", raison="interrompu par un redémarrage de Hermes OS")
    if _horloge is None or _horloge.done():
        _horloge = asyncio.get_running_loop().create_task(_tourner(), name="travaux-chat")


def arreter_l_horloge() -> None:
    for tache in (_horloge, _tour):
        if tache is not None:
            tache.cancel()


# ── Pendant ton absence ──────────────────────────────────────────────────


def absence(depuis: float) -> dict[str, Any]:
    """Ce qui a bougé depuis la dernière visite. Rien n'est inventé ni résumé par un modèle : on relit les registres."""
    finis = [t for t in lister() if t["modifie"] >= depuis and (t["statut"] in ("fini", "echec") or (t["genre"] == "repete" and t["essais"]))]
    filles = {t["fille"] for t in lister() if t["genre"] != "objectif"}
    lignes = [{"genre": t["genre"], "titre": "Relecture finie" if t["genre"] == "relecture" else t["texte"][:120],
               "statut": "echec" if t["statut"] == "echec" else "fini", "detail": (t["raison"] or t["resultat"])[:200],
               "session_id": t["fille"] or t["session_id"], "a": t["modifie"]} for t in finis]
    try:
        lignes += _reponses_depuis(depuis, filles)
    except Exception:  # noqa: BLE001 — une source en panne n'efface pas les autres
        logger.debug("réponses de l'absence illisibles", exc_info=True)
    try:
        lignes += _atelier_depuis(depuis)
    except Exception:  # noqa: BLE001
        logger.debug("travaux de l'absence illisibles", exc_info=True)
    return {"depuis": depuis, "lignes": sorted(lignes, key=lambda x: x["a"], reverse=True)[:12], "total": len(lignes)}


def _reponses_depuis(depuis: float, sauf: set[str]) -> list[dict[str, Any]]:
    from sqlalchemy import select

    from backend.conversation.tours import TourRow, _session_db

    debut = datetime.fromtimestamp(depuis).astimezone()
    with _session_db() as s:
        rows = s.execute(select(TourRow).where(TourRow.fin.is_not(None)).order_by(TourRow.debut.desc()).limit(40)).scalars().all()
        vus = [(r.session_id, r.statut, _instant(r.fin), r.raison_fin or "") for r in rows]
    lignes, deja = [], set()
    for sid, statut, fin, raison in vus:
        if fin is None or fin < debut.timestamp() or sid in deja or sid in sauf or statut == "annule":
            continue
        deja.add(sid)
        session = _manager().get_session(sid)
        if session is not None:
            lignes.append({"genre": "reponse", "titre": _titre(session), "statut": "fini" if statut == "termine" else "echec",
                           "detail": raison if statut != "termine" else "", "session_id": sid, "a": fin})
    return lignes


def _instant(brut: Any) -> Optional[float]:
    if isinstance(brut, (int, float)):
        return float(brut)
    try:
        quand = brut if isinstance(brut, datetime) else datetime.fromisoformat(str(brut))
    except ValueError:
        return None
    if quand.tzinfo is None:
        from datetime import UTC

        quand = quand.replace(tzinfo=UTC)
    return quand.timestamp()


def _atelier_depuis(depuis: float) -> list[dict[str, Any]]:
    from backend.factory.service import orchestrateur

    lignes = []
    for t in orchestrateur().store.lister():
        quand = _instant(t.get("modifie_le"))
        if quand is None or quand < depuis or t["statut"] not in ("COMPLETED", "FAILED", "BLOCKED", "PAUSED", "WAITING_APPROVAL"):
            continue
        lignes.append({"genre": "atelier", "titre": t["titre"][:120], "statut": "fini" if t["statut"] == "COMPLETED" else "echec"
                       if t["statut"] == "FAILED" else "attend", "detail": t.get("detail_blocage") or "", "travail_id": t["id"], "a": quand})
    return lignes
