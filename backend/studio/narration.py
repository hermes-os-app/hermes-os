"""La voix off du Studio : Drama 3 lit les répliques, sur la carte (2026-12-17).

## Ce qui a changé

La narration lisait avec les voix du chat (Supertonic, Piper), puis avec un clone Qwen3-TTS et ZONOS3, sur le
processeur. L'opérateur a comparé à l'écoute et ne garde que Drama 3 (`drama3.py`) pour les vidéos : lui seul joue un texte.
Les voix du Voice Center restent celles du chat et de Jarvis, elles ne sont plus proposées ici.

En échange, une voix off a besoin de la carte : elle est refusée, raison à l'appui, quand un rendu ou un modèle la tient.

## Quelle prise

Trois graines par réplique ; Whisper réentend chacune et la prise juste gagne. Une voix inconnue est refusée avec son
nom : un repli silencieux ferait entendre au montage une voix que personne n'a choisie.
"""

from __future__ import annotations

import io
import os
import re
import time
import wave
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Optional

from backend.runtime import menage_memoire
from backend.studio import drama3

#: La voix de la chaîne (montage-video §4) : le timbre « voix 6 » choisi le 2026-11-21, désormais cloné par Drama 3.
VOIX_DEFAUT = "drama/chaine"
#: Trois graines par phrase : la prise retenue est celle que Whisper réentend juste, puis la plus proche du débit visé.
GRAINES = (1, 2, 3)
DEBIT_VISE = 3.6
DEBIT_MINI, DEBIT_MAXI = 2.8, 4.5

_NOM_SUR = re.compile(r"[^A-Za-z0-9_\-]+")


#: La voix du chat, sur le processeur : la voix off d'un PC sans Drama 3, qui demande 13 Gio de carte (2026-12-28). Elle lit, sans jouer.
_VOIX_DU_PC = re.compile(r"^pocket/([a-z][a-z0-9_]{0,40})$")


class VoixIndisponible(RuntimeError):
    pass


def voix_du_pc() -> list[dict[str, str]]:
    """Les voix toutes faites de Pocket TTS installées ici, avec la langue que chacune parle."""
    from backend.voice import pocket_tts

    if pocket_tts.statut()[0] == "dependance_manquante":
        return []
    return [{"id": f"pocket/{nom}", "nom": nom.capitalize(), "langue": langue}
            for langue in pocket_tts.langues() for nom in (pocket_tts.VOIX_TOUTE_FAITE[langue], *pocket_tts.VOIX_EN_PLUS[langue])
            if pocket_tts.chemin_voix_toute_faite(nom, langue)]


def voix_connues() -> list[dict[str, str]]:
    return drama3.voix_connues() or voix_du_pc()


def voix_par_defaut() -> str:
    connues = [v["id"] for v in voix_connues()]
    return VOIX_DEFAUT if VOIX_DEFAUT in connues or not connues else connues[0]


@dataclass
class SegmentNarre:
    identifiant: str
    chemin: Optional[str] = None
    duree_s: float = 0.0
    erreur: Optional[str] = None
    #: Chaque prise, ce que Whisper y a entendu et son débit, pour voir pourquoi l'une a gagné.
    prises: list[dict] = field(default_factory=list)

    @property
    def reussi(self) -> bool:
        return bool(self.chemin) and not self.erreur


@dataclass
class Narration:
    segments: list[SegmentNarre] = field(default_factory=list)
    voix: str = ""
    appareil: str = "gpu"
    charge_s: float = 0.0
    erreur: Optional[str] = None
    #: Toutes les répliques réussies bout à bout, quand il y en a au moins deux.
    complete: Optional[str] = None

    @property
    def reussie(self) -> bool:
        return not self.erreur and all(s.reussi for s in self.segments)


def _duree(wav: bytes) -> float:
    with wave.open(io.BytesIO(wav), "rb") as w:
        return round(w.getnframes() / float(w.getframerate() or 1), 3)


def _nom_fichier(identifiant: str, rang: int) -> str:
    """L'identifiant vient de la requête : il nomme un fichier, jamais un chemin."""
    nom = _NOM_SUR.sub("_", identifiant).strip("_")[:64]
    return f"{rang:03d}_{nom or 'replique'}.wav"


