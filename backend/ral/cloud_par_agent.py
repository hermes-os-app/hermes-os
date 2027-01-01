"""Un modèle cloud, servi par Hermes Agent (§9.4, étapes 3 à 5).

## Ce que Hermes OS fait, et ce qu'il ne fait pas

Décision de l'opérateur (2026-09-29) : tous les fournisseurs passent par
Hermes Agent, qui les gère nativement. Hermes OS **transmet** — le
fournisseur et le modèle, sous la forme que l'agent comprend
(`session/set_model` avec `<fournisseur>:<modèle>`, résolu par son propre
`switch_model`) ; la clé, l'agent la lit lui-même (`security/cles_api`).
Aucun adaptateur par fournisseur ici : pas de tarif, pas de format de
requête, pas de client HTTP.

Ce que Hermes OS garde, parce que c'est son rôle de système
d'exploitation et pas celui de l'agent :

* **qui est ouvert** — une clé posée, et pour un fournisseur payant un
  plafond de dépense ; il n'en existe aucun (étape 5), donc aucun payant
  n'est ouvert. OpenRouter ne sert que ses modèles `:free` ;
* **le consentement** — Aegis, catégorie `envoi_cloud`, à validation
  obligatoire : « accord explicite à chaque fois, même gratuit » (profil de
  l'opérateur, 2026-09-30), quel que soit le niveau d'autonomie. Refusé, le
  tour repasse en local ;
* **le pare-feu de données** — ce que Hermes OS transmet (message,
  rattrapage, amorce) passe par `pare_feu.examiner` : un identifiant dans le
  contexte et rien ne part ; un chemin personnel part caviardé.

## Une session d'agent à part

Le tour cloud ne bascule pas la session locale de la conversation : il a la
sienne (`cle_de_session`). Mesuré dans le code de l'agent : un
`set_model` qui change de fournisseur abandonne le point d'accès courant
(`keep_endpoint` ne vaut qu'à fournisseur égal) ; revenir ensuite au local
reconstruirait l'agent sur l'URL de la configuration — llama-server en
direct — et non sur le relais de Hermes OS, hors de tout bail (§9.1). Deux
sessions, chacune sur un seul fournisseur, n'ont jamais à revenir. Le
rattrapage de conversation (`_rattrapage_pour_l_agent`) donne à l'une ce
que l'autre a dit.
"""
from __future__ import annotations

import logging
import threading
import time
import uuid
from dataclasses import dataclass
from typing import Any, Optional

from backend.security import claude_subscription, cles_api

logger = logging.getLogger("hermes_os.ral.cloud_par_agent")

#: La catégorie Aegis d'un envoi (`config/security.yaml`). Pas
#: `cloud_inference` : son seuil laisse passer seul à l'autonomie `high` et
#: `full` — mesuré le 2026-10-09, cette machine est à `full`, et le premier
#: tour cloud de la recette est parti sans rien demander.
CATEGORIE_AEGIS = "envoi_cloud"

#: Suffixe des clés de session d'agent servies par un fournisseur cloud.
SUFFIXE_SESSION = "|cloud"

#: Le catalogue public d'OpenRouter change peu ; le relire à chaque
#: ouverture du sélecteur coûterait une seconde et un appel sortant.
TTL_CATALOGUE_S = 600.0
CLAUDE_SUBSCRIPTION_ID = claude_subscription.IDENTIFIANT


class CloudFerme(ValueError):
    """Ce modèle cloud ne peut pas servir maintenant — et pourquoi."""


@dataclass(frozen=True)
class FournisseurAbonnement:
    """Fournisseur authentifié par abonnement, sans clé API à gérer."""

    identifiant: str
    nom: str
    fournisseur_agent: str
    payant: bool = False


@dataclass(frozen=True)
class ModeleCloud:
    service: cles_api.Service | FournisseurAbonnement
    modele: str

    @property
    def identifiant(self) -> str:
        """Ce que l'interface envoie et que les journaux gardent."""
        return f"{self.service.identifiant}:{self.modele}"

    @property
    def pour_l_agent(self) -> str:
        """Ce que `session/set_model` reçoit : le fournisseur **de l'agent**
        (`openai` y est `openai-api`), puis le modèle."""
        return f"{self.service.fournisseur_agent}:{self.modele}"


