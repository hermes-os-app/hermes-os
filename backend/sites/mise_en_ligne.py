"""« Mettre en ligne » : du dossier d'un travail à une adresse https, avec retour à la version précédente.

Coolify devait servir à cela. Il est arrêté depuis des semaines, il demande un jeton d'administrateur et un service créé à
la main par site. L'adresse et le certificat, eux, viennent déjà de Tailscale, et le PC sert déjà une page de cette façon
(`/legal`, un simple nginx). Un seul nginx pour tous les sites suffit donc : mettre en ligne, c'est copier un dossier.

    <racine>/versions/<site>/<horodatage>/   les copies, immuables, cinq au plus
    <racine>/www/<site>                      un lien vers la copie servie ; le déplacer, c'est publier ou revenir
    <racine>/sites.json                      qui voit quoi

Deux portées : **mes appareils** (Tailscale, port 8445) et **tout Internet** (Funnel, port 10000). Jamais le 443 ni le 8443 :
Hermes y vit, et une page écrite par un modèle lirait le jeton du téléphone rangé par la même origine.

Le partage éphémère d'une mission (`backend/runs/publication.py`, adresse au hasard, éteinte avec le serveur) reste à côté :
il montre un essai dix minutes, ceci tient un site des mois.

Rien ne part sans l'accord d'Aegis, à tout niveau d'autonomie (`deployment`, config/security.yaml).
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import logging
import os
import re
import shutil
import subprocess
import threading
import unicodedata
from pathlib import Path
from typing import Any, Callable, Optional

from backend.core import etat
from backend.runs.publication import EXTENSIONS_PUBLIEES

logger = logging.getLogger("hermes_os.sites")

ACTION = "deployment"
CONTENEUR = "hermes-sites"
#: Déjà sur le PC (la page `/legal` tourne dessus) : rien à télécharger la première fois.
IMAGE = "nginx:1.27-alpine"
PORT = 4011
PORTEES = {"appareils": ("serve", 8445), "internet": ("funnel", 10000)}
VERSIONS_GARDEES = 5
OCTETS_MAXI = 300 * 1024 * 1024
FICHIERS_MAXI = 5000
#: Où un outil de construction pose le site fini. La racine passe en dernier : `index.html` y est souvent la source.
SORTIES = ("dist", "build", "out", "public", "_site", "")
IGNORES = {"node_modules", "__pycache__", "venv"}
#: Ce qu'un site sert, et rien d'autre : quand la page d'accueil est à la racine, les notes et le code du travail sont à côté.
SERVIS = EXTENSIONS_PUBLIEES | {".json", ".txt", ".xml", ".pdf", ".wasm"}
PAS_DU_SITE = {"package.json", "package-lock.json", "tsconfig.json", "requirements.txt"}
TEXTES = {".html", ".htm", ".js", ".mjs", ".css", ".json", ".txt", ".xml", ".map", ".svg", ".md", ".yml", ".yaml", ".toml"}

NGINX = """server {
    listen 80;
    root /srv/www;
    server_tokens off;
    absolute_redirect off;
    add_header X-Content-Type-Options nosniff always;
    add_header Referrer-Policy strict-origin-when-cross-origin always;
    gzip on;
    gzip_types text/css application/javascript application/json image/svg+xml;
    location ~ /\\. { return 404; }
    location = / { return 404; }
    # Une adresse sans extension est une page du site : une application d'une seule page la dessine elle-même.
    location ~ ^/(?<site>[a-z0-9-]+)/[^.]*$ { try_files $uri $uri/index.html /$site/index.html =404; }
}
"""

Executer = Callable[[list[str]], tuple[int, str]]
_verrou = threading.Lock()


class MiseEnLigneRefusee(ValueError):
    pass


def _executer(argv: list[str]) -> tuple[int, str]:
    try:
        p = subprocess.run(argv, capture_output=True, text=True, timeout=60, encoding="utf-8", errors="replace")
    except (OSError, subprocess.TimeoutExpired) as exc:
        return 1, str(exc)
    return p.returncode, (p.stdout + p.stderr).strip()


def _base_sites() -> Path:
    demandee = os.environ.get("HERMES_SITES_RACINE")
    r = Path(demandee).expanduser() if demandee else etat.chemin("sites", "x").parent
    for d in ("www", "versions"):
        (r / d).mkdir(parents=True, exist_ok=True)
    return r


def nom_de_site(brut: str) -> str:
    """« Vitrine d'Été » → `vitrine-d-ete` : c'est un morceau d'adresse, écrit et dicté."""
    ascii_ = unicodedata.normalize("NFKD", brut).encode("ascii", "ignore").decode()
    nom = re.sub(r"[^a-z0-9]+", "-", ascii_.lower()).strip("-")[:40].strip("-")
    if not nom:
        raise MiseEnLigneRefusee("donne un nom au site : des lettres ou des chiffres")
    return nom


