"""Le briefing dit par la voix du Studio (Drama 3), demandé le 2026-12-25 : « une voix de meilleure qualité ».

Drama 3 prend presque toute la carte et calcule deux fois plus lentement qu'il ne parle (54 s dites en 107 s). Il n'a
donc sa place ni dans une conversation ni sous le bail du modèle qui rédige : le briefing l'appelle une fois le texte
écrit et la carte rendue. Tout échec rend la main à la voix locale, un briefing ne se perd pas pour une voix.

Trois prises par phrase, comme pour une voix off, feraient cinquante minutes. Ici une seule prise, réécoutée par Whisper
sur le processeur, et seules les phrases mal dites sont rejouées avec d'autres graines.
"""
from __future__ import annotations

import logging
import re
import tempfile
import wave
from difflib import SequenceMatcher
from functools import partial
from pathlib import Path
from typing import Any, Callable, Optional

from backend.studio import drama3
from backend.voice import nombres

logger = logging.getLogger("hermes_os.services.voix_du_briefing")

#: Sous le plafond de Drama 3 (120) : une réplique qui en approche se met à répéter des phrases.
SYLLABES = 90
PAUSE_PHRASE_S, PAUSE_PARAGRAPHE_S = 0.25, 0.7
#: Part des mots que Whisper doit réentendre. Pas « tous », comme pour une voix off : il écrit les noms anglais à sa
#: façon, et une phrase juste qui en porte trois serait rejouée pour rien.
RESSEMBLANCE_MINI = 0.8
GRAINE, REPRISES = 11, (12, 13)


def _syllabes(texte: str) -> int:
    from backend.studio.narration import _syllabes as compter

    return compter(texte)


def _couper(phrase: str) -> list[str]:
    """Une phrase trop longue, coupée à ses virgules, et à défaut entre deux mots."""
    if _syllabes(phrase) <= SYLLABES:
        return [phrase]
    morceaux = re.split(r"(?<=[,;:]) ", phrase)
    if len(morceaux) == 1:
        morceaux = phrase.split(" ")
        if len(morceaux) == 1:
            return [phrase]
    return [m for bloc in _grouper(morceaux) for m in (_couper(bloc) if bloc != phrase else [bloc])]


def _grouper(morceaux: list[str]) -> list[str]:
    groupes = [""]
    for m in morceaux:
        essai = f"{groupes[-1]} {m}".strip()
        if groupes[-1] and _syllabes(essai) > SYLLABES:
            groupes.append(m)
        else:
            groupes[-1] = essai
    return [g for g in groupes if g]


def repliques(texte: str) -> list[tuple[str, float]]:
    """Le texte en répliques dicibles, chacune avec le silence qui la suit."""
    sortie: list[tuple[str, float]] = []
    for paragraphe in re.split(r"\n\s*\n", texte):
        # Les crochets sont des consignes de jeu pour Drama 3 : un « [Resolved] » lu sur une page ne doit pas en devenir une.
        propre = re.sub(r"\s+", " ", re.sub(r"[\[\]]", " ", paragraphe)).strip()
        if not propre:
            continue
        phrases = [m for p in re.split(r"(?<=[.!?…]) ", propre) for m in _couper(p)]
        blocs = _grouper(phrases)
        sortie += [(b, PAUSE_PHRASE_S) for b in blocs[:-1]] + [(blocs[-1], PAUSE_PARAGRAPHE_S)]
    return sortie


def ressemblance(texte: str, entendu: str, langue: str = "fr") -> float:
    """La part du texte réentendue. Whisper écrit « 27 » ce que la voix a lu « vingt-sept » : les deux passent en lettres."""
    from backend.studio.narration import _sonne

    return SequenceMatcher(None, _sonne(nombres.normaliser(texte, langue)),
                           _sonne(nombres.normaliser(entendu, langue)), autojunk=False).ratio()


def _assembler(prises: list[tuple[str, float]], sortie: Path) -> None:
    with wave.open(str(sortie), "wb") as s:
        for i, (chemin, pause) in enumerate(prises):
            with wave.open(chemin, "rb") as e:
                if i == 0:
                    s.setparams(e.getparams())
                elif e.getparams()[:3] != s.getparams()[:3]:
                    raise drama3.Drama3Refuse("les prises n'ont pas toutes le même format")
                s.writeframes(e.readframes(e.getnframes()))
                s.writeframes(b"\0" * (int(pause * e.getframerate()) * e.getnchannels() * e.getsampwidth()))


def dire(texte: str, voix: str, sortie: Path, *, generer: Optional[Callable[..., dict]] = None,
         ecouter: Optional[Callable[[str, str], str]] = None) -> dict[str, Any]:
    """Écrire `sortie`, ou lever `Drama3Refuse` : jamais un briefing amputé d'une phrase sans le dire."""
    from backend.studio.narration import _ecouter

    # Le 2026-12-26, un banc a repris la carte trois secondes après le texte : sans attente, la voix a renoncé aussitôt.
    generer = generer or partial(drama3.generer, reserver=drama3.attendre_la_carte)
    ecouter = ecouter or _ecouter
    langue = drama3.fiche(voix)["langue"]
    lignes = repliques(texte)
    if not lignes:
        raise drama3.Drama3Refuse("rien à lire")
    meilleures: dict[int, tuple[float, str]] = {}
    with tempfile.TemporaryDirectory(prefix="briefing-voix-") as tmp:

        def passe(rangs: list[int], graines: tuple[int, ...]) -> None:
            demandes = {str(Path(tmp) / f"{r:03d}_{g}.wav"): (r, g) for r in rangs for g in graines}
            faites = generer([{"texte": lignes[r][0], "graine": g, "jetons": 80 + 12 * _syllabes(lignes[r][0]),
                               "sortie": chemin} for chemin, (r, g) in demandes.items()], voix=voix)["prises"]
            for p in faites:
                rang = demandes[p["sortie"]][0]
                note = ressemblance(lignes[rang][0], ecouter(p["sortie"], langue), langue)
                if note > meilleures.get(rang, (-1.0, ""))[0]:
                    meilleures[rang] = (note, p["sortie"])

        passe(list(range(len(lignes))), (GRAINE,))
        a_reprendre = [r for r in range(len(lignes)) if meilleures.get(r, (0.0, ""))[0] < RESSEMBLANCE_MINI]
        if a_reprendre:
            try:
                passe(a_reprendre, REPRISES)
            except drama3.Drama3Refuse as e:
                logger.warning("reprise de %d réplique(s) impossible : %s", len(a_reprendre), e)
        absentes = [r for r in range(len(lignes)) if r not in meilleures]
        if absentes:
            raise drama3.Drama3Refuse(f"{len(absentes)} réplique(s) sur {len(lignes)} sans aucune prise")
        _assembler([(meilleures[r][1], lignes[r][1]) for r in range(len(lignes))], sortie)
    return {"repliques": len(lignes), "reprises": len(a_reprendre),
            "douteuses": [lignes[r][0][:80] for r in range(len(lignes)) if meilleures[r][0] < RESSEMBLANCE_MINI]}


__all__ = ["dire", "repliques", "ressemblance"]
