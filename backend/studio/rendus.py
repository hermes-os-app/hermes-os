"""La mémoire des rendus du Studio : quels réglages ont fait quel fichier (2026-12-11).

Un rush retrouvé trois jours après ne disait plus rien de sa consigne, de sa graine ni de ses références : il fallait
relire les journaux des scripts. Chaque plan terminé laisse ici une ligne, que l'écran relit pour « reprendre ces
réglages », pour retrouver le latent d'un brouillon à agrandir, et pour annoncer une durée d'après les derniers
rendus plutôt que d'après une estimation.
"""

from __future__ import annotations

import json
import logging
import os
import statistics
import threading
from typing import Any

from backend.studio import emplacements

logger = logging.getLogger("hermes_os.studio.rendus")


def chemin() -> str:
    return emplacements.travail("nuit", "rendus.jsonl")


def memoriser(plan: Any) -> None:
    """Une ligne par plan terminé. N'échoue jamais : le rendu, lui, est déjà sur le disque."""
    ligne = {"le": plan.fin, "identifiant": plan.identifiant, "workflow": plan.gabarit, "consigne": plan.consigne,
             "parametres": plan.parametres, "jeton": plan.jeton, "fichiers": plan.fichiers,
             "duree_s": round(plan.duree_s, 1)}
    try:
        os.makedirs(os.path.dirname(chemin()), exist_ok=True)
        with _VERROU, open(chemin(), "a", encoding="utf-8") as f:  # pas pendant une réécriture
            f.write(json.dumps(ligne, ensure_ascii=False) + "\n")
    except (OSError, TypeError, ValueError):
        logger.warning("rendu non mémorisé : %s", plan.identifiant, exc_info=True)


def envoyer_si_demande(plan: Any) -> None:
    """« Envoyer à la fin » : le dernier fichier du plan part sur Telegram, dans un fil à part pour ne pas retenir le
    plan suivant (2026-12-11). N'échoue jamais : un envoi raté se lit dans le journal, le rendu reste sur le disque."""
    if not getattr(plan, "envoyer", False) or not plan.fichiers:
        return

    def envoyer() -> None:
        from pathlib import Path

        from backend.services import telegram
        try:
            r = telegram.envoyer_fichier(Path(plan.fichiers[-1]), f"{plan.identifiant} — {Path(plan.fichiers[-1]).name}")
        except Exception:  # noqa: BLE001 - jamais au prix de la file
            logger.warning("envoi Telegram de %s impossible", plan.identifiant, exc_info=True)
            return
        if not r.get("envoye"):
            logger.warning("%s non envoyé sur Telegram : %s", plan.identifiant, r.get("raison"))

    threading.Thread(target=envoyer, name=f"telegram-{plan.identifiant}", daemon=True).start()


#: Déclarés dans `event_wiring`.
STUDIO_EVENTS = {"rendu_termine": "studio.rendu.termine", "rendu_echoue": "studio.rendu.echoue"}


def _quand_prevenir() -> str:
    """Le choix fait dans la File de l'écran ; sans choix lisible, chaque rendu prévient."""
    try:
        with open(emplacements.travail("nuit", "notifications.json"), encoding="utf-8") as f:
            return str(json.load(f).get("quand") or "chaque")
    except (OSError, ValueError, AttributeError):
        return "chaque"


def prevenir(plan: Any, en_attente: int = 0) -> None:
    """Annonce la fin d'un plan au concentrateur d'événements : le téléphone abonné est prévenu (demandé par
    l'opérateur le 2026-12-16). Un plan abandonné n'a pas été rendu, et un morceau de visages n'est pas un rendu : ni
    l'un ni l'autre ne sonne. N'échoue jamais."""
    etat = str(getattr(plan.etat, "value", plan.etat))
    echec = etat == "echoue"
    p = plan.parametres or {}
    if etat in ("en_attente", "en_cours", "abandonne") or (
            not echec and p.get("visages_de") and not p.get("visages_morceaux")):
        return
    quand = _quand_prevenir()
    if quand == "jamais" or (quand == "echec" and not echec) or (quand == "fin" and en_attente and not echec):
        return
    try:
        from backend.core.event_hub import get_event_hub

        get_event_hub().publish(STUDIO_EVENTS["rendu_echoue" if echec else "rendu_termine"], {
            "identifiant": plan.identifiant, "workflow": plan.gabarit, "duree_s": round(plan.duree_s, 1),
            "raison": plan.raison, "en_attente": en_attente})
    except Exception:  # noqa: BLE001 - jamais au prix de la file
        logger.warning("fin de %s non annoncée", plan.identifiant, exc_info=True)


