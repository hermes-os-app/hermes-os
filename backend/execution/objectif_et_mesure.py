"""L'objectif déposé dans le projet, et ce qu'un tour a coûté (sortis de `task_executor.py` le 2026-12-28)."""
from __future__ import annotations

import logging
import time
from pathlib import Path
from typing import Any

logger = logging.getLogger("hermes_os.execution.objectif_et_mesure")


#: Au-delà de cette taille, l'objectif n'est envoyé en entier qu'une fois par
#: session ; les tâches suivantes en reçoivent un rappel. Run 8 du
#: 2026-10-07 : ~15 000 caractères (demande et annexe des images) répétés à
#: chacune des six tâches, dans une session qui les avait déjà tous.
SEUIL_RAPPEL_OBJECTIF = 2000


FICHIER_OBJECTIF = ".hermes/objectif.md"


#: Lu par `config/hooks/garde_workspace.py` ; vit le temps d'un tour.
FICHIER_PERIMETRE = ".hermes/perimetre.txt"


def _retirer_perimetre(workspace: str) -> None:
    # Hors d'un tour de mission — le chat sur le même projet — rien n'est
    # interdit : un périmètre oublié refuserait des écritures légitimes.
    try:
        (Path(workspace) / FICHIER_PERIMETRE).unlink(missing_ok=True)
    except OSError:
        logger.debug("périmètre non retiré dans %s", workspace, exc_info=True)


def _rappel_objectif(brief: str) -> str:
    return (brief[:600].rstrip() + " […]\n\n(Objective given in full at the start "
            f"of this session, and kept in {FICHIER_OBJECTIF} — re-read it if "
            "your context was compacted or a detail is missing.)")


def _deposer_objectif(workspace: str, brief: str) -> None:
    """L'objectif entier, là où l'agent peut le relire après une compression.

    `.hermes/` est le dossier de Hermes OS dans le workspace (journal du
    projet, HOS-123) : hors des livrables, et exclu de la vérification."""
    try:
        chemin = Path(workspace) / FICHIER_OBJECTIF
        chemin.parent.mkdir(parents=True, exist_ok=True)
        chemin.write_text(brief + "\n", encoding="utf-8")
    except OSError:
        logger.warning("objectif non déposé dans %s", workspace, exc_info=True)


def _mesure_du_tour(avant: tuple[int, int, int], apres: tuple[int, int, int]) -> dict:
    """Ce que llama-server a compté entre deux relevés du relais.

    `prompt_tokens` est la **somme** des entrées de chaque appel du tour —
    ce que le modèle a réellement lu, contexte relu à chaque appel compris.
    """
    entree, sortie, appels = (b - a for a, b in zip(avant, apres))
    if appels <= 0:
        return {}
    return {"prompt_tokens": entree, "completion_tokens": sortie, "appels_modele": appels}


# Rough token estimate, used only when the runtime does not report counts.
# Flagged as an estimate in the metadata so telemetry never presents it as
# measured — the point of R-001 is that reported numbers are real.
_CHARS_PER_TOKEN = 4


async def _avec_wattmetre(coro: Any, sink: dict[str, Any], fabrique: Any = None) -> Any:
    """Exécuter `coro` en échantillonnant le capteur de puissance de la carte.

    Sans capteur (`power1_average` absent), rien n'est mesuré et `sink`
    reste vide — NO SENSOR = NOT MEASURED, jamais 0. Avec capteur, `sink`
    reçoit l'énergie de l'appel (traîne du capteur comprise, voir
    `benchmark_suite/energie.py`) et la puissance de repos lue juste avant.
    L'attribution à la tâche (run exclusif ou non) se décide plus loin,
    par celui qui lit `ressources_physiques`.
    """
    try:
        from backend.benchmark_suite.energie import Wattmetre, bilan

        wattmetre = (fabrique or Wattmetre)()
    except Exception:  # pragma: no cover - module de mesure indisponible
        return await coro
    if not getattr(wattmetre, "disponible", False):
        return await coro
    debut = time.perf_counter()
    wattmetre.demarrer()
    fin = None
    try:
        resultat = await coro
        fin = time.perf_counter()
        return resultat
    finally:
        fin = fin or time.perf_counter()
        try:
            await wattmetre.arreter()
            mesure = bilan(wattmetre.echantillons, debut=debut, premier_jeton=None,
                           fin=fin, jetons_sortie=None, repos_w=wattmetre.repos_w)
            if mesure.get("energy_j") is not None:
                sink.update({"energy_j": mesure["energy_j"],
                             "power_avg_w": mesure.get("power_avg_w"),
                             "power_idle_w": mesure.get("power_idle_w"),
                             "duration_s": round(fin - debut, 3),
                             "sensor": "amdgpu power1_average (puce, pas la prise)"})
        except BaseException:  # pragma: no cover - une mesure ne casse jamais l'appel
            logger.debug("mesure d'énergie abandonnée", exc_info=True)


def _estimate_tokens(text: str) -> int:
    return max(1, len(text) // _CHARS_PER_TOKEN) if text else 0
