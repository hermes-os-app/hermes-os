"""Windows : les services par tâches planifiées de l'utilisateur, à l'ouverture de sa session.

**Simulé, non démontré** : rien ici n'a tourné sur une machine Windows. Les tests vérifient les commandes produites.

Une tâche planifiée plutôt qu'un service Windows : un service exige les droits d'administration, tourne hors de la session
et n'y voit ni la carte graphique de l'utilisateur ni son dossier personnel. C'est le même contrat que `systemd --user`.

    python -m installer.windows backend     # ce que lance la tâche : le service, sortie dans un journal
"""
from __future__ import annotations

import base64
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Callable, Optional

from .langue import tr
from .systeme import RACINE, WINDOWS, Execution, python_du_venv

DOSSIER_TACHES = "\\HermesOS\\"
SERVICES = ("backend", "frontend", "petits-modeles")
#: Celle-ci n'existe que si le Studio est installé (`installer.studio_windows`) et ne part qu'à la demande.
A_LA_DEMANDE = ("comfyui",)
#: La mise à jour (`installer.maj_windows`) : une tâche, parce qu'un enfant du backend mourrait avec lui (`mourir_ensemble`).
MISE_A_JOUR = "maj"
REDEMARRAGE = "redemarrer"


def _litteral(texte: object) -> str:
    """Chaîne PowerShell entre apostrophes : `C:\\Users\\L'Hermite` ne doit pas fermer la chaîne."""
    return "'" + str(texte).replace("'", "''") + "'"


def script_enregistrer(racine: Path, *, active: bool = True) -> str:
    # pythonw : pas de console ouverte en permanence sur le bureau.
    python = python_du_venv(racine, WINDOWS).with_name("pythonw.exe")
    lignes = [
        "$ErrorActionPreference = 'Stop'",
        "$moi = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name",
        "$quand = New-ScheduledTaskTrigger -AtLogOn -User $moi",
        "$droits = New-ScheduledTaskPrincipal -UserId $moi -LogonType Interactive -RunLevel Limited",
        # Sans `ExecutionTimeLimit` à zéro, Windows arrête une tâche au bout de trois jours ; sans les deux options de
        # batterie, un portable débranché ne la lance pas, puis la coupe.
        "$reglages = New-ScheduledTaskSettingsSet -ExecutionTimeLimit ([TimeSpan]::Zero) -MultipleInstances IgnoreNew "
        "-RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries",
    ]
    for service in SERVICES:
        lignes += [
            f"$action = New-ScheduledTaskAction -Execute {_litteral(python)} -Argument '-m installer.windows {service}' "
            f"-WorkingDirectory {_litteral(racine)}",
            f"Register-ScheduledTask -TaskPath {_litteral(DOSSIER_TACHES)} -TaskName {_litteral(service)} -Action $action "
            "-Trigger $quand -Principal $droits -Settings $reglages -Force | Out-Null"]
        if not active:
            lignes.append(f"Disable-ScheduledTask -TaskPath {_litteral(DOSSIER_TACHES)} -TaskName {_litteral(service)} | Out-Null")
    return "\n".join(lignes)


def script_retirer() -> str:
    # `-ErrorAction SilentlyContinue` : une seconde désinstallation n'a rien à retirer, ce n'est pas une erreur.
    # La fenêtre de Hermes OS d'abord (`installer.fenetre`), reconnue à son profil : ouverte, elle tiendrait le dossier des données.
    fermer = ("Get-CimInstance Win32_Process -Filter \"Name='msedge.exe' or Name='chrome.exe' or Name='brave.exe'\" | Where-Object { $_.CommandLine -like "
              "'*HermesOS\\fenetre*' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }\n")
    return fermer + "\n".join(f"Get-ScheduledTask -TaskPath {_litteral(DOSSIER_TACHES)} -TaskName {_litteral(s)} -ErrorAction SilentlyContinue "
                     "| ForEach-Object { $_ | Stop-ScheduledTask; $_ | Unregister-ScheduledTask -Confirm:$false }" for s in (*SERVICES, *A_LA_DEMANDE, MISE_A_JOUR, REDEMARRAGE, "sauvegarde"))


