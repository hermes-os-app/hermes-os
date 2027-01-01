"""Ce que la machine a, ce qui lui manque, et la commande exacte pour y remédier. Lecture seule."""
from __future__ import annotations

import importlib.util
import json
import platform
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional, Sequence

from backend.core.venvs import python_de_l_agent
from backend.runtime import moteur as moteurs
from backend.runtime.resources.materiel import GIO, Materiel, detecter

from .systeme import Execution, commande_pour, gestionnaire

OK, ALERTE, MANQUE = "ok", "alerte", "manque"
#: Hermes OS le pose lui-même, après l'installation. En alerte, avec ses lignes à compiler, un débutant croyait devoir les taper (Ubuntu neuf, 2027-01-01).
PLUS_TARD = "plus_tard"
PYTHON_MIN = (3, 11)
#: Aucune de nos bibliothèques à compiler n'est publiée pour cette version (relevé du 2026-12-31) : pip échouerait au milieu.
PYTHON_TROP_RECENT = (3, 15)
#: `engines` de next dans frontend/package-lock.json : ^18.18.0 || ^19.8.0 || >= 20.0.0.
NODE_MIN = (18, 18)
#: Mesuré le 2026-12-23 sur une installation complète : .venv 0,94 Gio, node_modules 0,58, build 0,94 ; doublé, car une
#: reconstruction garde l'ancien build à côté du nouveau. Les modèles se comptent à part.
DISQUE_MIN_GIO = 5.0

#: Les réglages de git sont ceux de `paquet.GIT_D_UN_BLOC` : sans eux, GitHub coupe la réception sous Ubuntu 24.04.
INSTALLER_AGENT = ("curl -fsSL https://hermes-agent.nousresearch.com/install.sh | GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=http.postBuffer "
                   "GIT_CONFIG_VALUE_0=52428800 bash")
INSTALLER_AGENT_WINDOWS = "iex (irm https://hermes-agent.nousresearch.com/install.ps1)"


@dataclass(frozen=True)
class Point:
    """Un constat. `manque` empêche d'installer ; `alerte` laisse le cockpit marcher, mais pas tout ce qu'il fait."""

    nom: str
    etat: str
    detail: str
    commande: str = ""


def _version(commande: Sequence[str], executer: Callable[..., "subprocess.CompletedProcess[str]"]) -> tuple[int, ...]:
    try:
        r = executer(commande, capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.SubprocessError):
        return ()
    m = re.search(r"(\d+)\.(\d+)(?:\.(\d+))?", (r.stdout or "") + (r.stderr or ""))
    return tuple(int(x) for x in m.groups() if x) if m and r.returncode == 0 else ()


def _texte(version: tuple[int, ...]) -> str:
    return ".".join(str(n) for n in version)


def prerequis(ex: Execution, *, trouver: Callable[[str], Optional[str]] = shutil.which,
              executer: Callable[..., "subprocess.CompletedProcess[str]"] = subprocess.run,
              version_python: Optional[tuple[int, ...]] = None, a_venv: Optional[bool] = None) -> list[Point]:
    gestion = gestionnaire(trouver)
    python = version_python or tuple(sys.version_info[:3])
    a_venv = importlib.util.find_spec("ensurepip") is not None if a_venv is None else a_venv
    points = [Point("Python", MANQUE, f"{_texte(python)}, trop récent : il faut une version avant {_texte(PYTHON_TROP_RECENT)}", "./install.sh")
              if python >= PYTHON_TROP_RECENT else Point("Python", OK, _texte(python)) if python >= PYTHON_MIN else
              Point("Python", MANQUE, f"{_texte(python)}, il faut {_texte(PYTHON_MIN)} ou plus", commande_pour("python", gestion))]
    if not a_venv:
        # Debian et Ubuntu séparent `ensurepip` : `python3 -m venv` échouerait au milieu de l'installation.
        points.append(Point("Python venv", MANQUE, "module venv incomplet", commande_pour("venv", gestion)))

    node = trouver("node")
    version = _version([node, "--version"], executer) if node else ()
    if not node or not version:
        points.append(Point("Node.js", MANQUE, "introuvable" if not node else "ne se lance pas", commande_pour("node", gestion)))
    elif version < NODE_MIN or (19, 0) <= version < (19, 8):
        points.append(Point("Node.js", MANQUE, f"{_texte(version)}, il faut {_texte(NODE_MIN)} ou plus "
                            "(le paquet de la distribution peut être trop ancien : https://nodejs.org/)", commande_pour("node", gestion)))
    else:
        points.append(Point("Node.js", OK, _texte(version)))
    for outil in ("npm", "git"):
        points.append(Point(outil, OK, str(trouver(outil))) if trouver(outil) else
                      Point(outil, MANQUE, "introuvable", commande_pour(outil, gestion)))
    return points


