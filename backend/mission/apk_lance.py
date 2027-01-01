"""Un APK livré qu'on installe et qu'on ouvre vraiment (2026-10-08).

## L'incident

Mission « Pong : plantage au lancement », et avant elle la mission Pong :
`pong.apk` compilait, s'installait sur le téléphone de l'opérateur, et se
fermait à l'ouverture. `MainActivity` construisait sa vue dans un
initialiseur de champ, avant qu'Android ne lui donne son contexte. Aucun
build ne le voit, aucun diff non plus : le fichier existe, il est gros de
12 Mo, et un projet Android n'a pas de tests que `runner_pour` saurait
lancer. C'est l'opérateur qui l'a trouvé, téléphone en main.

## Ce qui contredit un succès

Chaque cas est une preuve positive, observée sur un émulateur
(`config/docker/emulateur-android/`) :

* l'APK ne s'installe pas, ou ne se lit pas ;
* une exception fatale du paquet dans le tampon `crash` de logcat ;
* le processus n'existe plus quelques secondes après l'ouverture.

Avertit seulement : un APK sans activité de lancement — une bibliothèque
ou un service le sont légitimement.

« Vivant après huit secondes » ne dit pas que le jeu marche : une raquette
qui ne bouge pas et une balle invisible passent ce contrôle. Il ferme le
cas le plus grossier, celui qui a coûté un aller-retour avec le téléphone,
et laisse une capture d'écran sous `.hermes/verification/`.

Ne lève jamais. Sans Docker, sans l'image, sans /dev/kvm, ou si
l'émulateur ne démarre pas : `{"ran": False}`. On ne conclut pas de ce
qu'on n'a pas mesuré, et un émulateur lent n'est pas un APK cassé.
"""
from __future__ import annotations

import json
import logging
import os
import secrets
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Iterable, Optional

from backend.security.sous_processus import executer_groupe

logger = logging.getLogger(__name__)

IMAGE = "hermes-os/emulateur-android:1"
MAX_APK = 2
#: Démarrage à froid mesuré sous KVM, plus l'installation et l'observation ;
#: largement au-dessus, pour qu'une machine chargée ne fabrique pas un
#: « non mesuré » de plus.
DELAI_S = 420
_IGNORES = {".hermes", ".git", "node_modules", ".gradle", "build", "intermediates"}

#: Étapes où le script s'arrête sur un défaut de l'APK, pas de l'instrument.
_DEFAUTS_D_ETAPE = {"apk_illisible", "installation_refusee"}


def _apks(base: Path, touches: Iterable[str]) -> list[Path]:
    choisis = []
    for t in touches:
        t = str(t).replace("\\", "/")
        if Path(t).suffix.lower() != ".apk" or set(Path(t).parts) & _IGNORES:
            continue
        if (base / t).is_file():
            choisis.append(base / t)
    return sorted(set(choisis))[:MAX_APK]