#: Silence entre deux répliques de la piste complète : sans lui, la phrase suivante
#: commence sur la dernière syllabe de la précédente.
PAUSE_S = 0.4
NOM_COMPLETE = "narration_complete.wav"


def _assembler(chemins: list[str], sortie: str, pause_s: float = PAUSE_S) -> Optional[str]:
    """Les répliques bout à bout, pour le montage qui ne prend qu'une voix (2026-11-16).

    Le premier montage avec narration fait depuis l'écran n'a pu poser que la
    première réplique : le nœud Montage retient un seul fichier audio, et la
    narration en écrivait un par réplique. Rendu `None` si les formats diffèrent,
    plutôt qu'une piste au mauvais débit.
    """
    params = None
    morceaux: list[bytes] = []
    for chemin in chemins:
        with wave.open(chemin, "rb") as w:
            p = (w.getnchannels(), w.getsampwidth(), w.getframerate())
            if params is not None and p != params:
                return None
            params = p
            morceaux.append(w.readframes(w.getnframes()))
    if params is None:
        return None
    canaux, largeur, frequence = params
    silence = b"\0" * (int(pause_s * frequence) * canaux * largeur)
    with wave.open(sortie, "wb") as w:
        w.setnchannels(canaux)
        w.setsampwidth(largeur)
        w.setframerate(frequence)
        w.writeframes(silence.join(morceaux))
    return sortie


def synthetiser(
    textes: list[tuple[str, str]],
    dossier: str,
    *,
    voix: Optional[str] = None,
    generer: Optional[Callable[..., dict]] = None,
    ecouter: Optional[Callable[[str], str]] = None,
    horodater: Optional[Callable[[str, str], list]] = None,
) -> Narration:
    """Un WAV par réplique dans `dossier`. Une réplique en échec n'arrête pas les autres."""
    if not textes:
        return Narration()
    voix = (voix or voix_par_defaut()).strip()
    if _VOIX_DU_PC.match(voix):
        return _lire_sur_le_pc(textes, dossier, voix)
    if not drama3.NOM_VOIX.match(voix):
        raise VoixIndisponible(f"voix refusée : {voix!r} (le Studio ne lit plus qu'avec Drama 3, voix « drama/… »)")
    try:
        langue = drama3.fiche(voix)["langue"]
        return _synthetiser_prises(textes, dossier, voix=voix, langue=langue,
                                   generer=generer or (lambda lignes: drama3.generer(lignes, voix=voix)),
                                   ecouter=ecouter, horodater=horodater)
    except drama3.Drama3Refuse as e:
        raise VoixIndisponible(str(e)) from e


def _lire_sur_le_pc(textes: list[tuple[str, str]], dossier: str, voix: str) -> Narration:
    """Une seule prise, sans réécoute : cette voix dit ce qui est écrit, et la carte reste libre pour un rendu."""
    from backend.voice import prononciation
    from backend.voice.pocket_tts import PocketTtsLocal

    langue = next((v["langue"] for v in voix_du_pc() if v["id"] == voix), "")
    moteur, debut, segments = PocketTtsLocal(voix.removeprefix("pocket/"), famille="pocket"), time.monotonic(), []
    if not langue:
        raise VoixIndisponible(f"la voix {voix} n'est pas sur ce PC : installe les voix depuis Garde, État de l'installation")
    os.makedirs(dossier, exist_ok=True)
    for rang, (identifiant, texte) in enumerate(textes):
        dit = drama3.sans_consignes(texte)
        if not dit:
            segments.append(SegmentNarre(identifiant, erreur="réplique vide"))
            continue
        try:
            wav = moteur.synthesize(prononciation.appliquer(dit, langue), language=langue)
        except Exception as e:  # noqa: BLE001 - une réplique en échec n'arrête pas les autres
            segments.append(SegmentNarre(identifiant, erreur=f"{type(e).__name__} : {e}"[:200]))
            continue
        chemin = os.path.join(dossier, _nom_fichier(identifiant, rang))
        Path(chemin).write_bytes(wav)
        segments.append(SegmentNarre(identifiant, chemin=chemin, duree_s=_duree(wav)))
    reussis = [s.chemin for s in segments if s.chemin]
    complete = _assembler(reussis, str(Path(dossier) / NOM_COMPLETE)) if len(reussis) >= 2 else None
    return Narration(segments=segments, voix=voix, appareil="cpu", charge_s=round(time.monotonic() - debut, 2), complete=complete)