def lire() -> list[dict[str, Any]]:
    """Du plus récent au plus ancien. Une ligne abîmée est sautée, pas toute la mémoire."""
    lignes = []
    try:
        with open(chemin(), encoding="utf-8") as f:
            for brut in f:
                try:
                    d = json.loads(brut)
                except json.JSONDecodeError:
                    continue
                if isinstance(d, dict):
                    lignes.append(d)
    except OSError:
        return []
    return lignes[::-1]


def par_fichier() -> dict[str, dict[str, Any]]:
    sortie: dict[str, dict[str, Any]] = {}
    for r in lire():
        for f in r.get("fichiers") or []:
            sortie.setdefault(os.path.realpath(f), r)
    return sortie


_VERROU = threading.Lock()


def remplacer(valeur: Any, correspondances: dict[str, str]) -> Any:
    """Les chemins d'un objet JSON, suivis après un déplacement : `avant` ou `avant/…` devient `apres`."""
    if isinstance(valeur, str):
        for avant, apres in correspondances.items():
            if valeur == avant or valeur.startswith(avant.rstrip("/") + "/"):
                return apres + valeur[len(avant):]
        return valeur
    if isinstance(valeur, list):
        return [remplacer(v, correspondances) for v in valeur]
    if isinstance(valeur, dict):
        return {k: remplacer(v, correspondances) for k, v in valeur.items()}
    return valeur


def reecrire(correspondances: dict[str, str], *, sauvegarde: str = "") -> int:
    """Suivre des fichiers ou dossiers déplacés : chaque chemin absolu `avant` (ou sous `avant/`) devient `apres`.

    Sans cela, un rush déplacé perdait sa recette : l'écran la cherche par le chemin du fichier (2026-12-12). Les
    lignes illisibles sont gardées telles quelles ; l'écriture est atomique. Rend le nombre de lignes changées.
    """
    if not correspondances:
        return 0
    with _VERROU:
        try:
            with open(chemin(), encoding="utf-8") as f:
                brutes = f.readlines()
        except OSError:
            return 0
        if sauvegarde:
            with open(sauvegarde, "w", encoding="utf-8") as f:
                f.writelines(brutes)
        changees, sortie = 0, []
        for brut in brutes:
            try:
                d = json.loads(brut)
            except json.JSONDecodeError:
                sortie.append(brut)
                continue
            if isinstance(d, dict):
                neuf = {k: (remplacer(v, correspondances) if k in ("fichiers", "parametres") else v) for k, v in d.items()}
                if neuf != d:
                    changees += 1
                    brut = json.dumps(neuf, ensure_ascii=False) + "\n"
            sortie.append(brut)
        provisoire = f"{chemin()}.{os.getpid()}.tmp"
        with open(provisoire, "w", encoding="utf-8") as f:
            f.writelines(sortie)
        os.replace(provisoire, chemin())
        return changees


def minutes_typiques(dernieres: int = 5) -> dict[str, float]:
    """La durée médiane des derniers rendus de chaque workflow."""
    durees: dict[str, list[float]] = {}
    for r in lire():
        d = durees.setdefault(str(r.get("workflow") or ""), [])
        if len(d) < dernieres and r.get("duree_s"):
            d.append(float(r["duree_s"]))
    return {w: round(statistics.median(d) / 60, 1) for w, d in durees.items() if w and d}


__all__ = ["STUDIO_EVENTS", "chemin", "envoyer_si_demande", "lire", "memoriser", "minutes_typiques", "par_fichier", "prevenir", "reecrire", "remplacer"]
