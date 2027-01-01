"""« Vérifier Hermes OS » : le diagnostic d'installation, lancé depuis la Garde (audit A16, 2026-12-23).

`python -m backend.diagnostic` existait, mais il fallait connaître la commande : le modèle du résumé a manqué deux mois sans
qu'aucun écran ne le dise. Cette route n'ajoute aucun contrôle. Elle lance le même, en lecture seule (rien n'est démarré,
aucun modèle n'est chargé), met ce qui échoue en tête et remplace les identifiants par des noms.

`GET` rend le dernier résultat sans rien lancer : l'écran peut l'interroger sans coût. `POST` lance le contrôle (3 à 4 s).
"""
from __future__ import annotations

import asyncio
import time
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from backend import diagnostic
from backend.mobile import noms

router = APIRouter()

_DERNIER: dict[str, Any] | None = None
_VERROU = asyncio.Lock()

STATUTS = {diagnostic.ECHEC: "echec", diagnostic.ALERTE: "alerte", diagnostic.OK: "ok"}
_ORDRE = {"echec": 0, "alerte": 1, "ok": 2}

DOMAINES = {
    "binaire": "Moteur des modèles", "moteur": "Carte graphique et moteur", "agent": "Hermes Agent", "service": "Service",
    "modèle": "Fichier de modèle", "voix": "Voix", "vram": "Mémoire de la carte", "routines": "Routines",
    "fenêtre": "Modèle du rôle", "sauvegarde": "Sauvegarde", "essais": "Essais de la semaine",
}
SUJETS = {
    "hermes-os-backend.service": "serveur de Hermes OS", "hermes-os-frontend.service": "interface",
    "hermes-os-embedding.socket": "recherche dans la mémoire", "hermes-os-decide.socket": "routage des demandes",
    "hermes-os-resume.socket": "souvenirs tirés du chat",
    "service embedding": "recherche dans la mémoire", "service resume": "souvenirs tirés du chat",
    "service decide": "routage des demandes", "service laya": "ancien routage",
    "transcription": "écoute", "synthese": "parole", "ticker tiers": "aucune exécution hors de Hermes OS",
    "table rocBLAS": "table de calcul de la carte",
    "carte": "lecture de l'occupation", "copie": "copie de la semaine", "restauration": "essai de restauration",
    "tests lents": "tests lents", "essai de nuit": "essai de nuit",
}


#: Ce qu'un clic a le droit de relancer : un service que Hermes OS a posé, voulu par le préréglage, et trouvé arrêté. Rien
#: n'est activé, installé ni téléchargé ici ; un service éteint exprès n'est pas un échec, donc jamais proposé.
RELANCABLES = frozenset(unite for unite, _, _ in diagnostic.SERVICES if unite != "hermes-os-backend.service")


def _reparable(c: diagnostic.Constat) -> bool:
    return c.domaine == "service" and c.statut == diagnostic.ECHEC and c.sujet in RELANCABLES


def _titre(c: diagnostic.Constat) -> str:
    domaine = DOMAINES.get(c.domaine, c.domaine.capitalize())
    if c.domaine == "fenêtre":
        return f"{domaine} « {noms.role(c.sujet)} »"
    if c.domaine in {"binaire", "moteur", "agent"}:
        return domaine
    return f"{domaine} : {SUJETS.get(c.sujet, c.sujet)}"


def composer(constats: list[diagnostic.Constat], *, a: float, duree_s: float) -> dict[str, Any]:
    lignes = [
        {"domaine": c.domaine, "sujet": c.sujet, "titre": _titre(c), "statut": STATUTS.get(c.statut, "alerte"),
         "raison": c.raison, "reparable": _reparable(c), "action": c.action if c.statut != diagnostic.OK else ""}
        for c in constats
    ]
    lignes.sort(key=lambda ligne: _ORDRE[ligne["statut"]])
    bilan = {statut: sum(ligne["statut"] == statut for ligne in lignes) for statut in _ORDRE}
    return {"verifie_a": a, "duree_s": round(duree_s, 1), "bilan": bilan, "constats": lignes}


@router.get("/system/verification-generale")
async def derniere_verification() -> dict[str, Any]:
    return {"dernier": _DERNIER}


@router.post("/system/verification-generale")
async def verifier_hermes_os() -> dict[str, Any]:
    """Lecture seule. Hors de la boucle : les contrôles lancent `systemctl` et `llama-server --version`."""
    global _DERNIER
    demande = time.time()
    async with _VERROU:
        # Un double clic ne refait pas le tour : le résultat arrivé pendant l'attente répond aux deux.
        if _DERNIER is None or _DERNIER["verifie_a"] < demande:
            depart = time.monotonic()
            constats = await asyncio.to_thread(diagnostic.diagnostiquer)
            _DERNIER = composer(constats, a=time.time(), duree_s=time.monotonic() - depart)
        return {"dernier": _DERNIER}


class Reparation(BaseModel):
    sujet: str


@router.post("/system/verification-generale/reparer")
async def reparer(demande: Reparation) -> dict[str, Any]:
    """Relancer un service arrêté, puis revérifier : c'est le nouveau contrôle qui dit si la réparation a tenu."""
    constats = await asyncio.to_thread(diagnostic.diagnostiquer)
    if not any(_reparable(c) and c.sujet == demande.sujet for c in constats):
        raise HTTPException(409, "Ce point ne se répare pas d'ici, ou il va déjà bien.")
    await asyncio.to_thread(diagnostic._systemctl, "start", demande.sujet)
    return await verifier_hermes_os()


_ESSAI: set[asyncio.Task[Any]] = set()


@router.get("/system/essai-de-nuit")
async def lire_essai_de_nuit() -> dict[str, Any]:
    from backend import essai_de_nuit

    r = await asyncio.to_thread(essai_de_nuit.resultat)
    return {"en_cours": bool(_ESSAI), "le": (r or {}).get("le"),
            "essais": [{"nom": essai_de_nuit.LIBELLES.get(n, n), "etat": e.get("etat"), "dit": e.get("dit"), "duree_s": e.get("duree_s")}
                       for n, e in ((r or {}).get("essais") or {}).items()]}


@router.post("/system/essai-de-nuit")
async def jouer_l_essai() -> dict[str, Any]:
    """Le jouer maintenant, sur demande : refusé si la carte sert à autre chose."""
    from backend import essai_de_nuit

    if not _ESSAI:
        if not await asyncio.to_thread(essai_de_nuit._libre):
            raise HTTPException(409, "La carte sert à autre chose. L'essai se jouera cette nuit.")
        t = asyncio.create_task(essai_de_nuit.passer(borne=False), name="essai-a-la-demande")
        _ESSAI.add(t)
        t.add_done_callback(_ESSAI.discard)
    return await lire_essai_de_nuit()
