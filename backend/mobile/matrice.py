"""Ce qu'un jeton d'appareil ouvre (§9.3b Lot A).

Une liste blanche, et rien d'autre : une route absente d'ici est refusée à
un téléphone, quelle que soit sa portée. Le mobile n'a **aucune route
métier propre** — chaque entrée désigne une route que le Cockpit emploie
déjà, avec la même autorité derrière (Aegis, gardes de workspace, bail).

Ce que la liste ne contient pas, et pourquoi :

* `POST /security/approvals/{id}` — elle accepte une portée
  `arborescence` qui accorde un type d'action sous tout un dossier. Depuis
  un téléphone, un accord ne vaut que pour **une action exacte** : il passe
  par la commande `approval.accept` (`commandes.py`), qui n'envoie que
  cette portée-là.
* les clés d'API, réglages, services, déchargement de modèles, mémoire,
  fichiers, MCP, relais de l'agent : rien qui ne relève du pilotage.

Les chemins sont ceux de `/api/v1` ; les routes historiques sans préfixe ne
sont pas ouvertes, à l'exception du flux d'événements `/ws` qui n'existe
que là pour certains clients.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

_SEG = r"[^/]+"


@dataclass(frozen=True)
class Regle:
    portee: str  # "" : tout appareil authentifié
    methodes: frozenset[str]
    motif: re.Pattern[str]


def _r(portee: str, methodes: str, chemin: str) -> Regle:
    return Regle(portee, frozenset(methodes.split()),
                 re.compile("^" + chemin.replace("{}", _SEG) + "$"))


V1 = "/api/v1"

REGLES: tuple[Regle, ...] = (
    # ── Tout appareil : lui-même ─────────────────────────────────────
    _r("", "GET", V1 + "/health"),
    _r("", "GET", V1 + "/mobile/me"),
    _r("", "POST", V1 + "/mobile/revoke"),
    _r("", "POST", V1 + "/mobile/commands/interpret"),
    # Le billet qui ouvre le Cockpit entier (porte_complete.py) : réservé à l'appareil à qui l'opérateur a accordé
    # « complet ».
    _r("complet", "POST", V1 + "/mobile/os/ticket"),
    # L'exécution d'une commande se rejuge sur la route qu'elle appelle,
    # avec le jeton de l'appareil : passer ici n'ouvre rien d'autre.
    _r("", "POST", V1 + "/mobile/commands/execute"),
    # Les couleurs du thème Omarchy actif : le téléphone prend celles du
    # bureau. Lecture d'un fichier local, rien de sensible.
    _r("", "GET", V1 + "/bridge/omarchy/theme/colors"),
    # Son propre abonnement Web Push (notifications.py) : un appareil ne
    # gère jamais celui d'un autre, la route ne lit que le jeton présenté.
    _r("", "GET", V1 + "/mobile/push/public-key"),
    _r("", "POST", V1 + "/mobile/push/subscribe"),
    _r("", "POST", V1 + "/mobile/push/unsubscribe"),
    # La séance d'essais de ce téléphone : il ne lit et n'écrit que la sienne.
    _r("", "POST", V1 + "/mobile/push/essai"),
    _r("", "GET", V1 + "/mobile/essais"),
    _r("", "POST", V1 + "/mobile/essais"),

    # ── Un proche du foyer : la semaine partagée, sans les rappels ni les agendas gardés pour soi ──
    _r("foyer", "GET", V1 + "/quotidien/foyer"),
    # Le widget du téléphone de l'opérateur : ses courses, en lecture.
    _r("chat", "GET", V1 + "/quotidien/foyer"),
    _r("foyer", "POST", V1 + "/quotidien/evenements"),
    _r("foyer", "POST", V1 + "/quotidien/articles"),
    _r("foyer", "PUT", V1 + "/quotidien/articles/{}"),
    _r("foyer", "PUT", V1 + "/quotidien/repas/{}"),

    # ── Projets : choisir où travaille une mission ─────────────────────
    # Des lectures seulement. La création passe par la commande
    # `project.create`, confirmée, qui ne prend qu'un nom
    # (projects/espace.py) ; `POST /projects`, qui accepte un chemin
    # quelconque, n'est pas ouvert. Ni modification ni suppression.
    _r("missions", "GET", V1 + "/projects"),
    _r("missions", "GET", V1 + "/projects/{}"),
    _r("autonomous", "GET", V1 + "/projects"),
    _r("autonomous", "GET", V1 + "/projects/{}"),

    # ── runtime_read : ce que l'Accueil et Runtime affichent ─────────
    # La situation du Cockpit (six questions), en lecture seule par contrat.
    _r("runtime_read", "GET", V1 + "/cockpit/overview"),
    _r("runtime_read", "GET", V1 + "/system/status"),
    _r("runtime_read", "GET", V1 + "/system/models"),
    _r("runtime_read", "GET", V1 + "/system/model-runtime"),
    _r("runtime_read", "GET", V1 + "/system/execution-leases"),
    _r("runtime_read", "GET", V1 + "/system/runtime-services"),
    _r("runtime_read", "GET", V1 + "/runtime/resources"),
    _r("runtime_read", "GET", V1 + "/runtime/resources/status"),
    _r("runtime_read", "GET", V1 + "/runtime/resources/loaded-models"),
    _r("runtime_read", "GET", V1 + "/runtime/events"),
    _r("runtime_read", "WS", V1 + "/ws"),
    _r("runtime_read", "WS", "/ws"),

    # ── chat : l'Assistant et la voix ────────────────────────────────
    _r("chat", "POST", V1 + "/conversation/start"),
    _r("chat", "POST", V1 + "/conversation/stream"),
    _r("chat", "GET", V1 + "/conversation/sessions"),
    _r("chat", "GET", V1 + "/conversation/{}"),
    _r("chat", "POST", V1 + "/conversation/{}/cancel"),
    _r("chat", "POST", V1 + "/conversation/{}/orienter"),
    _r("chat", "POST", V1 + "/conversation/{}/questions/{}"),
    _r("chat", "GET", V1 + "/voice/state"),
    _r("chat", "POST", V1 + "/voice/speak"),
    _r("chat", "POST", V1 + "/voice/transcribe"),
    # Mains libres, application ouverte : le téléphone envoie son PCM et le
    # serveur détecte la parole, comme pour le micro du PC.
    _r("chat", "WS", V1 + "/voice/ecoute"),
    _r("chat", "GET", V1 + "/mobile/jarvis/carnet"),
    _r("chat", "PUT", V1 + "/mobile/jarvis/options"),
    _r("chat", "PUT", V1 + "/mobile/jarvis/carnet/{}"),
    _r("chat", "DELETE", V1 + "/mobile/jarvis/carnet/{}"),
    _r("chat", "POST", V1 + "/mobile/jarvis/page"),
    _r("chat", "POST", V1 + "/mobile/jarvis/erreur"),
    _r("chat", "POST", V1 + "/mobile/jarvis/hors-ligne"),

    # ── missions ─────────────────────────────────────────────────────
    _r("missions", "POST", V1 + "/factory/travaux/depuis-phrase"),
    _r("missions", "GET POST", V1 + "/missions"),
    _r("missions", "GET", V1 + "/missions/{}"),
    _r("missions", "GET", V1 + "/missions/{}/(graph|report|progress)"),
    _r("missions", "POST", V1 + "/missions/{}/(start|pause|resume|cancel)"),

    # La vue d'exécution commune à Mission et Objectif : lecture et journal.
    _r("missions", "GET", V1 + "/executions"),
    _r("missions", "GET", V1 + "/executions/{}"),
    _r("missions", "GET", V1 + "/executions/{}/journal"),

    # ── autonomous : l'Atelier du téléphone ───────────────────────────
    # La portée garde son nom (les appareils déjà appairés la portent) ; elle
    # ouvre désormais les travaux de la Factory, là où l'ancien moteur autonome
    # recevait un but : confier, suivre, suspendre, reprendre, annuler. Les
    # mêmes routes que l'Atelier du Cockpit, la même autorité derrière.
    _r("autonomous", "GET", V1 + "/executions"),
    _r("autonomous", "GET", V1 + "/executions/{}"),
    _r("autonomous", "GET", V1 + "/executions/{}/journal"),
    _r("autonomous", "GET", V1 + "/factory/travaux"),
    _r("autonomous", "GET", V1 + "/factory/travaux/{}"),
    _r("autonomous", "POST", V1 + "/factory/travaux"),
    _r("autonomous", "POST", V1 + "/factory/travaux/{}/(pause|reprendre|annuler)"),

    # ── benchmarks ───────────────────────────────────────────────────
    _r("benchmarks", "GET", V1 + "/models/benchmark-suite/(roles|reconnues|active|runs)"),
    _r("benchmarks", "GET", V1 + "/models/benchmark-suite/runs/{}"),
    _r("benchmarks", "GET", V1 + "/models/benchmark-suite/runs/{}/tasks"),
    _r("benchmarks", "GET", V1 + "/models/benchmark-suite/reconnues/runs/{}"),
    _r("benchmarks", "POST", V1 + "/models/benchmark-suite/(runs|reconnues/runs)"),
    _r("benchmarks", "POST", V1 + "/models/benchmark-suite/runs/{}/cancel"),

    # ── complet : le Studio, en lecture ───────────────────────────────
    # Un appareil « complet » a déjà le Cockpit entier par sa propre porte (`porte_complete.py`) : ces lectures ne lui
    # donnent rien de plus, elles évitent de l'ouvrir pour regarder un rendu. Aucun rendu ne se lance d'ici.
    _r("complet", "GET", V1 + "/studio/outputs"),
    _r("complet", "GET", V1 + "/studio/thumb"),
    _r("complet", "GET", V1 + "/studio/preview"),
    _r("complet", "GET", V1 + "/studio/queue"),
    _r("complet", "GET", V1 + "/studio/night"),
    _r("complet", "GET", V1 + "/studio/progress"),
    # Une vidéo partagée depuis le téléphone (audit E13) : récupérée puis analysée, rien ne se génère.
    _r("complet", "POST", V1 + "/studio/decortiquer"),

    # ── approvals : lecture seule ici, décision par `approval.*` ─────
    _r("approvals", "GET", V1 + "/security/approvals"),
    _r("approvals", "GET", V1 + "/security/approvals/{}"),
    # Tout ce qui attend, en une liste (attente.py). Sans « complet », elle ne contient que les demandes d'Aegis.
    _r("approvals", "GET", V1 + "/mobile/attente"),
)


def autorise(methode: str, chemin: str, portees: tuple[str, ...] | frozenset[str]) -> bool:
    """`methode` vaut `WS` pour une poignée de main WebSocket."""
    methode = methode.upper()
    if methode == "HEAD":
        methode = "GET"
    chemin = chemin.rstrip("/") or "/"
    for regle in REGLES:
        if methode in regle.methodes and regle.motif.match(chemin):
            if not regle.portee or regle.portee in portees:
                return True
    return False
