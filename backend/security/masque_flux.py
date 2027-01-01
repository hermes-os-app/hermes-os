"""Masquer un secret qui arrive en morceaux (§9.3 Lot C, item 17).

`audit_log.redact` reconnaît une clé entière. Un modèle qui recopie une
clé dans sa réponse la livre jeton par jeton : `sk-or-v1-`, puis `3fa9…`,
puis la suite — aucun morceau ne ressemble à une clé, chacun passait,
et l'écran du Cockpit la reconstituait.

`MasqueFlux` retient la fin du texte reçu jusqu'à un **point de coupe
sûr** — un blanc qui ne peut pas se trouver à l'intérieur d'un secret —
et ne livre que ce qui le précède, passé par `redact`. Un secret n'est
donc jamais coupé entre deux envois : il est masqué entier.

Ce qui interdit une coupe, parce que les motifs de `redact` enjambent un
blanc :

* le mot qui précède est `Bearer` ou un nom de clé (`api_key`,
  `password`, `token`…) — la valeur suit ;
* le caractère non blanc qui précède est `:` ou `=` — idem ;
* un bloc `-----BEGIN … PRIVATE KEY-----` est ouvert et pas refermé.

Le coût : l'affichage avance par mots au lieu de jetons, et un mot qui
suit « token » attend le suivant. Le masquage reste **à l'émission** : le
texte brut va au modèle et à l'historique, comme pour l'item 17.
"""
from __future__ import annotations

import re

from backend.core.audit_log import redact

# Les mots après lesquels `redact` attend une valeur (motifs « Bearer » et
# « clé : valeur » d'`audit_log`).
_MOT_ANNONCE = re.compile(
    r"(?i)(?:bearer|[\w-]*(?:api[_-]?key|secret|token|password|passwd"
    r"|authorization|access[_-]?key|private[_-]?key|client[_-]?secret))$")
_PEM_OUVERT = "-----BEGIN"
_PEM_FERME = re.compile(r"-----END (?:[A-Z0-9]+ )*PRIVATE KEY-----")


def _coupe_permise(texte: str, i: int) -> bool:
    """Peut-on livrer `texte[:i + 1]`, `texte[i]` étant un blanc ?"""
    avant = texte[:i].rstrip()
    if not avant:
        return True
    if avant[-1] in ":=":
        return False
    mot = avant.split()[-1]
    return not _MOT_ANNONCE.search(mot)


class MasqueFlux:
    """Un masque par flux (contenu, raisonnement) et par tour."""

    def __init__(self) -> None:
        self._retenu = ""

    def pousser(self, morceau: str) -> str:
        """Ajoute `morceau`, rend ce qui peut être livré (éventuellement
        vide), déjà masqué."""
        self._retenu += morceau
        texte = self._retenu
        # Aucune coupe dans un bloc PEM, ouvert ou refermé : ses lignes
        # d'en-tête et de fin contiennent elles-mêmes des blancs (mesuré :
        # une coupe entre « PRIVATE » et « KEY----- » laissait la fin du
        # bloc hors du motif).
        interdit = (len(texte), len(texte))
        debut_pem = texte.rfind(_PEM_OUVERT)
        if debut_pem != -1:
            fin = _PEM_FERME.search(texte, debut_pem)
            interdit = (debut_pem, fin.end() if fin else len(texte))
        coupe = -1
        for i in range(len(texte) - 1, -1, -1):
            if interdit[0] <= i < interdit[1]:
                continue
            if texte[i].isspace() and _coupe_permise(texte, i):
                coupe = i
                break
        if coupe < 0:
            return ""
        livre, self._retenu = texte[:coupe + 1], texte[coupe + 1:]
        return redact(livre)

    def vider(self) -> str:
        """Fin du flux : tout ce qui reste, masqué (un bloc PEM tronqué
        compris — `redact` a un motif pour lui)."""
        livre, self._retenu = self._retenu, ""
        return redact(livre) if livre else ""


class MasqueDeTour:
    """Les masques d'un tour de chat : contenu et raisonnement.

    Changer de flux — raisonnement puis contenu, ou un appel d'outil au
    milieu — livre d'abord ce que l'autre flux retenait : l'ordre de
    l'affichage reste celui du modèle."""

    FLUX = ("content", "thinking")

    def __init__(self) -> None:
        self._masques = {k: MasqueFlux() for k in self.FLUX}

    def recevoir(self, kind: str, texte: str) -> list[tuple[str, str]]:
        """Ce qu'il faut émettre, dans l'ordre, pour ce morceau."""
        sortie = [(k, reste) for k, m in self._masques.items()
                  if k != kind and (reste := m.vider())]
        if kind in self._masques and (livre := self._masques[kind].pousser(texte)):
            sortie.append((kind, livre))
        return sortie

    def vider(self) -> list[tuple[str, str]]:
        return [(k, reste) for k, m in self._masques.items()
                if (reste := m.vider())]
