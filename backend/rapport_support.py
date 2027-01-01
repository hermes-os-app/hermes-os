"""Un seul rapport à envoyer au support, sans secret ni donnée personnelle (roadmap commerciale, phase 2.7).

    .venv/bin/python -m backend.diagnostic --rapport [fichier]

Le diagnostic dit ce qui ne va pas à qui est devant la machine. Celui qui dépanne n'y est pas : il lui faut aussi le
matériel, le moteur, la flotte et les versions, en un fichier. Et ce fichier quitte la machine.

## Ce qui n'y est jamais

- **Aucune ligne de journal.** Un journal porte des titres de missions, des chemins de projets, parfois une réponse du
  modèle. On compte les exceptions par nom de classe, on ne cite aucun message.
- **Aucune valeur de configuration**, sauf une liste fermée de réglages techniques. Pour le reste, « réglé » ou
  « absent » suffit au support.
- **Ni nom d'utilisateur, ni nom de machine, ni adresse**, ni chemin personnel : `~/…/fichier`.

## Pourquoi deux passes

Le masquage remplace ce qu'il reconnaît, donc il rate ce qu'il ne reconnaît pas. Une seconde passe, `fuites`, relit le
texte final et y cherche les valeurs exactes des secrets de cette machine. Si elle en trouve une, **rien n'est écrit** :
un rapport refusé se répare, un secret envoyé non.
"""
from __future__ import annotations

import getpass
import json
import os
import platform
import re
import socket
import subprocess
from collections import Counter
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable, Optional

FORMAT = 1

#: Les réglages dont la valeur aide et ne dit rien de personne. Tout autre réglage : « réglé », sans sa valeur.
REGLAGES_LISIBLES = frozenset({
    "LLAMACPP_BINARY", "LLAMACPP_DEVICE", "LLAMACPP_PORT", "LOCAL_INFERENCE_BACKEND", "OLLAMA_NUM_CTX",
    "HERMES_BACKEND_PORT", "HERMES_FRONTEND_PORT", "HERMES_FRONTEND_SCRIPT", "HERMES_PRESET",
    "HERMES_DEMARRAGE_SESSION", "HERMES_CLASSIFIEUR", "HERMES_STARTUP_TIMEOUT_S"})

#: Les dossiers de l'utilisateur dont le chemin est celui du produit, pas le sien.
_CHEMINS_DU_PRODUIT = (".local/share/hermes-os", ".local/state/hermes-os", ".config/hermes-os", ".hermes/hermes-agent",
                       ".local/bin/hermes-", ".config/systemd/user/hermes-")
_RACINES_SYSTEME = ("/usr/", "/opt/", "/sys/", "/proc/", "/dev/", "/etc/", "/lib")

_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
_IPV4 = re.compile(r"\b(?!127\.|0\.0\.0\.0\b)(?:\d{1,3}\.){3}\d{1,3}\b")
_MAC = re.compile(r"\b(?:[0-9a-fA-F]{2}:){5}[0-9a-fA-F]{2}\b")
_CHEMIN = re.compile(r"(?<![\w~.:/])(?:/[^\s/:;,'\"()«»]+){2,}/?|\b[A-Za-z]:\\[^\s:;,'\"()«»]+")
_NOM_SECRET = re.compile(r"(?i)token|secret|key|password|passwd|mdp|jeton|credential|dsn|auth")
_EXCEPTION = re.compile(r"^(?:[\w.]+\.)?([A-Z]\w*(?:Error|Exception|Timeout))(?::|$)")

#: Des noms de machine par défaut : ils n'identifient personne, et « omarchy » est dans tous nos chemins.
_NOMS_COMMUNS = frozenset({"localhost", "omarchy", "archlinux", "arch", "ubuntu", "fedora", "debian", "linux", "hermes"})

DEPOT = Path(__file__).resolve().parents[1]


# ── Masquer ────────────────────────────────────────────────────────────────

def _masquer_chemin(chemin: str, accueil: str, depot: str) -> str:
    if chemin.startswith(depot):
        return "<dépôt>" + chemin[len(depot):]
    nom = re.split(r"[\\/]", chemin.rstrip("\\/"))[-1]
    if chemin == accueil or chemin.startswith((accueil + "/", accueil + "\\")):
        relatif = chemin[len(accueil):].lstrip("\\/")
        if not relatif:
            return "~"
        return f"~/{relatif}" if relatif.replace("\\", "/").startswith(_CHEMINS_DU_PRODUIT) else f"~/…/{nom}"
    if chemin.startswith(_RACINES_SYSTEME) or not nom:
        return chemin
    return f"<chemin>/{nom}"


