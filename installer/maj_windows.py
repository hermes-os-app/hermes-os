"""La mise à jour d'une installation faite par le `.exe`, et son retour arrière.

    python -m installer.maj_windows <ordre.json>

Lancé par la tâche planifiée `maj`, depuis une **copie** de Python et de ce dossier rangée avec les données : l'installeur
remplace le Python livré, et le backend qui a demandé la mise à jour est arrêté en route.

Copier la version en place, installer la nouvelle, vérifier qu'elle répond. Sinon, remettre l'ancienne et ses données, et vérifier
qu'elle répond aussi. Tout s'écrit dans `suivi.json`, que le backend relit à son retour (`backend/maj/exe.py`).
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
import zipfile
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Callable

from .systeme import RACINE
from .windows import A_LA_DEMANDE, DOSSIER_TACHES, SANTE, SERVICES, attendre, commande_powershell

INSTALLATION_MAX_S = 60 * 60
#: Ce que la nouvelle version peut avoir migré. `config/maj` porte l'opération en cours : la remettre l'effacerait.
DONNEES = ("db", "memoire", "eventbus", "config")
MARGE_OCTETS = 2 * 1024**3


class MajEchouee(RuntimeError):
    pass


def empreinte(fichier: Path) -> str:
    h = hashlib.sha256()
    with fichier.open("rb") as f:
        while bloc := f.read(1 << 20):
            h.update(bloc)
    return h.hexdigest()


def miroir(source: Path, cible: Path) -> None:
    """`cible` devient identique à `source`. robocopy : lui seul copie les chemins de plus de 260 caractères de node_modules."""
    if sys.platform != "win32":
        shutil.rmtree(cible, ignore_errors=True)
        shutil.copytree(source, cible, symlinks=True)
        return
    r = subprocess.run(["robocopy.exe", str(source), str(cible), "/MIR", "/MT:8", "/R:5", "/W:2", "/XJ", "/NFL", "/NDL", "/NP", "/NJH"],
                       capture_output=True, text=True, errors="replace", creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), encoding="utf-8")
    if r.returncode >= 8:  # sous 8, robocopy dit ce qu'il a copié ; à partir de 8, un fichier manque
        raise MajEchouee(f"copie incomplète de {source} (robocopy {r.returncode}) : {r.stdout.strip()[-300:]}")


def taille(dossier: Path) -> int:
    return sum(f.stat().st_size for f in dossier.rglob("*") if f.is_file() and not f.is_symlink())


def _taches(verbe: str, noms: tuple[str, ...]) -> None:
    script = "\n".join(f"Get-ScheduledTask -TaskPath '{DOSSIER_TACHES}' -TaskName '{n}' -ErrorAction SilentlyContinue "
                       f"| Where-Object {{ $_.State -ne 'Disabled' }} | {verbe}-ScheduledTask" for n in noms)
    subprocess.run(commande_powershell(script), check=True, timeout=120, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def arreter_services() -> None:
    _taches("Stop", (*SERVICES, *A_LA_DEMANDE))
    fin = time.monotonic() + 60
    while time.monotonic() < fin:
        if not any(_ecoute(p) for p in (3000, 8000)):
            return
        time.sleep(1)
    raise MajEchouee("Hermes OS ne s'est pas arrêté")


def _ecoute(port: int) -> bool:
    with socket.socket() as s:
        s.settimeout(1)
        return s.connect_ex(("127.0.0.1", port)) == 0


def lancer_installeur(exe: Path) -> int:
    return subprocess.run([str(exe), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/options=--sans-ouvrir"],
                          timeout=INSTALLATION_MAX_S).returncode


#: Du code et rien d'autre : ce qui n'y est plus dans la nouvelle version doit disparaître. Ailleurs (`config/`, `outils/`), un fichier
#: inconnu peut appartenir à l'utilisateur ou à l'installeur : il reste.
CODE_SEUL = ("backend", "frontend", "installer")
JAMAIS = {"node_modules", ".venv"}


def poser_code(app: Path, paquet: Path) -> None:
    """Le paquet léger (`backend/maj/publication.py`) : le code et le cockpit construit, sans Python, Node ni les moteurs."""
    with zipfile.ZipFile(paquet) as z:
        noms = {n for n in z.namelist() if not n.endswith("/")}
        for n in noms:
            p = PurePosixPath(n)
            if p.is_absolute() or ".." in p.parts or "\\" in n or ":" in n or JAMAIS & set(p.parts):
                raise MajEchouee(f"le paquet contient un chemin interdit : {n}")
        if not {"paquet.json", "requirements.txt", "installer/paquet.py"} <= noms:
            raise MajEchouee("le paquet est incomplet")
        exigences = app / "requirements.txt"
        if not exigences.is_file() or exigences.read_bytes() != z.read("requirements.txt"):
            # Les bibliothèques livrées par le `.exe` ne sont plus les bonnes, et `installer/paquet.py` n'utiliserait qu'elles.
            shutil.rmtree(app / "roues", ignore_errors=True)
        for racine in CODE_SEUL:
            for dossier, sous, fichiers in os.walk(app / racine):
                sous[:] = [s for s in sous if s not in JAMAIS]
                for f in fichiers:
                    chemin = Path(dossier) / f
                    if chemin.relative_to(app).as_posix() not in noms:
                        chemin.unlink()
        z.extractall(app, members=sorted(noms))


def repond() -> bool:
    return attendre(SANTE) and attendre()


def version_posee(app: Path) -> str:
    try:
        return str(json.loads((app / "paquet.json").read_text(encoding="utf-8")).get("version") or "")
    except (OSError, ValueError):
        return ""


def reparer(app: Path) -> int:
    """L'ancienne version refait sa propre mise en route : elle remet aussi l'agent à la version qu'elle connaît."""
    return subprocess.run([str(app / "outils" / "python" / "python.exe"), "-X", "utf8", "-u", "-m", "installer.paquet", "--sans-ouvrir"],
                          cwd=app, timeout=INSTALLATION_MAX_S).returncode


