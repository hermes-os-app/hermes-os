"""Ce que Hermes a changé, partout, et de quoi revenir en arrière.

Trois sources, une seule liste : les actions du chat (`mcp_server/cockpit.py`), le carnet (agenda, courses, rappels, notes) et les
fichiers (`security/ecritures_hors_projet.py`, qui garde déjà une copie de chacun). Le geste inverse est écrit ici, action par
action : l'agent dit ce qu'il a fait, jamais comment le défaire. Une action sans inverse le dit au lieu de promettre un « Annuler ».
"""
from __future__ import annotations

import copy
import json
import logging
import re
import threading
import time
import uuid
from typing import Any, Callable, Optional

from fastapi import APIRouter, Body, HTTPException

from backend.core import etat
from backend.core.ecriture_atomique import ecrire_texte

logger = logging.getLogger("hermes_os.historique")
router = APIRouter(prefix="/historique", tags=["historique"])
GARDES = 400
_verrou = threading.RLock()
_ID = re.compile(r"[\w.-]{1,120}")

#: `(méthode, chemin, corps)`, ou `None` quand cette fois-là ne se défait pas.
Inverse = Optional[tuple[str, str, dict[str, Any]]]


def _fichier():
    return etat.chemin("config", "historique.json")


def _lire() -> list[dict[str, Any]]:
    try:
        d = json.loads(_fichier().read_text(encoding="utf-8"))
        return d if isinstance(d, list) else []
    except (OSError, ValueError):
        return []


def _ecrire(lignes: list[dict[str, Any]]) -> None:
    ecrire_texte(_fichier(), json.dumps(lignes[-GARDES:], ensure_ascii=False))


def noter(quoi: str, *, source: str, inverse: Any = None, raison: str = "") -> str:
    ident = uuid.uuid4().hex[:12]
    with _verrou:
        _ecrire([*_lire(), {"id": ident, "le": time.time(), "quoi": quoi[:300], "source": source, "inverse": inverse,
                            "raison": raison, "annulee": False}])
    return ident


# ── Les actions du chat ──────────────────────────────────────────────────


def _sur(valeur: Any) -> str:
    """Un identifiant venu de l'agent ou d'une réponse : jamais un bout de chemin."""
    texte = str(valeur or "")
    if not _ID.fullmatch(texte) or ".." in texte:
        raise ValueError("identifiant inattendu")
    return texte


def _nouveau(prefixe: str, suite: str) -> Callable[[dict, Any, Any], Inverse]:
    def inverse(p: dict, avant: Any, r: Any) -> Inverse:
        d = r if isinstance(r, dict) else {}
        d = d["travail"] if isinstance(d.get("travail"), dict) else d
        return ("POST", f"{prefixe}/{_sur(d.get('id'))}/{suite}", {}) if d.get("id") else None
    return inverse


def _geste(chemin: str, cle: str) -> Callable[[dict, Any, Any], Inverse]:
    return lambda p, avant, r: ("POST", chemin.format(_sur(p.get(cle))), {})


def _regle_creee(p: dict, avant: Any, r: Any) -> Inverse:
    neuves = [x["id"] for x in (r or {}).get("regles") or [] if x["id"] not in (avant or [])]
    return ("DELETE", f"/automatismes/{_sur(neuves[0])}", {}) if len(neuves) == 1 else None


def _regle_retiree(p: dict, avant: Any, r: Any) -> Inverse:
    return ("POST", "/automatismes", {k: v for k, v in avant.items() if k != "id"}) if avant else None


def _role(p: dict, avant: Any, r: Any) -> Inverse:
    chemin = f"/factory/roles/{_sur(p.get('role'))}/modele"
    return ("POST", chemin, {"model": avant}) if avant else ("DELETE", chemin, {})