def assainir(valeur: Any, *, accueil: Optional[str] = None, utilisateur: Optional[str] = None,
             machine: Optional[str] = None, depot: Optional[str] = None) -> Any:
    """Masque secrets, identité et chemins personnels, dans une chaîne ou toute une structure."""
    from backend.core.audit_log import redact

    accueil = accueil if accueil is not None else str(Path.home())
    utilisateur = utilisateur if utilisateur is not None else _utilisateur()
    machine = machine if machine is not None else socket.gethostname()
    depot = depot if depot is not None else str(DEPOT)
    if isinstance(valeur, dict):
        return {k: assainir(v, accueil=accueil, utilisateur=utilisateur, machine=machine, depot=depot)
                for k, v in valeur.items()}
    if isinstance(valeur, (list, tuple)):
        return [assainir(v, accueil=accueil, utilisateur=utilisateur, machine=machine, depot=depot) for v in valeur]
    if not isinstance(valeur, str):
        return valeur
    texte = redact(valeur)
    texte = _CHEMIN.sub(lambda m: _masquer_chemin(m[0], accueil, depot), texte)
    texte = texte.replace(accueil, "~") if len(accueil) > 1 else texte
    texte = _EMAIL.sub("<e-mail>", texte)
    texte = _MAC.sub("<mac>", _IPV4.sub("<ip>", texte))
    # La machine d'abord : elle porte souvent le nom de son utilisateur (« tour-de-camille »).
    for nom, remplacant in ((machine, "<machine>"), (utilisateur, "<utilisateur>")):
        if nom and len(nom) >= 3 and nom.lower() not in _NOMS_COMMUNS:
            texte = re.sub(rf"(?<!\w){re.escape(nom)}(?!\w)", remplacant, texte)
    return texte


def _utilisateur() -> str:
    try:
        return getpass.getuser()
    except (KeyError, OSError):
        return ""


def _lire_env(fichier: Path) -> dict[str, str]:
    try:
        lignes = fichier.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return {}
    paires = (l.partition("=") for l in lignes if "=" in l and not l.lstrip().startswith("#"))
    return {k.strip().removeprefix("export "): v.strip().strip("'\"") for k, _, v in paires}


def fichiers_env() -> tuple[Path, ...]:
    return (DEPOT / ".env", Path.home() / ".config/hermes-os/environment",
            Path(os.environ.get("HERMES_HOME") or Path.home() / ".hermes") / ".env")


def secrets_connus(fichiers: Optional[Iterable[Path]] = None) -> set[str]:
    """Les valeurs exactes à ne jamais laisser sortir. Lues, comparées, jamais affichées."""
    connus = {v for f in (fichiers if fichiers is not None else fichiers_env())
              for k, v in _lire_env(f).items() if _NOM_SECRET.search(k)}
    if fichiers is None:
        try:
            from backend.security.jeton_api import chemin_jeton

            connus.add(chemin_jeton().read_text(encoding="utf-8").strip())
        except Exception:  # noqa: BLE001 — pas encore de jeton : rien à protéger
            pass
    # Une valeur courte (« 1 », « none ») se retrouverait partout et ferait refuser tous les rapports.
    return {v for v in connus if len(v) >= 8}


def fuites(texte: str, secrets: Iterable[str], accueil: Optional[str] = None) -> list[str]:
    """Ce qui reste d'interdit dans le texte final. Rend des catégories, jamais les valeurs."""
    accueil = accueil if accueil is not None else str(Path.home())
    trouvees = ["un secret de la configuration"] if any(s in texte for s in secrets) else []
    if len(accueil) > 1 and (accueil in texte or json.dumps(accueil)[1:-1] in texte):
        trouvees.append("le dossier personnel")
    return trouvees


# ── Rassembler ─────────────────────────────────────────────────────────────

def _sortie(commande: list[str]) -> str:
    try:
        r = subprocess.run(commande, capture_output=True, text=True, errors="replace", timeout=15, cwd=DEPOT, encoding="utf-8")
    except (OSError, subprocess.SubprocessError):
        return ""
    return (r.stdout or r.stderr).strip() if r.returncode == 0 else ""


