"""Pré-charger le modèle du rôle probable pendant que l'opérateur écrit
(chantier Laya, 2026-09-27).

Sur 16 Go, un seul modèle tient dans la rotation llama.cpp : servir un tour
avec un autre coûte une bascule mesurée en secondes (`bascule_s` de
`config/models.yaml`), payée *après* l'envoi, en silence. Le type de tâche
est pourtant connaissable avant — règles, puis Laya, en ~150 ms.

## Ce que ce module ne fait pas

Il ne choisit **aucun outil** et ne filtre rien de ce que l'agent recevra
(CLAUDE.md : Hermes OS « ne choisit pas ses outils »). Il ne prend pas non
plus de décision de routage à part : la décision est celle de
`BaseAgent.routing_decision`, la même que le tour réel prendra, avec le
même profil llama.cpp (`resolve_profile(model, num_ctx)`), si bien que
l'envoi trouve le serveur déjà conforme et ne recharge rien.

## Quand il refuse

* **Un run tient des ressources** (`ResourceManager.get_current_allocations`).
  La rotation est unique : charger un autre modèle sur une simple frappe
  couperait une mission en cours pour une phrase qui ne sera peut-être
  jamais envoyée. Une spéculation ne doit jamais coûter un travail réel.
* **Un pré-chargement est déjà en cours.** Des frappes rapprochées ne
  doivent pas faire tourner la carte d'un modèle à l'autre.
* **Le modèle n'est pas dans la rotation llama.cpp** : rien à préparer.
* **Choix manuel de modèle** : c'est l'appelant qui ne demande rien.
"""
from __future__ import annotations

import asyncio
import logging
from dataclasses import asdict, dataclass
from typing import Any, Callable, Optional

logger = logging.getLogger("hermes_os.conversation.prechauffage")

#: En dessous, un message n'a pas assez de signal pour qu'une bascule de
#: plusieurs secondes vaille le risque de s'être trompé.
LONGUEUR_MINIMALE = 12

_verrou = asyncio.Lock()


@dataclass(frozen=True)
class Prechauffage:
    action: str  # "charge" | "deja_charge" | "refuse"
    raison: str
    task_type: str = ""
    source: str = ""
    model: str = ""

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


async def prechauffer(
    message: str,
    *,
    agent: Any,
    resource_manager: Any = None,
    manager: Any = None,
    laya: Optional[Callable[[str], Any]] = None,
    profile_resolver: Optional[Callable[[str, Optional[int]], Any]] = None,
) -> Prechauffage:
    texte = (message or "").strip()
    if len(texte) < LONGUEUR_MINIMALE:
        return Prechauffage("refuse", "message trop court pour décider d'une bascule")
    if _verrou.locked():
        return Prechauffage("refuse", "un pré-chargement est déjà en cours")

    async with _verrou:
        from backend.core.task_type_resolver import resolve_task_type

        if laya is None:
            from backend.integrations.laya import client as _laya

            laya = _laya.classer
        resolution = await asyncio.to_thread(resolve_task_type, texte, laya=laya)
        decision = await agent.routing_decision(resolution.task_type)
        base = dict(task_type=resolution.task_type, source=resolution.source,
                    model=decision.model)

        if decision.model in set(await agent.modeles_charges()):
            return Prechauffage("deja_charge", "modèle déjà résident", **base)

        # §9.1 : un bail vivant tient llama-server même sans allocation — un
        # profil résident ou partagé n'en réserve pas. Les allocations seules
        # laissaient donc basculer le serveur sous un tour de chat en cours.
        from backend.runtime.execution_lease import get_execution_scheduler

        tenant = get_execution_scheduler().llama_server_tenu()
        if tenant is not None:
            return Prechauffage(
                "refuse", f"llama-server tenu par « {tenant.source} » : une bascule "
                "spéculative l'interromprait", **base)

        if resource_manager is not None:
            try:
                occupe = bool(resource_manager.get_current_allocations())
            except Exception:
                # Sans mesure, on refuse : même règle que l'admission (A-15).
                return Prechauffage("refuse", "occupation des ressources illisible", **base)
            if occupe:
                return Prechauffage(
                    "refuse", "un run tient des ressources : une bascule spéculative "
                    "l'interromprait", **base)

        if profile_resolver is None:
            from backend.runtime.llamacpp_catalog import resolve_profile as profile_resolver
        try:
            profile = profile_resolver(decision.model, decision.num_ctx)
        except Exception:
            return Prechauffage("refuse", "modèle hors de la rotation llama.cpp", **base)

        if manager is None:
            from backend.runtime.llamacpp_server import get_llamacpp_server_manager

            manager = get_llamacpp_server_manager()
        try:
            await manager.ensure(profile)
        except Exception as exc:
            logger.warning("pré-chargement de %s en échec : %s", decision.model, exc)
            return Prechauffage("refuse", f"chargement en échec : {exc}", **base)
        return Prechauffage("charge", "modèle chargé avant l'envoi", **base)
