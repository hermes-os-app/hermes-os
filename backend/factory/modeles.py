"""Le modèle que l'opérateur impose à un rôle de la Software Factory.

Même système que les rôles de `config/models.yaml` (`runtime/role_overrides.py`) :
un override persisté au-dessus du barème, jamais une réécriture de
`config/factory_roles.yaml`, appliqué tout de suite, retiré en revenant au
modèle que le routeur choisirait. Il vit dans son propre fichier parce que
les identifiants diffèrent : treize rôles opérationnels, qui se rangent sous
quelques rôles de routage. Réassigner `orchestrator` aurait changé le
planificateur de la Factory *et* tout ce qui le partage — pas ce qu'on demande.

L'override ne contourne pas le routeur : il devient la préférence de modèle de
la mission du rôle (`metadata["routage"]["modele"]`), que `_model_for` honore
déjà pour tout choix explicite de l'opérateur. Le runtime, le bail et
l'admission VRAM restent ceux de toute mission.
"""
from __future__ import annotations

import logging
from typing import Any, Optional

from backend.runtime.role_overrides import RoleIncompatibleError, RoleOverrideStore

logger = logging.getLogger("hermes_os.factory.modeles")

#: Hermes Agent tronque ses schémas d'outils sous ce seuil (CLAUDE.md,
#: « Contexte Ollama ») : un rôle de la Factory passe toujours par lui.
FENETRE_MINIMALE = 64000


class RoleFactoryInconnu(KeyError):
    """Le rôle ou le modèle n'existe pas sur cette machine."""


_store: Optional[RoleOverrideStore] = None


def store() -> RoleOverrideStore:
    global _store
    if _store is None:
        from backend.core import etat

        _store = RoleOverrideStore(etat.chemin("config", "factory_role_overrides.json"))
    return _store


def utiliser_pour_tests(s: Optional[RoleOverrideStore]) -> None:
    global _store
    _store = s


def modele_par_defaut(role: Any) -> Optional[str]:
    """Le modèle que le routeur donnerait à ce rôle sans override : le premier
    rôle de routage de son type de tâche, tel que servi maintenant."""
    from backend.core.config import load_models_config

    config = load_models_config()
    roles = config.get("roles") or {}
    for rid in (config.get("routing") or {}).get(role.type_tache) or [role.role_routage]:
        modele = (roles.get(rid) or {}).get("model")
        if modele:
            return str(modele)
    return None


#: Le modèle de même famille qui tient une fenêtre double, pour un rôle dont le prompt ne tient pas dans
#: celui que l'opérateur lui a donné (jamais un choix de qualité : le même rôle, une fenêtre plus large).
#: Rejeu fact_5fc1b42e3c38 (2026-10-22) : le constructeur, sur 64k, a subi 120 compactions en un mois sur ce tag.
VARIANTE_LONGUE: dict[str, str] = {
    # 2026-11-27 : les Qwen3.8-27B IQ3_S 64k et ByteShape 128k sont retirés du disque (décision de l'opérateur) ; Bonzai 2.5
    # qui les remplace sert déjà 196 608 jetons, il n'a pas de variante plus longue.
}


def modele_du_role(role: Any) -> Optional[str]:
    """Le modèle effectif d'un rôle : l'override de l'opérateur, sinon le choix du routeur."""
    return modele_impose(role.id) or modele_par_defaut(role)


def fenetre_du_modele(tag: Optional[str]) -> Optional[int]:
    """La fenêtre à laquelle `resolve_profile` charge `tag` (override de l'opérateur compris)."""
    if not tag:
        return None
    from backend.runtime.llamacpp_catalog import context_ceiling

    try:
        return context_ceiling(tag)
    except Exception:  # noqa: BLE001 — catalogue illisible : pas de fenêtre connue, jamais un blocage
        return None


def refus(tag: str, entree: dict) -> Optional[str]:
    """`None` si `tag` peut tenir un rôle de la Factory, sinon pourquoi."""
    from backend.runtime.llamacpp_catalog import _plafond
    from backend.runtime.role_overrides import _est_reranker

    if _est_reranker(entree):
        return f"{tag!r} est un reranker, pas un modèle génératif"
    try:
        plafond = int(_plafond(entree))
    except (KeyError, TypeError, ValueError):
        return f"{tag!r} : fenêtre servable inconnue"
    if plafond < FENETRE_MINIMALE:
        return (f"{tag!r} ne sert que {plafond} jetons : Hermes Agent en exige "
                f"{FENETRE_MINIMALE} pour ses outils")
    return None


def candidats() -> list[str]:
    from backend.core.config import load_models_config
    from backend.runtime.llamacpp_catalog import tags_sur_le_disque

    catalogue = load_models_config().get("llamacpp") or {}
    # Présent sur ce disque, et sans usage à part : le Qwen4 de Windows et le modèle de Jarvis étaient offerts (2026-12-27).
    return [t for t in tags_sur_le_disque() if (catalogue.get(t) or {}).get("reserve_a") is None and refus(t, catalogue.get(t) or {}) is None]


