r"""Les competences de Hermes Agent, lues par Hermes OS (HOS-153).

## Ce qui manquait

L'agent porte 81 `SKILL.md` repartis en quinze domaines, sous
`%LOCALAPPDATA%\hermes\hermes-agent\skills`. Hermes OS n'en connaissait
**aucune** : aucune ligne du depot ne citait ce dossier. L'agent pouvait les
lister lui-meme — `skills_list` fait partie de son toolset ACP, mesure du
2026-08-23 : 30 outils dont les trois de competences — mais un modele
n'appelle pas un outil dont rien ne lui rappelle l'existence.

C'est la meme asymetrie que pour les outils, resolue au meme endroit : le
systeme d'exploitation connait ce que porte son cerveau, et le lui rappelle
au bon moment.

## Ce que ce module ne fait pas

Il ne charge pas le contenu des competences et ne le sert pas au modele. Le
corps d'un `SKILL.md` appartient a l'agent, qui sait le charger a la demande
par `skill_view` — le dupliquer ici creerait deux verites pour un meme
fichier, et celle de Hermes OS vieillirait.

Il ne lit que l'en-tete : un nom, une description, un domaine. De quoi
**nommer** ce qui existe. Le reste est le travail de l'agent.
"""
from __future__ import annotations

import logging
import os
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Optional

logger = logging.getLogger("hermes_os.skills")

#: Le nom que les `SKILL.md` emploient dans `platforms:` — `linux`, `macos`,
#: `windows`. `sys.platform` rend `win32`/`darwin` : la table traduit plutot
#: que de laisser une comparaison silencieusement fausse.
_PLATEFORME = {"win32": "windows", "darwin": "macos"}.get(
    sys.platform, "linux")

def _foyer_par_defaut() -> Path:
    """Le foyer de l'agent, resolu comme `hermes_constants.get_hermes_home()`
    le fait : `HERMES_HOME` d'abord, sinon le defaut de plateforme.

    Le lire ici plutot que de coder un chemin en dur evite que Hermes OS
    regarde un profil pendant que l'agent en sert un autre.

    Le defaut de plateforme etait `%LOCALAPPDATA%` seul (HOS-138, meme
    famille de bogue que `prerequis_harnais.py`) : vide sous Linux/macOS,
    ca resolvait vers le chemin relatif `Path("hermes")` au lieu de
    `~/.hermes`, et les 81 SKILL.md de l'agent n'ont jamais ete lus sur
    cette machine Omarchy. Meme correction que `hermes_agent_acp._racine_agent`.
    """
    foyer = os.environ.get("HERMES_HOME", "").strip()
    if foyer:
        return Path(foyer)
    if sys.platform == "win32":
        return Path(os.environ.get("LOCALAPPDATA", "")) / "hermes"
    return Path.home() / ".hermes"


#: La racine des competences.
#:
#: **Elle pointait un segment trop loin** : `hermes/hermes-agent/skills`, les
#: competences livrees avec le *depot* de l'agent, alors que le runtime
#: resout `hermes/skills`, le dossier **actif**. Mesure du 2026-09-09 :
#: soixante noms d'un cote, soixante-cinq de l'autre, et **quarante seulement
#: en commun**. Hermes OS montrait donc vingt competences que le cerveau ne
#: sert pas — `imessage`, `findmy`, `apple-notes` a un agent Windows — et en
#: taisait vingt-cinq qu'il sert.
_RACINE_DEFAUT = _foyer_par_defaut()


@dataclass(frozen=True)
class Competence:
    """Ce qu'on retient d'un `SKILL.md` : de quoi le nommer, pas le servir."""

    nom: str
    description: str
    domaine: str

    def ligne(self) -> str:
        return f"{self.nom} — {self.description}" if self.description else self.nom


def racine_des_competences(racine_agent: Optional[str] = None) -> Path:
    base = Path(racine_agent) if racine_agent else _RACINE_DEFAUT
    return base / "skills"


