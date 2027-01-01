"""Le passage hebdomadaire des tests marqués `lent` (audit F10).

Le 23 décembre 2026, `pytest -m lent` lancé à la main a chargé le vrai Gyro sans rien demander à personne et poussé
7 Gio des autres programmes en mémoire compressée. Le bail de la carte est propre à chaque processus : un test ne voit
pas ce que tient le backend. Ce module pose donc la question à ceux qui peuvent tenir la carte (le backend et le Studio,
les sessions Claude, la mémoire mesurée), pose la réservation commune, puis lance les tests. Sans elle, ceux qui veulent
un vrai modèle sont sautés et disent pourquoi (`carte_tenue`, dans `conftest.py`) ; les autres passent quand même.

`python -m backend.essais_lents` ; tout argument va à pytest (`-k embedding`), et le résultat n'est alors pas gardé.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Optional

from fastapi import APIRouter, Body

from backend.core.ecriture_atomique import ecrire_texte
from backend.core import etat
from backend.runtime import planning_carte
from backend.security.sous_processus import executer_groupe

RACINE = Path(__file__).resolve().parents[1]
MINUTEUR = "hermes-os-essais-lents.timer"
#: Parti à 3 h 15, fini à 4 h 15 au plus : le briefing de 5 h charge son modèle dès 4 h 30.
DUREE_MAX_S = 3600
#: Le modèle des essais (`lfm3-1.7b-agents`, 2,5 Gio) et de quoi ne rien déborder à côté.
BESOIN_OCTETS = 4 * 2**30
#: Donnée à pytest : le numéro du processus qui tient la réservation, ou la raison pour laquelle il ne l'a pas.
VARIABLE = "HERMES_ESSAIS_CARTE"
#: Le reste ne passe pas : `CHROMA_PATH` de l'unité désigne la vraie mémoire, un test y écrirait.
_ENVIRONNEMENT = ("PATH", "HOME", "USER", "LANG", "LC_ALL", "XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS")


# ── La carte ───────────────────────────────────────────────────────────

def _planning_du_backend() -> Optional[dict[str, Any]]:
    """Ce que le backend dit de la carte ; `None` s'il est arrêté, auquel cas il ne tient rien."""
    from backend.core.config import get_settings
    from backend.security.jeton_api import ENTETE, jeton

    port = os.environ.get("HERMES_BACKEND_PORT") or get_settings().backend_port
    requete = urllib.request.Request(f"http://127.0.0.1:{port}/api/v1/resources/carte", headers={ENTETE: jeton()})
    try:
        with urllib.request.urlopen(requete, timeout=15) as r:
            return json.load(r)
    except urllib.error.HTTPError:
        raise
    except urllib.error.URLError as exc:
        if isinstance(exc.reason, ConnectionRefusedError):
            return None
        raise


def refus_de_la_carte() -> str:
    """Pourquoi ce passage n'aura pas la carte, ou « »."""
    from backend.studio.arbitrage import vram_libre_octets

    promise = planning_carte.refus_de_fond("essais_lents")
    if promise:
        return promise
    claude = planning_carte.session_claude()
    if claude:
        return f"une session Claude tient la carte : « {claude['travail']} »"
    try:
        carte = _planning_du_backend()
    except (OSError, ValueError) as exc:
        return f"Hermes OS n'a pas dit qui tient la carte ({exc})"
    if carte:
        occupants = [ligne["nom"] for ligne in carte["lignes"] if any(s["genre"] == "en_cours" for s in ligne["segments"])]
        if occupants:
            return f"la carte sert à : {', '.join(occupants)}"
        if carte["attente"]:
            return "un autre travail attend déjà la carte"
    libre = vram_libre_octets()
    if libre < BESOIN_OCTETS:
        return (f"il ne reste que {libre / 2**30:.1f} Gio sur la carte" if libre
                else "la mémoire libre de la carte n'a pas pu être mesurée")
    return ""


