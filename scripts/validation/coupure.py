"""Une coupure brutale en plein travail : rien de perdu, rien en double (lot « solidité », 2026-12-31).

    .venv/bin/python scripts/validation/coupure.py [tours] [dossier du code de la version précédente]

Un vrai Hermes OS est lancé dans un bac à sable (`bwrap`) : dossier personnel vide, aucun réseau, ni modèle, ni conteneur, ni clé. Pendant que
quatre clients écrivent, il reçoit un SIGKILL à un moment tiré au sort, puis redémarre. À chaque tour :

* chaque écriture confirmée (réponse 2xx) est encore là, **une seule fois** ;
* chaque base passe `PRAGMA integrity_check`, chaque JSON se lit ;
* le serveur répond de nouveau en moins de 60 s.

Avec une version précédente, l'essai fait aussi l'aller-retour : elle écrit, celle-ci ouvre ses données et écrit à son tour, puis la
précédente les rouvre. C'est ce que vit une mise à jour annulée : si elle ne sait plus lire, le retour arrière ne sert à rien.

Le code de sortie vaut 0 si tout tient, 1 sinon. `backend/maj/controles.py` peut le lancer avant une publication.
"""
from __future__ import annotations

import json
import os
import random
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Callable, Optional

RACINE = Path(__file__).resolve().parents[2]
PORT, JETON = 18099, "essai-de-coupure"
BASE = f"http://127.0.0.1:{PORT}/api/v1"


def appeler(methode: str, chemin: str, corps: object = None, delai: float = 10) -> tuple[int, object]:
    type_, donnees = "application/json", None if corps is None else json.dumps(corps).encode()
    if chemin.endswith("/importer"):  # la seule écriture de conversation qui n'appelle aucun modèle
        type_, donnees = "multipart/form-data; boundary=zz", (
            b'--zz\r\nContent-Disposition: form-data; name="fichier"; filename="c.json"\r\n\r\n' + (donnees or b"") + b"\r\n--zz--\r\n")
    r = urllib.request.Request(BASE + chemin, method=methode, data=donnees, headers={"X-Hermes-Token": JETON, "Content-Type": type_})
    try:
        with urllib.request.urlopen(r, timeout=delai) as rep:
            return rep.status, json.loads(rep.read() or b"null")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode(errors="replace")[:200]
    except (OSError, ValueError):
        return 0, None


def demarrer(donnees: Path, journal: Path, code: Path = RACINE) -> tuple[subprocess.Popen[bytes], float]:
    env = {**os.environ, "HERMES_DATA_DIR": str(donnees), "HERMES_API_TOKEN": JETON, "HERMES_BACKEND_PORT": str(PORT)}
    debut = time.monotonic()
    p = subprocess.Popen([sys.executable, "-m", "uvicorn", "backend.main:app", "--host", "127.0.0.1", "--port", str(PORT), "--log-level", "warning"],
                         cwd=code, env=env, stdout=journal.open("ab"), stderr=subprocess.STDOUT, start_new_session=True)
    while time.monotonic() - debut < 60:
        if p.poll() is not None:
            raise SystemExit(f"le serveur s'arrête au démarrage :\n{journal.read_text(encoding='utf-8', errors='replace')[-3000:]}")
        if appeler("GET", "/tasks", delai=2)[0] == 200:
            return p, time.monotonic() - debut
        time.sleep(0.2)
    raise SystemExit(f"pas de réponse en 60 s :\n{journal.read_text(encoding='utf-8', errors='replace')[-3000:]}")


def _conversation(m: str) -> object:
    return [{"uuid": m, "name": m, "created_at": "2026-12-31T00:00:00Z", "chat_messages": [
        {"sender": s, "text": f"{t} {m}", "created_at": "2026-12-31T00:00:00Z"} for s, t in (("human", "question"), ("assistant", "réponse"))]}]