INVERSES: dict[str, Callable[[dict, Any, Any], Inverse]] = {
    "factory.creer": _nouveau("/factory/travaux", "annuler"),
    "factory.depuis_phrase": _nouveau("/factory/travaux", "annuler"),
    "factory.suite": _nouveau("/factory/travaux", "annuler"),
    "factory.demarrer": _geste("/factory/travaux/{}/pause", "travail"),
    "factory.pause": _geste("/factory/travaux/{}/reprendre", "travail"),
    "factory.reprendre": _geste("/factory/travaux/{}/pause", "travail"),
    "factory.programmer": lambda p, a, r: ("DELETE", f"/factory/programmations/{_sur((r or {}).get('id'))}", {}),
    "factory.ordre": lambda p, a, r: ("POST", "/factory/file", {"ordre": a}) if a else None,
    "factory.changer_modele": _role,
    "factory.modele_par_defaut": _role,
    "chat.arriere_plan": _nouveau("/assistant/travaux", "arreter"),
    "chat.surveiller": _nouveau("/assistant/travaux", "arreter"),
    "chat.repeter": _nouveau("/assistant/travaux", "arreter"),
    "chat.retenir": lambda p, a, r: ("DELETE", f"/assistant/corrections/{_sur((r or {}).get('id'))}", {}),
    "chat.document_ecrire": lambda p, a, r: ("PUT", f"/assistant/document/{_sur(p.get('session_id'))}", {"contenu": a}) if a else None,
    "arsenal.lancer_banc": _nouveau("/banc/mesures", "arreter"),
    "automatismes.creer": _regle_creee,
    "automatismes.activer": lambda p, a, r: ("PATCH", f"/automatismes/{_sur(p.get('regle'))}", {"active": not p.get("active")}),
    "automatismes.supprimer": _regle_retiree,
    "routines.suspendre": _geste("/bridge/agent/routines/{}/reprendre", "routine"),
    "routines.reprendre": _geste("/bridge/agent/routines/{}/suspendre", "routine"),
    "amelioration.commencer": _nouveau("/ameliorations", "abandonner"),
    "amelioration.installer": _geste("/ameliorations/{}/annuler", "amelioration"),
}
#: Leur trace existe déjà ailleurs : la copie du fichier, avec son propre « Annuler ».
DEJA_SUIVIES = frozenset({"fichiers.ecrire", "fichiers.lire"})


def _avant(action: str, p: dict[str, Any]) -> Any:
    """L'état que l'action va remplacer, lu juste avant elle."""
    if action.startswith("automatismes."):
        from backend.automatismes import regles

        toutes = regles.lister()
        return [r["id"] for r in toutes] if action == "automatismes.creer" else next((r for r in toutes if r["id"] == p.get("regle")), None)
    if action == "factory.ordre":
        from backend.factory import service

        return [t["id"] for t in service.file_d_attente()]
    if action in ("factory.changer_modele", "factory.modele_par_defaut"):
        from backend.factory import modeles

        return modeles.store().get(str(p.get("role") or "")) or ""
    if action == "chat.document_ecrire":
        from backend.conversation import document_vivant

        return document_vivant.lire(str(p.get("session_id") or "")).get("contenu") or ""
    return None


_en_cours: dict[str, tuple[str, dict[str, Any], Any]] = {}


@router.post("/avant")
def preparer(corps: dict[str, Any] = Body(...)) -> dict[str, str]:
    """`{"action", "params"}`, juste avant de l'exécuter."""
    from backend.mcp_server.cockpit import _PAR_NOM, LECTURE

    action, p = str(corps.get("action") or ""), corps.get("params") if isinstance(corps.get("params"), dict) else {}
    if action not in _PAR_NOM or _PAR_NOM[action].risque == LECTURE or action in DEJA_SUIVIES:
        return {"id": ""}
    try:
        avant = _avant(action, p)
    except Exception:  # noqa: BLE001 — l'action se fait quand même ; elle ne pourra pas se défaire
        logger.debug("état d'avant illisible pour %s", action, exc_info=True)
        avant = None
    ident = uuid.uuid4().hex[:12]
    with _verrou:
        _en_cours[ident] = (action, p, avant)
        for vieux in list(_en_cours)[:-50]:
            _en_cours.pop(vieux)
    return {"id": ident}


@router.post("/fait/{ident}")
def consigner(ident: str, corps: dict[str, Any] = Body(...)) -> dict[str, str]:
    from backend.mcp_server.cockpit import _PAR_NOM

    with _verrou:
        action, p, avant = _en_cours.pop(ident, ("", {}, None))
    if not action:
        raise HTTPException(404, "action inconnue ou déjà consignée")
    a, inverse = _PAR_NOM[action], None
    try:
        inverse = INVERSES[action](p, avant, corps.get("resultat")) if action in INVERSES else None
    except (ValueError, KeyError, TypeError, AttributeError):
        logger.debug("inverse introuvable pour %s", action, exc_info=True)
    sujet = next((str(p[k]) for k in ("titre", "phrase", "texte", "quoi", "role", "travail", "regle", "routine", "fichier", "application") if p.get(k)), "")
    return {"id": noter(a.aide + (f" : {sujet}" if sujet else ""), source="chat", inverse=inverse and list(inverse),
                        raison="" if inverse else "cette action ne se défait pas")}


# ── Le carnet ────────────────────────────────────────────────────────────

RUBRIQUES = {"notes": "note", "agenda": "rendez-vous", "rappels": "rappel", "souvenirs": "souvenir", "memos": "mémo", "sante": "mesure",
             "anniversaires": "anniversaire", "repas": "repas", "placard": "au placard,", "favoris": "plat favori"}


