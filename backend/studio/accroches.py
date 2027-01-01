"""Deux accroches pour un Short, comparées avant de choisir (proposition 43, 2026-12-26).

Les trois premières secondes décident du reste, et on n'en rendait qu'une. Ici, le réécrivain propose l'autre phrase
d'ouverture, sur un geste ; l'opérateur la corrige, rend les deux, et garde celle qui l'arrête. Le texte reste le sien.
"""
from __future__ import annotations

from typing import Any, Callable, Optional

TEXTE_MAXI = 6000

_ROLE = """You write opening lines for narrated short videos. You receive the full narration and its first sentence.
Write TWO other opening sentences, in the language of the narration, that could replace the first one:
- one that shows the shock itself, in the present, not its preparation;
- one that raises a question the story really answers.
Each: at most 16 words, sayable in under 4 seconds, faithful to the story (invent no fact, name or number), no clickbait,
and the second sentence of the narration must still follow naturally.
Answer with one JSON object only: {"accroches": [{"texte": "...", "genre": "choc"}, {"texte": "...", "genre": "question"}]}"""


class AccrocheImpossible(ValueError):
    pass


def proposer(texte: str, premiere: str, *, demander: Optional[Callable[..., str]] = None) -> dict[str, Any]:
    from backend.studio import consigne
    from backend.studio.conversation import extraire_json

    texte, premiere = str(texte or "").strip()[:TEXTE_MAXI], str(premiere or "").strip()[:400]
    if not texte or not premiere:
        raise AccrocheImpossible("il faut le texte du Short et sa première phrase")
    modele, num_ctx = consigne._modele()
    d = extraire_json((demander or consigne._demander)(modele, num_ctx, [
        {"role": "system", "content": _ROLE},
        {"role": "user", "content": f"FIRST SENTENCE\n{premiere}\n\nNARRATION\n{texte}"}], 180.0))
    bonnes = [{"texte": str(a["texte"]).strip()[:300], "genre": "question" if a.get("genre") == "question" else "choc"}
              for a in (d.get("accroches") if isinstance(d, dict) and isinstance(d.get("accroches"), list) else [])
              if isinstance(a, dict) and str(a.get("texte") or "").strip() and str(a["texte"]).strip() != premiere]
    if not bonnes:
        raise AccrocheImpossible("le modèle n'a pas rendu d'accroche lisible : réessaie, ou écris-la")
    return {"accroches": bonnes[:2], "modele": modele}


__all__ = ["AccrocheImpossible", "proposer"]