def _indisponible() -> Optional[str]:
    if shutil.which("docker") is None:
        return "docker introuvable"
    if not os.access("/dev/kvm", os.R_OK | os.W_OK):
        return "/dev/kvm inaccessible : l'émulateur serait trop lent pour conclure"
    try:
        fini = subprocess.run(["docker", "image", "inspect", IMAGE],
                              capture_output=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return f"docker indisponible : {exc}"
    if fini.returncode != 0:
        return f"image {IMAGE} absente (config/docker/emulateur-android/construire.sh)"
    return None


def _lancer(apk: Path, base: Path) -> dict:
    nom = f"hermes-apk-{secrets.token_hex(4)}"
    with tempfile.TemporaryDirectory(prefix="hermes-apk-") as sortie:
        docker = ["docker", "run", "--rm", "--name", nom, "--network", "none",
                  "--security-opt", "no-new-privileges", "--pids-limit", "2048", "--device", "/dev/kvm", "--memory", "4g", "--cpus", "4",
                  "-v", f"{apk}:/apk/app.apk:ro", "-v", f"{sortie}:/sortie",
                  IMAGE, "/apk/app.apk", "/sortie"]
        try:
            fini = executer_groupe(docker, capture_output=True, text=True, encoding="utf-8",
                                   errors="replace", timeout=DELAI_S)
        except subprocess.TimeoutExpired:
            # Tuer le client ne tue pas le conteneur.
            subprocess.run(["docker", "rm", "-f", nom], capture_output=True, timeout=30)
            return {"ran": False, "reason": f"émulateur au-delà de {DELAI_S} s"}
        lignes = [l for l in (fini.stdout or "").splitlines() if l.strip()]
        try:
            mesure = json.loads(lignes[-1])
        except (IndexError, json.JSONDecodeError):
            return {"ran": False, "reason": f"sortie illisible (code {fini.returncode}) : "
                                            f"{(fini.stderr or '')[-300:]}"}
        ecran = Path(sortie) / "ecran.png"
        if ecran.is_file():
            dest = base / ".hermes" / "verification" / f"{apk.stem}-ecran.png"
            try:
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(ecran, dest)
                mesure["ecran"] = dest.relative_to(base).as_posix()
            except OSError:
                pass
    return {"ran": True, **mesure}


def _juger(apk: str, mesure: dict) -> tuple[list[dict], list[dict]]:
    etape = mesure.get("etape")
    if etape in _DEFAUTS_D_ETAPE:
        return [{"apk": apk, "genre": etape, "detail": str(mesure.get("detail", ""))[-600:]}], []
    if etape == "sans_activite":
        return [], [{"apk": apk, "genre": etape, "detail": "aucune activité de lancement"}]
    defauts = []
    if mesure.get("plantage"):
        defauts.append({"apk": apk, "genre": "plantage",
                        "detail": str(mesure["plantage"])[:1500]})
    if mesure.get("vivant") is False:
        defauts.append({"apk": apk, "genre": "ferme_au_lancement",
                        "detail": f"processus absent {mesure.get('observation_s')} s "
                                  "après l'ouverture"})
    return defauts, []


def verdict(racine: str, touches: Optional[Iterable[str]] = None) -> Optional[dict]:
    """Les APK touchés, ouverts sur un émulateur, ou None s'il n'y en a pas."""
    base = Path(racine)
    if touches is None or not base.is_dir():
        return None
    apks = _apks(base, touches)
    if not apks:
        return None
    raison = _indisponible()
    if raison:
        return {"ran": False, "reason": raison}
    defauts: list[dict] = []
    avertissements: list[dict] = []
    mesures: list[dict] = []
    try:
        for apk in apks:
            nom = apk.relative_to(base).as_posix()
            mesure = _lancer(apk, base)
            if not mesure.get("ran") or mesure.get("etape") == "demarrage_trop_long":
                # Un APK non mesuré suffit à ne rien conclure de l'ensemble.
                return {"ran": False, "apks": [nom],
                        "reason": mesure.get("reason") or "l'émulateur n'a pas démarré"}
            mesures.append({"apk": nom, **{k: mesure.get(k) for k in (
                "etape", "paquet", "activite", "vivant", "demarrage_s", "ecran")}})
            d, a = _juger(nom, mesure)
            defauts += d
            avertissements += a
    except Exception as exc:  # noqa: BLE001 - la mesure principale ne doit pas tomber
        logger.debug("APK non vérifié dans %r", racine, exc_info=True)
        return {"ran": False, "reason": f"{type(exc).__name__}: {exc}"[:300]}
    return {"ran": True, "apks": mesures, "defauts": defauts,
            "avertissements": avertissements}


def contredit(resultat: Optional[dict]) -> bool:
    """Seul un défaut observé contredit ; « pas lancé » ne contredit rien."""
    return bool(resultat) and bool(resultat.get("ran")) and bool(resultat.get("defauts"))
