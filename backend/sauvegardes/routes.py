"""Les sauvegardes dans la Garde (audit C9). La copie elle-même est faite par `hermes-os-sauvegarde.timer`, pas ici."""
from __future__ import annotations

import os
import subprocess
import time
from datetime import date
from typing import Any

from fastapi import APIRouter, Body, HTTPException
from fastapi.responses import FileResponse
from starlette.background import BackgroundTask

from backend.core import etat
from backend.diagnostic import _systemctl
from backend.sauvegardes import chiffre, copie, lisible, valise
from backend.stockage.disques import autres_disques

router = APIRouter(prefix="/sauvegardes", tags=["sauvegardes"])

MINUTEUR = "hermes-os-sauvegarde.timer"
#: Le même rendez-vous sous Windows : le dimanche à 12 h 30, rattrapé au démarrage suivant si le PC était éteint.
TACHE = "\\HermesOS\\sauvegarde"
_estimation: tuple[float, dict[str, Any]] | None = None


def _programmee() -> bool:
    if os.name != "nt":
        return _systemctl("is-enabled", MINUTEUR) == "enabled"
    return subprocess.run(["schtasks", "/query", "/tn", TACHE], capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW).returncode == 0


def _programmer(oui: bool) -> None:
    if os.name != "nt":
        _systemctl("enable" if oui else "disable", "--now", MINUTEUR)
        return
    from installer.systeme import RACINE, python_du_venv
    from installer.windows import _litteral, commande_powershell

    if oui:
        python = python_du_venv(RACINE).with_name("pythonw.exe")
        script = "\n".join((
            "$ErrorActionPreference = 'Stop'",
            f"$a = New-ScheduledTaskAction -Execute {_litteral(python)} -Argument '-X utf8 -m backend.sauvegardes' -WorkingDirectory {_litteral(RACINE)}",
            "$q = New-ScheduledTaskTrigger -Weekly -DaysOfWeek Sunday -At '12:30'",
            "$r = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit ([TimeSpan]::FromHours(6))",
            "Register-ScheduledTask -TaskPath '\\HermesOS\\' -TaskName 'sauvegarde' -Action $a -Trigger $q -Settings $r -Force | Out-Null"))
        subprocess.run(commande_powershell(script), capture_output=True, timeout=60, creationflags=subprocess.CREATE_NO_WINDOW)
    elif _programmee():
        subprocess.run(["schtasks", "/delete", "/tn", TACHE, "/f"], capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)


def _estimer() -> dict[str, Any]:
    """Une à deux secondes de lecture : gardée une heure, l'écran se relit plus souvent que l'état ne change de taille."""
    global _estimation
    if _estimation is None or time.time() - _estimation[0] > 3600:
        _estimation = (time.time(), copie.estimer())
    return _estimation[1]


@router.get("")
def lire() -> dict[str, Any]:
    return {"reglages": copie.reglages(), "disques": autres_disques(etat.racine()), "resultats": copie.resultats(),
            "estimation": _estimer(), "cle": str(chiffre.fichier_de_cle()) if chiffre.fichier_de_cle().is_file() else "",
            "programmee": _programmee()}


@router.put("/reglages")
def regler(corps: dict[str, Any] = Body(...)) -> dict[str, Any]:
    dossiers = corps.get("dossiers") or []
    if not isinstance(dossiers, list):
        raise HTTPException(422, "« dossiers » : une liste de chemins")
    try:
        copie.regler(str(corps.get("disque") or ""), str(corps.get("disque_chiffre") or ""), [str(x) for x in dossiers])
    except copie.SauvegardeImpossible as exc:
        raise HTTPException(422, str(exc)) from exc
    # Choisir un disque vaut programmation : sans cela, l'écran montrerait un réglage que rien n'exécute.
    r = copie.reglages()
    _programmer(bool(r["disque"] or r["disque_chiffre"]))
    return lire()


# ── La valise : tout dans un fichier, pour un autre PC ─────────────────


@router.get("/export")
def exporter() -> FileResponse:
    """Toutes ses données en texte, JSON et fichiers ordinaires. Le fichier part, puis disparaît du disque."""
    chemin, _ = lisible.faire()
    return FileResponse(chemin, media_type="application/zip", filename=f"mes-donnees-hermes-os-{date.today().isoformat()}.zip",
                        background=BackgroundTask(chemin.unlink, missing_ok=True))


@router.get("/valise")
def valise_lire() -> dict[str, Any]:
    return valise.lire()


@router.post("/valise")
def valise_faire(corps: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """`fichier` absent : en faire une. Présent : l'ouvrir et la vérifier, sans rien remplacer avant le prochain démarrage."""
    try:
        if corps.get("fichier"):
            return valise.lancer("ouvrir", fichier=str(corps["fichier"]), phrase=str(corps.get("phrase") or ""))
        return valise.lancer("faire", phrase=str(corps.get("phrase") or ""))
    except valise.ValiseImpossible as exc:
        raise HTTPException(422, str(exc)) from exc


@router.delete("/valise")
def valise_annuler() -> dict[str, Any]:
    valise.annuler()
    return valise.lire()
