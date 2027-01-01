"""Ce qu'est une épreuve, et le registre des compétences."""
from __future__ import annotations

import random
import re
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

#: Change quand un générateur change : une réponse gardée ne vaut que pour l'épreuve exacte qui l'a produite.
#: relecture 2 (2026-12-25) : les codes sans défaut étaient tirés au sort, et tombaient trois fois sur les quatre premières graines
#: du niveau 2 ; dire toujours « aucune » y suffisait.
#: rédaction 2 : « 12h » pour « 12 h » était refusé, et « le air », « un horloge » acceptés ; un modèle de 1,7 Md atteignait le niveau 5.
#: raisonnement 2 : Bonsai faisait 6 sur 6, niveau 5 compris ; deux bons modèles y auraient fini à égalité.
#: relecture 3 : on y demandait le numéro des lignes fausses. Bonsai décrivait les deux bons défauts et se trompait d'un à trois numéros :
#: ses deux seuls échecs du niveau 3. La ligne se recopie désormais.
VERSIONS = {"relecture": 3, "redaction": 2, "raisonnement": 2}
#: 6 et 7 depuis le 2026-12-25 : Bonsai, un des plus faibles du catalogue, tenait le niveau 5 en raisonnement ; les autres y auraient fini à égalité.
NIVEAUX = (1, 2, 3, 4, 5, 6, 7)


def identifiant(competence: str, niveau: int, graine: int) -> str:
    return f"{competence}:n{niveau}:g{graine}:v{version(competence, niveau)}"


def version(competence: str, niveau: int = 0) -> int:
    """À partir du niveau 3, le plafond de réponse a doublé le 2026-12-25 : une réponse coupée à l'ancien n'y vaut plus.

    Code, à partir du niveau 5 : l'énoncé disait « ajoute `ERREUR nom` », que Mistral 5 Nano a lu « ERREUR suivi du nom de la variable » ;
    ses trois seuls échecs venaient de là (2026-12-27). L'ajout est ici et non dans `VERSIONS`, qui sert de graine : les programmes tirés
    restent les mêmes, et les niveaux 1 à 4 gardent leurs réponses.

    Outils, niveau 4 : six modèles sur huit prévenaient la comptabilité sans qu'on le demande, et ce seul geste arrêtait la montée avant
    les niveaux où il est demandé (2026-12-27). L'énoncé l'interdit maintenant en toutes lettres."""
    return VERSIONS.get(competence, 1) + (niveau >= 3) + (competence == "code" and niveau >= 5) + (competence == "outils" and niveau == 4)


def a_jour(eid: str) -> bool:
    """La réponse porte-t-elle sur l'épreuve telle qu'on la pose aujourd'hui ?"""
    competence, second = eid.split(":")[:2]
    return eid.endswith(f":v{version(competence, int(second[1:]) if competence != 'cas' else 0)}")


@dataclass(frozen=True)
class Verdict:
    reussi: bool
    raison: str = ""


@dataclass
class Epreuve:
    competence: str
    niveau: int
    graine: int
    messages: list[dict[str, Any]]
    #: (texte final, monde simulé ou None) → verdict. Ne lève jamais pour une mauvaise réponse.
    juger: Callable[[str, Any], Verdict]
    max_jetons: int = 4096
    outils: Optional[list[dict[str, Any]]] = None
    monde: Any = None
    tours_max: int = 1
    #: Fenêtre dont l'épreuve a besoin : un modèle qui sert moins ne la joue pas.
    fenetre: int = 8192
    images: bool = False
    detail: dict[str, Any] = field(default_factory=dict)

    @property
    def id(self) -> str:
        return identifiant(self.competence, self.niveau, self.graine)


def hasard(competence: str, niveau: int, graine: int) -> random.Random:
    """Une chaîne et non un tuple : `hash()` d'une chaîne change à chaque processus, pas `Random(str)`."""
    return random.Random(f"{competence}/{niveau}/{graine}/{VERSIONS.get(competence, 1)}")


_BLOC = re.compile(r"```[ \t]*([\w+-]*)[ \t]*\n(.*?)```", re.S)


def code_python(texte: str) -> str:
    """Le dernier bloc qui compile. Un modèle montre souvent un exemple d'appel après sa solution : on préfère le plus long."""
    blocs = [c for lang, c in _BLOC.findall(texte) if lang.lower() in ("", "python", "py", "python3")] or [texte]
    bons = []
    for b in blocs:
        try:
            compile(b, "<reponse>", "exec")
            bons.append(b)
        except (SyntaxError, ValueError):
            continue
    return max(bons, key=len) if bons else ""


def derniere_ligne(texte: str, cle: str) -> str:
    """La valeur après la dernière mention de `cle :`. Le gras et les guillemets autour ne comptent pas."""
    t = re.findall(rf"{cle}\s*(?:\*\*)?\s*[:=]\s*(.+)", texte, re.I)
    return t[-1].strip().strip("*`« »\"'. ") if t else ""
