"""Profils contextuels : une voix et un débit par situation.

Cinq situations — quotidien, briefing, alerte, lecture, nuit — dont chacune
peut redéfinir la voix du serveur, le débit, et citer un profil de la
bibliothèque. Le **réglage manuel prime** : un contexte n'est appliqué que
si l'appelant le **nomme** (`/speak` avec `contexte`). Rien ici ne devine la
situation (pas d'horloge pour « nuit », pas de détection d'alerte) : un
automatisme qui change la voix sans qu'on l'ait demandé est exactement ce que
la préférence « mode vocal » existe pour éviter. Le contexte appliqué est
annoncé dans `X-Hermes-Contexte`.

Le profil cité est **mémorisé** ; il n'est **appliqué** que si Pocket TTS peut
réellement parler avec lui (moteur installé, empreinte du profil `pret`, voir
`pocket_tts.rendu_pret`). Sinon `profil_applique` reste faux dans la réponse —
l'interface ne prétend pas qu'une voix clonée parle.
"""
from __future__ import annotations

import json
import re
from dataclasses import replace
from pathlib import Path
from typing import Any

from backend.core import etat
from backend.core.ecriture_atomique import ecrire_texte

CONTEXTES = ("quotidien", "briefing", "alerte", "lecture", "nuit")
_VOIX = re.compile(r"^pocket/[a-z][a-z0-9_]{0,40}$")
#: Les voix du Studio (Drama 3) ne se donnent qu'au briefing : elles prennent la carte entière plusieurs minutes, ce
#: qu'aucune réponse parlée ne peut attendre.
_VOIX_STUDIO = re.compile(r"^drama/[a-z0-9][a-z0-9\-]{0,40}$")
CONTEXTES_STUDIO = ("briefing",)
_ID = re.compile(r"^[0-9a-f]{32}$")
DEBIT_MIN, DEBIT_MAX = 0.5, 2.0


class ContexteInvalide(ValueError):
    pass


def _fichier() -> Path:
    d = etat.resoudre_racine() / "voix"
    d.mkdir(parents=True, exist_ok=True)
    return d / "contextes.json"


def lire() -> dict[str, dict[str, Any]]:
    try:
        brut = json.loads(_fichier().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {k: v for k, v in brut.items() if k in CONTEXTES and isinstance(v, dict)} if isinstance(brut, dict) else {}


def enregistrer(contextes: Any) -> dict[str, dict[str, Any]]:
    if not isinstance(contextes, dict):
        raise ContexteInvalide("un objet {contexte: réglages} est attendu")
    propres: dict[str, dict[str, Any]] = {}
    for nom, r in contextes.items():
        if nom not in CONTEXTES:
            raise ContexteInvalide(f"contexte inconnu : {nom}")
        if not isinstance(r, dict):
            raise ContexteInvalide(f"{nom} : un objet est attendu")
        voix, debit, profil = r.get("voix_serveur"), r.get("debit"), r.get("profil_id")
        du_studio = nom in CONTEXTES_STUDIO and isinstance(voix, str) and _VOIX_STUDIO.fullmatch(voix)
        if voix is not None and not du_studio and not (isinstance(voix, str) and _VOIX.fullmatch(voix)):
            raise ContexteInvalide(f"{nom} : voix invalide")
        if debit is not None and (isinstance(debit, bool) or not isinstance(debit, (int, float))
                                  or not DEBIT_MIN <= debit <= DEBIT_MAX):
            raise ContexteInvalide(f"{nom} : débit entre {DEBIT_MIN} et {DEBIT_MAX}")
        if profil is not None and not (isinstance(profil, str) and _ID.fullmatch(profil)):
            raise ContexteInvalide(f"{nom} : identifiant de profil invalide")
        if profil is not None:
            from backend.voice import profils
            profils.lire(profil)  # lève si le profil n'existe pas
        propres[nom] = {"voix_serveur": voix, "debit": debit, "profil_id": profil}
    ecrire_texte(_fichier(), json.dumps(propres, ensure_ascii=False, indent=2))
    return propres


def voix_studio(nom: str) -> str | None:
    """La voix du Studio choisie pour ce contexte. Le profil cité à côté reste : c'est lui qui parle si elle échoue."""
    voix = (lire().get(nom) or {}).get("voix_serveur")
    return voix if nom in CONTEXTES_STUDIO and isinstance(voix, str) and _VOIX_STUDIO.fullmatch(voix) else None


def profils_references() -> set[str]:
    """Les profils cités par un contexte — la suppression les refuse."""
    return {r["profil_id"] for r in lire().values() if r.get("profil_id")}


def appliquer(nom: str | None, preferences: Any) -> tuple[Any, dict[str, Any] | None]:
    """Les préférences **pour ce contexte**, et ce qui a réellement changé.

    Un nom inconnu lève : une faute de frappe ne doit pas se lire « quotidien »."""
    if not nom:
        return preferences, None
    if nom not in CONTEXTES:
        raise ContexteInvalide(f"contexte inconnu : {nom}")
    r = lire().get(nom) or {}
    changements = {}
    if r.get("voix_serveur") and not voix_studio(nom):
        changements["voix_serveur"] = r["voix_serveur"]
    if r.get("debit") is not None:
        changements["debit"] = float(r["debit"])
    profil_applique = False
    if r.get("profil_id"):
        from backend.voice import pocket_tts

        # Un profil cité l'emporte sur la voix préréglée du même contexte, mais seulement s'il peut parler.
        if pocket_tts.statut()[0] != "dependance_manquante" and pocket_tts.rendu_pret(r["profil_id"]):
            changements["voix_serveur"] = f"profil/{r['profil_id']}"
            profil_applique = True
    return (replace(preferences, **changements) if changements else preferences), {
        "contexte": nom, "change": sorted(changements),
        "profil_cite": r.get("profil_id"), "profil_applique": profil_applique}