def _entete(source: str) -> dict:
    """Le frontmatter YAML, lu sans dependre d'un parseur YAML.

    Volontairement primitif : on ne cherche que `name:` et `description:` au
    premier niveau. Un `SKILL.md` mal forme doit rendre une competence
    incomplete, jamais faire echouer la lecture des quatre-vingts autres.
    """
    if not source.startswith("---"):
        return {}
    fin = source.find("\n---", 3)
    if fin < 0:
        return {}
    champs: dict[str, str] = {}
    lignes = source[3:fin].splitlines()
    for i, ligne in enumerate(lignes):
        if not ligne or ligne.startswith((" ", "\t", "#")):
            continue  # imbrique, commentaire : hors de ce qu'on lit
        cle, sep, valeur = ligne.partition(":")
        if not sep:
            continue
        cle = cle.strip()
        if cle not in ("name", "description", "platforms"):
            continue
        valeur = valeur.strip()
        if valeur in (">", "|", ">-", "|-", ">+", "|+"):
            # Scalaire en bloc : le texte est sur les lignes indentées qui
            # suivent. Lu littéralement, `description: >` affichait « > »
            # pour diagnose-crash et omarchy (tour des vues, 2026-09-28).
            suite = []
            for l in lignes[i + 1:]:
                if l and not l.startswith((" ", "\t")):
                    break
                suite.append(l.strip())
            joint = "\n" if valeur.startswith("|") else " "
            champs[cle] = joint.join(x for x in suite if x).strip()
        else:
            champs[cle] = valeur.strip('"').strip("'")
    return champs


def _servie_ici(champs: dict) -> bool:
    """`platforms: [macos]` sur Windows veut dire : l'agent ne la sert pas.

    Ce n'est pas reimplementer la resolution du runtime — c'est **lire un
    champ que le fichier declare**. Sans lui, la liste annoncait `imessage`,
    `findmy` et `apple-notes` a un agent Windows qui ne les chargera jamais.

    Une competence sans `platforms:` est servie partout ; l'absence de
    declaration n'est pas une exclusion.
    """
    brut = champs.get("platforms", "").strip()
    fin = brut.rfind("]")
    if not brut.startswith("[") or fin < 0:
        return True  # absente, ou sur plusieurs lignes : on n'exclut pas
    plateformes = {p.strip().strip('"').strip("'").lower()
                   for p in brut[1:fin].split(",")}
    plateformes.discard("")
    return _PLATEFORME in plateformes if plateformes else True


def _fichiers_skill_md(base: Path) -> list[Path]:
    """Comme `base.rglob("SKILL.md")`, mais qui traverse les dossiers de
    competences poses en lien symbolique.

    `omarchy` en est un : `~/.hermes/skills/omarchy` pointe vers
    `/usr/share/omarchy/default/agents/skills/omarchy`. `Path.rglob` sous
    `**` n'entre pas dans un dossier symlinke — comportement delibere de
    `glob`, pas un bogue de Python — si bien que cette competence etait
    lue, valide, jamais renvoyee : mesure le 2026-09-19, cinquante-huit
    `SKILL.md` trouves, `omarchy` absent malgre un fichier present et
    lisible a l'interieur. La marche manuelle ci-dessous suit les liens et
    se protege d'une boucle par le chemin reel deja visite.
    """
    trouvees: list[Path] = []
    vus: set[str] = set()

    def _marcher(dossier: Path) -> None:
        try:
            reel = str(dossier.resolve())
        except OSError:
            return
        if reel in vus:
            return
        vus.add(reel)
        try:
            entrees = sorted(dossier.iterdir())
        except OSError:
            return
        for entree in entrees:
            if entree.is_dir():
                _marcher(entree)
            elif entree.name == "SKILL.md":
                trouvees.append(entree)

    _marcher(base)
    return sorted(trouvees)


def lire(racine_agent: Optional[str] = None) -> list[Competence]:
    """Toutes les competences que porte l'agent, triees par domaine.

    Une lecture disque a chaque appel, et c'est delibere : l'agent peut
    creer une competence en cours de campagne (`skill_manage`), et un cache
    ferait mentir la liste au moment exact ou elle devient interessante.
    Mesure du 2026-08-23 : 81 fichiers en 35 ms a chaud, 1,1 s au premier
    appel — le cache disque de Windows fait la difference, pas le code.
    A l'echelle d'une section de mission, les deux sont negligeables.
    """
    base = racine_des_competences(racine_agent)
    if not base.is_dir():
        logger.debug("aucun dossier de competences sous %s", base)
        return []

    trouvees: list[Competence] = []
    for fichier in _fichiers_skill_md(base):
        try:
            source = fichier.read_text(encoding="utf-8", errors="replace")
        except OSError:
            logger.debug("competence illisible : %s", fichier, exc_info=True)
            continue
        champs = _entete(source)
        if not _servie_ici(champs):
            continue
        relatif = fichier.relative_to(base).parts
        trouvees.append(Competence(
            nom=champs.get("name") or fichier.parent.name,
            description=champs.get("description", ""),
            # Le domaine est le premier dossier ; une competence posee a plat
            # n'en a pas, et « (racine) » le dit plutot que de l'inventer.
            domaine=relatif[0] if len(relatif) > 1 else "(racine)",
        ))
    return trouvees


