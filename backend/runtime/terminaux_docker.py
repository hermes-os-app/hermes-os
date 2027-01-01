"""Les conteneurs du terminal isolé de l'agent, et ceux qui n'ont plus de maître.

L'agent crée un conteneur par session ACP (`hermes-<id>`, étiquettes
`hermes-agent=1` et `hermes-task-id=<session>`) et le retire à sa sortie. Mais
Hermes OS tue le groupe du processus agent (`fermer`) : un signal ne laisse
pas l'agent exécuter son nettoyage, et son propre ramasse-miettes ne retire que
les conteneurs *arrêtés*. Mesuré le 2026-10-21 : deux conteneurs vivants depuis
12 h et 30 h, chacun avec 8 Go de mémoire promis — contre une réserve de RAM
de 5 Go pour les modèles.

Deux filets : `retirer_de_la_session` à la fermeture d'une session, et
`ramasser` pour tout le reste (arrêt brutal du backend). Jamais `pkill -f` ni
une recherche par nom : on ne cible que ce qui porte l'étiquette de l'agent
*et* une image `hermes-os/`, jamais un conteneur de l'opérateur.
"""
from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

logger = logging.getLogger("hermes_os.runtime.terminaux_docker")

ETIQUETTE_AGENT = "hermes-agent=1"
ETIQUETTE_SESSION = "hermes-task-id"
PREFIXE_IMAGE = "hermes-os/"
#: Une session vient peut-être de naître : son conteneur existe avant que
#: l'enregistrement de la session ne soit visible. Pas de ramassage en dessous.
DELAI_DE_GRACE_S = 300.0
PERIODE_S = 300.0
#: Un agent hors session ACP (le mode jetable, `cron tick` du briefing) crée lui
#: aussi son conteneur, sous un identifiant que Hermes OS ne tient pas. Tant
#: qu'un processus agent vit, on ne retire que ce qui dépasse ce plafond : le
#: briefing dure jusqu'à 45 min, et le retirer en plein passage l'aurait tué.
PLAFOND_SANS_MAITRE_S = 2 * 3600.0
DELAI_DOCKER_S = 20.0


def _docker(*args: str) -> subprocess.CompletedProcess | None:
    exe = shutil.which("docker")
    if exe is None:
        return None
    try:
        return subprocess.run([exe, *args], capture_output=True, text=True,
                              timeout=DELAI_DOCKER_S, check=False, encoding="utf-8", errors="replace")
    except (OSError, subprocess.SubprocessError):
        logger.warning("docker %s : appel impossible", args[0], exc_info=True)
        return None


def _age_s(demarre: str) -> float:
    """Âge depuis `State.StartedAt` (RFC 3339, nanosecondes) ; inconnu = très vieux
    n'est PAS permis : un horodatage illisible ne doit jamais faire retirer un conteneur."""
    try:
        brut = demarre.split(".")[0].rstrip("Z")
        quand = datetime.fromisoformat(brut).replace(tzinfo=timezone.utc)
    except ValueError:
        return 0.0
    return max(0.0, time.time() - quand.timestamp())


def lister() -> list[dict[str, Any]]:
    """Les conteneurs de terminal de l'agent qui tournent : id, nom, session, âge, image."""
    r = _docker("ps", "--filter", f"label={ETIQUETTE_AGENT}", "--format", "{{.ID}}")
    if r is None or r.returncode != 0:
        return []
    ids = r.stdout.split()
    if not ids:
        return []
    r = _docker("inspect", *ids)
    if r is None or r.returncode != 0:
        return []
    try:
        brut = json.loads(r.stdout)
    except ValueError:
        return []
    sortie = []
    for c in brut:
        image = (c.get("Config") or {}).get("Image", "")
        if not image.startswith(PREFIXE_IMAGE):
            continue
        etat = c.get("State") or {}
        sortie.append({
            "id": c.get("Id", "")[:12], "nom": str(c.get("Name", "")).lstrip("/"),
            "session": ((c.get("Config") or {}).get("Labels") or {}).get(ETIQUETTE_SESSION, ""),
            "image": image, "age_s": _age_s(str(etat.get("StartedAt", ""))),
            "memoire_octets": (c.get("HostConfig") or {}).get("Memory") or 0,
        })
    return sortie


