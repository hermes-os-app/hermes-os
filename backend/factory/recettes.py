"""Les recettes de la Factory v2 : un type de travail, ses contrôles, ses revues.

Refonte du 2026-10-30 (validée par l'opérateur, page `.archify/explainer-factory-v2-*`). Cinq essais de Carnet n'ont
pas abouti, et le parcours unique y comptait : treize rôles pour tout travail, jusqu'à six revues sur trois modèles
pour un script. Une recette dit, pour un type de travail, **ce qui décide** (le contrôle déterministe) et **qui relit**
(la grille de revues). Les revues restent soumises à leur applicabilité (`revues.applicabilite`, sur les chemins
réellement modifiés) : la grille ne fait que borner ce qui peut l'être.

Le classement est déterministe, sur le texte de la demande : aucun modèle n'est appelé pour choisir une recette, et
une demande qu'on ne sait pas classer retombe sur la plus prudente (`correction`).
"""
from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Recette:
    id: str
    libelle: str
    #: Ce qui décide, dit au constructeur et affiché : jamais un verdict de modèle.
    controle: str
    #: Les revues que cette recette peut demander ; les autres sont « hors de la grille ».
    revues: tuple[str, ...]

    def en_dict(self) -> dict:
        return {"id": self.id, "libelle": self.libelle, "controle": self.controle, "revues": list(self.revues)}


RECETTES: dict[str, Recette] = {r.id: r for r in (
    Recette("application_web", "Application web (API + interface)",
            "les tests du projet (pytest ou npm test) passent dans l'atelier, et l'interface se charge sans erreur",
            ("CODE_REVIEW", "SECURITY_REVIEW", "UI_REVIEW")),
    Recette("script", "Script, API ou outil en ligne de commande",
            "les tests du projet passent dans l'atelier et l'outil s'exécute réellement",
            ("CODE_REVIEW", "SECURITY_REVIEW")),
    Recette("site_statique", "Site statique",
            "la page se charge sans erreur, sans débordement ni image manquante, à 1440 et 390 px",
            ("UI_REVIEW", "CODE_REVIEW")),
    Recette("application_android", "Application Android",
            "l'APK se construit et se lance",
            ("CODE_REVIEW", "UI_REVIEW")),
    Recette("correction", "Correction dans un dépôt existant",
            "les tests du dépôt passent avant et après le changement",
            ("CODE_REVIEW", "SECURITY_REVIEW")),
)}

#: Les recettes où « fini » se prouve par des tests exécutables. Un site se juge au rendu mesuré, un APK à sa construction.
A_TESTS = ("application_web", "script", "correction")

_ANDROID = re.compile(r"\b(apk|android|kotlin|jetpack\s+compose|gradle)\b", re.I)
_WEB_APP = re.compile(
    r"\b(api|backend|back[\s-]?end|fastapi|django|flask|express|serveur|base\s+de\s+donn[ée]es|sqlite|postgres(?:ql)?|"
    r"authentification|jwt|application\s+web|web\s*app|full[\s-]?stack)\b", re.I)
#: « Script », « CLI » disent la nature du livrable ; « outil », « module » peuvent décrire un site (« un outil en ligne »).
#: « script.js » est un fichier de site, pas un script : le premier site de la v2 (fact_c5a695a26a90, 2026-10-30) a été
#: classé « script en ligne de commande » et a perdu ses revues d'interface et d'expérience.
_SCRIPT = re.compile(r"\b(script(?!\.\w)|cli|ligne\s+de\s+commande)\b", re.I)
_SCRIPT_FAIBLE = re.compile(r"\b(outil|biblioth[èe]que|module|package|convertisseur)\b", re.I)
#: Avant les mots faibles : « corriger le module stock » classait m6 en script, et la correction perdait sa recette (2026-11-06).
_CORRECTION = re.compile(r"\b(corrige[rz]?|r[ée]pare[rz]?|bugs?|bogues?|r[ée]gression|tests?\s+rouges?)\b", re.I)
_SITE = re.compile(r"\b(site|vitrine|landing|page\s+web|page\s+d['’]accueil|portfolio|html)\b", re.I)


def est_une_correction(texte: str) -> bool:
    return bool(_CORRECTION.search(texte or ""))


_HORS_PERIMETRE = re.compile(r"^\W*hors[ -]p[ée]rim[èe]tre\b.*?(?=^\W*(?:\*\*|#)|\n\s*\n|\Z)", re.I | re.M | re.S)


def sans_hors_perimetre(demande: str) -> str:
    """La demande sans sa rubrique « Hors périmètre » : « pas de base de données » y nommait une base de données, et une page se classait
    en application web, avec toutes ses revues (demandes réécrites, 2026-12-30)."""
    return _HORS_PERIMETRE.sub("", demande or "")


def classer(titre: str, demande: str) -> Recette:
    """La recette d'une demande. L'ordre compte : un APK peut avoir une API, une application web a une interface,
    un site peut mentionner un « outil » — on garde la plus exigeante qui s'applique."""
    texte = f"{titre or ''}\n{sans_hors_perimetre(demande)}"
    if _ANDROID.search(texte):
        return RECETTES["application_android"]
    if _WEB_APP.search(texte):
        # Une API seule, sans interface, se relit comme un script ; avec une interface, comme une application web.
        return RECETTES["application_web"] if _interface(texte) else RECETTES["script"]
    if _SCRIPT.search(texte):
        return RECETTES["script"]
    if _SITE.search(texte):
        return RECETTES["site_statique"]
    if _CORRECTION.search(texte):
        return RECETTES["correction"]
    if _SCRIPT_FAIBLE.search(texte):
        return RECETTES["script"]
    return RECETTES["correction"]


_INTERFACE = re.compile(r"\b(front[\s-]?end|interface|html|css|page|écran|ecran|ui|navigateur|web)\b", re.I)


def _interface(texte: str) -> bool:
    return bool(_INTERFACE.search(texte))


def grille(recette: Recette, roles_requis: list[str]) -> tuple[list[str], list[str]]:
    """Sépare les revues que l'applicabilité demande entre celles de la grille et celles qui en sortent.
    Rend `(gardees, hors_grille)`. Une grille qui ne garde rien d'applicable retombe sur CODE_REVIEW si elle
    était requise : un travail qui a modifié du code est toujours relu."""
    gardees = [r for r in roles_requis if r in recette.revues]
    if not gardees and "CODE_REVIEW" in roles_requis:
        gardees = ["CODE_REVIEW"]
    return gardees, [r for r in roles_requis if r not in gardees]
