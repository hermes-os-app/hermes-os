"""Diagnostic d'environnement avant une mission (lot 10, 2026-10-14).

Le preflight disait la politique qui gouvernera l'exécution ; rien ne
disait si la machine pouvait la porter. Une mission lancée sur un harnais
absent, un projet non validé ou un disque plein échouait ensuite — ou pire,
« réussissait » sans rien écrire.

**Lecture seule.** Chaque sonde lit l'état existant (fichiers de config,
sysfs, base des projets) ; aucune n'installe, ne démarre ni ne modifie
quoi que ce soit sur la machine. Une sonde qui ne sait pas répond
« inconnu », jamais « ok ».

Niveaux : ``ok`` ; ``attention`` (la mission peut tourner, moins bien) ;
``bloquant`` (elle échouera ou ne pourra rien vérifier) ; ``inconnu``.
"""
from __future__ import annotations

import shutil
from typing import Any, Callable

#: Sous ce seuil, une mission qui écrit, teste et journalise risque l'échec.
DISQUE_MIN_OCTETS = 2 * 1024**3


def _sonde(nom: str, fn: Callable[[], tuple[str, str]]) -> dict[str, Any]:
    try:
        niveau, detail = fn()
    except Exception as exc:  # noqa: BLE001 - une sonde cassée dit « inconnu »
        niveau, detail = "inconnu", f"sonde en échec : {type(exc).__name__}"
    return {"nom": nom, "niveau": niveau, "detail": detail}


def _harnais() -> tuple[str, str]:
    from backend.ral.adapters.prerequis_harnais import verifier

    etat = verifier()
    return ("ok" if etat.pret else "bloquant", etat.explication())


def _terminal() -> tuple[str, str]:
    from backend.ral.adapters.lanceur_agent import environnement_terminal

    env = environnement_terminal()
    if env:
        sortie = ("sortie filtrée par proxy" if env.get("TERMINAL_DOCKER_NETWORK") == "true"
                  else "sans réseau")
        return "ok", f"terminal isolé (conteneur, {sortie}) déclaré dans le profil"
    return "attention", "pas de terminal isolé : l'agent ne pourra pas lancer de tests"


def _projet(project_id: str) -> Callable[[], tuple[str, str]]:
    def f() -> tuple[str, str]:
        from backend.projects.store import get_project_store

        if not project_id:
            return "attention", "aucun projet lié : rien à vérifier sur le disque après coup"
        p = get_project_store().get(project_id)
        if p is None:
            return "bloquant", "projet introuvable"
        if not p.root_path:
            return "attention", "projet documentaire : aucun dossier, aucune écriture vérifiable"
        if p.validation_status != "valid":
            return "bloquant", f"dossier non validé ({p.validation_status or 'jamais'}) : aucun accès fichier"
        if not p.validated_writable:
            return "attention", "dossier en lecture seule"
        return "ok", f"{p.root_path} — lecture et écriture validées"
    return f


def _disque() -> tuple[str, str]:
    libre = shutil.disk_usage(".").free
    go = libre / 1024**3
    if libre < DISQUE_MIN_OCTETS:
        return "bloquant", f"{go:.1f} Gio libres"
    return "ok", f"{go:.0f} Gio libres"


def _vram() -> tuple[str, str]:
    from backend.runtime.resources.vram_physique import occupation_physique_octets, vram_total_linux

    occupee, totale = occupation_physique_octets(), vram_total_linux()
    if occupee is None or not totale:
        # CLAUDE.md : sans mesure, on ne suppose pas — l'admission refusera.
        return "inconnu", "occupation VRAM non mesurable"
    libre = (totale - occupee) / 1024**3
    return ("ok" if libre >= 4 else "attention",
            f"{libre:.1f} Gio libres sur {totale / 1024**3:.1f} (mesure du compteur GPU)")


def diagnostiquer(project_id: str = "") -> dict[str, Any]:
    sondes = [
        _sonde("harnais Hermes Agent", _harnais),
        _sonde("terminal isolé", _terminal),
        _sonde("projet", _projet(project_id)),
        _sonde("disque", _disque),
        _sonde("VRAM", _vram),
    ]
    niveaux = {s["niveau"] for s in sondes}
    global_ = "bloquant" if "bloquant" in niveaux else "attention" if niveaux & {"attention", "inconnu"} else "ok"
    return {"niveau": global_, "sondes": sondes}