#: (nom, chemin d'écriture, corps selon un repère unique, chemin de lecture). `{m}` : relu un par un, sur un échantillon.
ECRITURES = (
    ("tâche", "POST", "/tasks", lambda m: {"title": m}, "/tasks?limit=5000"),
    ("souvenir", "POST", "/memory", lambda m: {"content": f"repère {m}", "type": "note"}, "/memory?limit=5000"),
    ("conversation", "POST", "/conversation/importer", _conversation, "/conversation/sessions?limit=500&q={m}"),
    ("courses", "POST", "/quotidien/articles", lambda m: {"textes": [m]}, "/quotidien"),
)
#: Une coupure menace d'abord les dernières écritures : elles sont toutes relues, le reste au hasard.
DERNIERES, AU_HASARD = 40, 20


def ecrire(tour: int, qui: int, confirmes: dict[str, list[str]], arret: threading.Event) -> None:
    nom, methode, chemin, corps, _ = ECRITURES[qui]
    n = 0
    while not arret.is_set():
        repere = nom[:4] + "".join(chr(97 + int(c)) for c in f"{tour}{n:05d}")  # des lettres : une course perdrait ses chiffres en quantité
        if 200 <= appeler(methode, chemin, corps(repere))[0] < 300:
            confirmes[nom].append(repere)
        n += 1


def _lignes(lu: object) -> list[str]:
    """Les textes propres à chaque objet d'une réponse, à toute profondeur : une ligne par objet, donc un repère vu
    deux fois est bien enregistré deux fois."""
    if isinstance(lu, list):
        return [x for e in lu for x in _lignes(e)]
    if not isinstance(lu, dict):
        return []
    propre = " ".join(v for v in lu.values() if isinstance(v, str)).lower()
    return [propre, *(x for v in lu.values() for x in _lignes(v))]


def controler(donnees: Path, confirmes: dict[str, list[str]]) -> list[str]:
    defauts = []
    for nom, _, _, _, lecture in ECRITURES:
        if not confirmes[nom]:
            defauts.append(f"{nom} : aucune écriture confirmée, l'essai ne prouve rien")
        un_par_un = "{m}" in lecture
        reperes = confirmes[nom] if not un_par_un else sorted({*confirmes[nom][-DERNIERES:], *random.sample(confirmes[nom], min(AU_HASARD, len(confirmes[nom])))})
        lu: object = None
        for r in reperes:
            if un_par_un or lu is None:
                code, lu = appeler("GET", lecture.format(m=r), delai=30)
                if code != 200:
                    defauts.append(f"{nom} : lecture {code}")
                    break
                lignes = _lignes(lu)
            fois = sum(r in t for t in lignes)
            if fois != 1:
                defauts.append(f"{nom} confirmé puis perdu : {r}" if not fois else f"{nom} en double : {r}")
    for base in donnees.rglob("*.db"):
        try:
            with sqlite3.connect(f"file:{base}?mode=ro", uri=True, timeout=20) as c:
                if (r := c.execute("PRAGMA integrity_check").fetchone()[0]) != "ok":
                    defauts.append(f"{base.name} : {r[:120]}")
        except sqlite3.DatabaseError as e:
            defauts.append(f"{base.name} : {e}")
    for f in donnees.rglob("*.json"):
        try:
            json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError) as e:
            defauts.append(f"{f.relative_to(donnees)} illisible : {e}")
    return defauts


def salve(tour: int, confirmes: dict[str, list[str]], duree: float, finir: Callable[[], object]) -> None:
    """Quatre clients écrivent pendant `duree`, puis le serveur s'arrête pendant qu'ils écrivent encore."""
    arret = threading.Event()
    clients = [threading.Thread(target=ecrire, args=(tour, i, confirmes, arret)) for i in range(len(ECRITURES))]
    for c in clients:
        c.start()
    time.sleep(duree)
    finir()
    arret.set()
    for c in clients:
        c.join()


def arreter(p: subprocess.Popen[bytes], defauts: list[str]) -> float:
    debut = time.monotonic()
    p.terminate()
    try:
        p.wait(25)
    except subprocess.TimeoutExpired:
        p.kill()
        p.wait()
        defauts.append("l'arrêt demandé dépasse 25 s")
    return time.monotonic() - debut