def etat_du_carnet(d: dict[str, Any]) -> dict[str, tuple[str, dict[str, Any]]]:
    """Chaque entrée par identifiant, avec sa rubrique. Copiée en profondeur : un article change dans le détail de ses repas. Les minuteurs n'y sont pas : ils ne durent pas."""
    vus = {e["id"]: (r, copy.deepcopy(e)) for r in RUBRIQUES for e in d.get(r) or [] if isinstance(e, dict) and "id" in e and e.get("genre") != "minuteur"}
    for nom, liste in (d.get("listes") or {}).items():
        vus.update({a["id"]: (f"listes:{nom}", copy.deepcopy(a)) for a in liste if isinstance(a, dict) and "id" in a})
    return vus


def noter_le_carnet(avant: dict[str, tuple[str, dict]], apres: dict[str, tuple[str, dict]]) -> None:
    changes = [i for i in {**avant, **apres} if avant.get(i) != apres.get(i)]
    if not changes:
        return
    ajoutes, retires = [i for i in changes if i not in avant], [i for i in changes if i not in apres]
    verbe = "ajouté" if len(ajoutes) == len(changes) else "retiré" if len(retires) == len(changes) else "modifié"

    def nom(i: str) -> str:
        rubrique, e = apres.get(i) or avant[i]
        return f"{RUBRIQUES.get(rubrique, 'article')} « {str(e.get('texte') or e.get('titre') or e.get('nom') or e.get('plat') or '')[:60]} »"

    quoi = nom(changes[0]) + (f" et {len(changes) - 1} de plus" if len(changes) > 1 else "")
    noter(f"{quoi[0].upper()}{quoi[1:]} : {verbe}", source="carnet",
          inverse={"avant": {i: avant.get(i) for i in changes}, "apres": {i: apres.get(i) for i in changes}})


# ── Lire et annuler ──────────────────────────────────────────────────────


def lister(limite: int = 60) -> list[dict[str, Any]]:
    from backend.security import ecritures_hors_projet

    lignes = [{"id": x["id"], "le": x["le"], "quoi": x["quoi"], "source": x["source"], "annulable": bool(x["inverse"]) and not x["annulee"],
               "annulee": x["annulee"], "raison": x["raison"]} for x in _lire()]
    lignes += [{"id": f"fichier:{c['id']}", "le": c["le"], "quoi": f"{c['chemin']} : {'modifié' if c['existait'] else 'créé'}", "source": "fichier",
                "annulable": not c["annulee"], "annulee": c["annulee"], "raison": ""} for c in ecritures_hors_projet.lister(limite=limite)]
    return sorted(lignes, key=lambda x: x["le"], reverse=True)[:limite]


@router.get("")
def lire() -> dict[str, Any]:
    return {"lignes": lister()}


async def _defaire(methode: str, chemin: str, corps: dict[str, Any]) -> None:
    import httpx

    from backend.mcp_server.cockpit import DELAI_ROUTE_S, base_de_l_api
    from backend.security.jeton_api import jeton

    async with httpx.AsyncClient(timeout=DELAI_ROUTE_S, headers={"X-Hermes-Token": jeton()}) as client:
        r = await client.request(methode, base_de_l_api() + chemin, **({} if methode == "DELETE" else {"json": corps}))
    if r.status_code >= 400:
        try:
            detail = r.json().get("detail")
        except (ValueError, AttributeError):
            detail = ""
        raise HTTPException(409, f"impossible de revenir en arrière : {detail or r.status_code}")


@router.post("/{ident}/annuler")
async def annuler(ident: str) -> dict[str, Any]:
    if ident.startswith("fichier:"):
        from backend.security import ecritures_hors_projet

        try:
            ecritures_hors_projet.annuler(ident.removeprefix("fichier:"))
        except KeyError as exc:
            raise HTTPException(404, "cette copie n'existe plus") from exc
        except OSError as exc:
            raise HTTPException(409, str(exc)) from exc
        return lire()
    ligne = next((x for x in _lire() if x["id"] == ident), None)
    if ligne is None:
        raise HTTPException(404, "ligne inconnue")
    if ligne["annulee"] or not ligne["inverse"]:
        raise HTTPException(409, ligne["raison"] or "déjà annulé")
    if isinstance(ligne["inverse"], dict):
        from backend.jarvis.carnet import carnet

        try:
            carnet().remettre(ligne["inverse"]["avant"], ligne["inverse"]["apres"])
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc
    else:
        await _defaire(*ligne["inverse"])
    with _verrou:
        lignes = _lire()
        for x in lignes:
            if x["id"] == ident:
                x["annulee"] = True
        _ecrire(lignes)
    return lire()