@dataclass
class Gestes:
    """Ce qui touche la machine, remplacé dans les tests."""

    arreter: Callable[[], None] = arreter_services
    demarrer: Callable[[], None] = lambda: _taches("Start", SERVICES)
    installer: Callable[[Path], int] = lancer_installeur
    reparer: Callable[[Path], int] = reparer
    repond: Callable[[], bool] = repond
    miroir: Callable[[Path, Path], None] = miroir


@dataclass
class Suivi:
    fichier: Path
    op: str
    journal: list[dict] = field(default_factory=list)
    fini: bool = False
    ok: bool = False
    message: str = ""

    def __post_init__(self) -> None:
        self._verrou = threading.Lock()

    def ecrire(self) -> None:
        with self._verrou:
            tmp = self.fichier.with_suffix(".tmp")
            tmp.write_text(json.dumps({"op": self.op, "journal": self.journal, "fini": self.fini, "ok": self.ok, "message": self.message},
                                      ensure_ascii=False), encoding="utf-8")
            for _ in range(20):
                try:
                    os.replace(tmp, self.fichier)
                    return
                except PermissionError:  # Windows : le backend est en train de le lire
                    time.sleep(0.1)

    def noter(self, message: str) -> None:
        self.journal.append({"t": time.time(), "message": message})
        self.ecrire()

    def finir(self, ok: bool, message: str) -> None:
        self.fini, self.ok, self.message = True, ok, message
        self.ecrire()

    def battre(self) -> None:
        """La date du fichier dit au backend que ce programme vit encore, même pendant une copie de dix minutes."""
        def boucle() -> None:
            while not self.fini:
                time.sleep(10)
                if not self.fini:
                    self.ecrire()
        threading.Thread(target=boucle, daemon=True).start()


def _garder_donnees(donnees: Path, copie: Path, g: Gestes) -> None:
    for nom in DONNEES:
        if (donnees / nom).is_dir():
            g.miroir(donnees / nom, copie / nom)


def _remettre_donnees(donnees: Path, copie: Path, g: Gestes) -> None:
    for nom in DONNEES:
        if not (copie / nom).is_dir():
            continue
        if nom == "config":
            shutil.rmtree(copie / nom / "maj", ignore_errors=True)
            if (donnees / nom / "maj").is_dir():
                shutil.copytree(donnees / nom / "maj", copie / nom / "maj")
        g.miroir(copie / nom, donnees / nom)


