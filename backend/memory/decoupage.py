"""Découpage d'un document selon sa structure (§9.3 Lot B, item 8).

Repris de `connectors/chunker.py` d'OpenJarvis (commit `52659ca`), adapté.
Remplace `semantic.chunk_text`, qui coupait tous les 512 mots quelle que
soit la forme du texte : un morceau commençait au milieu d'une phrase et
mêlait la fin d'une section au début de la suivante, si bien que son
vecteur décrivait deux sujets à moitié.

Ordre de découpe : titres → paragraphes → phrases → coupe forcée. Le
titre de section est gardé en métadonnée *et* en tête du morceau — un
paragraphe « Elle est portée à 95 % » ne dit pas de quoi il parle ; sous
« Marge d'admission », si.

**Double plafond, mots et caractères.** Le service d'embedding
(`hermes-os-embedding`, `-ub 2048`) refuse toute entrée de plus de 2 048
jetons, et un plafond en mots seul ne le garantit pas : une URL, un bloc
de code ou une table sans espace font 1 « mot » et des centaines de
jetons. `MAX_CARACTERES` tient sous ce plafond même à 2 caractères par
jeton (le français en fait ~3, mesuré pour le routage).

Écarts délibérés avec OpenJarvis :

- tous les niveaux de titre (`#` à `######`), pas seulement `##` ;
- aucun titre reconnu **dans un bloc de code** : un `# commentaire` bash
  y aurait ouvert une section ;
- les sections et paragraphes courts consécutifs sont regroupés jusqu'à
  la cible — OpenJarvis émet un morceau par paragraphe, soit un vecteur
  par puce de liste ;
- une liste ou une table se coupe entre ses éléments avant ses phrases ;
- le recouvrement ne traverse pas une frontière de section : la fin d'une
  section en tête de la suivante n'est que du bruit ;
- découpe en phrases qui reconnaît les majuscules accentuées et « ».
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

#: Change chaque fois que le découpage change de résultat : la
#: synchronisation incrémentale (`synchro.py`) ré-indexe alors les
#: documents découpés par l'ancienne version plutôt que de les croire à
#: jour sur la foi de leur contenu inchangé.
VERSION_DECOUPAGE = "structure-1"

MAX_MOTS = 400
MAX_CARACTERES = 3000
RECOUVREMENT_MOTS = 48

_TITRE = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
_CLOTURE = re.compile(r"^\s*(```|~~~)")
_FIN_DE_PHRASE = re.compile(r"(?<=[.!?…])\s+(?=[A-ZÀ-ÖØ-Þ«\"(\d])")
_ELEMENT = re.compile(r"^\s*(?:[-*+]\s|\d+[.)]\s|\|)")
_COUPE = re.compile(r"[.!?…](?:\s|$)")

#: Formats sans structure de titres : on découpe par paragraphes.
_FORMATS_MARKDOWN = {"markdown", "md", "note", "obsidian"}


@dataclass(frozen=True)
class Morceau:
    contenu: str
    index: int
    #: Chemin de titres, « Parent > Enfant » ; vide hors section.
    section: str = ""
    meta: dict = field(default_factory=dict)


def _mots(texte: str) -> int:
    return len(texte.split())


def _tient(texte: str, mots: int, caracteres: int) -> bool:
    return len(texte) <= caracteres and _mots(texte) <= mots


def _sections(texte: str) -> list[tuple[str, str]]:
    """`[(chemin de titres, corps)]`, dans l'ordre. Le préambule avant le
    premier titre a un chemin vide."""
    pile: list[tuple[int, str]] = []
    sections: list[tuple[str, list[str]]] = [("", [])]
    dans_code = False
    for ligne in texte.splitlines():
        if _CLOTURE.match(ligne):
            dans_code = not dans_code
        titre = None if dans_code else _TITRE.match(ligne)
        if titre:
            niveau = len(titre.group(1))
            while pile and pile[-1][0] >= niveau:
                pile.pop()
            pile.append((niveau, titre.group(2).strip()))
            sections.append((" > ".join(t for _, t in pile), []))
        else:
            sections[-1][1].append(ligne)
    return [(chemin, "\n".join(lignes).strip()) for chemin, lignes in sections
            if chemin or "\n".join(lignes).strip()]


def _paragraphes(corps: str) -> list[str]:
    return [p.strip() for p in re.split(r"\n\s*\n", corps) if p.strip()]


def _forcer(texte: str, mots: int, caracteres: int) -> list[str]:
    """Coupe un bloc trop grand : fin de phrase, sinon espace, sinon net."""
    reste = texte.strip()
    sortie: list[str] = []
    while reste:
        if _tient(reste, mots, caracteres):
            sortie.append(reste)
            break
        fin = min(caracteres, len(reste))
        while fin > 1 and _mots(reste[:fin]) > mots:
            fin = max(1, int(fin * 0.9))
        fenetre = reste[:fin]
        coupes = list(_COUPE.finditer(fenetre))
        if coupes and coupes[-1].end() > fin // 3:
            coupe = coupes[-1].end()
        else:
            espace = fenetre.rfind(" ", fin // 2)
            coupe = espace + 1 if espace > 0 else fin
        morceau = reste[:coupe].strip()
        if morceau:
            sortie.append(morceau)
        reste = reste[coupe:].strip()
    return sortie


def _elements(texte: str) -> list[str]:
    """Les éléments d'une liste ou les rangées d'une table — pas les
    lignes : un paragraphe replié à 80 colonnes a des lignes qui ne sont
    pas des unités, et y couper tomberait au milieu d'une phrase. Rend un
    seul élément quand le paragraphe n'est ni une liste ni une table."""
    elements: list[str] = []
    for ligne in texte.splitlines():
        if not ligne.strip():
            continue
        if _ELEMENT.match(ligne) or not elements:
            elements.append(ligne)
        else:
            elements[-1] += "\n" + ligne
    return elements if sum(bool(_ELEMENT.match(e)) for e in elements) >= 2 else [texte]


