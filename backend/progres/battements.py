"""Un mécanisme de fond qui se tait doit se voir.

La relecture de nuit a répondu « 0 lue » pendant toute sa vie (du 27 au 30 décembre 2026) sans que rien ne le signale : elle tournait,
elle notait son passage, et chaque passage plantait. Un passage dit donc ici s'il a réussi, et une panne qui se répète se montre.
"""
from __future__ import annotations

import time
from typing import Any, Optional

from backend.progres import magasin

ECHECS_ALERTE = 2
JOUR = 86_400

#: identifiant → (nom à l'écran, silence toléré en jours). Absent du registre : jamais encore passé, ce n'est pas une panne.
MECANISMES: dict[str, tuple[str, float]] = {
    "relecture": ("La relecture de tes conversations", 4),
    "contradictions": ("La recherche de souvenirs contradictoires", 4),
    "essai_de_nuit": ("L'essai de nuit", 4),
    "bilan": ("Le bilan de la semaine", 9),
    "cycle": ("L'amélioration de nuit", 4),
}


def battre(nom: str, *, erreur: str = "", produit: int = 0) -> None:
    with magasin.verrou:
        d = magasin.lire("battements", {})
        b = d.get(nom) or {}
        d[nom] = {"le": time.time(), "erreur": erreur[:300], "echecs": int(b.get("echecs") or 0) + 1 if erreur else 0,
                  "reussi_le": b.get("reussi_le") if erreur else time.time(), "produit": int(b.get("produit") or 0) + produit}
        magasin.ecrire("battements", d)


def _decisions_sans_resultat() -> Optional[str]:
    """Des choix de modèle vieux d'une heure au moins dont aucun n'a reçu son résultat : la chaîne est coupée (2 321 d'affilée)."""
    r = magasin.requete("hermes.db", "SELECT outcome_at FROM intel_decision WHERE created_at BETWEEN ? AND ? AND kind != 'advisory' "
                        "ORDER BY created_at DESC LIMIT 30", (time.time() - 7 * JOUR, time.time() - 3600))
    return f"{len(r)} choix de modèle d'affilée sans leur résultat" if len(r) >= 20 and all(x["outcome_at"] is None for x in r) else None


def pannes(maintenant: Optional[float] = None) -> list[dict[str, Any]]:
    t = maintenant if maintenant is not None else time.time()
    d, sortie = magasin.lire("battements", {}), []
    for nom, (titre, jours) in MECANISMES.items():
        b = d.get(nom)
        if not b:
            continue
        if int(b.get("echecs") or 0) >= ECHECS_ALERTE:
            sortie.append({"id": nom, "titre": f"{titre} échoue", "detail": f"{b['echecs']} fois de suite : {b['erreur']}", "depuis": b.get("reussi_le")})
        elif t - float(b["le"]) > jours * JOUR:
            sortie.append({"id": nom, "titre": f"{titre} ne passe plus", "detail": f"Dernier passage il y a {int((t - float(b['le'])) / JOUR)} jours.",
                           "depuis": b["le"]})
    if dit := _decisions_sans_resultat():
        sortie.append({"id": "decisions", "titre": "Hermes ne sait plus si ses choix de modèle sont bons", "detail": dit, "depuis": None})
    return sortie