def est_cloud(choix: str) -> bool:
    """`choix` nomme-t-il un modèle cloud (préfixe d'un service connu) ?

    Les tags locaux portent aussi des deux-points (`qwen3.5:9b-128k`) : seul
    un préfixe du catalogue fermé de `cles_api` fait un modèle cloud.
    """
    prefixe, sep, reste = (choix or "").partition(":")
    identifiant = prefixe.strip().lower()
    return bool(
        sep and reste
        and (
            identifiant in cles_api.SERVICES
            or identifiant == CLAUDE_SUBSCRIPTION_ID
        )
    )


def ouverture(identifiant_service: str) -> tuple[bool, str]:
    """Ce fournisseur peut-il servir ? Sinon, pourquoi — en clair."""
    if identifiant_service.strip().lower() == CLAUDE_SUBSCRIPTION_ID:
        etat = claude_subscription.etat()
        if not etat["disponible"] or not etat["connecte"]:
            return False, str(etat["raison"])
        if not claude_subscription.modeles():
            return False, "Catalogue des modèles DirectSDK indisponible."
        return True, ""

    s = cles_api.service(identifiant_service)
    if not cles_api.configuree(s.identifiant):
        return False, f"aucune clé {s.nom} configurée (Sécurité → Clés d'API)"
    if cles_api.etat(s.identifiant)["verdict"] == "invalide":
        return False, f"la clé {s.nom} a été refusée par le fournisseur (Sécurité → Clés d'API)"
    if s.payant:
        # §9.4, étape 5 : « plafond de dépense avant ouverture — aucun
        # n'existe ». Une clé payante se range, elle ne s'utilise pas.
        return False, (f"{s.nom} est payant : fermé tant qu'aucun plafond de "
                       "dépense n'existe (§9.4, étape 5)")
    return True, ""


def analyser(choix: str) -> ModeleCloud:
    """Le modèle cloud nommé par `choix`, s'il peut servir. Lève `CloudFerme`."""
    prefixe, _, modele = (choix or "").partition(":")
    prefixe = prefixe.strip().lower()
    modele = modele.strip()

    if prefixe == CLAUDE_SUBSCRIPTION_ID:
        ouvert, raison = ouverture(prefixe)
        if not ouvert:
            raise CloudFerme(raison)

        disponibles = {
            entree["id"] for entree in claude_subscription.modeles()
        }
        if modele not in disponibles:
            raise CloudFerme(
                f"Modèle DirectSDK inconnu ou absent du catalogue : {modele}"
            )

        service = FournisseurAbonnement(
            identifiant=CLAUDE_SUBSCRIPTION_ID,
            nom="Claude Pro · DirectSDK",
            fournisseur_agent=CLAUDE_SUBSCRIPTION_ID,
        )
        return ModeleCloud(service=service, modele=modele)

    try:
        s = cles_api.service(prefixe)
    except KeyError as exc:
        raise CloudFerme(str(exc)) from None
    if not modele:
        raise CloudFerme("modèle cloud sans nom")
    ouvert, raison = ouverture(s.identifiant)
    if not ouvert:
        raise CloudFerme(raison)
    if s.identifiant == "openrouter" and not modele.endswith(":free"):
        # Décision de l'opérateur : OpenRouter, modèles gratuits uniquement.
        raise CloudFerme(f"{modele} n'est pas un modèle gratuit d'OpenRouter (« :free »)")
    return ModeleCloud(service=s, modele=modele)


def cle_de_session(cle: str) -> str:
    return f"{cle}{SUFFIXE_SESSION}"


# ── Ce que le sélecteur propose ───────────────────────────────────────

_cache: dict[str, Any] = {"quand": 0.0, "modeles": []}
_verrou = threading.Lock()