def demon_joignable() -> bool:
    """Le démon Docker répond-il ? Sans lui le terminal isolé se ferme : mieux vaut
    le dire que laisser l'agent découvrir un terminal « indisponible »."""
    r = _docker("version", "--format", "{{.Server.Version}}")
    return bool(r is not None and r.returncode == 0 and r.stdout.strip())


def etat_terminaux(vivantes: set[str] | None = None) -> dict[str, Any]:
    """Les terminaux Docker vivants avec leur consommation *réelle* (`docker stats`),
    pas le plafond configuré : `container_memory` borne, il ne réserve rien. Le total
    se lit contre la RAM libre de la machine, dont la réserve de 5 Go des modèles."""
    if vivantes is None:
        from backend.ral.adapters.hermes_agent_acp import sessions_vivantes

        vivantes = sessions_vivantes()
    liste = lister()
    usage: dict[str, int] = {}
    if liste:
        r = _docker("stats", "--no-stream", "--format", "{{json .}}", *[c["id"] for c in liste])
        for ligne in (r.stdout.splitlines() if r is not None and r.returncode == 0 else []):
            try:
                brut = json.loads(ligne)
                texte = str(brut.get("MemUsage", "")).split("/")[0].strip()
                usage[str(brut.get("ID", ""))[:12]] = _octets(texte)
            except ValueError:
                continue
    sortie = [{**c, "vivant": c["session"] in vivantes,
               "memoire_utilisee_octets": usage.get(c["id"], 0)} for c in liste]
    return {"demon": demon_joignable(), "terminaux": sortie,
            "memoire_utilisee_totale_octets": sum(c["memoire_utilisee_octets"] for c in sortie)}


def _octets(texte: str) -> int:
    unites = {"B": 1, "KIB": 1 << 10, "MIB": 1 << 20, "GIB": 1 << 30, "KB": 1000, "MB": 10 ** 6, "GB": 10 ** 9}
    import re

    m = re.fullmatch(r"([\d.]+)\s*([A-Za-z]+)", texte.strip())
    if not m:
        return 0
    return int(float(m.group(1)) * unites.get(m.group(2).upper(), 1))


def agent_hors_session_vivant() -> bool:
    """Un processus Hermes Agent tourne-t-il (hors des sessions que l'on tient) ?
    Lecture de /proc, sans `pgrep -f` : le motif se retrouverait dans sa propre ligne."""
    from pathlib import Path

    if not Path("/proc").is_dir():  # Windows : sans cette lecture, chaque conteneur restait jusqu'au plafond de deux heures
        try:
            import psutil

            lignes = [" ".join(p.info["cmdline"] or ()) for p in psutil.process_iter(["cmdline"])]
        except Exception:  # noqa: BLE001 — invérifiable : on garde les conteneurs, plutôt que d'en tuer un vivant
            return True
        return any("hermes_cli.main" in x and "hermes-agent" in x for x in lignes)
    for dossier in Path("/proc").iterdir():
        if not dossier.name.isdigit():
            continue
        try:
            ligne = (dossier / "cmdline").read_bytes().replace(b"\0", b" ").decode("utf-8", "replace")
        except OSError:
            continue
        if "hermes_cli.main" in ligne and "hermes-agent" in ligne:
            return True
    return False


def orphelins(vivantes: set[str], conteneurs: list[dict[str, Any]] | None = None,
              grace_s: float = DELAI_DE_GRACE_S,
              agent_vivant: bool | None = None) -> list[dict[str, Any]]:
    """Les conteneurs sans maître : session absente, délai de grâce passé, et — si
    un agent hors session tourne — plafond dépassé."""
    cibles = lister() if conteneurs is None else conteneurs
    sans_session = [c for c in cibles if c["session"] not in vivantes and c["age_s"] >= grace_s]
    if not sans_session:
        return []
    if agent_vivant is None:
        agent_vivant = agent_hors_session_vivant()
    if not agent_vivant:
        return sans_session
    return [c for c in sans_session if c["age_s"] >= PLAFOND_SANS_MAITRE_S]


