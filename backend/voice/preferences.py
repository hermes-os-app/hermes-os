"""Les réglages de la voix, et ce que la machine sait vraiment faire (HOS-173).

## Ce qui existait

`backend/voice/` portait depuis HOS-064 deux interfaces et quatre classes
concrètes — `WhisperProvider`, `PiperProvider`, et leurs pendants cloud —
**sans un seul importateur**. Une première version de ce commentaire les
disait absentes : c'était faux, elles existent. Ce qu'elles n'ont pas, c'est
leur dépendance : chacune lève `NotImplementedError` et son `is_available()`
rend False.

La nuance importe, parce que compter une classe pour une capacité est
exactement la confusion que ce dépôt a déjà payée — la capacité `tools`
d'Ollama est annoncée jusque par un modèle d'embedding.

Le frontend, lui, dicte déjà — `voice-input.tsx` utilise la
`SpeechRecognition` du navigateur, qui existe et fonctionne. La capacité
était donc réelle **et** invisible : aucun écran ne la présentait, aucun
réglage ne la gouvernait.

## Ce que ce module fait, et ce qu'il refuse de faire

Il garde les préférences et **dit la vérité sur les fournisseurs**.

## Amendement (HOS-183)

Le paragraphe qui suivait ici affirmait que la reconnaissance et la synthèse
devaient rester dans le navigateur, au motif qu'« un Whisper local
disputerait les 16 Gio de VRAM au modèle qui porte les missions ».

Le raisonnement était juste et la prémisse fausse. `backend/voice/locale.py`
fait tourner faster-whisper en `device="cpu", compute_type="int8"` et Piper
sur CPU également : **ni l'un ni l'autre ne touche la VRAM**. Le coût
redouté n'existe pas, et l'argument tombe avec lui.

Mesuré le 2026-08-26 : `POST /voice/speak` rend 70 188 octets de WAV depuis
`fr_FR-siwis-medium`, et `/voice/state` déclare les deux fournisseurs
serveur disponibles. La capacité était donc réelle, installée, exposée — et
l'interface continuait d'appeler `window.speechSynthesis`.

Le réglage `moteur` ci-dessous tranche désormais explicitement, et le repli
navigateur reste offert : une voix système imparfaite vaut mieux qu'un
silence si le serveur ne répond pas.
"""
from __future__ import annotations

import json
import logging
import os
import re
import threading
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from backend.core.ecriture_atomique import ecrire_texte
from backend.voice.moteurs import etats_creation, etats_synthese

logger = logging.getLogger("hermes_os.voice")

#: Le fichier, sous `<racine d'état>/voix/`. Il vivait dans `~/.hermes_os`
#: (ou `$HERMES_DATA_DIR`) : un dossier que ni `etat.racine()` ni la liste
#: des données qu'une mise à jour préserve ne connaissaient, alors que le
#: commentaire d'origine promettait « le même dossier que le reste ».
FICHIER = "preferences.json"
DOSSIER = "voix"
FICHIER_ANCIEN = "voix.json"

MODES_VOCAUX = ("silencieux", "reponses", "mains_libres")

#: Un nom de voix du serveur : une famille, une barre, un identifiant sans
#: séparateur de chemin. `pocket/../../x` passait l'ancienne vérification et
#: construisait `dossier/../../x.onnx`.
_VOIX_SERVEUR = re.compile(r"^(pocket/[a-z][a-z0-9_]{0,40}|profil/[0-9a-f]{32})$")
#: Une balise de langue au sens large (BCP-47 simplifié) : `fr`, `fr-FR`,
#: `zh-Hant-TW`. Ce n'est pas une preuve qu'un moteur la parle — c'est ce qui
#: empêche de passer à Whisper une chaîne qui n'est pas une langue.
_LANGUE = re.compile(r"^[A-Za-z]{2,3}(-[A-Za-z0-9]{2,8}){0,3}$")

#: Un seul écrivain à la fois dans ce processus : lire, fusionner et écrire
#: forment une transaction, sinon deux `PUT` perdent chacun la moitié de
#: l'autre.
_verrou = threading.Lock()


class EcritureImpossible(OSError):
    """Les préférences n'ont pas pu être enregistrées. Le détail technique
    (chemin, errno) reste dans le journal, pas dans la réponse."""


class RevisionPerimee(Exception):
    """Le client a modifié une version que le serveur a déjà dépassée."""

    def __init__(self, actuelle: int) -> None:
        super().__init__(f"révision périmée (serveur : {actuelle})")
        self.actuelle = actuelle


