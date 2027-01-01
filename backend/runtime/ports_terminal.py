"""Exposer un port du terminal isolé sur le loopback de l'hôte.

Mesuré le 2026-10-21 (test de bout en bout) : un serveur de développement lancé
par l'agent dans son conteneur restait injoignable depuis l'hôte — réseau
interne sans publication de port, passerelle du bridge enfermée dans le netns de
rootlesskit. Et publier le port du conteneur lui-même (`-p`) est impossible sur
un réseau `--internal`, et lui donner un second réseau ouvrirait la sortie que
le proxy filtre.

Le relais est donc un conteneur à part, du même modèle que le proxy de sortie :
relié au réseau interne (pour joindre le terminal par son nom) et au bridge
(pour que Docker publie le port), avec ce seul rôle de recopier les octets.

Décisions de sécurité, une par ligne : acte de l'opérateur (route
authentifiée, l'agent n'a aucun outil qui l'atteigne) ; publié sur 127.0.0.1
uniquement, jamais 0.0.0.0 ; ports non privilégiés ; retiré avec la session de
son terminal.
"""
from __future__ import annotations

import logging
from typing import Any

from backend.runtime.proxy_sortie import IMAGE, RACINE, RESEAU, _docker
from backend.runtime.terminaux_docker import ETIQUETTE_SESSION

logger = logging.getLogger("hermes_os.runtime.ports_terminal")

ETIQUETTE_RELAIS = "hermes-os=port-relay"
ETIQUETTE_PORT = "hermes-os-port"
SCRIPT = RACINE / "config" / "docker" / "proxy" / "relais_port.py"
PORT_MIN, PORT_MAX = 1024, 65535


class PortRefuse(ValueError):
    """Le port, la session ou Docker ne permet pas l'exposition demandée."""


def _nom(session: str, port: int) -> str:
    return f"hermes-os-port-{session[:12]}-{port}"


def conteneur_du_terminal(session: str) -> str | None:
    """Le nom du conteneur de terminal de cette session, relu sur Docker."""
    r = _docker("ps", "--filter", "label=hermes-agent=1",
                "--filter", f"label={ETIQUETTE_SESSION}={session}", "--format", "{{.Names}}")
    noms = r.stdout.split() if r is not None and r.returncode == 0 else []
    return noms[0] if noms else None


def exposer(session: str, port: int) -> dict[str, Any]:
    """Publie `127.0.0.1:<port>` vers le même port du terminal de la session.

    Le serveur doit écouter sur 0.0.0.0 dans son conteneur (pas 127.0.0.1) : le
    relais vient d'un autre conteneur."""
    if not session:
        raise PortRefuse("session absente")
    if not PORT_MIN <= port <= PORT_MAX:
        raise PortRefuse(f"port {port} hors de {PORT_MIN}-{PORT_MAX}")
    cible = conteneur_du_terminal(session)
    if cible is None:
        raise PortRefuse(f"aucun terminal Docker vivant pour la session {session}")
    nom = _nom(session, port)
    _docker("rm", "-f", nom)
    r = _docker(
        "run", "-d", "--name", nom, "--label", ETIQUETTE_RELAIS,
        "--label", f"{ETIQUETTE_SESSION}={session}", "--label", f"{ETIQUETTE_PORT}={port}",
        "--network", "bridge", "-p", f"127.0.0.1:{port}:{port}",
        "--read-only", "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
        "--memory", "64m", "--pids-limit", "64",
        "-v", f"{SCRIPT}:/app/relais.py:ro",
        "-e", f"CIBLE={cible}:{port}", "-e", f"PORT_ECOUTE={port}",
        IMAGE, "python", "/app/relais.py")
    if r is None or r.returncode != 0:
        raise PortRefuse("docker run a échoué : "
                         + (r.stderr.strip()[:300] if r is not None else "docker absent"))
    c = _docker("network", "connect", RESEAU, nom)
    if c is None or c.returncode != 0:
        _docker("rm", "-f", nom)
        raise PortRefuse("le relais n'a pas pu rejoindre le réseau du terminal")
    return {"session": session, "port": port, "terminal": cible, "url": f"http://127.0.0.1:{port}"}


def lister() -> list[dict[str, Any]]:
    r = _docker("ps", "--filter", f"label={ETIQUETTE_RELAIS}", "--format",
                '{{.Names}}\t{{.Label "' + ETIQUETTE_SESSION + '"}}\t{{.Label "' + ETIQUETTE_PORT + '"}}')
    sortie = []
    for ligne in (r.stdout.splitlines() if r is not None and r.returncode == 0 else []):
        nom, _, reste = ligne.partition("\t")
        session, _, port = reste.partition("\t")
        if port.isdigit():
            sortie.append({"nom": nom, "session": session, "port": int(port),
                           "url": f"http://127.0.0.1:{port}"})
    return sortie


def retirer(session: str, port: int) -> bool:
    nom = _nom(session, port)
    existait = any(p["nom"] == nom for p in lister())
    if existait:
        _docker("rm", "-f", nom)
    return existait


def retirer_de_la_session(session: str) -> list[str]:
    """À la fermeture d'une session : ses relais partent avec son terminal."""
    if not session:
        return []
    noms = [p["nom"] for p in lister() if p["session"] == session]
    if noms:
        _docker("rm", "-f", *noms)
    return noms


def ramasser_orphelins() -> list[str]:
    """Un relais dont le terminal n'existe plus ne mène nulle part."""
    vivants = {s for s in (p["session"] for p in lister()) if conteneur_du_terminal(s)}
    noms = [p["nom"] for p in lister() if p["session"] not in vivants]
    if noms:
        _docker("rm", "-f", *noms)
        logger.info("relais de port orphelins retirés : %s", ", ".join(noms))
    return noms
