"""Overrides utilisateur pour le profil llama.cpp d'un tag (volet frontend,
chantier llama.cpp, 2026-09-26 ; étendu 2026-10-09, onglet Personnalisation).

Un override ne remplace jamais le catalogue benchmarké de
`config/models.yaml` — il se pose au-dessus, pour un tag donné, et
`resolve_profile()` (llamacpp_catalog.py) est le seul lecteur qui l'applique
: aucun second chemin ne doit servir un `ctk`/`ctv`/`num_ctx`/`extra_args`
différent de celui que `ModelLease`/`LlamaServerManager` voient, ni de
celui que le Runtime Center affiche.

Quatre champs, posés indépendamment : `ctk`/`ctv` (cache KV), `num_ctx`
(fenêtre servie, bornée à `context_max` par `resolve_profile`),
`extra_args` (l'échappatoire déjà documentée par `LlamaCppProfile` —
MTP et tout flag futur passent par là, jamais par un booléen générique :
une tête MTP dépend du GGUF, pas d'un interrupteur). `label` est à part :
un alias d'affichage cosmétique, jamais lu par `resolve_profile` ni par
aucun code qui résout un tag — seulement par l'UI.

Persisté sous la racine d'état (`backend/core/etat.py`, sous-dossier
`config` — dans le « preserve set », survit à une mise à jour), jamais
dans `config/models.yaml` : ce fichier est le benchmark livré, suivi par
git, jamais une cible d'écriture utilisateur (même principe que
`config.user_workflows_dir`, HOS-215 A-5).
"""
from __future__ import annotations

import json
import logging
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from backend.core.ecriture_atomique import ecrire_texte

logger = logging.getLogger("hermes_os.runtime.llamacpp_overrides")

#: Ce que le binaire llama-server de ce déploiement accepte réellement pour
#: `-ctk`/`-ctv` — une capacité logicielle fixe, pas une mesure par modèle.
#: Choisir une valeur hors du couple benchmarké par `config/models.yaml`
#: pour un tag donné n'est pas garanti conserver son débit ou sa qualité —
#: seulement que llama.cpp sait démarrer avec.
KV_CACHE_TYPES: tuple[str, ...] = ("f16", "q8_0", "q4_0")


class OverrideInvalideError(ValueError):
    """Un `ctk`/`ctv` hors de `KV_CACHE_TYPES` — jamais persisté."""


@dataclass(frozen=True)
class KvOverride:
    ctk: Optional[str] = None
    ctv: Optional[str] = None
    num_ctx: Optional[int] = None
    extra_args: Optional[tuple[str, ...]] = None
    label: Optional[str] = None


class LlamaCppOverrideStore:
    """Magasin clé (tag) → override KV, thread-safe, persisté en JSON."""

    def __init__(self, chemin: Optional[Path] = None) -> None:
        self._lock = threading.Lock()
        self._chemin_force = chemin
        self._overrides: dict[str, KvOverride] = {}
        self._charge()

    def _fichier(self) -> Path:
        if self._chemin_force is not None:
            return self._chemin_force
        from backend.core import etat

        return etat.chemin("config", "llamacpp_overrides.json")

    def _charge(self) -> None:
        fichier = self._fichier()
        if not fichier.exists():
            return
        try:
            brut = json.loads(fichier.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            logger.warning("overrides llama.cpp illisibles à %s — ignorés", fichier)
            return
        for tag, valeurs in (brut or {}).items():
            if not isinstance(valeurs, dict):
                continue
            extra_args = valeurs.get("extra_args")
            self._overrides[tag] = KvOverride(
                ctk=valeurs.get("ctk"), ctv=valeurs.get("ctv"),
                num_ctx=valeurs.get("num_ctx"),
                extra_args=tuple(extra_args) if extra_args is not None else None,
                label=valeurs.get("label"),
            )

    def _sauver(self) -> None:
        fichier = self._fichier()
        brut = {
            tag: {
                "ctk": o.ctk, "ctv": o.ctv, "num_ctx": o.num_ctx,
                "extra_args": list(o.extra_args) if o.extra_args is not None else None,
                "label": o.label,
            }
            for tag, o in self._overrides.items()
        }
        ecrire_texte(fichier, json.dumps(brut, indent=2, ensure_ascii=False))

    def get(self, tag: str) -> Optional[KvOverride]:
        with self._lock:
            return self._overrides.get(tag)

    def set(self, tag: str, *, ctk: Optional[str] = None,
            ctv: Optional[str] = None, num_ctx: Optional[int] = None,
            extra_args: Optional[tuple[str, ...]] = None,
            label: Optional[str] = None,
            clear_num_ctx: bool = False, clear_extra_args: bool = False,
            clear_label: bool = False) -> KvOverride:
        """Valide avant de persister — jamais un `ctk`/`ctv` inventé qui
        ferait échouer `llama-server` au démarrage suivant.

        Chaque champ se pose indépendamment : fournir `ctk` ne touche pas
        un `num_ctx` déjà réglé, et réciproquement (`test_set_ne_touche_que_
        le_champ_fourni`). Un champ qui a un sens d'« effacement » distinct
        de son absence (`num_ctx`/`extra_args`/`label`, où `None` voudrait
        normalement dire « ne change rien ») prend son propre drapeau
        `clear_*` plutôt que de surcharger `None`.
        """
        for valeur, nom in ((ctk, "ctk"), (ctv, "ctv")):
            if valeur is not None and valeur not in KV_CACHE_TYPES:
                raise OverrideInvalideError(
                    f"{nom}={valeur!r} n'est pas un type de cache llama.cpp "
                    f"reconnu ({', '.join(KV_CACHE_TYPES)})")
        if num_ctx is not None and num_ctx < 2048:
            raise OverrideInvalideError(
                f"num_ctx={num_ctx!r} est sous le plancher llama.cpp (2048)")
        with self._lock:
            actuel = self._overrides.get(tag) or KvOverride()
            nouveau = KvOverride(
                ctk=ctk if ctk is not None else actuel.ctk,
                ctv=ctv if ctv is not None else actuel.ctv,
                num_ctx=(None if clear_num_ctx
                         else num_ctx if num_ctx is not None else actuel.num_ctx),
                extra_args=(None if clear_extra_args
                            else extra_args if extra_args is not None else actuel.extra_args),
                label=(None if clear_label
                       else label if label is not None else actuel.label),
            )
            self._overrides[tag] = nouveau
            self._sauver()
            return nouveau

    def clear(self, tag: str) -> None:
        with self._lock:
            if tag in self._overrides:
                del self._overrides[tag]
                self._sauver()


_store: Optional[LlamaCppOverrideStore] = None


def get_override_store() -> LlamaCppOverrideStore:
    global _store
    if _store is None:
        _store = LlamaCppOverrideStore()
    return _store


def reset_override_store_for_tests() -> None:
    """Test-only: drop the singleton so a test can inject its own store
    (pointed at a tmp_path file) without touching the real state root."""
    global _store
    _store = None