def essai(tours: int, ancien: Optional[Path]) -> int:
    graine = random.randrange(10**6)
    alea, defauts = random.Random(graine), []
    maison = Path(tempfile.mkdtemp(prefix="coupure-", dir="/tmp"))
    donnees, journal = maison / "donnees", maison / "serveur.log"
    confirmes: dict[str, list[str]] = {e[0]: [] for e in ECRITURES}

    def bilan(quoi: str, d: float) -> None:
        neufs = controler(donnees, confirmes)
        defauts.extend(f"{quoi} : {x}" for x in neufs)
        print(f"{quoi} : repart en {d:.1f} s, {sum(map(len, confirmes.values()))} écritures confirmées, {len(neufs)} défaut(s)", flush=True)

    if ancien:
        p, _ = demarrer(donnees, journal, ancien)
        salve(8, confirmes, 2.0, lambda: arreter(p, defauts))
        p, d = demarrer(donnees, journal)
        bilan("données de la version précédente", d)
    else:
        p, _ = demarrer(donnees, journal)
    print(f"graine {graine}", flush=True)
    for tour in range(1, tours + 1):
        salve(tour, confirmes, alea.uniform(0.8, 3.0), lambda: (p.kill(), p.wait()))
        p, d = demarrer(donnees, journal)
        bilan(f"coupure {tour}", d)
    if ancien:
        salve(9, confirmes, 1.0, lambda: arreter(p, defauts))
        p, d = demarrer(donnees, journal, ancien)
        bilan("retour à la version précédente", d)
    print(f"arrêt demandé : {arreter(p, defauts):.1f} s")
    print("\n".join(sorted(set(defauts))[:30]) or "rien de perdu, rien en double")
    return bool(defauts)


def en_bac(tours: int, ancien: str) -> int:
    return dans_un_bac([str(Path(__file__).resolve()), str(tours), ancien], ancien=ancien)


def dans_un_bac(commande: list[str], *, ancien: str = "", temoin: str = "HERMES_COUPURE") -> int:
    """`commande` (un script Python et ses arguments) sur une machine sans modèle, sans réseau, sans conteneur ni dossier personnel."""
    if shutil.which("bwrap") is None:
        raise SystemExit("bwrap est nécessaire : sans lui, cet essai toucherait aux modèles et aux conteneurs de la machine")
    maison = Path.home()
    masques = [a for nom in (".hermes", ".config", ".ssh", ".gnupg", ".cache", ".local/share", ".claude", "Documents", "AI")
               if (maison / nom).is_dir() for a in ("--tmpfs", str(maison / nom))]
    # Les interpréteurs posés par uv ou pyenv vivent sous `.local/share` : la cible du `.venv` reste lisible.
    for python in (maison / ".local/share/uv/python", maison / ".pyenv/versions"):
        if python.is_dir():
            masques += ["--ro-bind", str(python), str(python)]
    # Son code seulement, en lecture : sans lui, le serveur ne démarre pas. Ni ses clés, ni ses sessions.
    if (agent := maison / ".hermes" / "hermes-agent").is_dir():
        masques += ["--ro-bind", str(agent), str(agent)]
    # Le code essayé peut lui-même vivre sous un dossier masqué, comme l'atelier d'une publication.
    for code in filter(None, (str(RACINE), ancien)):
        masques += ["--ro-bind", code, code]
    return subprocess.run(["bwrap", "--die-with-parent", "--unshare-all", "--new-session", "--ro-bind", "/", "/", "--dev", "/dev", "--proc", "/proc",
                           "--tmpfs", "/tmp", "--tmpfs", "/run", *masques, "--chdir", str(RACINE), "--clearenv", "--setenv", "HOME", str(maison),
                           "--setenv", "PATH", "/usr/bin:/bin", "--setenv", "LANG", "C.UTF-8", "--setenv", temoin, "1",
                           "--setenv", "PYTHONDONTWRITEBYTECODE", "1", sys.executable, *commande]).returncode


if __name__ == "__main__":
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 5
    precedent = str(Path(sys.argv[2]).resolve()) if len(sys.argv) > 2 and sys.argv[2] else ""
    sys.exit(essai(n, Path(precedent) if precedent else None) if os.environ.get("HERMES_COUPURE") else en_bac(n, precedent))
