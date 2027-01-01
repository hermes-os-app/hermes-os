"""Remplacer le code, et pouvoir le remettre (HOS-233).

## Ce qui manquait

HOS-232 sauvegardait l'**état** et le restaurait. Il ne touchait pas au
code : `mise_a_jour.py` n'écrivait rien hors de la racine d'état. Le
moteur n'était donc pas un moteur de mise à jour — c'était un filet.

Agent OS le dit sans détour dans son `UPDATE.md` : *« what an update DOES
replace: the app code itself (everything in the app folder) »*, avec une
sauvegarde datée de l'ancienne version à côté. C'est le patron, et il
est juste.

## Trois choses qu'Agent OS n'a pas à protéger, et Hermes si

**Le dépôt git.** Leur dossier d'application n'en est pas un. Ici, `.git`
porte l'historique, la branche, l'index et le travail non commité de
l'utilisateur. Il n'est **jamais** touché : ni sauvé, ni remplacé, ni
lu. Une mise à jour laisse donc `HEAD`, la branche et l'index
exactement où ils étaient — et l'utilisateur voit le changement comme un
diff, ce qui vaut mieux qu'un avertissement dans un fichier Markdown.

**Le `.env` de l'utilisateur.** Mesuré : `SettingsConfigDict(env_file=
".env")` le résout depuis le répertoire courant, donc **à la racine du
dépôt** — c'est-à-dire *dans* l'arbre que la mise à jour remplace. Un
remplacement naïf détruirait la clé API.

Il est donc **préservé en place** : ni copié, ni remplacé. Pas copié
parce qu'une sauvegarde de secret est un secret de plus, en clair, dans
un dossier que personne ne surveille. Pas remplacé parce qu'il est à
l'utilisateur.

**Les environnements installés.** `.venv` et `node_modules` pèsent des
gigaoctets et se reconstruisent. Les sauver ferait de chaque mise à jour
une copie de plusieurs minutes, donc une mise à jour qu'on ne lance pas.

## La règle

Ce qui est **remplacé** est sauvegardé. Ce qui est **préservé en place**
n'est ni sauvegardé ni remplacé. Il n'y a pas de troisième catégorie, et
c'est ce qui rend le retour arrière exact.
"""

from __future__ import annotations

import logging
import os
import shutil
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

logger = logging.getLogger("hermes_os.maj.code")

#: Où `remplacer()` met en scène et où il range l'ancien contenu le temps
#: d'une bascule. Sous l'installation elle-même — pas sous la racine
#: d'état — pour que la mise en scène et la cible partagent le même
#: système de fichiers : c'est ce qui rend `os.replace` atomique.
DOSSIER_STAGING = ".maj_staging"

#: Ce qu'une mise à jour ne touche **jamais**, même à l'intérieur d'une
#: racine qu'elle remplace. Ni sauvegardé, ni remplacé, ni lu.
#:
#: `.env` y figure pour une raison mesurée : c'est là que vit la clé
#: OpenRouter de l'utilisateur, et l'arbre de code est l'endroit où
#: `pydantic-settings` la cherche.
PRESERVE_EN_PLACE: frozenset[str] = frozenset({
    ".git", ".venv", "venv", "node_modules", ".env", ".env.local",
    "__pycache__", ".next", ".pytest_cache",
})

#: Où la version précédente est gardée. Sous la racine d'état, comme
#: Agent OS la garde « next to the app » : hors de ce qui est remplacé,
#: sinon la sauvegarde partirait avec l'ancienne version.
DOSSIER_CODE = "code_precedent"


class RemplacementImpossible(RuntimeError):
    """Dit, jamais avalé."""


@dataclass(frozen=True)
class SauvegardeCode:
    """L'ancienne version, et ce qu'elle contenait."""

    chemin: str
    prise_le: str
    racines: tuple[str, ...] = ()
    #: Ce qui a été laissé sur place, par nom. Rangé pour l'audit :
    #: un lecteur doit pouvoir vérifier qu'aucun secret n'a été copié.
    preserves: tuple[str, ...] = field(default_factory=tuple)


def _ignorer(dossier: str, noms: list[str]) -> set[str]:
    """Ce que `copytree` saute. La même liste des deux côtés.

    Une copie et un remplacement qui n'ignoreraient pas la même chose
    laisseraient un `.venv` de l'ancienne version dans la nouvelle — ou
    supprimeraient celui de l'utilisateur.
    """
    return {n for n in noms if n in PRESERVE_EN_PLACE}