#: L'ordre de repli du constructeur retenu par l'opérateur (2026-10-31) : aucun ne demande de RAM d'experts, donc aucun
#: ne peut être refusé pour la raison qui fait replier.
#: 2026-11-13 : le repli « Q2 » (IQ2_S) est retiré avec son fichier, décision de l'opérateur.
#: 2026-11-27 : le Qwen3.8-27B IQ3_S est retiré et Saluki remplacé par Bonzai 2.5 (décision de l'opérateur) : un 27B dense
#: tout sur la carte, 196 608 jetons, rappel 5/5 aux cinq paliers (experiments/bonsai-2.5/).
#: 2026-12-23 : le même modèle en 131k (13,1 Gio contre 14,5) s'ajoute derrière. Le bureau occupait 0,8 Gio au lieu de 0,3,
#: la relecture a été refusée à 96 % pour 95 permis, et une heure de construction réussie s'est arrêtée là.
#: 2026-12-29 (répartition validée par l'opérateur) : Muse Glimmer passe devant, tout sur la carte elle aussi, 7,63 en code
#: quand Bonsai fait 3,00.
REPLIS_SANS_RAM = ("muse-glimmer-1.5-30b-262k", "bonsai2.5-27b-mtp-196k", "bonsai2.5-27b-vision-131k")


def repli_ressource(tag: Optional[str], essayes: tuple[str, ...] = ()) -> Optional[str]:
    """Le modèle qui remplace `tag` quand le runtime refuse de le servir, ou `None`.

    fact m6 du 2026-11-06 : 41 minutes de travail bloquées pour 0,3 Gio de marge RAM manquant sur Tiel, alors qu'un 27B
    tenait entièrement sur la carte. Le refus reste dit (événement `repli_modele`), le travail continue."""
    from backend.core.config import load_models_config

    catalogue = load_models_config().get("llamacpp") or {}
    entree_tag = catalogue.get(tag or "") or {}
    # Jusqu'au 2026-12-29, un modèle à experts en cache (Gyro) passait d'abord par Qwen4 : les deux quittent le disque.
    ordre = REPLIS_SANS_RAM
    # Un repli propre au modèle, déclaré au catalogue, passe d'abord : Gyro 262k → sa fenêtre 131k, même moteur avec moins
    # de RAM et plus rapide, avant de quitter le modèle (décision de l'opérateur du 2026-11-15).
    if entree_tag.get("repli_ram"):
        ordre = (entree_tag["repli_ram"],) + ordre
    for candidat in ordre:
        entree = catalogue.get(candidat)
        if candidat == tag or candidat in essayes or not entree or entree.get("available") is False:
            continue
        if refus(candidat, entree) is None:
            return candidat
    return None


def modele_impose(role_id: str) -> Optional[str]:
    """Le tag imposé à `role_id`, s'il est encore servable ; sinon `None` — un
    override devenu invalide (modèle retiré du catalogue) est ignoré plutôt que
    d'envoyer le rôle vers un modèle qui ne répondra pas."""
    from backend.factory.roles import registre
    from backend.runtime import modele_unique

    role = registre().roles.get(role_id)
    if role is not None and role.declenchement != "jarvis" and (unique := modele_unique.actif()):
        return unique
    tag = store().get(role_id)
    if not tag:
        return None
    from backend.core.config import load_models_config

    entree = (load_models_config().get("llamacpp") or {}).get(tag)
    if not entree or entree.get("available") is False or refus(tag, entree) is not None:
        logger.warning("override du rôle Factory %s ignoré : %r n'est plus servable", role_id, tag)
        return None
    return tag


def assigner(role_id: str, tag: str) -> str:
    """Impose `tag` à `role_id`, ou retire l'override si c'est le modèle que le
    routeur choisirait. Rend ``"pose"`` ou ``"retire"``."""
    from backend.core.config import load_models_config
    from backend.factory.roles import registre
    from backend.runtime.llamacpp_catalog import list_catalog_tags

    role = registre().roles.get(role_id)
    if role is None:
        raise RoleFactoryInconnu(f"{role_id!r} n'est pas un rôle de la Factory")
    if tag not in list_catalog_tags():
        raise RoleFactoryInconnu(f"{tag!r} n'est pas catalogué llama.cpp sur cette machine")
    motif = refus(tag, (load_models_config().get("llamacpp") or {}).get(tag) or {})
    if motif is not None:
        raise RoleIncompatibleError(motif)
    if tag == modele_par_defaut(role):
        store().clear(role_id)
        return "retire"
    store().set(role_id, tag)
    return "pose"


def vue() -> list[dict[str, Any]]:
    """Ce que l'éditeur affiche : le modèle effectif de chaque rôle, celui du
    routeur à côté, et les candidats compatibles."""
    from backend.factory import gabarit
    from backend.factory.roles import registre
    from backend.model_intelligence.agentic_probe import measured_success_for

    propose = candidats()
    posés = store().all()
    sortie = []
    for role in registre().roles.values():
        if role.declenchement == "jarvis":
            continue  # leur modèle se règle dans `config/jarvis.yaml`, avec les slots qui vont avec
        defaut = modele_par_defaut(role)
        impose = modele_impose(role.id)
        sortie.append({
            "sans_essai": measured_success_for(impose or defaut or "") is None,
            "role": role.id, "description": role.responsabilite,
            "tier": role.role_routage, "type_tache": role.type_tache,
            "model": impose or defaut, "model_defaut": defaut,
            "override": impose is not None,
            "override_ignore": role.id in posés and impose is None,
            "candidats": propose,
            "court": gabarit.ROLES_DU_COURT.get(role.id),
        })
    return sortie