def _racine() -> Path:
    """La racine d'état **sans cache** : les tests (et un changement de
    `HERMES_DATA_DIR`) doivent être vus, ce que `etat.racine()` ne fait pas."""
    from backend.core.etat import resoudre_racine

    return resoudre_racine()


def _dossier() -> Path:
    return _racine() / DOSSIER


def _ancien_chemin() -> Path:
    base = os.environ.get("HERMES_DATA_DIR") or os.path.join(
        os.path.expanduser("~"), ".hermes_os")
    return Path(base) / FICHIER_ANCIEN


def _nombre(valeur: Any, defaut: float) -> float:
    try:
        v = float(valeur)
    except (TypeError, ValueError):
        return defaut
    return v if v == v and abs(v) != float("inf") else defaut


def _langue_installee() -> str:
    from backend.voice.pocket_tts import langue_par_defaut

    return langue_par_defaut()


def _voix_par_defaut() -> str:
    from backend.voice.pocket_tts import VOIX_TOUTE_FAITE

    return f"pocket/{VOIX_TOUTE_FAITE[_langue_installee()]}"


@dataclass
class Preferences:
    """Ce que l'opérateur a choisi pour la voix.

    Les valeurs par défaut décrivent un usage francophone où rien ne parle
    tant que personne ne l'a demandé. Une application qui se met à parler
    seule au premier lancement est une mauvaise surprise, pas une
    fonctionnalité.
    """

    #: Langue de la **dictée** (ce que le micro entend), BCP-47.
    langue_dictee: str = "fr-FR"
    #: Langue de la **synthèse** (ce que la voix lit). Séparée de la
    #: précédente : on peut dicter en français et se faire lire un texte
    #: anglais, et un moteur ne parle pas toutes les langues.
    langue_synthese: str = field(default_factory=lambda: "en-US" if _langue_installee() == "en" else "fr-FR")
    #: Nom de la voix de synthèse, tel que le navigateur l'expose. Vide =
    #: la voix par défaut du système, qui existe toujours.
    voix: str = ""
    #: Débit et hauteur, dans les bornes que l'API Web Speech accepte.
    debit: float = 1.0
    hauteur: float = 1.0
    #: Le mode vocal de l'Assistant — **une seule** valeur au lieu des trois
    #: booléens (`silencieux`, `lecture_automatique`, `mains_libres`) qui
    #: pouvaient se contredire : silencieux (rien n'est lu), réponses
    #: (les réponses sont lues, micro fermé), mains libres (micro ouvert).
    mode_vocal: str = "reponses"
    #: En mode « réponses », lire aussi les réponses aux messages **écrits**.
    #: Faux par défaut : l'Assistant lit la réponse à ce que l'opérateur a dit,
    #: pas à ce qu'il a tapé — c'était le comportement de `lecture_automatique`
    #: à faux, que l'écran présentait comme le mode « Réponses ». Rien ne parle
    #: seul au premier lancement.
    lire_tours_ecrits: bool = False
    #: Qui parle et qui écoute : les modèles locaux du serveur, ou les API
    #: du navigateur. Défaut au serveur — c'est la qualité supérieure, elle
    #: est installée, et le navigateur reste le repli quand elle échoue.
    moteur: str = "serveur"
    #: La voix du serveur, au format de `get_name()` — `pocket/estelle`,
    #: `profil/<id>`. Distincte de `voix`, qui nomme une voix
    #: *du navigateur* : les confondre enverrait au serveur un nom qu'il ne
    #: connaît pas (Voice 2.0, 2026-09-27).
    voix_serveur: str = field(default_factory=lambda: _voix_par_defaut())
    #: En mains libres, n'ouvrir l'écoute qu'après le mot d'éveil. Faux par
    #: défaut : le seul modèle installé est « hey Mycroft », en anglais.
    mot_eveil: bool = False
    #: Numéro d'écriture, incrémenté à chaque enregistrement. Le client le
    #: renvoie (`revision_attendue`) : une modification faite sur une version
    #: que le serveur a déjà dépassée est refusée plutôt qu'écrasée.
    revision: int = 0

    def valide(self) -> "Preferences":
        """Ramener chaque valeur dans ses bornes plutôt que refuser.

        Un réglage hors bornes vient d'un client qui a mal calculé, pas
        d'une intention. Le corriger coûte moins qu'une erreur 422 qui
        laisserait l'interface sans réglages du tout.
        """
        self.debit = min(max(_nombre(self.debit, 1.0), 0.5), 2.0)
        self.hauteur = min(max(_nombre(self.hauteur, 1.0), 0.5), 2.0)
        for champ in ("langue_dictee", "langue_synthese"):
            brute = str(getattr(self, champ) or "").strip()
            setattr(self, champ, brute if _LANGUE.match(brute) else "fr-FR")
        self.voix = str(self.voix or "").strip()[:120]
        if self.mode_vocal not in MODES_VOCAUX:
            # Un mode inconnu fait taire : se tromper vers le silence coûte un
            # clic, se tromper vers la voix ouvre un micro ou lit à voix haute.
            self.mode_vocal = "silencieux"
        self.lire_tours_ecrits = bool(self.lire_tours_ecrits)
        # Deux valeurs et pas d'autre. Un moteur inconnu ferait taire
        # l'interface sans rien dire ; le repli navigateur, lui, parle
        # toujours.
        if self.moteur not in ("serveur", "navigateur"):
            self.moteur = "serveur"
        if not _VOIX_SERVEUR.match(str(self.voix_serveur or "").strip()):
            # Un réglage d'avant le retrait de Piper et de Supertonic arrive ici : il est ramené, pas laissé muet.
            self.voix_serveur = _voix_par_defaut()
        self.voix_serveur = str(self.voix_serveur).strip()
        self.mot_eveil = bool(self.mot_eveil)
        try:
            self.revision = max(int(self.revision), 0)
        except (TypeError, ValueError):
            self.revision = 0
        return self


