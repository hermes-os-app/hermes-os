"""Overrides utilisateur pour l'assignation modèle↔rôle (onglet
Personnalisation, 2026-10-10).

`config/models.yaml` reste le barème benchmarké, suivi par git — jamais
une cible d'écriture utilisateur (même principe que `llamacpp_overrides.py`
pour le cache KV).

Appliqué à la source, pas chez un lecteur : plus de vingt modules lisent
`load_models_config()["roles"]` directement (assistant, missions, SDS,
oh-my-pi, planificateur…) sans passer par `ModelRouter`. Un override posé
seulement dans le routeur aurait changé l'affichage et laissé l'usage
réel sur l'ancien modèle — `load_models_config()` le pose donc pour tous,
et `ModelRouter` le relit à chaque décision pour ses instances construites
au démarrage. Effet immédiat, sans redémarrage.
"""
from __future__ import annotations

import json
import logging
import threading
import time
from pathlib import Path
from typing import Optional

from backend.core.ecriture_atomique import ecrire_texte

logger = logging.getLogger("hermes_os.runtime.role_overrides")


HISTORIQUE_MAX = 200


class RoleOverrideStore:
    """Magasin rôle → tag de modèle, thread-safe, persisté en JSON."""

    def __init__(self, chemin: Optional[Path] = None) -> None:
        self._lock = threading.Lock()
        self._chemin_force = chemin
        self._overrides: dict[str, str] = {}
        self._charge()

    def _fichier(self) -> Path:
        if self._chemin_force is not None:
            return self._chemin_force
        from backend.core import etat

        return etat.chemin("config", "role_overrides.json")

    def _charge(self) -> None:
        fichier = self._fichier()
        if not fichier.exists():
            return
        try:
            brut = json.loads(fichier.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            logger.warning("overrides de rôle illisibles à %s — ignorés", fichier)
            return
        self._overrides = {
            str(role): str(tag) for role, tag in (brut or {}).items() if tag
        }

    def _sauver(self) -> None:
        ecrire_texte(self._fichier(), json.dumps(self._overrides, indent=2, ensure_ascii=False))

    def get(self, role: str) -> Optional[str]:
        with self._lock:
            return self._overrides.get(role)

    def all(self) -> dict[str, str]:
        with self._lock:
            return dict(self._overrides)

    def set(self, role: str, model: str) -> None:
        with self._lock:
            self._overrides[role] = model
            self._sauver()

    def clear(self, role: str) -> bool:
        with self._lock:
            if role not in self._overrides:
                return False
            del self._overrides[role]
            self._sauver()
            return True

    # --- historique : qui servait quoi, et depuis quand ---

    def _fichier_historique(self) -> Path:
        return self._fichier().with_name("role_historique.json")

    def historique(self) -> list[dict]:
        """Les changements de modèle, du plus récent au plus ancien."""
        try:
            brut = json.loads(self._fichier_historique().read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []
        return [x for x in brut if isinstance(x, dict) and x.get("role")] if isinstance(brut, list) else []

    def noter(self, role: str, avant: Optional[str], apres: Optional[str]) -> None:
        """Garde un changement. Un journal illisible ou un disque plein n'empêche pas de changer de modèle."""
        if avant == apres:
            return
        with self._lock:
            lignes = [{"role": role, "avant": avant, "apres": apres, "le": time.time()}, *self.historique()][:HISTORIQUE_MAX]
            try:
                ecrire_texte(self._fichier_historique(), json.dumps(lignes, indent=1, ensure_ascii=False))
            except OSError as exc:
                logger.warning("historique des rôles non écrit : %s", exc)


class RoleIncompatibleError(ValueError):
    """Un modèle qui ne peut pas tenir ce rôle — jamais persisté."""


def _est_reranker(entree: dict) -> bool:
    return "--reranking" in [str(a) for a in entree.get("extra_args") or []]


def compatibilite(role: str, spec: dict, tag: str, entree: dict) -> Optional[str]:
    """`None` si `tag` peut tenir `role`, sinon la raison du refus.

    Les rôles spécialisés ne sont pas interchangeables : `embedding` et
    `resume_fond` tournent dans leur propre service CPU, dont le modèle ne
    suivrait pas la réassignation (le rôle mentirait) ; un reranker exige
    `--reranking` ; l'OCR exige une projection d'image (`mmproj`), la vision
    et la perception un modèle qui lit les images, par `mmproj` ou par Strata
    (`images`) : Mistral et Heretic en étaient exclus à tort (2026-12-27) ;
    un rôle génératif ne peut pas recevoir un reranker."""
    if spec.get("resident_service"):
        return (f"{role!r} tourne dans son propre service, dont le modèle ne "
                "suivrait pas une réassignation ici")
    if role == "reranker":
        return None if _est_reranker(entree) else f"{tag!r} n'est pas un reranker"
    if role in ("vision", "perception"):
        return None if entree.get("mmproj") or entree.get("images") else f"{tag!r} ne lit pas les images"
    if role == "ocr":
        return None if entree.get("mmproj") else f"{tag!r} n'a pas de projection d'image"
    if _est_reranker(entree):
        return f"{tag!r} est un reranker, pas un modèle génératif"
    return None


def proposable(role: str, spec: dict, tag: str, entree: dict) -> bool:
    """Compatible, et pas gardé pour un autre usage (`reserve_a`) : le lecteur de documents et les modèles de Jarvis étaient
    proposés pour le code (2026-12-27). Une proposition seulement : l'installation d'un PC neuf confie d'abord tous les rôles au
    petit modèle de base, et ne doit pas être refusée."""
    reserve = entree.get("reserve_a")
    return (reserve is None or role in reserve) and compatibilite(role, spec, tag, entree) is None


def _adapter(spec: dict, tag: str, entree: dict) -> dict:
    """Le rôle tel qu'il doit être servi par `tag` : la VRAM, la fenêtre
    et le raisonnement de l'ancien modèle n'ont aucun sens pour le nouveau.
    Un `reasoning_effort` hors de ce que son template accepte lui vaudrait
    un HTTP 500 (Qwen3.8-27B IQ3 répond ainsi à « high ») ; sa fenêtre est
    celle que `resolve_profile` sert, quoi que demande le rôle. Garder la plus
    petite des deux faisait annoncer 196 608 jetons à une conversation que
    Qwen4 sert à 1 048 576, et le chat résumait trop tôt (2026-12-27)."""
    from backend.runtime.llamacpp_catalog import _fenetre_posee, _plafond

    nouveau = dict(spec)
    nouveau["model"] = tag
    if entree.get("vram_gb") is not None:
        nouveau["vram_gb"] = entree["vram_gb"]
    try:
        nouveau["num_ctx"] = _fenetre_posee(tag, entree) or _plafond(entree)
    except (KeyError, TypeError, ValueError):
        pass
    if nouveau.get("reasoning_effort") not in (entree.get("reasoning_efforts") or []):
        nouveau.pop("reasoning_effort", None)
    if (entree.get("thinking_control") or "none") == "none":
        nouveau.pop("reasoning_budget_tokens", None)
    return nouveau


def apply_role_overrides(roles: dict[str, dict],
                         catalogue: Optional[dict] = None) -> dict[str, dict]:
    """Une copie de `roles` (la section `roles:` de `config/models.yaml`),
    chaque rôle réassigné servi par son nouveau modèle (`_adapter`). Les
    rôles sans override traversent inchangés ; sans aucun override, c'est
    l'objet reçu lui-même. Un override devenu invalide (modèle retiré du
    catalogue, rôle incompatible) est ignoré plutôt que de router vers un
    modèle qui ne répondra pas."""
    overrides = get_role_override_store().all()
    if not overrides:
        return roles
    if catalogue is None:
        from backend.core.config import load_models_config

        catalogue = load_models_config().get("llamacpp") or {}
    resultat = dict(roles)
    for role, tag in overrides.items():
        spec, entree = roles.get(role), catalogue.get(tag)
        if spec is None or not entree or entree.get("available") is False:
            continue
        if compatibilite(role, spec, tag, entree) is not None:
            continue
        resultat[role] = _adapter(spec, tag, entree)
    return resultat


class RoleInconnuError(KeyError):
    """Le rôle ou le tag n'existe pas sur cette machine."""


def assigner(role: str, tag: str) -> str:
    """Affecte `tag` à `role` (override), ou retire l'override si `tag` est
    le modèle du catalogue. Le seul chemin d'écriture : l'onglet
    Personnalisation et les propositions de la qualification le partagent,
    pour qu'une proposition ne contourne jamais `compatibilite`. Rend
    ``"pose"`` ou ``"retire"``."""
    from backend.core.config import load_models_config, roles_du_catalogue
    from backend.runtime.llamacpp_catalog import list_catalog_tags

    avant = _en_place(role)
    spec = roles_du_catalogue().get(role)
    if spec is None:
        raise RoleInconnuError(f"{role!r} n'est pas un rôle connu")
    if tag not in list_catalog_tags():
        raise RoleInconnuError(f"{tag!r} n'est pas catalogué llama.cpp sur cette machine")
    entree = (load_models_config().get("llamacpp") or {}).get(tag) or {}
    refus = compatibilite(role, spec, tag, entree)
    if refus is not None:
        raise RoleIncompatibleError(refus)
    if tag == spec.get("model"):
        # Revenir au modèle du catalogue, c'est retirer l'override — pas
        # en poser un identique qui afficherait « changé » pour rien.
        get_role_override_store().clear(role)
        get_role_override_store().noter(role, avant, tag)
        return "retire"
    get_role_override_store().set(role, tag)
    get_role_override_store().noter(role, avant, tag)
    return "pose"


def _en_place(role: str) -> Optional[str]:
    from backend.core.config import load_models_config

    return ((load_models_config().get("roles") or {}).get(role) or {}).get("model")


def retablir(role: str) -> bool:
    """Rend à `role` le modèle du catalogue, et le garde dans l'historique."""
    avant = _en_place(role)
    efface = get_role_override_store().clear(role)
    if efface:
        get_role_override_store().noter(role, avant, _en_place(role))
    return efface


_store: Optional[RoleOverrideStore] = None


def get_role_override_store() -> RoleOverrideStore:
    global _store
    if _store is None:
        _store = RoleOverrideStore()
    return _store


def utiliser_pour_tests(store: Optional[RoleOverrideStore]) -> None:
    """Un magasin jetable (fichier sous `tmp_path`) — sans lui, un rôle
    réassigné depuis l'interface de la machine changerait le routage
    attendu par les tests."""
    global _store
    _store = store