def sauvegarder(installation: Path, racines: tuple[str, ...],
                destination: Path) -> SauvegardeCode:
    """Copier l'arbre de code, moins ce qui est préservé en place."""
    destination.mkdir(parents=True, exist_ok=True)
    copiees: list[str] = []
    preserves: set[str] = set()

    for nom in racines:
        source = installation / nom
        if not source.exists():
            continue
        for entree in source.rglob("*"):
            if entree.name in PRESERVE_EN_PLACE:
                preserves.add(entree.name)
        shutil.copytree(source, destination / nom, ignore=_ignorer,
                        dirs_exist_ok=True)
        copiees.append(nom)

    for nom in sorted(PRESERVE_EN_PLACE):
        if (installation / nom).exists():
            preserves.add(nom)

    return SauvegardeCode(
        chemin=str(destination),
        prise_le=datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ"),
        racines=tuple(copiees), preserves=tuple(sorted(preserves)))


def _confiner(racine: Path, nom: str) -> Path:
    """Résoudre `nom` sous `racine`, ou refuser.

    La même garde que `paquet._sous` (HOS-233), appliquée ici à
    l'installation cible plutôt qu'au paquet source : un remplacement ne
    doit jamais écrire hors de sa propre racine, même si `racines`
    portait un `..` par erreur en amont.
    """
    if not nom or nom.strip() in (".", "..", "/", "\\"):
        raise RemplacementImpossible(f"racine de remplacement invalide : {nom!r}")
    cible = (racine / nom).resolve()
    racine_resolue = racine.resolve()
    if cible != racine_resolue and racine_resolue not in cible.parents:
        raise RemplacementImpossible(
            f"la racine {nom!r} sort de l'installation — un remplacement "
            "n'écrit que chez lui")
    return cible


def _chemin_nouveau(installation: Path, nom: str) -> Path:
    return installation / DOSSIER_STAGING / f"{nom}.nouveau"


def _chemin_precedent(installation: Path, nom: str) -> Path:
    return installation / DOSSIER_STAGING / f"{nom}.precedent"


def _copier_preserves_imbriques(source: Path, destination: Path) -> None:
    """Reporter, dans une mise en scène neuve, ce qui doit survivre en
    profondeur — le miroir de `_vider`, en construction plutôt qu'en
    destruction.

    `remplacer()` ne copie plus le paquet directement dans l'arbre actif :
    il le copie dans une mise en scène séparée, que `_ignorer` a déjà
    privée de tout `node_modules` ou `__pycache__` que le paquet porterait
    par erreur. Sans ce report, un `node_modules` ou un `.venv` niché sous
    une racine — pas à sa racine, où `PRESERVE_EN_PLACE` le protège déjà
    par construction — disparaîtrait à la bascule.
    """
    if not source.is_dir():
        return
    for entree in source.iterdir():
        if entree.name in PRESERVE_EN_PLACE:
            cible = destination / entree.name
            if cible.exists():
                continue
            destination.mkdir(parents=True, exist_ok=True)
            if entree.is_dir():
                shutil.copytree(entree, cible)
            else:
                shutil.copy2(entree, cible)
        elif entree.is_dir():
            _copier_preserves_imbriques(entree, destination / entree.name)


def _reprendre_apres_interruption(installation: Path, nom: str) -> None:
    """Se remettre d'aplomb avant de commencer, si un remplacement
    précédent a été interrompu en cours de bascule.

    Trois traces possibles, jamais plus d'une à la fois puisque le moteur
    n'exécute qu'un remplacement à la fois :

    - `{nom}.precedent` existe et `{nom}` n'existe plus : la bascule a été
      interrompue entre les deux renommages. L'installation active ne
      doit jamais rester absente — on remet l'ancien en place.
    - `{nom}.precedent` existe et `{nom}` existe aussi : la bascule a
      réussi mais le nettoyage a été interrompu. Il ne reste qu'à jeter
      le résidu.
    - `{nom}.nouveau` existe : une mise en scène abandonnée, jamais
      activée. Jetée sans condition — elle n'a jamais rien remplacé.
    """
    precedent = _chemin_precedent(installation, nom)
    cible = installation / nom
    if precedent.exists():
        if not cible.exists():
            os.replace(precedent, cible)
            logger.warning(
                "remplacement de %r repris après interruption : "
                "l'ancienne version a été restaurée", nom)
        else:
            shutil.rmtree(precedent, ignore_errors=True)

    nouveau = _chemin_nouveau(installation, nom)
    if nouveau.exists():
        shutil.rmtree(nouveau, ignore_errors=True)