def _mode_ancien(brut: dict[str, Any]) -> str:
    """Les trois anciens booléens, ramenés à un mode. L'ordre est celui que
    l'Assistant appliquait déjà (`modeDe`) : silencieux l'emporte, puis les
    mains libres ; tout le reste était le mode « réponses » — y compris le cas
    où les trois étaient faux, que l'écran présentait comme « Réponses »."""
    if brut.get("silencieux"):
        return "silencieux"
    if brut.get("mains_libres"):
        return "mains_libres"
    return "reponses"


def _depuis_dict(brut: dict[str, Any]) -> Preferences:
    """Un dictionnaire — fichier ou requête — vers des préférences, en
    migrant ce qui vient d'une version antérieure sans rien effacer de ce
    que l'opérateur avait réglé : `langue` devient les deux langues, et les
    trois booléens deviennent le mode."""
    brut = dict(brut)
    ancienne = brut.pop("langue", None)
    if ancienne is not None:
        brut.setdefault("langue_dictee", ancienne)
        brut.setdefault("langue_synthese", ancienne)
    anciens_modes = {"silencieux", "lecture_automatique", "mains_libres"}
    if "mode_vocal" not in brut and anciens_modes & brut.keys():
        brut["mode_vocal"] = _mode_ancien(brut)
    if "lire_tours_ecrits" not in brut and "lecture_automatique" in brut:
        brut["lire_tours_ecrits"] = bool(brut["lecture_automatique"])
    connus = set(Preferences.__dataclass_fields__)
    return Preferences(**{k: v for k, v in brut.items() if k in connus}).valide()