def _gratuits_openrouter() -> list[dict[str, Any]]:
    """Les modèles gratuits d'OpenRouter qui savent appeler des outils.

    `tools` exigé : Hermes Agent ne fait rien sans outils, et un modèle
    qui ne les accepte pas répondrait qu'il n'en a pas — vrai, et inutile.
    Gratuit lu dans le tarif (`"0"`), pas seulement dans le suffixe.
    """
    with _verrou:
        if time.monotonic() - _cache["quand"] < TTL_CATALOGUE_S and _cache["modeles"]:
            return list(_cache["modeles"])
    from backend.model_intelligence.cloud_catalog import _is_free_pricing, lister_modeles_publics

    modeles = []
    for entree in lister_modeles_publics():
        ident = str(entree.get("id") or "")
        if not ident.endswith(":free") or not _is_free_pricing(entree.get("pricing") or {}):
            continue
        if "tools" not in (entree.get("supported_parameters") or []):
            continue
        sortie = (entree.get("architecture") or {}).get("output_modalities") or ["text"]
        if "text" not in sortie:
            continue
        modeles.append({"id": f"openrouter:{ident}", "nom": str(entree.get("name") or ident),
                        "contexte": int(entree.get("context_length") or 0)})
    modeles.sort(key=lambda m: m["nom"].lower())
    with _verrou:
        _cache.update(quand=time.monotonic(), modeles=modeles)
    return list(modeles)


def catalogue() -> list[dict[str, Any]]:
    """Chaque service, ouvert ou non, avec ses modèles et la raison."""
    services = []
    for s in cles_api.SERVICES.values():
        ouvert, raison = ouverture(s.identifiant)
        modeles: list[dict[str, Any]] = []
        if ouvert and s.identifiant == "openrouter":
            try:
                modeles = _gratuits_openrouter()
            except Exception as exc:  # noqa: BLE001 - dit, jamais avalé
                ouvert, raison = False, f"catalogue OpenRouter illisible : {type(exc).__name__}"
        services.append({"service": s.identifiant, "nom": s.nom, "payant": s.payant,
                         "mode_authentification": "cle_api",
                         "configuree": cles_api.configuree(s.identifiant),
                         "ouvert": ouvert, "raison": raison, "modeles": modeles})
    services.append(claude_subscription.service_catalogue())
    return services


# ── Consentement ──────────────────────────────────────────────────────

def demande_d_accord(modele: ModeleCloud, *, ou: str, quoi: str,
                     project_id: Optional[str] = None,
                     task_id: Optional[str] = None) -> Any:
    """L'action Aegis d'un envoi au cloud. Une par envoi.

    Le jeton `envoi` rend chaque demande unique : un accord donné en retard
    pour un tour déjà repassé en local ne peut pas être consommé par le
    tour suivant — l'accord vaut pour **cet** envoi (profil de l'opérateur :
    « accord explicite à chaque fois »).
    """
    from backend.security.aegis_engine import ActionRequest

    return ActionRequest(
        action_type=CATEGORIE_AEGIS,
        # Dit sans adoucir : l'agent charge lui-même `SOUL.md` (le profil de
        # l'opérateur) et sa mémoire dans son prompt système, et ce qu'il lit
        # par ses outils part avec le tour. Rien de cela ne passe par Hermes OS.
        description=(f"Envoyer {quoi} à {modele.service.nom} ({modele.modele}) "
                     "par Hermes Agent. Part chez ce fournisseur : le contexte de la "
                     "session d'agent, ton profil (SOUL.md) et la mémoire de l'agent, "
                     "et ce que l'agent lira par ses outils pendant le tour"),
        requesting_agent=ou, project_id=project_id, task_id=task_id,
        discriminants=(("service", modele.service.identifiant), ("modele", modele.modele),
                       ("envoi", uuid.uuid4().hex)),
    )


def filtrer(texte: str, *, racines: tuple[str, ...] = ()) -> tuple[str, str]:
    """Le texte que Hermes OS transmet au tour cloud, passé au pare-feu.

    Rend `(texte_à_envoyer, "")`, ou `("", raison)` quand rien ne doit
    partir — un identifiant dans le contexte (`pare_feu.examiner` refuse
    plutôt que de caviarder autour). Les chemins personnels partent
    caviardés, comme sur le chemin direct d'OpenRouter.

    Ce que le pare-feu ne voit pas, et que la demande d'accord dit : ce
    que l'agent lira lui-même par ses outils pendant le tour part aussi.
    """
    from backend.security.pare_feu import examiner

    decision = examiner([{"role": "user", "content": texte}], racines=racines)
    if not decision.envoyable:
        return "", decision.raison
    return str(decision.messages[0]["content"]), ""


__all__ = ["CloudFerme", "ModeleCloud", "SUFFIXE_SESSION", "analyser", "catalogue",
           "cle_de_session", "demande_d_accord", "est_cloud", "filtrer",
           "ouverture"]