def refus_pour_un_test() -> str:
    """Ce que `carte_tenue` demande : pourquoi ce test ne peut pas charger de modèle, ou « »."""
    qui = os.environ.get(VARIABLE, "")
    if not qui.isdigit():
        return qui or "la carte n'est pas réservée : lancer `python -m backend.essais_lents`"
    if _tenant() != int(qui) or planning_carte.session_claude() is None:
        return "la réservation de la carte a été retirée pendant le passage"
    return ""


def _tenant() -> Optional[int]:
    try:
        return int(json.loads(planning_carte.FICHIER_DES_SESSIONS.read_text(encoding="utf-8"))["pid"])
    except (OSError, ValueError, KeyError, TypeError):
        return None


# ── Le passage ─────────────────────────────────────────────────────────

def _lire(junit: Path) -> dict[str, Any]:
    r: dict[str, Any] = {"reussis": 0, "echecs": [], "sautes": []}
    for cas in ET.parse(junit).getroot().iter("testcase"):
        nom = f"{cas.get('classname', '').rsplit('.', 1)[-1]} : {cas.get('name', '')}"
        for etiquette, liste in (("failure", "echecs"), ("error", "echecs"), ("skipped", "sautes")):
            issue = cas.find(etiquette)
            if issue is not None:
                r[liste].append({"nom": nom, "raison": (issue.get("message") or "")[:400]})
                break
        else:
            r["reussis"] += 1
    return r


def passer(arguments: list[str]) -> dict[str, Any]:
    debut, raison = time.time(), refus_de_la_carte()
    if not raison:
        ecrire_texte(planning_carte.FICHIER_DES_SESSIONS, json.dumps({"pid": os.getpid(), "travail": "tests lents de Hermes OS"}))
    env = {k: os.environ[k] for k in _ENVIRONNEMENT if k in os.environ}
    env[VARIABLE] = raison or str(os.getpid())
    r: dict[str, Any] = {"reussis": 0, "echecs": [], "sautes": [], "interrompu": ""}
    try:
        with tempfile.TemporaryDirectory(prefix="hermes_essais_") as dossier:
            junit = Path(dossier) / "resultat.xml"
            try:
                fini = executer_groupe(
                    [sys.executable, "-m", "pytest", "-m", "lent", "-q", "-p", "no:warnings", "-p", "no:cacheprovider",
                     f"--junitxml={junit}", *arguments], cwd=RACINE, env=env, timeout=DUREE_MAX_S)
                if fini.returncode not in (0, 1):
                    r["interrompu"] = f"pytest s'est arrêté avec le code {fini.returncode}"
            except subprocess.TimeoutExpired:
                r["interrompu"] = f"arrêté au bout de {DUREE_MAX_S // 60} minutes, avant le briefing"
            if junit.is_file():
                r.update(_lire(junit))
    finally:
        if _tenant() == os.getpid():
            planning_carte.FICHIER_DES_SESSIONS.unlink(missing_ok=True)
    return {"le": debut, "duree_s": round(time.time() - debut, 1), "carte": raison, **r}


def _fichier() -> Path:
    return etat.chemin("logs", "essais-lents.json")


def resultat() -> Optional[dict[str, Any]]:
    try:
        return json.loads(_fichier().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def main(argv: list[str]) -> int:
    r = passer(argv)
    if not argv:
        ecrire_texte(_fichier(), json.dumps(r, ensure_ascii=False))
    return 1 if r["echecs"] or r["interrompu"] else 0


# ── La Garde ───────────────────────────────────────────────────────────

router = APIRouter(prefix="/essais-lents", tags=["essais-lents"])


@router.get("")
def lire() -> dict[str, Any]:
    from backend.diagnostic import _systemctl

    return {"resultat": resultat(), "programme": _systemctl("is-enabled", MINUTEUR) == "enabled"}


@router.put("/reglages")
def regler(corps: dict[str, Any] = Body(...)) -> dict[str, Any]:
    from backend.diagnostic import _systemctl

    _systemctl("enable" if corps.get("programme") else "disable", "--now", MINUTEUR)
    return lire()


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