def par_domaine(competences: Optional[Iterable[Competence]] = None,
                racine_agent: Optional[str] = None) -> dict[str, list[Competence]]:
    groupes: dict[str, list[Competence]] = {}
    for c in (competences if competences is not None else lire(racine_agent)):
        groupes.setdefault(c.domaine, []).append(c)
    return groupes


def rappel_pour_brief(racine_agent: Optional[str] = None,
                      plafond: int = 15) -> str:
    """Ce qu'on glisse dans un brief de section, ou "" s'il n'y a rien.

    Nomme les **domaines**, pas les 81 competences : une liste de quatre-
    vingts lignes dans un brief coute du contexte a chaque section et se
    fait ignorer. Nommer les domaines et rappeler l'outil qui les ouvre
    suffit a ce qu'un modele aille chercher, ce qu'il ne fait jamais de
    lui-meme.
    """
    competences = lire(racine_agent)
    # Item 14 (§9.3 Lot C) : ce rappel est le seul endroit où Hermes OS
    # PROPOSE une compétence à l'agent. Une compétence dont le disque
    # contredit sa référence — signature de l'opérateur ou empreinte de
    # l'agent — n'y est plus comptée, et y est nommée comme à ne pas
    # charger : la retirer sans un mot laisserait l'agent la trouver quand
    # même par `skills_list`, sans savoir pourquoi elle est suspecte.
    # Seulement pour la racine par défaut : la vérification lit les
    # magasins de l'agent et les signatures de CE foyer.
    avertissement = ""
    if racine_agent is None and competences:
        try:
            from backend.skills import security

            ecartees = security.a_ecarter(competences)
        except Exception:  # noqa: BLE001
            # Une vérification qui plante ne doit pas se taire en
            # proposant tout : elle le dit dans le brief.
            logger.warning("verification de confiance des Skills impossible",
                           exc_info=True)
            ecartees = {}
            avertissement = ("\nATTENTION : l'integrite des competences n'a "
                             "pas pu etre verifiee pour ce brief.")
        if ecartees:
            competences = [c for c in competences if c.nom not in ecartees]
            avertissement = security.avertissement_pour_brief(ecartees)
        # §9.3 Lot D item 24 : le SKILL.md importé garde les noms d'outils
        # de son auteur (Hermes OS n'écrit pas chez l'agent) ; la table de
        # traduction lui est donc dite ici, seulement pour ce qui reste
        # proposé.
        try:
            from backend.skills import importer

            avertissement = importer.rappel_pour_brief(
                {c.nom for c in competences}) + avertissement
        except Exception:  # noqa: BLE001 - une aide, pas une garde
            logger.debug("rappel des imports impossible", exc_info=True)
    groupes = par_domaine(competences)
    if not groupes:
        return avertissement
    domaines = sorted(groupes)[:plafond]
    detail = ", ".join(f"{d} ({len(groupes[d])})" for d in domaines)
    return (
        f"\n\nCOMPETENCES DISPONIBLES — tu portes "
        f"{sum(len(v) for v in groupes.values())} competences deja ecrites, "
        f"reparties en : {detail}.\n"
        # « Avant d'improviser une methode » valait pour tout : a « combien font 17 fois 23 ? », un petit modele a ouvert
        # les competences une a une pendant 297 s (essai de tous les modeles, 2026-12-24).
        f"Question simple, calcul ou conversation : reponds directement, sans "
        f"en ouvrir aucune. Pour un travail qui demande une methode, appelle "
        f"`skills_list` puis `skill_view` sur la seule qui correspond. Si la tache que tu viens de "
        f"mener n'en avait aucune et meriterait d'en devenir une, propose-la "
        f"avec `skill_manage` — la proposition remonte a l'operateur."
        f"{avertissement}"
    )