def _lire_fichier() -> dict[str, Any] | None:
    chemin = _dossier() / FICHIER
    if not chemin.is_file():
        ancien = _ancien_chemin()
        chemin = ancien if ancien.is_file() else chemin
    try:
        brut = json.loads(chemin.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        # Un fichier présent mais illisible n'est pas un fichier absent : on
        # le dit. Les valeurs par défaut sont rendues, mais l'opérateur voit
        # dans le journal pourquoi ses réglages ont disparu.
        logger.warning("préférences vocales illisibles : valeurs par défaut", exc_info=True)
        return None
    if not isinstance(brut, dict):
        logger.warning("préférences vocales : le fichier ne contient pas un objet")
        return None
    return brut


def lire() -> Preferences:
    """Les préférences enregistrées, ou celles par défaut."""
    brut = _lire_fichier()
    return _depuis_dict(brut) if brut else Preferences()


def _ecrire_unique(valides: Preferences) -> None:
    try:
        ecrire_texte(_dossier() / FICHIER,
                     json.dumps(asdict(valides), indent=2, ensure_ascii=False))
    except OSError as exc:
        # Le détail (chemin, errno) va au journal, pas au client : l'opérateur
        # a besoin de savoir que ça n'a PAS été enregistré, pas où.
        logger.error("préférences vocales non enregistrées", exc_info=True)
        raise EcritureImpossible("écriture impossible") from exc


def ecrire(preferences: Preferences) -> Preferences:
    """Enregistrer, et rendre ce qui a réellement été retenu.

    Rend l'objet validé plutôt que celui reçu : le client voit alors la
    valeur bornée, au lieu de croire qu'un débit de 9 a été accepté. Une
    écriture qui échoue **lève** `EcritureImpossible` : l'ancienne version
    rendait les valeurs comme si elles avaient été enregistrées, et le
    prochain démarrage les perdait sans que personne n'ait été prévenu.
    """
    valides = preferences.valide()
    with _verrou:
        valides.revision = lire().revision + 1
        _ecrire_unique(valides)
    return valides


def modifier(changements: dict[str, Any],
             revision_attendue: int | None = None) -> Preferences:
    """Fusionner des changements **partiels** dans les préférences.

    Le `PUT` d'origine remplaçait tout : un champ omis revenait à sa valeur
    par défaut, si bien qu'un client dont `state()` avait échoué écrasait les
    réglages du serveur avec ses propres défauts. Ici, seuls les champs
    envoyés changent.

    `revision_attendue` : si elle est donnée et que le serveur est déjà plus
    loin, `RevisionPerimee` — la modification est faite sur une version
    périmée et ne doit pas écraser la plus récente.
    """
    with _verrou:
        courantes = lire()
        if revision_attendue is not None and revision_attendue != courantes.revision:
            raise RevisionPerimee(courantes.revision)
        entrants = dict(changements)
        entrants.pop("revision", None)
        fusion = asdict(courantes)
        retenues = _depuis_dict(_fusionner(fusion, entrants))
        retenues.revision = courantes.revision + 1
        _ecrire_unique(retenues)
    return retenues


def _fusionner(courantes: dict[str, Any], entrants: dict[str, Any]) -> dict[str, Any]:
    """Les champs envoyés l'emportent ; les anciens noms sont traduits
    **avant** la fusion pour qu'ils l'emportent aussi sur les nouveaux."""
    traduits = dict(entrants)
    if "langue" in traduits:
        ancienne = traduits.pop("langue")
        traduits.setdefault("langue_dictee", ancienne)
        traduits.setdefault("langue_synthese", ancienne)
    if "mode_vocal" not in traduits and (
            {"silencieux", "lecture_automatique", "mains_libres"} & traduits.keys()):
        # Un client d'avant la refonte n'envoie que le ou les booléens qu'il
        # connaît : chacun est appliqué au mode courant, le plus fort en dernier
        # (silencieux l'emporte, comme dans `modeDe` de l'Assistant).
        mode = courantes.get("mode_vocal", "reponses")
        if "lecture_automatique" in traduits:
            traduits.setdefault("lire_tours_ecrits", bool(traduits["lecture_automatique"]))
            if mode == "silencieux" and traduits["lecture_automatique"]:
                mode = "reponses"
        if "mains_libres" in traduits:
            if traduits["mains_libres"]:
                mode = "mains_libres"
            elif mode == "mains_libres":
                mode = "reponses"
        if "silencieux" in traduits:
            if traduits["silencieux"]:
                mode = "silencieux"
            elif mode == "silencieux":
                mode = "reponses"
        traduits["mode_vocal"] = mode
        for k in ("silencieux", "lecture_automatique", "mains_libres"):
            traduits.pop(k, None)
    return courantes | traduits


@dataclass
class Capacite:
    """Un fournisseur, et s'il est réellement là."""

    nom: str
    genre: str          # "transcription" | "synthese"
    ou: str             # "navigateur" | "serveur"
    disponible: bool
    detail: str


def capacites() -> list[Capacite]:
    """Ce que **le serveur** sait faire de la voix, sans rien enjoliver.

    Les capacités du navigateur n'y figurent plus : elles étaient déclarées
    `disponible=True` en dur, par le serveur, pour un navigateur qu'il ne voit
    pas (Firefox n'a pas de `SpeechRecognition`). Le navigateur se détecte dans
    le navigateur ; l'interface affiche ses propres mesures à côté de celles-ci.

    Le côté serveur est interrogé pour de bon : une interface abstraite
    sans implémentation rend `disponible: False`, et le détail dit pourquoi.
    C'est la différence entre « nous pourrions » et « nous pouvons », et
    c'est exactement ce que ce module existe pour ne pas confondre.
    """
    trouvees: list[Capacite] = []
    trouvees.append(_capacite_serveur("transcription"))
    trouvees.append(_capacite_serveur("synthese"))
    return trouvees


def capacites_d_ecoute() -> list[Capacite]:
    """Détection de parole et mot d'éveil (Voice 2.0) — présents si leurs
    fichiers le sont ; rien n'est chargé pour répondre.

    À part de `capacites()`, qui décrit les fournisseurs de transcription
    et de synthèse, un par côté : l'écoute n'a pas de pendant navigateur."""
    from backend.voice import ecoute

    vad = ecoute.vad_disponible()
    eveil = ecoute.eveil_disponible()
    return [
        Capacite(
            nom="silero-vad" if vad else "aucune détection de parole",
            genre="detection", ou="serveur", disponible=vad,
            detail="Détecte le début et la fin de chaque phrase : mains libres "
                   "et interruption en parlant. 0,06 ms par trame de 32 ms, CPU."
                   if vad else "`VAD/silero_vad.onnx` absent de la bibliothèque "
                               "de modèles : seul l'appui maintenu fonctionne."),
        Capacite(
            nom="openwakeword/hey_mycroft" if eveil else "aucun mot d'éveil",
            genre="eveil", ou="serveur", disponible=eveil,
            detail="« Hey Mycroft » ouvre l'écoute pour une phrase. Seul "
                   "modèle installé, en anglais." if eveil else
                   "Modèles openWakeWord absents de `WakeWord/`."),
    ]


def voix_serveur() -> list[dict[str, Any]]:
    """Les voix que le serveur peut réellement prendre, au format du
    réglage `voix_serveur`."""
    from backend.voice import pocket_tts

    return pocket_tts.voix_pretes()


def _capacite_serveur(genre: str) -> Capacite:
    """Un fournisseur local existe-t-il vraiment pour ce genre ?

    On **demande**, on ne suppose pas. `is_available()` regarde la
    bibliotheque et le fichier de modele ; il ne charge rien, si bien que ce
    rapport ne paie jamais les neuf secondes d'un modele que personne n'a
    demande.

    Les souches de HOS-064 qui vivaient ici ont ete retirees en HOS-175 :
    elles annoncaient leur disponibilite sur un simple `import` et
    l'installation de `piper-tts` les a fait mentir d'un coup.
    """
    from backend.voice import locale

    fournisseur = locale.fournisseurs().get(genre)
    if fournisseur is not None:
        try:
            if fournisseur.is_available():
                return Capacite(
                    nom=fournisseur.get_name(), genre=genre, ou="serveur",
                    disponible=True,
                    detail="Modele local sur CPU — 0 de VRAM, donc aucune "
                           "concurrence avec le modele des missions.")
        except Exception:  # noqa: BLE001 - un fournisseur casse est absent
            logger.debug("fournisseur local %s inutilisable", genre,
                         exc_info=True)

    manque = ("Pocket TTS n'a aucune voix prête sur cette machine"
              if genre == "synthese"
              else "`faster-whisper` n'est pas installe")
    return Capacite(
        nom="aucun fournisseur local", genre=genre, ou="serveur",
        disponible=False,
        detail=f"`is_available()` rend False : {manque}. Le navigateur fait "
               f"ce travail sans rien coûter au GPU.")


def conversation_directe() -> bool:
    """Le micro ouvert en continu demande Omni et la détection de parole. Sans eux (une carte de 8 Go), le téléphone maintient pour parler."""
    from backend.jarvis.reglages import reglages
    from backend.runtime.llamacpp_catalog import tags_sur_le_disque
    from backend.voice import ecoute

    return ecoute.vad_disponible() and reglages()["omni"]["modele"] in tags_sur_le_disque()


def rapport() -> dict[str, Any]:
    """Préférences et capacités en un seul appel, pour un seul écran."""
    return {
        "conversation_directe": conversation_directe(),
        "preferences": asdict(lire()),
        "capacites": [asdict(c) for c in capacites()],
        "ecoute": [asdict(c) for c in capacites_d_ecoute()],
        "voix_serveur": voix_serveur(),
        "moteurs": [e.en_dict() for e in etats_synthese()],
        "moteurs_creation": [e.en_dict() for e in etats_creation()],
    }