def script_mise_a_jour(programme: Path, ordre: Path) -> str:
    """Enregistre et lance la tâche `maj`. Sans déclencheur : elle ne part que d'ici."""
    argument = f'-X utf8 -m installer.maj_windows "{ordre}"'
    return "\n".join([
        "$ErrorActionPreference = 'Stop'",
        "$moi = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name",
        "$droits = New-ScheduledTaskPrincipal -UserId $moi -LogonType Interactive -RunLevel Limited",
        "$reglages = New-ScheduledTaskSettingsSet -ExecutionTimeLimit ([TimeSpan]::FromHours(3)) -MultipleInstances IgnoreNew "
        "-AllowStartIfOnBatteries -DontStopIfGoingOnBatteries",
        f"$action = New-ScheduledTaskAction -Execute {_litteral(programme / 'python' / 'pythonw.exe')} -Argument {_litteral(argument)} "
        f"-WorkingDirectory {_litteral(programme)}",
        f"Register-ScheduledTask -TaskPath {_litteral(DOSSIER_TACHES)} -TaskName {_litteral(MISE_A_JOUR)} -Action $action "
        "-Principal $droits -Settings $reglages -Force | Out-Null",
        f"Start-ScheduledTask -TaskPath {_litteral(DOSSIER_TACHES)} -TaskName {_litteral(MISE_A_JOUR)}"])


def script_redemarrer(racine: Path) -> str:
    """Hermes OS se relance lui-même : par une tâche, parce que ce qui dépend du backend meurt avec lui."""
    python = python_du_venv(racine, WINDOWS).with_name("pythonw.exe")
    return "\n".join([
        "$ErrorActionPreference = 'Stop'",
        f"$action = New-ScheduledTaskAction -Execute {_litteral(python)} -Argument '-m installer.windows redemarrer' -WorkingDirectory {_litteral(racine)}",
        f"Register-ScheduledTask -TaskPath {_litteral(DOSSIER_TACHES)} -TaskName {_litteral(REDEMARRAGE)} -Action $action -Force | Out-Null",
        f"Start-ScheduledTask -TaskPath {_litteral(DOSSIER_TACHES)} -TaskName {_litteral(REDEMARRAGE)}"])


def redemarrer() -> int:
    import time

    time.sleep(2)  # la réponse au clic doit partir avant l'arrêt
    ex = Execution(oui=True)
    arreter(ex)
    time.sleep(3)
    demarrer(ex)
    return 0


def commande_powershell(script: str) -> list[str]:
    """Encodé en UTF-16 : un chemin accentué ou une apostrophe ne traversent pas deux analyses de guillemets.

    `exit 0` à la fin : sans lui, PowerShell rend 1 dès que la dernière commande n'a rien trouvé, même sous
    `SilentlyContinue`. Arrêter des services qui n'existent pas encore faisait échouer toute première installation
    (essai GitHub du 2026-12-23). Une vraie erreur, sous `Stop`, sort avant cette ligne avec 1."""
    return ["powershell.exe", "-NoProfile", "-NonInteractive", "-OutputFormat", "Text", "-EncodedCommand",
            base64.b64encode(("$ProgressPreference = 'SilentlyContinue'\n" + script + "\nexit 0").encode("utf-16-le")).decode("ascii")]


def _executer(ex: Execution, script: str, echec: str) -> None:
    # L'encodage est illisible : l'utilisateur voit ce qui est exécuté.
    ex.dire("\n".join("    " + l for l in script.splitlines()))
    ex.lancer(commande_powershell(script), echec=echec)


def enregistrer(ex: Execution, *, demarrage: Optional[bool] = None) -> None:
    """Par défaut les tâches partent avec la session. Refus : elles existent, désactivées. Le refus tient aux mises à jour."""
    from .etapes import completer, cles_presentes, dossier_donnees

    choix = dossier_donnees() / "config" / "demarrage.env"
    deja = cles_presentes(choix).get("HERMES_DEMARRAGE_SESSION")
    actif = demarrage if demarrage is not None else deja != "0"
    if not ex.a_blanc:
        choix.unlink(missing_ok=True)
        completer(ex, choix, {"HERMES_DEMARRAGE_SESSION": "1" if actif else "0"})
    _executer(ex, script_enregistrer(ex.racine, active=actif), "tâches planifiées non créées")
    ex.dire("  Démarrage avec la session : " + ("oui (refuser : python -m installer reparer --sans-demarrage)" if actif else "non"))


