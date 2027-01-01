"""Les réglages propres à chaque moteur de synthèse — ceux que le moteur applique réellement.

`debit` et `hauteur` des préférences sont communs et déjà gouvernés par les capacités du moteur
(`moteurs.CapacitesMoteur`) : un moteur qui les ignore l'annonce. Ici, le reste : ce que chaque
bibliothèque expose et qu'on peut régler à l'oreille. Chaque réglage vient du code de la bibliothèque
(signature lue le 2026-10-28), pas d'une liste d'options supposées :

- **Pocket TTS** : température d'échantillonnage (0,3 par défaut — plus haut, la voix varie davantage et
  se trompe plus), seuil de fin de phrase (-4,0), pas de l'échantillonneur (1). Ces valeurs se fixent au
  **chargement** du modèle : changer l'un redémarre le worker.

Ni tonalité ni émotion : ce moteur ne les expose pas (Ming le faisait ; supprimé le
2026-10-28). Le ton passe par la voix choisie (Studio : conception depuis une description).

Un réglage hors bornes est refusé, jamais tronqué en silence : un curseur qui affiche une valeur que le
moteur n'applique pas serait exactement l'erreur que `moteurs.py` corrige.
"""
from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Any

from backend.core import etat
from backend.core.ecriture_atomique import ecrire_texte

#: moteur → réglages {cle: (libellé, min, max, pas, défaut, aide)}.
SCHEMA: dict[str, dict[str, tuple[str, float, float, float, float, str]]] = {
    "pocket_tts": {
        "temperature": ("Expressivité", 0.0, 1.5, 0.05, 0.3,
                        "Variation du ton d'une phrase à l'autre. Bas = posé et régulier ; haut = vivant, mais plus d'erreurs."),
        "seuil_fin": ("Seuil de fin de phrase", -8.0, 0.0, 0.5, -4.0,
                      "Plus haut, la phrase s'arrête plus tôt ; plus bas, la voix peut traîner à la fin."),
        "pas_echantillonneur": ("Pas de l'échantillonneur", 1, 8, 1, 1,
                                "Plus de pas = grain plus fin, mais plus lent."),
    },
}
#: Réglages entiers (les autres sont des flottants).
ENTIERS = {("pocket_tts", "pas_echantillonneur")}

_verrou = threading.Lock()


class ReglageInvalide(ValueError):
    pass


def _fichier() -> Path:
    d = etat.resoudre_racine() / "voix"
    d.mkdir(parents=True, exist_ok=True)
    return d / "reglages_moteurs.json"


def defauts(moteur: str) -> dict[str, float]:
    return {k: v[4] for k, v in SCHEMA.get(moteur, {}).items()}


def _stockes() -> dict[str, dict[str, float]]:
    try:
        brut = json.loads(_fichier().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return brut if isinstance(brut, dict) else {}


def lire(moteur: str | None = None) -> Any:
    """Les réglages **effectifs** : le défaut du moteur, recouvert par ce qui est stocké et encore valide."""
    stockes = _stockes()

    def effectifs(m: str) -> dict[str, float]:
        sortie = defauts(m)
        for cle, val in (stockes.get(m) or {}).items():
            spec = SCHEMA[m].get(cle)
            if spec and isinstance(val, (int, float)) and not isinstance(val, bool) and spec[1] <= val <= spec[2]:
                sortie[cle] = val
        return sortie

    return effectifs(moteur) if moteur else {m: effectifs(m) for m in SCHEMA}


def valeur(moteur: str, cle: str) -> float:
    return lire(moteur)[cle]


def schema() -> dict[str, list[dict[str, Any]]]:
    """Ce que l'interface affiche : un curseur par réglage, avec ses bornes et son défaut."""
    return {m: [{"cle": c, "libelle": s[0], "min": s[1], "max": s[2], "pas": s[3], "defaut": s[4], "aide": s[5],
                 "entier": (m, c) in ENTIERS} for c, s in specs.items()] for m, specs in SCHEMA.items()}


def enregistrer(moteur: str, valeurs: Any) -> dict[str, float]:
    """Fixe des réglages d'un moteur. Rend les réglages effectifs ; lève sur un nom ou une valeur hors bornes."""
    if moteur not in SCHEMA:
        raise ReglageInvalide(f"moteur inconnu : {moteur}")
    if not isinstance(valeurs, dict) or not valeurs:
        raise ReglageInvalide("un objet {réglage: valeur} est attendu")
    propres: dict[str, float] = {}
    for cle, val in valeurs.items():
        spec = SCHEMA[moteur].get(cle)
        if spec is None:
            raise ReglageInvalide(f"{moteur} : réglage inconnu « {cle} »")
        if isinstance(val, bool) or not isinstance(val, (int, float)):
            raise ReglageInvalide(f"{moteur}.{cle} : un nombre est attendu")
        if not spec[1] <= val <= spec[2]:
            raise ReglageInvalide(f"{moteur}.{cle} : entre {spec[1]} et {spec[2]}")
        if (moteur, cle) in ENTIERS and int(val) != val:
            raise ReglageInvalide(f"{moteur}.{cle} : un entier est attendu")
        propres[cle] = int(val) if (moteur, cle) in ENTIERS else float(val)
    with _verrou:
        stockes = _stockes()
        stockes.setdefault(moteur, {}).update(propres)
        ecrire_texte(_fichier(), json.dumps(stockes, ensure_ascii=False, indent=2))
    if moteur == "pocket_tts":
        # Fixés au chargement du modèle : le worker résident repart avec les nouvelles valeurs.
        from backend.voice import pocket_tts

        pocket_tts.arreter()
    return lire(moteur)


def reinitialiser(moteur: str) -> dict[str, float]:
    if moteur not in SCHEMA:
        raise ReglageInvalide(f"moteur inconnu : {moteur}")
    with _verrou:
        stockes = _stockes()
        stockes.pop(moteur, None)
        ecrire_texte(_fichier(), json.dumps(stockes, ensure_ascii=False, indent=2))
    if moteur == "pocket_tts":
        from backend.voice import pocket_tts

        pocket_tts.arreter()
    return lire(moteur)
