"""Les étapes d'une installation, chacune rejouable sans rien défaire de la précédente."""
from __future__ import annotations

import hashlib
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Mapping, Optional

from backend.runtime.moteur import Moteur

from .systeme import EtapeEchouee, Execution

#: Les réglages que l'installeur propose. Un réglage déjà écrit, même différent, est celui de l'utilisateur.
ENTETE = "# Ajouté par `python -m installer` : modifiable, jamais réécrit."


# ── Python ─────────────────────────────────────────────────────────────────

def _empreinte(*fichiers: Path) -> str:
    return hashlib.sha256(b"\0".join(f.read_bytes() for f in fichiers)).hexdigest()


def _marque_a_jour(marque: Path, valeur: str) -> bool:
    return marque.is_file() and marque.read_text(encoding="utf-8").strip() == valeur


def environnement_python(ex: Execution, *, refaire: bool = False) -> None:
    """`.venv` de Hermes OS, jamais celui de Hermes Agent (CLAUDE.md)."""
    import sys

    dossier = ex.racine / ".venv"
    if dossier.is_symlink():
        ex.dire("  .venv est un lien vers un autre environnement : laissé tel quel")
        return
    sain = ex.python.exists() and (ex.a_blanc or _demarre(ex.python))
    if not sain:
        # Après une montée de version de Python, l'interpréteur du venv n'existe plus : `--clear` le refait sur place.
        ex.lancer([sys.executable, "-m", "venv", *(["--clear"] if dossier.exists() else []), dossier],
                  echec="création de .venv impossible")
    exigences = ex.racine / "requirements.txt"
    marque, valeur = dossier / "hermes-dependances", _empreinte(exigences)
    if sain and not refaire and _marque_a_jour(marque, valeur):
        ex.dire("  dépendances Python déjà à jour")
        return
    ex.lancer([ex.python, "-m", "pip", "install", "-q", "--upgrade", "pip"], echec="pip ne se met pas à jour (réseau ?)")
    ex.lancer([ex.python, "-m", "pip", "install", "-q", "-r", exigences], echec="dépendances Python non installées")
    if not ex.a_blanc:
        marque.write_text(valeur + "\n", encoding="utf-8")


def _demarre(python: Path) -> bool:
    try:
        return subprocess.run([str(python), "-c", "import pip"], capture_output=True, timeout=60).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


# ── Frontend ───────────────────────────────────────────────────────────────

#: Next.js envoie des statistiques d'usage par défaut. Hermes OS n'envoie rien.
SANS_STATISTIQUES = {"NEXT_TELEMETRY_DISABLED": "1"}


def frontend(ex: Execution, *, refaire: bool = False) -> None:
    dossier = ex.racine / "frontend"
    marque = dossier / "node_modules" / ".hermes-dependances"
    valeur = _empreinte(dossier / "package-lock.json")
    if refaire or not _marque_a_jour(marque, valeur):
        # `npm ci` efface node_modules d'abord : un cockpit en marche perdrait ses fichiers sous lui, d'où la marque.
        ex.lancer(["npm", "ci", "--prefix", dossier, "--no-audit", "--no-fund"], echec="dépendances du frontend non installées")
        if not ex.a_blanc:
            marque.write_text(valeur + "\n", encoding="utf-8")
    else:
        ex.dire("  dépendances du frontend déjà à jour")
    if ex.windows:
        construire(ex, refaire=refaire)
        return
    if refaire and not ex.a_blanc:
        (dossier / ".next" / "hermes-empreinte").unlink(missing_ok=True)
    # Le lanceur sait seul quand un build est périmé : le construire ici autrement ferait un second build au démarrage.
    ex.lancer(["bash", ex.racine / "packaging" / "omarchy" / "hermes-os-frontend", "--construire"],
              env={"HERMES_OS_ROOT": str(ex.racine)}, echec="construction du cockpit en échec")


def empreinte_frontend(racine: Path) -> str:
    """Les sources du cockpit, commitées ou non. Sans dépôt git (archive), le contenu des fichiers fait foi : le même sur Linux, qui
    construit une version publiée, et sur Windows, qui la reçoit."""
    def git(*args: str) -> bytes:
        return subprocess.run(["git", *args], cwd=racine, capture_output=True, check=True).stdout

    somme = hashlib.sha1()
    try:
        somme.update(git("rev-parse", "HEAD:frontend"))
        somme.update(git("diff", "HEAD", "--", "frontend"))
        fichiers = [racine / f for f in git("ls-files", "-o", "--exclude-standard", "--", "frontend").decode().splitlines()]
    except (OSError, subprocess.CalledProcessError):
        fichiers = [f for f in sorted((racine / "frontend").rglob("*"), key=lambda f: f.relative_to(racine).as_posix())
                    if f.is_file() and not {"node_modules", ".next"} & set(f.relative_to(racine).parts)
                    and f.name != "next-env.d.ts" and f.suffix != ".tsbuildinfo"]     # écrits par le build lui-même
    for f in fichiers:
        somme.update(f.relative_to(racine).as_posix().encode() + b"\0" + f.read_bytes())
    return somme.hexdigest()