# ── ce qui partirait ─────────────────────────────────────────────────


def dossier_du_site(workspace: str) -> Path:
    base = Path(workspace).resolve()
    for s in SORTIES:
        # `dist` remplacé par un lien vers un dossier de la machine aurait été publié en entier (2026-12-31).
        if (base / s / "index.html").is_file() and (base / s).resolve().is_relative_to(base):
            return base / s
    raise MiseEnLigneRefusee("ce travail n'a pas de page d'accueil (index.html) : ce n'est pas un site, ou il n'est pas encore construit")


def fichiers(dossier: Path) -> list[Path]:
    """Ce qui se sert à un visiteur : ni dossier caché, ni dépendances, ni lien qui sortirait du site."""
    lot = []
    for p in sorted(dossier.rglob("*")):
        parts = p.relative_to(dossier).parts
        if any(x.startswith(".") or x in IGNORES for x in parts) or p.is_symlink() or not p.is_file():
            continue
        if p.suffix.lower() not in SERVIS or p.name in PAS_DU_SITE:
            continue
        if not p.resolve().is_relative_to(dossier.resolve()):
            continue
        lot.append(p)
    return lot


def examiner(workspace: str) -> dict[str, Any]:
    """Ce qui partirait en ligne, ce qui l'empêche et ce qu'il faut savoir avant de dire oui."""
    from backend.core.audit_log import _KEYED_PATTERN, _SECRET_PATTERNS
    from config.hooks.fichiers_sensibles import motif_sensible

    dossier = dossier_du_site(workspace)
    lot = fichiers(dossier)
    octets = sum(p.stat().st_size for p in lot)
    empreinte, bloquants, alertes, absolus = hashlib.sha256(), [], [], []
    for p in lot:
        rel = p.relative_to(dossier).as_posix()
        contenu = p.read_bytes()
        empreinte.update(rel.encode() + b"\0" + hashlib.sha256(contenu).digest())
        if motif_sensible(str(p)):
            bloquants.append(f"{rel} ressemble à un fichier de secrets")
        elif p.suffix.lower() in TEXTES and len(contenu) < 5_000_000:
            texte = contenu.decode("utf-8", "ignore")
            if any(m is not _KEYED_PATTERN and m.search(texte) for m, _ in _SECRET_PATTERNS):
                bloquants.append(f"{rel} contient une clé d'accès")
            elif p.suffix.lower() not in (".js", ".mjs", ".map") and _KEYED_PATTERN.search(texte):
                # Dans un script, `token: lire()` est du code ordinaire : seule la forme même d'une clé y arrête l'envoi.
                alertes.append(f"{rel} parle d'un mot de passe ou d'un jeton : relis-le avant de le rendre visible")
            if p.suffix.lower() in (".html", ".htm") and re.search(r"""(?:src|href)\s*=\s*["']/(?!/)""", texte):
                absolus.append(rel)
    if len(lot) > FICHIERS_MAXI or octets > OCTETS_MAXI:
        bloquants.append(f"{len(lot)} fichiers, {octets / 1e6:.0f} Mo : c'est trop pour un site servi depuis le PC")
    if absolus:
        alertes.append(f"{absolus[0]} appelle ses fichiers depuis la racine (« /… ») : ils manqueront à l'adresse du site. "
                       "Demande à l'Atelier des chemins relatifs")
    return {"dossier": str(dossier), "fichiers": len(lot), "octets": octets, "empreinte": empreinte.hexdigest(),
            "bloquants": bloquants[:8], "alertes": alertes[:8]}


# ── le registre ──────────────────────────────────────────────────────


