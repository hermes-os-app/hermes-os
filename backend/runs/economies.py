"""Économies équivalent-cloud — §9.3 A-5.

Repris d'OpenJarvis (`server/savings.py`) : ce qu'auraient coûté, au tarif
d'un modèle cloud de référence, les jetons que la machine a traités
elle-même.

Ce que le chiffre est, et ce qu'il n'est pas :

* un **plancher**. L'audit de la conversation ne garde que les jetons de
  réponse (`tokens_used`), pas ceux du prompt ; les runs de mission
  gardent les deux. Tout jeton non compté manque au total, aucun n'y est
  ajouté par estimation ;
* **brut d'électricité**. La consommation de la carte n'est mesurée qu'au
  banc (energie.py), pas par mission ; la soustraire d'une estimation
  serait inventer un coût pour afficher un gain ;
* au tarif **du jour**, lu dans le catalogue public d'OpenRouter
  (`/models`, sans clé). Catalogue injoignable → prix `None`, économie
  `None` : jamais un tarif gardé de mémoire.

Un run est local quand il n'a rien coûté (`cout == 0`) et que son
fournisseur n'est pas un fournisseur cloud connu. Un run cloud n'est pas
une économie ; le compter en serait une fausse.
"""
from __future__ import annotations

import threading
import time
from typing import Any, Iterable, Optional

#: Des alias « latest » plutôt que des versions : ils suivent le
#: catalogue au lieu de pointer un jour sur un modèle retiré.
REFERENCES = ("~anthropic/claude-sonnet-latest", "~anthropic/claude-haiku-latest")
_TTL_S = 24 * 3600.0

#: Noms de fournisseurs qui facturent. Un fournisseur inconnu n'est pas
#: présumé local : il est compté à part, sous `non_attribues`.
FOURNISSEURS_CLOUD = ("openrouter", "anthropic", "openai", "google", "mistral",
                      "groq", "deepseek", "together", "cloud")
_LOCAUX = ("", "local", "llamacpp", "ollama", "hermes-agent", "hermes_agent")

_cache: dict[str, Any] = {"a": 0.0, "prix": None}
_verrou = threading.Lock()


def _prix(valeur: Any) -> Optional[float]:
    try:
        v = float(valeur)
    except (TypeError, ValueError):
        return None
    return v if v >= 0 else None


def prix_de_reference(references: Iterable[str] = REFERENCES, *,
                      charger: Any = None) -> dict[str, Optional[dict[str, float]]]:
    """Prix par jeton (USD) de chaque référence, `None` si introuvable.

    `charger()` rend la liste `data` du catalogue ; par défaut, un GET
    public mis en cache 24 h — le tarif ne bouge pas à la minute, et la
    vue ne doit pas frapper OpenRouter à chaque rafraîchissement."""
    references = tuple(references)
    if charger is None:
        charger = _catalogue_en_cache
    try:
        data = charger() or []
    except Exception:
        data = []
    index = {str(m.get("id")): m.get("pricing") or {} for m in data}
    resultat: dict[str, Optional[dict[str, float]]] = {}
    for ref in references:
        tarifs = index.get(ref)
        entree = _prix((tarifs or {}).get("prompt"))
        sortie = _prix((tarifs or {}).get("completion"))
        resultat[ref] = ({"entree": entree, "sortie": sortie}
                         if entree is not None and sortie is not None else None)
    return resultat


def _catalogue_en_cache() -> list[dict[str, Any]]:
    with _verrou:
        if _cache["prix"] is not None and time.time() - _cache["a"] < _TTL_S:
            return _cache["prix"]
    from backend.model_intelligence.cloud_catalog import lister_modeles_publics

    data = lister_modeles_publics()
    with _verrou:
        _cache.update(a=time.time(), prix=data)
    return data


def _classe(run: dict[str, Any]) -> str:
    fournisseur = str(run.get("fournisseur") or "").lower()
    if float(run.get("cout") or 0) > 0 or any(c in fournisseur for c in FOURNISSEURS_CLOUD):
        return "cloud"
    parts = [p.strip() for p in fournisseur.split(",")]
    if all(p in _LOCAUX for p in parts):
        return "local"
    return "non_attribue"


def _modele_cloud(modele: str) -> bool:
    """Un identifiant cloud porte son éditeur (`vendor/modele`) ; un tag
    local du catalogue n'a jamais de `/`."""
    return "/" in modele


def economies(runs: Iterable[dict[str, Any]], chat_par_modele: dict[str, int],
              prix: dict[str, Optional[dict[str, float]]]) -> dict[str, Any]:
    locaux_entree = locaux_sortie = 0
    compte = {"local": 0, "cloud": 0, "non_attribue": 0}
    cout_cloud_reel = 0.0
    for r in runs:
        classe = _classe(r)
        compte[classe] += 1
        if classe == "local":
            locaux_entree += int(r.get("jetons_entree") or 0)
            locaux_sortie += int(r.get("jetons_sortie") or 0)
        elif classe == "cloud":
            cout_cloud_reel += float(r.get("cout") or 0)

    chat_sortie = sum(n for m, n in chat_par_modele.items() if not _modele_cloud(m))
    entree, sortie = locaux_entree, locaux_sortie + chat_sortie
    par_reference = {}
    for ref, tarif in prix.items():
        par_reference[ref] = (None if tarif is None else round(
            entree * tarif["entree"] + sortie * tarif["sortie"], 4))
    return {
        "jetons_locaux": {"entree": entree, "sortie": sortie,
                          "dont_conversation_sortie": chat_sortie},
        "runs": compte,
        "cout_cloud_reel_usd": round(cout_cloud_reel, 4),
        "equivalent_cloud_usd": par_reference,
        "tarifs": prix,
        "plancher": True,
        "note": ("jetons de prompt de la conversation non enregistrés ; "
                 "électricité non déduite (mesurée au banc seulement)"),
    }
