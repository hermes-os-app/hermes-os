"""Proposer une commande système reconnue, jamais l'exécuter seul
(chantier Laya, 2026-09-27).

« Passe au thème nord » n'a pas besoin d'un modèle pour être compris. Ce
module reconnaît, par règles explicites, un petit nombre de commandes
Omarchy et en fait une **proposition** que l'opérateur confirme d'un clic.

## Trois autorités, chacune à sa place

* **La classification propose.** Elle ne décide de rien : une proposition
  sans confirmation n'a aucun effet, et elle expire.
* **L'opérateur confirme.** Une proposition ne sert qu'une fois.
* **Aegis tranche.** La confirmation n'accorde aucun droit : l'exécution
  passe par `backend/integrations/omarchy/mcp.py`, le même chemin que la
  route `/omarchy/*` et les outils du chat, où `OmarchyCommandExecutor`
  soumet la commande à Aegis. Un refus d'Aegis reste un refus, confirmé ou
  non.

## Ce que ce module ne fait pas

Il ne retire rien à l'agent : la conversation part vers le modèle comme
avant, avec ses outils intacts (CLAUDE.md : Hermes OS ne choisit pas les
outils de l'agent). La proposition est une offre à côté de la réponse, pas
un raccourci à sa place.

Un nom de thème n'est proposé que s'il est **installé** — sinon rien n'est
proposé et le modèle répond seul. Proposer un thème inexistant ferait
cliquer l'opérateur sur un échec annoncé.
"""
from __future__ import annotations

import re
import threading
import time
import uuid
from collections import OrderedDict
from dataclasses import asdict, dataclass, field
from typing import Any, Callable, Optional

#: Une proposition vit le temps qu'un humain la lise, pas davantage : une
#: confirmation tardive agirait sur un contexte qui a pu changer.
DUREE_DE_VIE_S = 300.0
MAX_PROPOSITIONS = 32

_THEME = re.compile(
    r"^\s*(?:"
    r"(?:change|passe|mets?|bascule|applique|active)\w*\s+(?:le\s+|au\s+|sur\s+le\s+)?"
    r"th[èe]me\s+(?:en\s+|à\s+|a\s+|sur\s+|vers\s+|pour\s+)?"
    r"|(?:switch|set|change)\s+(?:the\s+)?theme\s+to\s+"
    r")[«\"']?\s*(?P<nom>[\w][\w\- ]*?)\s*[»\"']?\s*[.!]?\s*$",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class Proposition:
    id: str
    action: str
    arguments: dict[str, Any]
    libelle: str
    expire_a: float = field(default=0.0)

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def _normaliser(nom: str) -> str:
    return re.sub(r"[\s_]+", "-", nom.strip().lower())


def _nom_affiche(dossier: str) -> str:
    """Le nom que `omarchy theme list` affiche pour un dossier de thème —
    même transformation que son `sed` : majuscule en tête de mot, tirets
    en espaces (`tokyo-night` -> `Tokyo Night`)."""
    return " ".join(p[:1].upper() + p[1:] for p in dossier.split("-"))


def _themes_installes() -> list[str]:
    """Les thèmes installés, lus sur disque aux deux endroits que parcourt
    `omarchy-theme-list`.

    Pas par la CLI : mesuré le 2026-09-27, `omarchy theme list` est une
    `system_command` qu'Aegis soumet à validation humaine. La lancer pour
    chaque message qui ressemble à une commande déposait une approbation en
    attente dans la file de Sécurité — et, sans approbation, rendait une
    liste vide, donc aucune proposition. Lire des noms de dossiers n'exécute
    rien ; l'action elle-même reste soumise à Aegis.
    """
    import os
    from pathlib import Path

    racines = [Path.home() / ".config" / "omarchy" / "themes",
               Path(os.environ.get("OMARCHY_PATH") or "/usr/share/omarchy") / "themes"]
    noms: set[str] = set()
    for racine in racines:
        try:
            noms.update(e.name for e in racine.iterdir() if e.is_dir())
        except OSError:
            continue
    return sorted(_nom_affiche(n) for n in noms)


def _executer_theme(nom: str) -> dict[str, Any]:
    from backend.integrations.omarchy import mcp as omarchy_mcp

    return omarchy_mcp.omarchy_theme_set(nom)


class RegistreDePropositions:
    def __init__(
        self, *,
        lister_themes: Callable[[], list[str]] = _themes_installes,
        executer_theme: Callable[[str], dict[str, Any]] = _executer_theme,
        horloge: Callable[[], float] = time.monotonic,
    ) -> None:
        self._lister_themes = lister_themes
        self._executer_theme = executer_theme
        self._horloge = horloge
        self._lock = threading.Lock()
        self._propositions: OrderedDict[str, Proposition] = OrderedDict()

    def proposer(self, message: str) -> Optional[Proposition]:
        m = _THEME.match(message or "")
        if not m:
            return None
        demande = _normaliser(m.group("nom"))
        try:
            installes = self._lister_themes()
        except Exception:
            return None
        nom = next((t for t in installes if _normaliser(t) == demande), None)
        if nom is None:
            return None
        proposition = Proposition(
            id=uuid.uuid4().hex, action="omarchy_theme_set", arguments={"name": nom},
            libelle=f"Passer au thème « {nom} »",
            expire_a=self._horloge() + DUREE_DE_VIE_S,
        )
        with self._lock:
            self._propositions[proposition.id] = proposition
            while len(self._propositions) > MAX_PROPOSITIONS:
                self._propositions.popitem(last=False)
        return proposition

    def confirmer(self, proposition_id: str) -> dict[str, Any]:
        with self._lock:
            proposition = self._propositions.pop(proposition_id, None)
        if proposition is None:
            return {"executed": False, "reason": "proposition inconnue ou déjà utilisée"}
        if self._horloge() > proposition.expire_a:
            return {"executed": False, "reason": "proposition expirée"}
        if proposition.action != "omarchy_theme_set":
            return {"executed": False, "reason": f"action inconnue {proposition.action!r}"}
        resultat = dict(self._executer_theme(proposition.arguments["name"]))
        verdict = (resultat.get("mutation") or {}).get("verdict")
        if verdict == "require_human_validation":
            # Aegis veut sa propre validation, dans sa propre file : la
            # confirmation de cette carte n'en tient pas lieu. La proposition
            # reste donc réessayable jusqu'à expiration — une fois l'accord
            # donné dans Sécurité, le même clic trouve l'approbation et
            # Aegis la consomme.
            with self._lock:
                self._propositions[proposition.id] = proposition
            resultat["en_attente_aegis"] = True
        return resultat


_registre: Optional[RegistreDePropositions] = None


def registre() -> RegistreDePropositions:
    global _registre
    if _registre is None:
        _registre = RegistreDePropositions()
    return _registre