def _unites_de(texte: str, mots: int, caracteres: int, sep: str = "\n\n"
               ) -> list[tuple[str, str]]:
    """Paragraphe → lignes → phrases → coupe forcée : le premier niveau
    qui tient. Chaque unité porte le séparateur qui la liait à la
    précédente, pour la recoller telle quelle. Les lignes passent avant
    les phrases : une liste ou une table est un seul paragraphe sans une
    seule fin de phrase."""
    if _tient(texte, mots, caracteres):
        return [(texte, sep)]
    elements = _elements(texte)
    if len(elements) > 1:
        niveau, s_int = elements, "\n"
    else:
        niveau, s_int = [p.strip() for p in _FIN_DE_PHRASE.split(texte) if p.strip()], " "
        if len(niveau) < 2:
            return [(m, sep if i == 0 else " ")
                    for i, m in enumerate(_forcer(texte, mots, caracteres))]
    return [(u, sep if i == 0 and j == 0 else (s_u if j else s_int))
            for i, morceau in enumerate(niveau)
            for j, (u, s_u) in enumerate(_unites_de(morceau, mots, caracteres, s_int))]


def _decouper_corps(corps: str, mots: int, caracteres: int) -> list[tuple[str, bool]]:
    """Blocs d'une section trop grande pour tenir entière, chacun avec
    « commence au milieu d'un paragraphe » — seul cas où le recouvrement
    apporte quelque chose : entre deux paragraphes, la frontière est déjà
    une frontière de sens, et y recopier la fin du bloc précédent
    dupliquerait un paragraphe entier."""
    blocs: list[tuple[str, bool]] = []
    for paragraphe in _paragraphes(corps):
        for texte, sep in _unites_de(paragraphe, mots, caracteres):
            if blocs and _tient(f"{blocs[-1][0]}{sep}{texte}", mots, caracteres):
                blocs[-1] = (f"{blocs[-1][0]}{sep}{texte}", blocs[-1][1])
            else:
                blocs.append((texte, sep != "\n\n"))
    return blocs


def _queue(texte: str, mots: int) -> str:
    """Les derniers `mots` mots, bornés aussi en caractères : un « mot »
    peut être une URL de 300 caractères."""
    return " ".join(texte.split()[-mots:])[-mots * 8:]


