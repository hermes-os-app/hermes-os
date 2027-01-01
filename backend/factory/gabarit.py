"""La profondeur d'un travail : proportionnée à la demande, pas la même pour tous.

Banc du 2026-11-06 (`experiments/banc-factory`) : écrire une ligne dans `VERSION.txt` a coûté 18 min et sept rôles, et s'est
terminé en attente d'un accord humain. Le nombre de critères, seul signal jusqu'ici (`parcours_court_max_criteres`), ne dit
rien : le spécifieur en écrit cinq pour une ligne. Classement déterministe, sur le texte, comme les recettes ; une demande
qu'on ne sait pas classer garde le parcours complet, le plus prudent.

- `micro` : du texte inerte nommé par la demande. Ni spécification, ni plan, ni revue : le constructeur écrit, le disque juge.
- `petit` : un livrable de code d'un seul tenant. Spécification et tests, pas de planification.
- `standard` : le parcours complet.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from backend.factory import consignes
from backend.factory.recettes import Recette, est_une_correction, sans_hors_perimetre

_FICHIER_INERTE = re.compile(r"[\w./-]+\.(txt|md|rst)\b", re.I)
_FICHIER_CODE = re.compile(r"[\w./-]+\.(py|js|ts|tsx|jsx|mjs|html|css|sh|sql|json|ya?ml|toml|kt|java|go|rs)\b", re.I)
_CODE = re.compile(r"\b(script|fonction|classe|code|bug|api|test|tests|application|programme|site|page|module)\b", re.I)
#: Plusieurs couches qui se construisent séparément : le découpage rapporte plus qu'il ne coûte.
_COUCHES = re.compile(
    r"\b(api|backend|back[\s-]?end|front[\s-]?end|interface|base\s+de\s+donn[ée]es|sqlite|postgres(?:ql)?|authentification|jwt|"
    r"routes?|migration|docker|microservices?)\b", re.I)
MICRO_MAX = 400
PETIT_MAX = 2_500


@dataclass(frozen=True)
class Gabarit:
    id: str
    libelle: str
    #: Le travail ne passe ni par le spécifieur, ni par une revue tant qu'il ne touche que du texte inerte.
    direct: bool = False
    #: Une seule tâche de construction, sans MISSION_PLANNING.
    sans_plan: bool = False

    def en_dict(self) -> dict:
        return {"id": self.id, "libelle": self.libelle, "direct": self.direct, "sans_plan": self.sans_plan}


MICRO = Gabarit("micro", "Texte inerte nommé par la demande", direct=True, sans_plan=True)
PETIT = Gabarit("petit", "Un livrable d'un seul tenant", sans_plan=True)
#: Choisi par l'opérateur, jamais deviné : la demande tient lieu de spécification, un constructeur, les tests du projet, une revue.
RAPIDE = Gabarit("rapide", "Petite retouche, à la demande de l'opérateur", direct=True, sans_plan=True)
#: Choisi par l'opérateur : cadrer (besoin et tests, un seul modèle, une seule session), construire d'un trait, une relecture. Sur les
#: 29 travaux réussis de novembre et décembre 2026, la construction ne prenait que 26 % du temps ; audit des preuves et revue de
#: sécurité n'avaient jamais rien signalé (8 et 15 avis). Comparé au complet sur neuf essais le 2026-12-31 (mêmes
#: notes, 40 % de temps en moins) : c'est le défaut de la commande, le complet reste au choix.
COURT = Gabarit("court", "Parcours court : cadrer, construire, une relecture", sans_plan=True)
STANDARD = Gabarit("standard", "Parcours complet")

#: Ce que l'Arsenal et la commande annoncent du parcours court. Les deux derniers dépendent du travail : des écrans, du code sensible.
ROLES_DU_COURT = {"SPEC_WRITER": "toujours", "TEST_DESIGNER": "toujours", "FACTORY_BUILDER": "toujours", "CODE_REVIEW": "toujours",
                  "TARGETED_REPAIR": "si besoin", "UI_REVIEW": "si besoin", "SECURITY_REVIEW": "si besoin"}


def classer(titre: str, demande: str, recette: Recette) -> Gabarit:
    demande = sans_hors_perimetre(demande)
    texte = f"{titre or ''}\n{demande}"
    if (len(demande or "") <= MICRO_MAX and _FICHIER_INERTE.search(texte) and not _FICHIER_CODE.search(texte)
            and not _CODE.search(texte) and not consignes.est_visuel(titre, demande)):
        return MICRO
    corrige = recette.id == "correction" and est_une_correction(texte)
    if corrige or (recette.id in ("script", "correction") and not _COUCHES.search(texte) and len(demande or "") <= PETIT_MAX):
        # Une correction se comprend d'un seul regard, même listée en quatre bugs : m6 du 2026-11-06, découpée par le planificateur,
        # a enchaîné quatre fois constructeur, arbitrage et réparation, sept bascules, 90 min, pour trois petits fichiers.
        return PETIT
    return STANDARD


def specification_directe(titre: str, demande: str) -> tuple[str, list[str]]:
    """La demande tient lieu de spécification : un modèle ne ferait que la paraphraser."""
    critere = " ".join((demande or "").split())
    return f"# {titre}\n## Exigences\n1. {demande.strip()}\n## Critères d'acceptation\n- {critere}\n", [critere]
