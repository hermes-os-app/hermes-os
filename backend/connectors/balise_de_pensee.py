"""La balise `</think>` restée seule dans une réponse.

Réflexion coupée, le petit modèle de base écrit parfois sa réponse, la balise, puis la même réponse. `resume_fond` le savait pour les résumés
depuis le 2026-12-27 ; Dialogue affichait encore « Tokyo. Autre ?</think>Tokyo. » à la première question posée sur un PC neuf (2027-01-01)."""
from __future__ import annotations

from typing import Optional

OUVRE, FERME = "<think>", "</think>"


class SansBalise:
    """Reçoit la réponse morceau par morceau, rend ce qui peut s'afficher. La suite de la balise attend la fin : un doublon se tait, du neuf se
    dit. Une réponse qui contient aussi la balise ouvrante parle de balises : elle passe telle quelle."""

    def __init__(self) -> None:
        self._recu, self._dit = "", 0
        self._suite: Optional[str] = None
        self._en_tete = False  # la balise ouvrait la réponse : les sauts de ligne qui la suivent partent avec elle

    def passer(self, morceau: str) -> str:
        if self._suite is not None:
            self._suite += morceau
            return ""
        self._recu += morceau
        if OUVRE not in self._recu:
            avant, balise, apres = self._recu.partition(FERME)
            if balise and avant.strip():
                rendu, self._recu, self._suite = avant[self._dit:], avant, apres
                return rendu
            if balise:
                self._recu, self._dit, self._en_tete = apres, 0, True
        if self._en_tete and not self._dit:
            self._recu = self._recu.lstrip()
        # Une balise peut arriver en deux fois : son début attend la suite.
        sur = next((len(self._recu) - n for n in range(min(len(FERME) - 1, len(self._recu)), 0, -1) if self._recu.endswith(FERME[:n])), len(self._recu))
        rendu, self._dit = self._recu[self._dit:sur], max(self._dit, sur)
        return rendu

    def finir(self) -> str:
        if self._suite is None:
            rendu, self._dit = self._recu[self._dit:], len(self._recu)
            return rendu
        suite, self._suite = self._suite.strip(), ""
        return "" if not suite or suite.rstrip(" .!") in self._recu else f"\n\n{suite}"