def _lire() -> dict[str, dict[str, Any]]:
    try:
        d = json.loads((_base_sites() / "sites.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return d if isinstance(d, dict) else {}


def _ecrire(sites: dict[str, dict[str, Any]]) -> None:
    f = _base_sites() / "sites.json"
    tampon = f.with_suffix(".tmp")
    tampon.write_text(json.dumps(sites, ensure_ascii=False, indent=1), encoding="utf-8")
    tampon.replace(f)


def _versions(site: str) -> list[str]:
    d = _base_sites() / "versions" / site
    return sorted((p.name for p in d.iterdir() if p.is_dir() and not p.name.startswith(".")), reverse=True) if d.is_dir() else []


def _servie(site: str) -> Optional[str]:
    lien = _base_sites() / "www" / site
    return Path(os.readlink(lien)).name if lien.is_symlink() else None


def lister(executer: Executer = _executer) -> list[dict[str, Any]]:
    hote = nom_du_pc(executer) if (sites := _lire()) else ""
    return [{"site": s, **d, "adresse": adresse(hote, s, d["portee"]), "servie": _servie(s), "versions": _versions(s)}
            for s, d in sorted(sites.items(), key=lambda x: -x[1].get("le", 0))]


# ── servir ───────────────────────────────────────────────────────────


def nom_du_pc(executer: Executer = _executer) -> str:
    code, sortie = executer(["tailscale", "status", "--json"])
    try:
        return str(json.loads(sortie)["Self"]["DNSName"]).rstrip(".") if code == 0 else ""
    except (ValueError, KeyError, TypeError):
        return ""


def adresse(hote: str, site: str, portee: str) -> str:
    return f"https://{hote}:{PORTEES[portee][1]}/sites/{site}/" if hote else ""


def _assurer_serveur(executer: Executer) -> None:
    racine = _base_sites()
    conf = racine / "nginx.conf"
    if not conf.is_file() or conf.read_text(encoding="utf-8") != NGINX:
        conf.write_text(NGINX, encoding="utf-8")
        executer(["docker", "rm", "-f", CONTENEUR])
    code, etat_ = executer(["docker", "inspect", "-f", "{{.State.Running}}", CONTENEUR])
    if code == 0 and etat_.strip() == "true":
        return
    executer(["docker", "rm", "-f", CONTENEUR])
    # Joignable de ce PC seulement : c'est Tailscale qui décide qui entre. Lecture seule, sans aucun droit.
    code, sortie = executer([
        "docker", "run", "-d", "--name", CONTENEUR, "--restart", "unless-stopped", "--pull", "never",
        "-p", f"127.0.0.1:{PORT}:80", "--read-only", "--tmpfs", "/var/cache/nginx", "--tmpfs", "/run",
        "--security-opt", "no-new-privileges", "--memory", "128m",
        "-v", f"{racine}:/srv:ro", "-v", f"{conf}:/etc/nginx/conf.d/default.conf:ro", IMAGE])
    if code != 0:
        raise MiseEnLigneRefusee(f"le serveur des sites n'a pas démarré : {sortie[-300:]}")


def _router(site: str, portee: str, ouvrir: bool, executer: Executer) -> None:
    commande, port = PORTEES[portee]
    argv = ["tailscale", commande, "--bg", f"--https={port}", f"--set-path=/sites/{site}"]
    code, sortie = executer([*argv, f"http://127.0.0.1:{PORT}/{site}"] if ouvrir else [*argv, "off"])
    if ouvrir and code != 0:
        raise MiseEnLigneRefusee(f"Tailscale a refusé l'adresse : {sortie[-300:]}")


def _repond(site: str) -> bool:
    import time
    import urllib.error
    import urllib.request

    for _ in range(20):
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{PORT}/{site}/", timeout=3) as r:  # noqa: S310
                return r.status == 200
        except (urllib.error.URLError, OSError):
            time.sleep(0.25)
    return False


def _pointer(site: str, version: str) -> None:
    """Le changement tient en un renommage : un visiteur voit l'ancienne version ou la nouvelle, jamais un mélange."""
    www = _base_sites() / "www"
    neuf = www / f".{site}.neuf"
    neuf.unlink(missing_ok=True)
    neuf.symlink_to(Path("..") / "versions" / site / version)
    neuf.replace(www / site)


# ── les gestes ───────────────────────────────────────────────────────


def _accord(site: str, portee: str, empreinte: str, description: str) -> Optional[dict[str, Any]]:
    """None quand l'opérateur a dit oui pour ce contenu-là et cette portée-là, sinon ce qu'il faut lui dire."""
    from backend.security.aegis_engine import ActionRequest, Verdict
    from backend.skills import installation

    d = installation._aegis().evaluate(ActionRequest(
        action_type=ACTION, description=description, requesting_agent="hermes-os.cockpit",
        discriminants=(("site", site), ("portee", portee), ("sha256", empreinte))))
    if d.verdict is Verdict.ALLOW:
        return None
    return {"statut": "accord" if d.verdict is Verdict.REQUIRE_HUMAN_VALIDATION else "refuse", "raison": d.reason}


def publier(workspace: str, nom: str, portee: str, *, travail: str = "", executer: Executer = _executer,
            accord: Callable[..., Optional[dict[str, Any]]] = _accord, repond: Callable[[str], bool] = _repond) -> dict[str, Any]:
    if portee not in PORTEES:
        raise MiseEnLigneRefusee("choisis qui voit le site : tes appareils ou tout Internet")
    site, examen = nom_de_site(nom), examiner(workspace)
    if examen["bloquants"]:
        raise MiseEnLigneRefusee(" ; ".join(examen["bloquants"]))
    qui = "tes appareils" if portee == "appareils" else "TOUT INTERNET"
    if attente := accord(site, portee, examen["empreinte"],
                         f"Mettre en ligne « {site} » pour {qui} ({examen['fichiers']} fichiers, depuis {examen['dossier']})"):
        return attente
    hote = nom_du_pc(executer)
    if not hote:
        raise MiseEnLigneRefusee("Tailscale ne répond pas : c'est lui qui donne l'adresse et le certificat")
    with _verrou:
        sites, avant = _lire(), _servie(site)
        source, racine = Path(examen["dossier"]), _base_sites()
        version = seconde = dt.datetime.now().strftime("%Y-%m-%d_%Hh%M%S")
        for i in range(1, 100):
            if version not in _versions(site):
                break
            version = f"{seconde}-{i:02d}"
        tampon = racine / "versions" / site / f".{version}"
        shutil.rmtree(tampon, ignore_errors=True)
        for p in fichiers(source):
            cible = tampon / p.relative_to(source)
            cible.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(p, cible)
        # Le dossier a pu changer pendant que la demande attendait : l'accord porte sur un contenu, pas sur un nom.
        if examiner(str(tampon))["empreinte"] != examen["empreinte"]:
            shutil.rmtree(tampon, ignore_errors=True)
            raise MiseEnLigneRefusee("le site a changé pendant la copie : recommence")
        tampon.rename(tampon.with_name(version))
        _pointer(site, version)
        try:
            _assurer_serveur(executer)
            if not repond(site):
                raise MiseEnLigneRefusee("le site copié ne s'ouvre pas : l'ancienne version reste en ligne" if avant else "le site copié ne s'ouvre pas")
            ancienne = (sites.get(site) or {}).get("portee")
            _router(site, portee, True, executer)
            if ancienne and ancienne != portee:
                _router(site, ancienne, False, executer)
        except MiseEnLigneRefusee:
            if avant:
                _pointer(site, avant)
            else:
                (racine / "www" / site).unlink(missing_ok=True)
            raise
        sites[site] = {"portee": portee, "travail": travail, "le": dt.datetime.now().timestamp()}
        _ecrire(sites)
        for vieille in [v for v in _versions(site) if v != version][VERSIONS_GARDEES - 1:]:
            shutil.rmtree(racine / "versions" / site / vieille, ignore_errors=True)
    return {"statut": "en_ligne", "site": site, "adresse": adresse(hote, site, portee)}


def revenir(site: str, version: str) -> None:
    """Sans nouvel accord : cette version a déjà été approuvée, pour cette adresse."""
    with _verrou:
        if site not in _lire() or version not in _versions(site):
            raise MiseEnLigneRefusee("cette version n'est plus gardée")
        _pointer(site, version)


def retirer(site: str, executer: Executer = _executer) -> None:
    """Hors ligne tout de suite. Les copies restent : remettre en ligne ne demande pas de reconstruire."""
    with _verrou:
        sites = _lire()
        if site not in sites:
            raise MiseEnLigneRefusee("ce site n'est pas en ligne")
        (_base_sites() / "www" / site).unlink(missing_ok=True)
        _router(site, sites.pop(site)["portee"], False, executer)
        _ecrire(sites)
        if not sites:
            executer(["docker", "rm", "-f", CONTENEUR])