def _mots(texte: str) -> list[str]:
    import unicodedata
    sans_accents = unicodedata.normalize("NFD", texte.lower())
    sans_accents = "".join(c for c in sans_accents if unicodedata.category(c) != "Mn")
    return re.findall(r"[a-z0-9]+", sans_accents)


def _sonne(texte: str) -> list[str]:
    """Les mots tels qu'ils sonnent : Whisper écrit « façonné » pour « façonnés » et « neighbor » pour « neighbour ».

    Comparées à la lettre, les cinq prises justes de « Il nous avait façonnés de ses mains » étaient toutes rejetées
    (Prométhée, 2026-12-17).
    """
    return [re.sub(r"our$", "or", re.sub(r"(?<=e)e$", "", re.sub(r"(?<=..)[sx]$", "", m))) for m in _mots(texte)]


def _syllabes(texte: str) -> int:
    return sum(max(1, len(re.findall(r"[aeiouy]+", m))) for m in _mots(texte))


def _whisper() -> Any:
    from faster_whisper import WhisperModel

    global _WHISPER
    pris = _WHISPER
    if pris is None:
        pris = _WHISPER = WhisperModel("small", device="cpu", compute_type="int8")
    menage_memoire.toucher("whisper (Studio)", _rendre_whisper)
    return pris


def _rendre_whisper() -> None:
    global _WHISPER
    _WHISPER = None


def _ecouter(chemin: str, langue: str = "fr") -> str:
    """Ce que Whisper réentend dans une prise (small, processeur) : une prise qui ajoute ou mange un mot est écartée."""
    segments, _ = _whisper().transcribe(chemin, language=langue, beam_size=5)
    return " ".join(s.text for s in segments).strip()


_WHISPER: Any = None


def choisir_prise(texte: str, prises: list[dict], ecouter: Callable[[str], str] = None) -> Optional[dict]:
    """La prise juste (Whisper réentend le texte), puis la plus proche du débit visé (montage-video §4).

    Sans prise juste, la plus proche quand même, marquée `juste: False` : l'écran le dit au lieu de cacher la phrase.
    """
    ecouter = ecouter or _ecouter
    syllabes = _syllabes(texte)
    for p in prises:
        p["entendu"] = ecouter(p["sortie"])
        p["juste"] = _sonne(p["entendu"]) == _sonne(texte)
        p["debit"] = round(syllabes / p["duree_s"], 2) if p.get("duree_s") else 0.0
        p["dans_la_plage"] = DEBIT_MINI <= p["debit"] <= DEBIT_MAXI
    if not prises:
        return None
    return sorted(prises, key=lambda p: (not p["juste"], not p["dans_la_plage"], abs(p["debit"] - DEBIT_VISE)))[0]


def _horodater(chemin: str, langue: str) -> list[tuple[str, float, float]]:
    """Les mots que Whisper entend, avec leur début et leur fin en secondes."""
    segments, _ = _whisper().transcribe(chemin, language=langue, beam_size=5, word_timestamps=True)
    return [(m.word, m.start, m.end) for seg in segments for m in (seg.words or [])]


def rogner_debord(prise: dict, texte: str, langue: str,
                  horodater: Optional[Callable[[str, str], list]] = None) -> bool:
    """Couper une prise qui dit le texte puis continue (2026-12-13, essai depuis l'écran).

    ZONOS3 a ajouté du charabia après « Then he turned around. » dans les trois prises (« then a people fee ») : le
    texte y était, juste, en tête. La prise est coupée dans le silence qui suit le dernier mot attendu, dans un
    nouveau fichier ; le choix la réécoute ensuite, la coupe n'est jamais crue sur parole.
    """
    mots = (horodater or _horodater)(prise["sortie"], langue)
    attendus = _mots(texte)
    entendus = [(_mots(m), debut, fin) for m, debut, fin in mots]
    plats = [(w, debut, fin) for ws, debut, fin in entendus for w in ws]
    if len(plats) <= len(attendus) or [w for w, _, _ in plats[:len(attendus)]] != attendus:
        return False
    fin_texte, debut_suite = plats[len(attendus) - 1][2], plats[len(attendus)][1]
    coupe = fin_texte + min(0.25, max(0.0, (debut_suite - fin_texte) / 2))
    with wave.open(prise["sortie"], "rb") as w:
        params, frequence = w.getparams(), w.getframerate()
        trames = w.readframes(min(w.getnframes(), int(coupe * frequence)))
    sortie = prise["sortie"].replace(".wav", "_coupee.wav")
    with wave.open(sortie, "wb") as w:
        w.setparams(params)
        w.writeframes(trames)
    prise.update(sortie=sortie, duree_s=round(len(trames) / (params.sampwidth * params.nchannels) / frequence, 3),
                 coupee=True)
    return True