def cockpit_pret(racine: Path) -> bool:
    """Rien à refaire : ce que `frontend` et `construire` jugeront chez l'utilisateur."""
    dossier = racine / "frontend"
    return (_marque_a_jour(dossier / "node_modules" / ".hermes-dependances", _empreinte(dossier / "package-lock.json"))
            and (dossier / ".next" / "BUILD_ID").is_file() and _marque_a_jour(dossier / ".next" / "hermes-empreinte", empreinte_frontend(racine)))


def construire(ex: Execution, *, refaire: bool = False) -> None:
    """Le pendant du lanceur shell pour Windows, où bash n'est pas garanti."""
    dossier = ex.racine / "frontend"
    marque, valeur = dossier / ".next" / "hermes-empreinte", "" if ex.a_blanc else empreinte_frontend(ex.racine)
    if not refaire and (dossier / ".next" / "BUILD_ID").is_file() and _marque_a_jour(marque, valeur):
        ex.dire("  cockpit déjà construit")
        return
    ex.lancer(["npm", "run", "build", "--prefix", dossier, "--", "--no-lint"], env=SANS_STATISTIQUES, echec="construction du cockpit en échec")
    if not ex.a_blanc:
        marque.write_text(valeur + "\n", encoding="utf-8")


# ── Configuration ──────────────────────────────────────────────────────────