def retirer(ex: Execution) -> None:
    _executer(ex, script_retirer(), "tâches planifiées non retirées")


def _sur_les_taches(verbe: str) -> str:
    return "\n".join(f"Get-ScheduledTask -TaskPath {_litteral(DOSSIER_TACHES)} -TaskName {_litteral(s)} -ErrorAction SilentlyContinue "
                     f"| Where-Object {{ $_.State -ne 'Disabled' }} | {verbe}-ScheduledTask" for s in SERVICES)


def arreter(ex: Execution) -> None:
    """Windows verrouille les fichiers ouverts : `npm ci` échouerait à moitié sur un cockpit en marche."""
    _executer(ex, _sur_les_taches("Stop"), "services non arrêtés")


def demarrer(ex: Execution) -> None:
    _executer(ex, _sur_les_taches("Start"), "services non relancés")


def outils_inclus(racine: Path = RACINE) -> list[str]:
    """Node et Git livrés par le `.exe` (`packaging/windows/assembler.py`). Vide pour une installation depuis les sources."""
    return [str(d) for d in (racine / "outils" / "node", racine / "outils" / "git" / "cmd") if d.is_dir()]


def chemin_avec_outils(environ: dict[str, str], racine: Path = RACINE) -> str:
    # Devant : un Node trop ancien déjà installé sur la machine ne doit pas servir le cockpit.
    return os.pathsep.join([*outils_inclus(racine), environ.get("PATH", "")])


# ── Ce que lance la tâche ──────────────────────────────────────────────────

def commande_service(service: str, racine: Path = RACINE, environ: Optional[dict[str, str]] = None) -> list[str]:
    environ = dict(os.environ if environ is None else environ)
    if service == "backend":
        return [str(python_du_venv(racine, WINDOWS)), "-m", "uvicorn", "backend.main:app",
                "--host", environ.get("HERMES_BACKEND_HOST", "127.0.0.1"), "--port", environ.get("HERMES_BACKEND_PORT", "8000"),
                "--timeout-graceful-shutdown", "3"]
    if service == "frontend":
        return ["npm.cmd", "--prefix", str(racine / "frontend"), "run", "start", "--",
                "--hostname", environ.get("HERMES_FRONTEND_HOST", "127.0.0.1")]
    if service == "petits-modeles":
        return [str(python_du_venv(racine, WINDOWS)), "-u", "-m", "installer.a_la_demande"]
    if service == "comfyui":
        # `--reserve-vram` : l'écran et le cockpit partagent la carte. Le reste est laissé à ComfyUI, dont la mémoire
        # dynamique est active d'office sur NVIDIA ; `--lowvram` n'y change rien (mesuré à 8 Go par des tiers).
        return [environ["HERMES_COMFYUI_PYTHON"], "-s", str(Path(environ["HERMES_COMFYUI_ROOT"]) / "main.py"), "--windows-standalone-build",
                "--disable-auto-launch",  # sinon il ouvre sa page dans le navigateur à chaque démarrage, donc après chaque rendu (2026-12-28)
                "--listen", "127.0.0.1", "--port", "8188", "--disable-comfy-compiler", "--reserve-vram", "0.8",
                "--output-directory", environ["HERMES_STUDIO_GENERATIONS"],
                "--extra-model-paths-config", str(racine / "packaging" / "comfyui" / "chemins.yaml"),
                *environ.get("HERMES_COMFYUI_ARGS", "").split()]
    raise ValueError(f"service inconnu : {service}")


def reglages_du_studio() -> dict[str, str]:
    """Écrits par `installer.studio_windows` ; vide tant que le Studio n'est pas installé."""
    from .etapes import cles_presentes, dossier_donnees

    return cles_presentes(dossier_donnees() / "config" / "studio.env")