def appliquer(ordre: dict, suivi: Suivi, g: Gestes) -> bool:
    app, donnees, exe = (Path(ordre[c]) for c in ("app", "donnees", "exe"))
    cible, travail = str(ordre["version"]), Path(ordre["travail"])
    copie = travail / "precedente"
    if empreinte(exe) != ordre["sha256"]:
        suivi.finir(False, "le fichier téléchargé a changé depuis sa vérification : rien n'a été installé")
        return False
    besoin = taille(app) + sum(taille(donnees / n) for n in DONNEES if (donnees / n).is_dir())
    libre = shutil.disk_usage(travail).free
    if libre < 2 * besoin + MARGE_OCTETS:
        suivi.finir(False, f"il faut {(2 * besoin + MARGE_OCTETS) / 1e9:.1f} Go libres pour garder l'ancienne version, il en reste {libre / 1e9:.1f}")
        return False

    try:
        suivi.noter("Arrêt de Hermes OS")
        g.arreter()
        suivi.noter("Copie de la version en place, pour pouvoir y revenir")
        g.miroir(app, copie / "app")
        _garder_donnees(donnees, copie / "donnees", g)
    except Exception as exc:  # noqa: BLE001 — rien n'est encore remplacé : on relance l'existant et on le dit
        g.demarrer()
        suivi.finir(False, f"la copie de sécurité a échoué, rien n'a été changé : {exc}")
        return False

    try:
        leger = exe.suffix == ".zip"
        suivi.noter(f"Installation de la version {cible}, {'quelques' if leger else '10 à 20'} minutes")
        if leger:
            poser_code(app, exe)
        # Une fois le code posé, la mise en route est celle que l'installeur lance lui-même.
        code = g.reparer(app) if leger else g.installer(exe)
        if code:
            raise MajEchouee(f"la nouvelle version n'a pas démarré (code {code})" if leger else f"l'installeur a rendu {code}")
        if version_posee(app) != cible:
            raise MajEchouee(f"la version en place est « {version_posee(app) or 'inconnue'} », pas {cible}")
        suivi.noter("Contrôle : Hermes OS doit répondre")
        if not g.repond():
            raise MajEchouee("la nouvelle version ne répond pas")
    except Exception as exc:  # noqa: BLE001 — toute raison mène au retour arrière
        suivi.noter(f"Échec : {exc}. Retour à la version précédente")
        return _revenir(app, donnees, copie, suivi, g, str(exc))
    suivi.finir(True, f"version {cible} installée, elle répond")
    shutil.rmtree(copie, ignore_errors=True)
    exe.unlink(missing_ok=True)
    return True


def _revenir(app: Path, donnees: Path, copie: Path, suivi: Suivi, g: Gestes, raison: str) -> bool:
    try:
        g.arreter()
        g.miroir(copie / "app", app)
        _remettre_donnees(donnees, copie / "donnees", g)
        g.demarrer()
        if not g.repond():
            suivi.noter("L'ancienne version ne répond pas encore : réparation")
            g.reparer(app)
            if not g.repond():
                raise MajEchouee("elle ne répond pas après réparation")
    except Exception as exc:  # noqa: BLE001 — la copie reste sur le disque, et son chemin est dit
        suivi.finir(False, f"{raison}. Le retour arrière a échoué aussi ({exc}). L'ancienne version est gardée dans {copie}")
        return False
    suivi.finir(False, f"{raison}. L'ancienne version a été remise, elle répond")
    shutil.rmtree(copie, ignore_errors=True)
    return False


def main(argv: list[str]) -> int:
    ordre = json.loads(Path(argv[0]).read_text(encoding="utf-8"))
    suivi = Suivi(Path(ordre["suivi"]), ordre["op"])
    suivi.battre()
    if RACINE == Path(ordre["app"]):
        suivi.finir(False, "le programme de mise à jour tourne depuis le dossier qu'il doit remplacer")
        return 1
    try:
        return 0 if appliquer(ordre, suivi, Gestes()) else 1
    except Exception as exc:  # noqa: BLE001 — sans console, une trace non écrite serait perdue
        suivi.finir(False, f"mise à jour interrompue : {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