def _synthetiser_prises(textes: list[tuple[str, str]], dossier: str, *, voix: str, langue: str,
                        generer: Callable[..., dict], ecouter: Optional[Callable[[str], str]] = None,
                        horodater: Optional[Callable[[str, str], list]] = None) -> Narration:
    """Trois graines par phrase, puis la prise réentendue juste au débit le plus proche du débit visé (§4)."""
    import shutil

    ecouter = ecouter or (lambda chemin: _ecouter(chemin, langue))
    os.makedirs(os.path.join(dossier, "prises"), exist_ok=True)
    debut = time.monotonic()
    lignes, segments = [], []
    #: Ce que la voix doit dire, sans les consignes de jeu : c'est ce que Whisper compare et ce que le débit compte.
    dits = [drama3.sans_consignes(t) for _, t in textes]
    trop_longues = {i for i, d in enumerate(dits) if _syllabes(d) > drama3.SYLLABES_MAXI}
    for rang, (identifiant, texte) in enumerate(textes):
        if not dits[rang] or rang in trop_longues:
            continue
        base = os.path.splitext(_nom_fichier(identifiant, rang))[0]
        for g in GRAINES:
            lignes.append({"texte": texte, "graine": g, "jetons": 80 + 12 * _syllabes(dits[rang]), "sortie": os.path.join(dossier, "prises", f"{base}_g{g}.wav"),
                           "rang": rang})
    faites = (generer([{k: v for k, v in l.items() if k != "rang"} for l in lignes]).get("prises") or []) if lignes else []
    durees = {p["sortie"]: p.get("duree_s") or _duree(Path(p["sortie"]).read_bytes()) for p in faites}
    for rang, (identifiant, _) in enumerate(textes):
        texte = dits[rang]
        if not texte:
            segments.append(SegmentNarre(identifiant, erreur="réplique vide"))
            continue
        if rang in trop_longues:
            segments.append(SegmentNarre(identifiant, erreur="réplique trop longue : au-delà d'une trentaine de secondes "
                                         "la voix répète des phrases, coupez-la en deux"))
            continue
        prises = [{"sortie": l["sortie"], "graine": l["graine"], "duree_s": durees[l["sortie"]]}
                  for l in lignes if l["rang"] == rang and l["sortie"] in durees]
        choisie = choisir_prise(texte, prises, ecouter)
        if choisie and not choisie["juste"] and any([rogner_debord(p, texte, langue, horodater) for p in prises]):
            choisie = choisir_prise(texte, prises, ecouter)
        if not choisie:
            segments.append(SegmentNarre(identifiant, erreur="aucune prise produite"))
            continue
        choisie["retenue"] = True
        chemin = os.path.join(dossier, _nom_fichier(identifiant, rang))
        shutil.copyfile(choisie["sortie"], chemin)
        segments.append(SegmentNarre(identifiant, chemin=chemin, duree_s=choisie["duree_s"], prises=prises,
                                     erreur=None if choisie["juste"] else
                                     f"aucune prise réentendue juste (meilleure : « {choisie['entendu']} »)"))
    reussis = [s.chemin for s in segments if s.chemin]
    complete = _assembler(reussis, str(Path(dossier) / NOM_COMPLETE)) if len(reussis) >= 2 else None
    return Narration(segments=segments, voix=voix, charge_s=round(time.monotonic() - debut, 2), complete=complete)


__all__ = ["Narration", "SegmentNarre", "VoixIndisponible", "synthetiser"]
