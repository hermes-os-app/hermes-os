"""La sortie réseau du terminal isolé : un réseau interne et un proxy qui filtre.

Décision de l'opérateur (2026-10-21) : le terminal de l'agent n'est plus sans
réseau, il n'a que le réseau interne `hermes-os-egress` (Docker `--internal`,
aucune route directe vers Internet). Le seul voisin joignable y est le
conteneur-proxy (`config/docker/proxy/proxy.py`), rattaché aussi au bridge :
liste blanche, journal, refus lisibles par l'agent.

Pourquoi un conteneur et pas un proxy sur l'hôte : en Docker rootless, la
passerelle d'un bridge vit dans le réseau de rootlesskit, pas dans celui de
l'hôte — un serveur à l'écoute côté hôte reste injoignable (`Connection
refused`, mesuré le 2026-10-21).

Fail-closed : sans proxy démarré, le lanceur refuse le profil filtré
(`pret()`), le terminal ne retombe jamais sur un réseau ouvert.
"""
from __future__ import annotations

import json
import logging
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

import yaml

from backend.core.ecriture_atomique import ecrire_texte

logger = logging.getLogger("hermes_os.runtime.proxy_sortie")

RACINE = Path(__file__).resolve().parents[2]
RESEAU = "hermes-os-egress"
NOM_PROXY = "hermes-os-egress-proxy"
PORT = 3128
#: La même base que l'image du terminal : déjà présente, aucune construction.
IMAGE = "nikolaik/python-nodejs:python3.11-nodejs20"
ETIQUETTE = "hermes-os=egress-proxy"
LISTE_LIVREE = RACINE / "config" / "sortie_reseau.yaml"
SCRIPT = RACINE / "config" / "docker" / "proxy" / "proxy.py"
DELAI_DOCKER_S = 30.0

_DOMAINE = re.compile(r"^(\*\.)?([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$")
#: Un joker sur un suffixe public ouvrirait tout un TLD : refus.
_TROP_LARGES = {"com", "net", "org", "io", "dev", "app", "fr", "co.uk", "github.io",
                "amazonaws.com", "cloudfront.net", "herokuapp.com", "vercel.app",
                "netlify.app", "pages.dev", "workers.dev"}


class DomaineInvalide(ValueError):
    pass


def _docker(*args: str) -> subprocess.CompletedProcess | None:
    exe = shutil.which("docker")
    if exe is None:
        return None
    try:
        return subprocess.run([exe, *args], capture_output=True, text=True,
                              timeout=DELAI_DOCKER_S, check=False, encoding="utf-8", errors="replace")
    except (OSError, subprocess.SubprocessError):
        logger.warning("docker %s : appel impossible", args[0] if args else "?", exc_info=True)
        return None


def dossier() -> Path:
    from backend.core import etat

    d = etat.chemin("sortie_reseau", "x").parent
    d.mkdir(parents=True, exist_ok=True)
    return d


def _fichier_operateur() -> Path:
    return dossier() / "ajouts_operateur.json"


def normaliser(domaine: str) -> str:
    d = str(domaine or "").strip().lower().rstrip(".")
    if not _DOMAINE.match(d):
        raise DomaineInvalide(f"{domaine!r} n'est pas un nom de domaine valide")
    base = d[2:] if d.startswith("*.") else d
    if d.startswith("*.") and base in _TROP_LARGES:
        raise DomaineInvalide(f"{d!r} ouvrirait un domaine public entier")
    if re.fullmatch(r"[\d.]+", base):
        raise DomaineInvalide("une adresse IP n'est pas un domaine")
    return d


def liste_livree() -> dict[str, Any]:
    brut = yaml.safe_load(LISTE_LIVREE.read_text(encoding="utf-8")) or {}
    return {"ports": [int(p) for p in brut.get("ports", [443])],
            "domaines": [normaliser(d) for d in brut.get("domaines", [])]}


def ajouts() -> list[str]:
    try:
        return [normaliser(d) for d in json.loads(_fichier_operateur().read_text(encoding="utf-8"))]
    except (OSError, ValueError, DomaineInvalide):
        return []


def liste_effective() -> dict[str, Any]:
    livree = liste_livree()
    return {"ports": livree["ports"],
            "domaines": sorted({*livree["domaines"], *ajouts()})}