def remplacer(installation: Path, paquet: Path,
              racines: tuple[str, ...]) -> list[str]:
    """Installer les racines du paquet à la place des existantes,
    racine par racine, sans jamais laisser l'arbre actif à moitié détruit.

    Pour chaque racine : mise en scène dans un répertoire temporaire
    (`{nom}.nouveau`), validation, puis bascule par deux renommages —
    `cible → {nom}.precedent`, `{nom}.nouveau → cible`. Un renommage sur
    un même système de fichiers est une opération unique du noyau : il
    n'y a pas de fenêtre où l'arbre actif est à moitié copié, seulement
    l'instant, négligeable, entre les deux renommages. C'est la même
    règle que `MiseAJour.restaurer` applique à l'état depuis HOS-232 —
    ne jamais écraser, toujours retirer puis remettre — appliquée ici
    avec des primitives qui ne laissent rien de partiel sur le disque.

    L'ancien contenu reste sur place sous `{nom}.precedent` jusqu'à la
    bascule suivante réussie : une interruption entre les deux
    renommages ne perd donc jamais l'installation active, et
    `_reprendre_apres_interruption` la retrouve au prochain appel.
    """
    remplacees: list[str] = []
    for nom in racines:
        source = _confiner(paquet, nom)
        if not source.is_dir():
            raise RemplacementImpossible(
                f"le paquet ne contient pas {nom!r} — un remplacement "
                "partiel laisserait un arbre incohérent")
        cible = _confiner(installation, nom)

        _reprendre_apres_interruption(installation, nom)

        nouveau = _chemin_nouveau(installation, nom)
        nouveau.parent.mkdir(parents=True, exist_ok=True)
        try:
            shutil.copytree(source, nouveau, ignore=_ignorer)
            _copier_preserves_imbriques(cible, nouveau)

            if not any(nouveau.iterdir()):
                raise RemplacementImpossible(
                    f"mise en scène vide pour {nom!r} — un remplacement "
                    "vide laisserait un arbre incohérent, refusé avant "
                    "toute bascule")

            precedent = _chemin_precedent(installation, nom)
            if cible.exists():
                os.replace(cible, precedent)
            os.replace(nouveau, cible)
        finally:
            # Que la bascule ait réussi ou non, la mise en scène ne doit
            # jamais survivre à cet appel : `os.replace(nouveau, cible)`
            # la vide déjà en cas de succès (elle n'existe plus sous ce
            # nom), et un échec avant la bascule la laisse orpheline.
            if nouveau.exists():
                shutil.rmtree(nouveau, ignore_errors=True)

        precedent = _chemin_precedent(installation, nom)
        if precedent.exists():
            shutil.rmtree(precedent, ignore_errors=True)
        remplacees.append(nom)
    return remplacees


def restaurer(installation: Path, sauvegarde: SauvegardeCode) -> list[str]:
    """Remettre l'ancienne version.

    Restaure **ce qui a été sauvé** — la liste voyage avec la sauvegarde,
    comme celle de l'état (HOS-232). Une version qui aurait ajouté une
    racine ne doit pas prétendre la restaurer depuis une copie qui ne la
    contient pas.
    """
    source_racine = Path(sauvegarde.chemin)
    if not source_racine.is_dir():
        raise RemplacementImpossible(
            f"sauvegarde de code introuvable : {sauvegarde.chemin}")

    rendues: list[str] = []
    for nom in sauvegarde.racines:
        source = source_racine / nom
        if not source.is_dir():
            continue
        cible = installation / nom
        _vider(cible)
        shutil.copytree(source, cible, ignore=_ignorer, dirs_exist_ok=True)
        rendues.append(nom)
    return rendues


def _vider(cible: Path) -> None:
    """Retirer une racine sans toucher à ce qui est préservé en place.

    `shutil.rmtree` emporterait le `.venv` et le `.env` qui vivent
    dessous. Ici on descend d'un niveau et on saute ce qui est protégé.
    """
    if not cible.exists():
        return
    if cible.name in PRESERVE_EN_PLACE:
        return
    for entree in cible.iterdir():
        if entree.name in PRESERVE_EN_PLACE:
            continue
        if entree.is_dir():
            _vider(entree)
            try:
                entree.rmdir()
            except OSError:
                # Reste quelque chose de préservé dessous : c'est le
                # comportement voulu, on laisse le dossier.
                logger.debug("dossier conservé (contenu préservé) : %s", entree)
        else:
            entree.unlink(missing_ok=True)


__all__ = ["DOSSIER_CODE", "DOSSIER_STAGING", "PRESERVE_EN_PLACE",
           "RemplacementImpossible", "SauvegardeCode", "remplacer",
           "restaurer", "sauvegarder"]