def retirer(ids: list[str]) -> list[str]:
    """`docker rm -f` ; rend les identifiants réellement retirés (vérifié, pas supposé)."""
    if not ids:
        return []
    _docker("rm", "-f", *ids)
    r = _docker("ps", "-a", "--format", "{{.ID}}")
    restants = set((r.stdout if r is not None else "").split())
    return [i for i in ids if i[:12] not in {x[:12] for x in restants}]


def retirer_de_la_session(session_id: str) -> list[str]:
    """À la fermeture d'une session : ses conteneurs, par l'étiquette."""
    if not session_id:
        return []
    r = _docker("ps", "-aq", "--filter", f"label={ETIQUETTE_AGENT}",
                "--filter", f"label={ETIQUETTE_SESSION}={session_id}")
    ids = (r.stdout.split() if r is not None and r.returncode == 0 else [])
    gone = retirer(ids)
    # Les ports exposés vers ce terminal n'ont plus de cible.
    from backend.runtime import ports_terminal

    ports_terminal.retirer_de_la_session(session_id)
    if gone:
        logger.info("session %s fermée : %d conteneur(s) retiré(s)", session_id, len(gone))
    return gone


def ramasser(vivantes: set[str] | None = None) -> list[dict[str, Any]]:
    """Retire les orphelins. Rend ce qui a été retiré, avec le motif."""
    if vivantes is None:
        from backend.ral.adapters.hermes_agent_acp import sessions_vivantes

        vivantes = sessions_vivantes()
    cibles = orphelins(vivantes)
    retires = set(retirer([c["id"] for c in cibles]))
    for c in cibles:
        if c["id"] in retires:
            logger.warning("conteneur orphelin retiré : %s (session %s, %.0f h, %d Mo promis)",
                           c["nom"], c["session"] or "?", c["age_s"] / 3600,
                           c["memoire_octets"] // (1024 * 1024))
    return [c for c in cibles if c["id"] in retires]


#: Une copie des compétences qui n'a servi à personne depuis ce délai s'en va.
COPIE_INUTILE_APRES_S = 6 * 3600.0


def _montes() -> set[str] | None:
    """Les dossiers montés par un conteneur, même arrêté ; `None` si on ne sait pas : on ne retire alors rien."""
    r = _docker("ps", "-aq", "--no-trunc")
    if r is None or r.returncode:
        return None
    ids = r.stdout.split()
    if not ids:
        return set()
    r = _docker("inspect", "--format", "{{range .Mounts}}{{println .Source}}{{end}}", *ids)
    return None if r is None or r.returncode else {x.strip() for x in r.stdout.splitlines() if x.strip()}


def retirer_les_copies_de_competences(racine: Path | None = None, maintenant: float | None = None) -> int:
    """Les copies de `~/.hermes/skills` laissées par des terminaux arrêtés (5 Go en un jour, 2026-12-27). Des copies seulement :
    l'original n'est jamais visé, ni une copie qu'un conteneur monte encore."""
    racine = racine or Path(os.path.expanduser(os.environ.get("HERMES_HOME") or "~/.hermes")) / "cache"
    t = maintenant or time.time()
    candidates = [d for motif in ("scratch/hermes-skills-safe-*", "hermes-os-competences/*") for d in racine.glob(motif)
                  if d.is_dir() and not d.is_symlink() and t - d.stat().st_mtime > COPIE_INUTILE_APRES_S]
    if not candidates or (montes := _montes()) is None:
        return 0
    retirees = 0
    for d in candidates:
        if str(d) not in montes and str(d.resolve()) not in montes:
            shutil.rmtree(d, ignore_errors=True)
            retirees += not d.exists()
    if retirees:
        logger.info("copies de compétences inutiles retirées : %d", retirees)
    return retirees


async def boucle() -> None:
    """Le ramassage périodique, lancé avec le backend."""
    import asyncio

    while True:
        try:
            await asyncio.to_thread(ramasser)
            from backend.runtime import ports_terminal

            await asyncio.to_thread(ports_terminal.ramasser_orphelins)
            await asyncio.to_thread(retirer_les_copies_de_competences)
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - dit, et le tour suivant réessaie
            logger.warning("ramassage des conteneurs orphelins échoué", exc_info=True)
        await asyncio.sleep(PERIODE_S)