def _ecrire_liste() -> None:
    """Le fichier lu par le proxy (relu à chaque connexion : effet immédiat)."""
    cible = dossier() / "liste.json"
    tmp = cible.with_suffix(".tmp")
    tmp.write_text(json.dumps(liste_effective(), ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, cible)


def ajouter(domaine: str) -> str:
    d = normaliser(domaine)
    courants = ajouts()
    if d not in courants:
        ecrire_texte(_fichier_operateur(), json.dumps(sorted([*courants, d])))
    _ecrire_liste()
    return d


def retirer(domaine: str) -> bool:
    d = normaliser(domaine)
    courants = ajouts()
    if d not in courants:
        return False
    ecrire_texte(_fichier_operateur(), json.dumps(sorted(x for x in courants if x != d)))
    _ecrire_liste()
    return True


def journal(n: int = 100) -> list[dict[str, Any]]:
    fichier = dossier() / "journal.jsonl"
    try:
        lignes = fichier.read_text(encoding="utf-8").splitlines()[-max(1, min(n, 1000)):]
    except OSError:
        return []
    sortie = []
    for ligne in lignes:
        try:
            sortie.append(json.loads(ligne))
        except ValueError:
            continue
    return sortie


def etat() -> dict[str, Any]:
    """Ce qui existe réellement, lu sur Docker — jamais supposé."""
    r = _docker("network", "inspect", RESEAU, "-f", "{{.Internal}}")
    reseau = r is not None and r.returncode == 0
    interne = reseau and r.stdout.strip() == "true"
    c = _docker("inspect", NOM_PROXY, "-f",
                "{{.State.Running}} {{json .NetworkSettings.Networks}}")
    tourne, sur_reseaux = False, []
    if c is not None and c.returncode == 0:
        tete, _, reste = c.stdout.strip().partition(" ")
        tourne = tete == "true"
        try:
            sur_reseaux = sorted(json.loads(reste))
        except ValueError:
            pass
    from backend.runtime.terminaux_docker import demon_joignable

    return {"docker": shutil.which("docker") is not None, "demon": demon_joignable(), "reseau": reseau,
            "reseau_interne": interne, "proxy": tourne, "reseaux_du_proxy": sur_reseaux,
            "pret": bool(interne and tourne and "bridge" in sur_reseaux and RESEAU in sur_reseaux)}


def pret() -> bool:
    return etat()["pret"]


def assurer() -> dict[str, Any]:
    """Crée le réseau interne et démarre le proxy s'il manque. Idempotent ; rend
    l'état *relu* après coup (`pret` dit si ça a vraiment marché)."""
    if shutil.which("docker") is None:
        return etat()
    _ecrire_liste()
    e = etat()
    if not e["demon"]:  # Docker installé mais éteint : chaque minute, une erreur de plus au journal (217 en un jour, 2026-12-29)
        return e
    if not e["reseau"]:
        _docker("network", "create", "--internal", RESEAU)
    elif not e["reseau_interne"]:
        # Un réseau du même nom, mais non interne : il donnerait Internet sans filtre.
        logger.error("le réseau %s existe mais n'est pas interne : proxy non démarré", RESEAU)
        return etat()
    if not e["proxy"]:
        _docker("rm", "-f", NOM_PROXY)
        d = dossier()
        r = _docker(
            "run", "-d", "--name", NOM_PROXY, "--label", ETIQUETTE, "--network", RESEAU,
            "--restart", "unless-stopped", "--read-only", "--cap-drop", "ALL",
            "--security-opt", "no-new-privileges", "--memory", "128m", "--pids-limit", "256",
            "-v", f"{SCRIPT}:/app/proxy.py:ro",
            "-v", f"{d / 'liste.json'}:/etc/sortie/liste.json:ro",
            "-v", f"{d}:/var/sortie",
            "-e", "SORTIE_LISTE=/etc/sortie/liste.json", "-e", "SORTIE_JOURNAL=/var/sortie/journal.jsonl",
            "-e", f"SORTIE_PORT={PORT}",
            IMAGE, "python", "/app/proxy.py")
        if r is None or r.returncode != 0:
            logger.error("démarrage du proxy de sortie échoué : %s",
                         (r.stderr if r is not None else "docker absent").strip()[:300])
            return etat()
        _docker("network", "connect", "bridge", NOM_PROXY)
    elif "bridge" not in e["reseaux_du_proxy"]:
        # Un premier `docker run` trop lent dépasse le délai : le proxy tournait sans avoir été relié, et le terminal de l'agent restait
        # sans réseau pour toujours (2026-12-28).
        _docker("network", "connect", "bridge", NOM_PROXY)
    return etat()


def caches() -> list[dict[str, Any]]:
    """Les volumes de cache de paquets : nom et taille réelle (`docker system df -v`)."""
    from config.hooks.terminal_isole import CACHES_PAQUETS

    noms = [c.split(":")[0] for c in CACHES_PAQUETS]
    r = _docker("system", "df", "-v", "--format", "{{json .Volumes}}")
    tailles: dict[str, str] = {}
    try:
        for v in json.loads(r.stdout) if r is not None and r.returncode == 0 else []:
            tailles[v.get("Name", "")] = v.get("Size", "")
    except ValueError:
        pass
    return [{"nom": n, "existe": n in tailles, "taille": tailles.get(n, "")} for n in noms]


def purger_caches() -> list[str]:
    """Supprime les caches ; un volume utilisé par un terminal vivant résiste, et le dit."""
    from config.hooks.terminal_isole import CACHES_PAQUETS

    retires = []
    for c in CACHES_PAQUETS:
        nom = c.split(":")[0]
        r = _docker("volume", "rm", nom)
        if r is not None and r.returncode == 0:
            retires.append(nom)
    return retires


def arreter() -> None:
    _docker("rm", "-f", NOM_PROXY)


async def boucle(periode_s: float = 60.0) -> None:
    """Garde le proxy en vie tant que le backend tourne (redémarrage après un
    arrêt du démon Docker, par exemple). Un échec est dit, jamais avalé."""
    import asyncio

    dernier_etat = None
    while True:
        try:
            e = await asyncio.to_thread(assurer)
            if e["pret"] != dernier_etat:
                logger.info("sortie réseau du terminal : %s",
                            "proxy prêt" if e["pret"] else f"indisponible ({e})")
                dernier_etat = e["pret"]
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001
            logger.warning("garde du proxy de sortie échouée", exc_info=True)
        await asyncio.sleep(periode_s)