def _produit() -> dict[str, Any]:
    from backend.maj.version import VERSION

    return {"version": VERSION, "commit": _sortie(["git", "rev-parse", "--short", "HEAD"]),
            "code_modifie": bool(_sortie(["git", "status", "--porcelain", "--untracked-files=no"]))}


def _systeme() -> dict[str, Any]:
    try:
        distribution = platform.freedesktop_os_release().get("PRETTY_NAME", "")
    except (OSError, AttributeError):
        distribution = ""
    return {"systeme": platform.system(), "version": platform.release(), "distribution": distribution,
            "python": platform.python_version(), "node": _sortie(["node", "--version"]),
            "bureau": os.environ.get("XDG_CURRENT_DESKTOP", "")}


def _materiel() -> dict[str, Any]:
    from backend.runtime.resources.materiel import detecter

    return detecter().to_dict()


def _moteur() -> dict[str, Any]:
    from backend.core.config import get_settings
    from backend.runtime import moteur
    from backend.runtime.resources.materiel import detecter

    retenu, refuses = moteur.choisir(detecter(), get_settings().llamacpp_binary)
    return {"retenu": asdict(retenu) if retenu else None, "refuses": [asdict(r) for r in refuses]}


def _flotte() -> dict[str, Any]:
    from backend.runtime.paliers import proposer
    from backend.runtime.resources.materiel import detecter

    f = proposer(detecter())
    return {"palier": f.palier.libelle, "machine_de_reference": f.reference,
            "roles": {c.role: c.modele or c.statut for c in f.choix}}


def _configuration(fichiers: Optional[Iterable[Path]] = None) -> dict[str, str]:
    lus: dict[str, str] = {}
    for f in fichiers if fichiers is not None else fichiers_env()[:2]:
        for cle, valeur in _lire_env(f).items():
            lus[cle] = valeur if cle in REGLAGES_LISIBLES else ("réglé" if valeur else "vide")
    return dict(sorted(lus.items()))


def compter_exceptions(lignes: Iterable[str]) -> dict[str, int]:
    """Le nom de classe seulement : le message d'une exception cite ce sur quoi elle a échoué."""
    return dict(Counter(m[1] for l in lignes if (m := _EXCEPTION.match(l.strip()))).most_common(20))


def _exceptions_24h() -> dict[str, int]:
    if platform.system() != "Linux":
        return {}
    journal = _sortie(["journalctl", "--user", "-u", "hermes-os-backend.service", "--since", "-24h", "-o", "cat",
                       "--no-pager"])
    return compter_exceptions(journal.splitlines())


def composer(constats: list[Any], *, sections: Optional[dict[str, Callable[[], Any]]] = None) -> dict[str, Any]:
    """Le rapport masqué. Une section qui plante laisse son nom d'erreur, pas une trace : le rapport sert surtout quand
    l'installation est cassée."""
    rapport: dict[str, Any] = {"format": FORMAT, "genere_le": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    for nom, lire in (sections if sections is not None else {
            "produit": _produit, "systeme": _systeme, "materiel": _materiel, "moteur": _moteur, "flotte": _flotte,
            "configuration": _configuration, "exceptions_24h": _exceptions_24h}).items():
        try:
            rapport[nom] = lire()
        except Exception as exc:  # noqa: BLE001
            rapport[nom] = {"illisible": type(exc).__name__}
    rapport["constats"] = [asdict(c) for c in constats]
    return assainir(rapport)


def ecrire(rapport: dict[str, Any], fichier: Optional[Path] = None, *, secrets: Optional[Iterable[str]] = None) -> Path:
    """Écrit le rapport, lisible de son seul propriétaire, ou lève `ValueError` s'il reste quelque chose d'interdit."""
    texte = json.dumps(rapport, ensure_ascii=False, indent=2)
    reste = fuites(texte, secrets if secrets is not None else secrets_connus())
    if reste:
        raise ValueError(f"rapport non écrit, il contiendrait encore {' et '.join(reste)}")
    fichier = fichier or Path.home() / f"hermes-os-diagnostic-{datetime.now():%Y-%m-%d-%H%M}.json"
    descripteur = os.open(fichier, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descripteur, "w", encoding="utf-8") as f:
        f.write(texte + "\n")
    return fichier