def _prefixe_commun(chemins: list[str]) -> str:
    parties = [c.split(" > ") if c else [] for c in chemins]
    commun: list[str] = []
    for niveau in zip(*parties):
        if len(set(niveau)) != 1:
            break
        commun.append(niveau[0])
    return " > ".join(commun)


def _entete(chemin: str) -> str:
    # Borné : un chemin de titres pathologique ne doit pas manger le
    # budget du contenu. On coupe les parents, jamais le titre de la section
    # elle-même : la coupe par la fin l'effaçait (MODELES.md, 2026-12-23).
    if len(chemin) > 200:
        coupe = chemin[-199:]
        chemin = "…" + (coupe.partition(" > ")[2] or coupe)
    return f"{chemin}\n\n" if chemin else ""


def _assembler(groupe: list[tuple[str, str]], titre_en_tete: bool) -> tuple[str, str]:
    """Plusieurs petites sections dans un morceau : l'entête porte leur
    chemin commun, chaque section garde en ligne la partie du sien qui en
    diffère."""
    commun = _prefixe_commun([c for c, _ in groupe])
    parties = []
    for chemin, corps in groupe:
        reste = chemin[len(commun):].lstrip(" >") if commun else chemin
        parties.append(f"{reste}\n\n{corps}".strip() if reste else corps)
    contenu = "\n\n".join(p for p in parties if p)
    return commun, (_entete(commun) if titre_en_tete else "") + contenu


def decouper(
    texte: str,
    *,
    format: str | None = None,
    max_mots: int = MAX_MOTS,
    max_caracteres: int = MAX_CARACTERES,
    recouvrement: int = RECOUVREMENT_MOTS,
    titre_en_tete: bool = True,
) -> list[Morceau]:
    """Découpe `texte`. Aucun morceau rendu ne dépasse `max_mots` ni
    `max_caracteres`, titre et recouvrement compris.

    `format` : `markdown`/`note` suivent les titres ; tout autre format
    (texte extrait d'un PDF, d'un DOCX…) n'a pas de titres fiables et se
    découpe par paragraphes.

    Les sections courtes consécutives sont regroupées jusqu'à la moitié du
    plafond : mesuré sur les 32 documents du corpus de `/research`, la
    section médiane fait 35 mots — un morceau par section en faisait 613,
    dont des titres seuls de 19 caractères."""
    if not texte or not texte.strip():
        return []
    if (format or "markdown").lower() in _FORMATS_MARKDOWN:
        sections = _sections(texte)
    else:
        sections = [("", texte.strip())]
    cible_mots, cible_car = max(1, max_mots // 2), max(1, max_caracteres // 2)

    sorties: list[tuple[str, str]] = []   # (section, contenu)
    groupe: list[tuple[str, str]] = []

    def vider() -> None:
        if groupe:
            sorties.append(_assembler(groupe, titre_en_tete))
            groupe.clear()

    for chemin, corps in sections:
        if _tient(_assembler([*groupe, (chemin, corps)], titre_en_tete)[1],
                  cible_mots, cible_car):
            groupe.append((chemin, corps))
            continue
        vider()
        if _tient(_assembler([(chemin, corps)], titre_en_tete)[1], cible_mots, cible_car):
            groupe.append((chemin, corps))
            continue
        # Section plus grande que la cible : découpée seule, sous son
        # chemin complet, le budget laissant la place au titre et au
        # recouvrement pour que le plafond tienne sur le texte embarqué.
        entete = _entete(chemin) if titre_en_tete else ""
        budget_mots = max(1, max_mots - _mots(entete) - recouvrement)
        budget_car = max(1, max_caracteres - len(entete) - recouvrement * 8 - 1)
        blocs = _decouper_corps(corps, budget_mots, budget_car)
        for i, (bloc, suite) in enumerate(blocs):
            if suite and i and recouvrement:
                bloc = f"{_queue(blocs[i - 1][0], recouvrement)} {bloc}"
            sorties.append((chemin, f"{entete}{bloc}"))
    vider()
    return [Morceau(contenu, i, section) for i, (section, contenu) in enumerate(sorties)]


__all__ = ["MAX_CARACTERES", "MAX_MOTS", "Morceau", "RECOUVREMENT_MOTS",
           "VERSION_DECOUPAGE", "decouper"]
