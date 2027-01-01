"""Une note a-t-elle un rapport avec la question ? Sans modèle, en quelques millisecondes (2026-12-27).

Le compilateur joignait les six notes « les plus proches » à chaque question, même quand aucune ne parlait du sujet : le modèle
d'embedding donne 0,85 à 0,98 à tout ce qui est écrit en français, et le reclasseur, seul score qui sépare, prend la carte au modèle
qui répond. Mesuré sur 18 questions (`experiments/harnais-30/notes.py`) : « la capitale du Portugal » recevait des notes de projet.

Le juge est la rareté des mots : la part des mots **rares** de la question que la note contient aussi. « Prométhée » se trouve dans
trois notes, « projet » dans mille ; retrouver le premier vaut huit fois le second."""
from __future__ import annotations

import math
import re
import unicodedata
from typing import Any, Optional

#: Assez de mots rares en commun : la note est jointe. Entre les deux : son nom seulement. En dessous : rien.
JOINDRE = 0.6
CITER = 0.35

#: Des mots de demande, pas de sujet. Un verbe rare dans des notes techniques (« raconte ») n'en fait pas une question sur elles.
_DEMANDE = frozenset("""
ajoute aide aimerais apres attend attendent aussi autre avant avec avoir beaucoup besoin bien bonjour chaque cherche chercher combien comme comment
compare connais cours crois dans deja depuis derniere dernier dernieres derniers dire dis dites donc donne donner dois encore entre envoie
ecris ecrire est-ce etait etat etre explique expliquer fais fait faire faut font fois generation genre ici internet jamais jour juste liste lire
maintenant meme merci mieux moins monde montre montrer note notes nouveau notre nous petit petite peux peut peux-tu plus plutot pour pourquoi pourrais
prends propose quand quel quelle quelles quels quelque question quoi raconte rappelle reponds reponse reste resume sais sait sans salut
savoir serait seulement simple souviens suis sujet tableau tout toute toutes tous tres trouve trouver trouve-moi utilise utiliser utilises vais veux
vers veut voir voudrais votre vraiment phrase phrases plait lignes court courte francais fais-moi donne-moi montre-moi dis-moi explique-moi raconte-moi
""".split())
_JETON = re.compile(r"\w+(?:[-.']\w+)*")
_PERSONNEL = re.compile(r"\b(?:mon|ma|mes|moi|je suis|suis-je|qui je|j'ai|mien)\b")


def aplatir(texte: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", texte.lower().replace("’", "'")) if not unicodedata.combining(c))


def racines(question: str) -> list[str]:
    """Les mots de sujet, coupés avant leur terminaison : « méthodes » retrouve « méthode »."""
    from backend.memory.index_lexical import _MOTS_VIDES

    vides = _DEMANDE | {aplatir(m) for m in _MOTS_VIDES}
    trouvees: list[str] = []
    for mot in _JETON.findall(aplatir(question)):
        mot = mot.split("'")[-1]
        if len(mot) < 4 or mot in vides:
            continue
        r = mot[:max(4, len(mot) - 2)][:8]
        if r not in trouvees:
            trouvees.append(r)
    return trouvees


class Pertinence:
    """Le juge d'une question. `None` au lieu d'un score : l'index par mots manque, on ne sait pas juger."""

    def __init__(self, question: str, index: Any) -> None:
        self.personnelle = bool(_PERSONNEL.search(aplatir(question)))
        self.poids: Optional[dict[str, float]] = None
        if index is None:
            return
        try:
            self.poids = index.raretes(racines(question))
        except Exception:  # noqa: BLE001 - un index illisible ne prive pas la question de ses notes
            self.poids = None

    def part(self, texte: str) -> Optional[float]:
        if self.poids is None:
            return None
        if not self.poids:
            return 0.0  # rien que des mots de demande : aucun sujet à chercher
        total = sum(self.poids.values())
        if not total:
            return None  # index vide
        plat = aplatir(texte)
        return sum(p for r, p in self.poids.items() if re.search(rf"\b{re.escape(r)}", plat)) / total

    def verdict(self, texte: str, *, note: bool = False) -> str:
        """`joindre`, `citer` ou `rien`. Une question sur lui (« qui je suis ») a peu de mots rares : ses notes sont citées."""
        part = self.part(texte)
        if part is None or part >= JOINDRE:
            return "joindre"
        return "citer" if part >= CITER or (note and self.personnelle) else "rien"


def rarete(total: int, trouves: int) -> float:
    """Jamais nulle : dans une petite mémoire, un mot présent partout reste le sujet de la question."""
    return round(math.log(1 + total / (trouves + 1)), 3)