def services(ex: Execution, *, systemd: Path = Path("/run/systemd/system")) -> Point:
    """Lu sur le disque : `systemctl` parlerait au vrai gestionnaire de l'utilisateur."""
    if ex.windows:
        return Point("Services", OK, "tâches planifiées de l'utilisateur, à l'ouverture de session")
    if ex.systeme != "Linux":
        return Point("Services", MANQUE, f"{ex.systeme} n'est pas pris en charge : ni systemd ni tâches planifiées")
    if systemd.is_dir():
        return Point("Services", OK, "systemd, services de l'utilisateur")
    return Point("Services", MANQUE, "systemd ne tourne pas : rien ne lancerait Hermes OS (WSL : `systemd=true` dans /etc/wsl.conf)")


def disque(ex: Execution, *, usage: Callable[[Path], object] = shutil.disk_usage) -> Point:
    libre = usage(ex.racine).free / GIO
    etat = OK if libre >= DISQUE_MIN_GIO else MANQUE
    return Point("Disque", etat, f"{libre:.0f} Gio libres, {DISQUE_MIN_GIO:.0f} nécessaires hors modèles")


def materiel_et_moteur(ex: Execution, materiel: Materiel, configure: str = "", *,
                       choisir: Callable[..., tuple] = moteurs.choisir) -> list[Point]:
    carte = materiel.carte_de_service
    if not materiel.pris_en_charge:
        points = [Point("Matériel", ALERTE, "; ".join(materiel.remarques) or "machine non prise en charge")]
    elif carte is None:
        points = [Point("Matériel", ALERTE, "aucune carte graphique utilisable : modèles sur le processeur, donc peu de rôles servis")]
    elif carte.vram_totale is None:
        points = [Point("Matériel", ALERTE, f"{carte.modele}, mémoire illisible : aucun modèle ne sera admis sur la carte")]
    else:
        points = [Point("Matériel", OK, f"{carte.modele}, {carte.vram_totale / GIO:.1f} Gio de VRAM")]
    retenu, refus = choisir(materiel, configure)
    if retenu is None:
        raison = refus[0].raison if refus else "aucun llama-server trouvé"
        if materiel.pris_en_charge and platform.machine() in ("x86_64", "AMD64"):  # ceux pour qui `moteurs_linux.assurer` et le paquet Windows en ont un
            points.append(Point("Moteur", PLUS_TARD, "Hermes OS pose le sien avec ton premier modèle"))
        else:
            points.append(Point("Moteur", ALERTE, f"aucun ne convient ({raison}) : pas d'inférence locale", moteurs.a_faire(materiel)))
    elif retenu.backend == moteurs.CPU and carte is not None:
        points.append(Point("Moteur", ALERTE, f"{retenu.binaire} n'utilise que le processeur alors qu'une carte est là",
                            moteurs.a_faire(materiel)))
    elif retenu.kv_mixte == "incomplet":
        # Le paquet de la distribution calcule l'attention d'un KV mixte sur le processeur, sans un mot : 4,9 jetons/s au
        # lieu de 23,5 (2026-09-28). C'est le cas normal d'une machine neuve, donc à dire ici.
        points.append(Point("Moteur", ALERTE, f"{retenu.binaire} marche, mais ralentit les modèles à cache compressé",
                            moteurs.a_faire(materiel)))
    else:
        points.append(Point("Moteur", OK, f"{retenu.binaire} ({retenu.backend}, {retenu.appareil})"))
    return points


def agent(ex: Execution, *, accueil: Optional[Path] = None) -> Point:
    """Hermes Agent est le cerveau des missions : sans lui, Hermes OS s'ouvre et ne mène aucune mission."""
    dossier = (accueil or Path.home()) / ".hermes" / "hermes-agent"
    if (dossier / "cli.py").is_file() and python_de_l_agent(dossier).exists():
        return Point("Hermes Agent", OK, str(dossier))
    return Point("Hermes Agent", PLUS_TARD, "Hermes OS le propose avec le modèle principal",
                 INSTALLER_AGENT_WINDOWS if ex.windows else INSTALLER_AGENT)


def tout(ex: Execution, configure: str = "") -> tuple[list[Point], Materiel]:
    materiel = detecter()
    return [*prerequis(ex), services(ex), disque(ex), *materiel_et_moteur(ex, materiel, configure), agent(ex)], materiel


def afficher(ex: Execution, points: Sequence[Point]) -> None:
    signes = {OK: "OK     ", ALERTE: "ALERTE ", MANQUE: "MANQUE ", PLUS_TARD: "ENSUITE"}
    for p in points:
        ex.dire(f"  {signes[p.etat]} {p.nom} : {p.detail}")
        if p.commande and p.etat not in (OK, PLUS_TARD):
            ex.dire(f"           → {p.commande}")


def en_json(points: Sequence[Point]) -> str:
    return json.dumps([p.__dict__ for p in points], ensure_ascii=False, indent=2)