def mourir_ensemble() -> Optional[int]:
    """Attache ce processus, et tout ce qu'il lancera, à un groupe que Windows ferme avec lui.

    Arrêter une tâche planifiée ne tue que son premier programme : le serveur et le cockpit continuaient, tenaient leur port et
    leurs fichiers, et survivaient à la désinstallation (essai n° 9, 2026-12-24). Rend la poignée : elle doit rester ouverte."""
    if sys.platform != "win32":
        return None
    import ctypes
    from ctypes import wintypes

    class Limites(ctypes.Structure):  # JOBOBJECT_EXTENDED_LIMIT_INFORMATION
        _fields_ = [("temps_processus", ctypes.c_int64), ("temps_groupe", ctypes.c_int64), ("drapeaux", wintypes.DWORD),
                    ("minimum", ctypes.c_size_t), ("maximum", ctypes.c_size_t), ("actifs", wintypes.DWORD),
                    ("affinite", ctypes.c_size_t), ("priorite", wintypes.DWORD), ("ordonnancement", wintypes.DWORD),
                    ("entrees_sorties", ctypes.c_uint64 * 6), ("memoire", ctypes.c_size_t * 4)]

    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateJobObjectW.restype = k.GetCurrentProcess.restype = wintypes.HANDLE
    k.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
    k.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    k.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    groupe = k.CreateJobObjectW(None, None)
    limites = Limites(drapeaux=0x2000)  # KILL_ON_JOB_CLOSE
    if not (groupe and k.SetInformationJobObject(groupe, 9, ctypes.byref(limites), ctypes.sizeof(limites))
            and k.AssignProcessToJobObject(groupe, k.GetCurrentProcess())):
        print(tr(f"groupe de processus refusé, erreur {ctypes.get_last_error()}"), file=sys.stderr)
        return None
    return groupe


def servir(service: str, *, racine: Path = RACINE) -> int:
    import shutil

    from backend.core.etat import chemin

    _groupe = mourir_ensemble()  # noqa: F841 — gardé ouvert jusqu'à la fin de ce programme
    # Next.js envoie des statistiques d'usage par défaut : coupées, Hermes OS n'envoie rien.
    env = {**dict(os.environ), **reglages_du_studio(), "NEXT_TELEMETRY_DISABLED": "1"}
    if sys.platform == "win32":
        from .liaison_windows import environnement_de_l_agent

        env |= environnement_de_l_agent(env)
    commande = commande_service(service, racine, env)
    if service == "backend" and chemin("demenagement", "pret.json").is_file():
        from backend.sauvegardes import valise

        valise.appliquer()  # avant que le backend n'ouvre ses bases
    if service == "frontend":
        from backend.security.jeton_api import jeton

        env["HERMES_API_TOKEN"] = jeton()
    if "HERMES_MODELS_DIR" not in env and not (Path.home() / "AI" / "Models").is_dir():
        # Avec les données : désinstaller en effaçant tout ne doit rien laisser derrière.
        env["HERMES_MODELS_DIR"] = str(chemin("modeles"))
    # La tâche planifiée hérite du PATH de la session, qui ne connaît pas les outils livrés.
    env["PATH"] = chemin_avec_outils(env, racine)
    commande[0] = shutil.which(commande[0], path=env["PATH"]) or commande[0]
    # Sous pythonw, stdout n'existe pas : sans journal, un démarrage raté ne laisserait aucune trace.
    with chemin("logs", f"service-{service}.log").open("ab") as journal:
        return subprocess.run(commande, cwd=racine, env=env, stdout=journal, stderr=subprocess.STDOUT,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).returncode


SANTE = "http://127.0.0.1:8000/health"
ADRESSE = "http://127.0.0.1:3000/dashboard"
ATTENTE_S = 420.0


def attendre(adresse: str = ADRESSE, *, delai: float = ATTENTE_S, dormir: Callable[[float], None] = time.sleep,
             ouvrir: Callable[..., object] = urllib.request.urlopen) -> bool:
    fin = time.monotonic() + delai
    while time.monotonic() < fin:
        try:
            with ouvrir(adresse, timeout=10) as reponse:
                if reponse.status == 200:
                    return True
        except (OSError, urllib.error.URLError):
            pass
        dormir(3)
    return False


if __name__ == "__main__":
    raise SystemExit(redemarrer() if sys.argv[1:] == [REDEMARRAGE] else servir(sys.argv[1] if len(sys.argv) > 1 else ""))