def cles_presentes(fichier: Path) -> dict[str, str]:
    """Les réglages actifs d'un fichier d'environnement. Sans casse : pydantic lit `llamacpp_binary` comme `LLAMACPP_BINARY`."""
    if not fichier.is_file():
        return {}
    motif = re.compile(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=(.*)$")
    trouves = (motif.match(l) for l in fichier.read_text(encoding="utf-8").splitlines())
    return {m[1].upper(): m[2].strip().strip("'\"") for m in trouves if m}


def completer(ex: Execution, fichier: Path, reglages: Mapping[str, str]) -> list[str]:
    """Ajoute à la fin ce qui manque, et rien d'autre. Rend les clés ajoutées."""
    deja = cles_presentes(fichier)
    absents = {k: v for k, v in reglages.items() if k.upper() not in deja}
    for cle in reglages:
        ex.dire(f"  {cle} : {'conservé' if cle not in absents else absents[cle]}")
    if not absents or ex.a_blanc:
        return [] if ex.a_blanc else list(absents)
    fichier.parent.mkdir(parents=True, exist_ok=True)
    neuf = not fichier.exists()
    avant = "" if neuf else fichier.read_text(encoding="utf-8")
    # 0600 dès la création : `.env` finit par porter des jetons.
    with os.fdopen(os.open(fichier, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600), "a", encoding="utf-8") as sortie:
        sortie.write(("" if neuf or avant.endswith("\n") or not avant else "\n") + ("" if ENTETE in avant else ENTETE + "\n"))
        sortie.writelines(f"{k}={v}\n" for k, v in absents.items())
    return list(absents)


def environnement_des_lanceurs() -> Path:
    return Path.home() / ".config" / "hermes-os" / "environment"


def dossier_donnees() -> Path:
    """Là où le backend écrit vraiment : `HERMES_DATA_DIR` se règle souvent dans le fichier des services, pas dans ce shell."""
    from backend.core.etat import resoudre_racine

    return resoudre_racine(os.environ.get("HERMES_DATA_DIR") or cles_presentes(environnement_des_lanceurs()).get("HERMES_DATA_DIR"))


def dossier_modeles_propose() -> Path:
    """Le défaut des lanceurs s'il existe déjà : proposer un dossier vide à côté ferait disparaître tous les modèles."""
    if os.environ.get("HERMES_DOSSIER_MODELES"):
        return Path(os.environ["LLAMACPP_GGUF_DIR"])
    historique = Path.home() / "AI" / "Models" / "GGUF"
    return historique if historique.is_dir() else dossier_donnees() / "modeles"


def ollama_present() -> bool:
    return bool(shutil.which("ollama")) or (Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "Programs" / "Ollama" / "ollama.exe").is_file()


def configuration(ex: Execution, moteur: Optional[Moteur]) -> None:
    # Le défaut de `config.py` est le dossier du développeur : chez quelqu'un d'autre, il n'existe pas.
    reglages = {"LLAMACPP_GGUF_DIR": str(dossier_modeles_propose())}
    if moteur is not None:
        reglages |= {"LLAMACPP_BINARY": moteur.binaire, "LLAMACPP_DEVICE": moteur.appareil}
    if ex.windows and not ollama_present():
        reglages["OLLAMA_FALLBACK"] = "false"  # absent, il coûtait deux secondes à chaque lecture (2026-12-28)
    fichier = ex.racine / ".env"
    completer(ex, fichier, reglages)
    if ex.windows:
        return
    # Les lanceurs shell (embedding, résumé) ne lisent pas `.env` mais l'autre fichier. On n'y écrit que ce qui s'écarte
    # de leurs propres défauts : ailleurs, ils continuent de marcher comme avant.
    retenus = {**reglages, **{k: v for k, v in cles_presentes(fichier).items() if k in reglages and v}}
    defauts = {"LLAMACPP_GGUF_DIR": str(Path.home() / "AI" / "Models" / "GGUF"), "LLAMACPP_DEVICE": "ROCm0",
               "LLAMACPP_BINARY": "/usr/bin/llama-server"}
    ecarts = {f"HERMES_{k}": v for k, v in retenus.items() if v != defauts[k]
              and not (k == "LLAMACPP_BINARY" and Path(defauts[k]).exists())}
    if ecarts and (environnement_des_lanceurs().is_file() or ex.a_blanc):
        completer(ex, environnement_des_lanceurs(), ecarts)


# ── Services ───────────────────────────────────────────────────────────────

def accueil_a_montrer(ex: Execution) -> None:
    """La première fois seulement : la page d'accueil guide le choix des modèles, de l'agent, du prénom et de la ville.
    Une installation qui a déjà servi n'a pas à être accueillie de nouveau."""
    donnees = dossier_donnees()
    if ex.a_blanc or (donnees / "db").exists() or (donnees / "config" / "installation.json").exists():
        return
    (donnees / "config").mkdir(parents=True, exist_ok=True)
    (donnees / "config" / "installation.json").write_text('{"accueil": true}', encoding="utf-8")


def integration(ex: Execution, *, preset: str = "", demarrage: Optional[bool] = None) -> None:
    """`install.sh` reste seul à écrire les lanceurs, les unités et l'entrée de menu (Linux)."""
    if ex.windows:
        from .windows import enregistrer

        enregistrer(ex, demarrage=demarrage)
        return
    options = [*(["--preset", preset] if preset else []),
               *([] if demarrage is None else ["--demarrage" if demarrage else "--sans-demarrage"])]
    ex.lancer(["bash", ex.racine / "packaging" / "omarchy" / "install.sh", *options],
              env={"HERMES_FRONTEND_SCRIPT_DEFAULT": "start"}, echec="intégration à la session en échec")


def demarrer_les_services(ex: Execution) -> None:
    """Tout de suite, pas seulement à la prochaine session : l'installation finissait sur « arrêté » (Linux neuf, 2026-12-31)."""
    if ex.systeme == "Linux":
        ex.lancer(["systemctl", "--user", "start", "hermes-os-backend.service", "hermes-os-frontend.service"])


def diagnostic(ex: Execution, *, bref: bool = False) -> int:
    """Le jugement final. Non bloquant : son code de sortie dit s'il reste quelque chose à faire. `bref` : les échecs seuls."""
    return ex.lancer([ex.python, "-m", "backend.diagnostic", *(["--bref"] if bref else [])])


# ── Mettre à jour ──────────────────────────────────────────────────────────

def backend_par_systemd(ex: Execution) -> bool:
    return ex.systeme == "Linux" and (Path.home() / ".config" / "systemd" / "user" / "hermes-os-backend.service").exists()


def version_a_installer(ex: Execution) -> str:
    """La référence à installer, vide si tout est à jour. `maj_git.py` la choisit, comme l'écran des mises à jour."""
    r = subprocess.run([str(ex.python), "scripts/maj_git.py", "--sans-fetch", "--a-installer"], cwd=ex.racine, capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    if r.returncode:
        raise EtapeEchouee(r.stderr.strip() or "version à installer illisible")
    return r.stdout.strip()


# ── Retirer ────────────────────────────────────────────────────────────────

def a_supprimer(ex: Execution, donnees: Path) -> list[Path]:
    """Les données et ce que l'installeur a construit. Le dépôt lui-même reste : il peut porter le travail de quelqu'un."""
    candidats = [donnees, ex.racine / ".venv", ex.racine / "frontend" / "node_modules", ex.racine / "frontend" / ".next"]
    return [c for c in candidats if c.exists() or c.is_symlink()]


def verifier_suppression(donnees: Path, racine: Path) -> None:
    """Un `HERMES_DATA_DIR` posé sur le dossier personnel viderait celui-ci. On refuse, et on dit où regarder."""
    d, accueil = donnees.resolve(), Path.home().resolve()
    if d == accueil or d in accueil.parents or d == racine.resolve() or d in racine.resolve().parents or len(d.parts) < 3:
        raise EtapeEchouee(f"{donnees} n'est pas un dossier propre à Hermes OS : à supprimer à la main après vérification")
    if d.name.lower() not in ("hermes-os", "hermesos") and not (d / "db").is_dir():
        raise EtapeEchouee(f"{donnees} ne ressemble pas aux données de Hermes OS : à supprimer à la main après vérification")


def supprimer(ex: Execution, chemins: list[Path]) -> None:
    for chemin in chemins:
        ex.dire(f"  {'à blanc, supprimerait' if ex.a_blanc else 'supprimé'} : {chemin}")
        if ex.a_blanc:
            continue
        if chemin.is_symlink() or chemin.is_file():
            chemin.unlink()
        else:
            shutil.rmtree(chemin)
