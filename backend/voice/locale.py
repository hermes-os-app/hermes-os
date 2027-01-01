"""Transcription et synthèse locales, sur CPU (HOS-175).

## Pourquoi ces modèles-là

Le choix est dicté par le matériel, pas par les classements. Sur cette
machine, `gpt-oss-20b-128k` occupe **11,92 Gio des 16** de la RX 6800, et la
carte n'est joignable que par Vulkan — ROCm n'y fonctionne pas. Un modèle
vocal sur GPU disputerait donc sa place au cerveau des missions, ce que ce
projet a mesuré et payé plusieurs fois.

Les deux retenus tournent sur CPU et n'approchent jamais la carte :

* **Pocket TTS** (`pocket_tts.py`) prononce, préféré à l'écoute le 2026-12-28. Piper (`piper-tts` passé sous GPL-3.0) et
  Supertonic 3 ont été retirés ce jour-là : ils ne servaient plus que de voix de secours et de voix de Jarvis.
* **faster-whisper** — modèle `small` en int8, 464 Mo. Retenu plutôt
  qu'`openai-whisper`, que la classe de HOS-064 visait : celui-ci tire
  PyTorch (~2,5 Gio) pour être plus lent sur CPU, là où CTranslate2 pèse
  35 Mo.

## Ce que la mesure a donné

Aller-retour réel du 2026-08-26 — une voix de synthèse prononce, Whisper relit :

    dit     : Mission lancée sur le cahier des charges, trois sections vérifiées.
    entendu : Mission lancée sur le cahier des charges, 3 sections vérifiées.

Mot pour mot ; « trois » devenu « 3 » est une normalisation, pas une faute.
1,5 s de transcription, 9,2 s de chargement une fois pour toutes, **356 Mio
de RAM et 0 de VRAM**.

Le modèle `medium` n'a pas été retenu : `small` transcrit déjà sans erreur
sur du français propre, et le triplement du coût CPU n'achèterait rien
d'observable ici.

## Les modèles sont chargés paresseusement

Neuf secondes de chargement au premier appel, zéro ensuite. Les charger au
démarrage retarderait chaque lancement de Hermes OS pour une capacité que
la plupart des sessions n'utilisent pas.
"""
from __future__ import annotations

import threading
import logging
import os
from pathlib import Path
from typing import Any

from backend.runtime import menage_memoire
from backend.voice.speech_to_text import SpeechToTextProvider

logger = logging.getLogger("hermes_os.voice")

def dossier_des_modeles() -> Path:
    """La bibliothèque de modèles de la machine — Pocket TTS, VAD et
    mot d'éveil y vivent côte à côte."""
    return Path(os.environ.get("HERMES_MODELS_DIR", os.path.expanduser("~/AI/Models")))


#: `small` plutôt que `medium` : mesuré sans erreur sur du français propre.
MODELE_WHISPER = "small"


_verrou_chargement = threading.RLock()


class WhisperLocal(SpeechToTextProvider):
    """Transcription faster-whisper, sur CPU, en int8."""

    def __init__(self, taille: str = MODELE_WHISPER) -> None:
        self._taille = taille
        self._charge: Any = None

    def _modele(self) -> Any:
        if self._charge is None:
            from faster_whisper import WhisperModel

            # `int8` et non `float16` : sans GPU, la quantification divise le
            # coût CPU sans perte mesurable sur du français propre. Sous
            # verrou : deux connexions d'écoute simultanées chargeaient le
            # modèle deux fois (2 × 0,9 Gio, 2 × 9 s).
            with _verrou_chargement:
                if self._charge is None:
                    self._charge = WhisperModel(
                        self._taille, device="cpu", compute_type="int8")
        pris = self._charge
        menage_memoire.toucher(f"whisper {self._taille}", self._rendre)
        return pris

    def _rendre(self) -> None:
        self._charge = None

    def transcribe(self, audio_path: Any, language: str = "fr") -> str:
        """`audio_path` est un chemin, ou un tableau float32 à 16 kHz :
        faster-whisper accepte les deux, et l'écoute continue (Voice 2.0)
        n'a aucune raison d'écrire chaque énoncé sur le disque."""
        segments, _ = self._modele().transcribe(
            audio_path, language=language or None)
        return " ".join(s.text for s in segments).strip()

    def is_available(self) -> bool:
        try:
            import faster_whisper  # noqa: F401
            from faster_whisper.utils import download_model
        except ImportError:
            return False
        # L'import ne suffit pas : le modèle est chargé **par nom** et, absent
        # du cache, serait téléchargé à la première dictée — hors ligne, ce
        # « disponible » mentait. On vérifie sa présence locale, sans réseau
        # et sans rien charger.
        try:
            download_model(self._taille, local_files_only=True)
        except Exception:  # noqa: BLE001 — absent, ou cache illisible
            return False
        return True

    def get_name(self) -> str:
        return f"faster-whisper/{self._taille}"


def fournisseurs() -> dict[str, Any]:
    """Les deux fournisseurs locaux, construits mais pas chargés.

    Construire ne coûte rien ; charger coûte neuf secondes. Cette
    séparation est ce qui permet au rapport de capacités d'interroger
    `is_available()` sans payer le chargement d'un modèle que personne
    n'a demandé.
    """
    return {"transcription": WhisperLocal(), "synthese": synthese_choisie()}


def construire_synthese(identifiant: str, debit: float = 1.0) -> Any:
    """`pocket/estelle` ou `profil/<id>` — le nom que rend
    `get_name()`, pour qu'un réglage relu soit le même texte qu'affiché."""
    from backend.voice.pocket_tts import PocketTtsLocal

    famille, _, voix = (identifiant or "").partition("/")
    return PocketTtsLocal(voix, famille="profil" if famille == "profil" else "pocket", debit=debit)


def voix_de_secours(sauf: str = "", debit: float = 1.0) -> Any | None:
    """La première voix prête, ou rien : une machine sans voix le dit, elle ne fait pas semblant."""
    from backend.voice.pocket_tts import voix_pretes

    autre = next((v["id"] for v in voix_pretes() if v["id"] != sauf), None)
    return construire_synthese(autre, debit) if autre else None


def synthese_choisie() -> Any:
    """La voix serveur que l'opérateur a retenue, ou une autre voix prête à défaut.

    Le repli est silencieux ici mais pas à l'écran : `get_name()` dit
    quelle voix a réellement parlé, et `/voice/state` le rapporte."""
    from backend.voice.preferences import lire

    preferences = lire()
    voulue = construire_synthese(preferences.voix_serveur, preferences.debit)
    if voulue.is_available():
        return voulue
    return voix_de_secours(debit=preferences.debit) or voulue


_partages: dict[tuple[str, float], Any] = {}


def synthese_partagee() -> Any:
    """La voix choisie, gardée chargée d'une phrase à l'autre.

    L'Assistant parle phrase par phrase : relire un
    réglage de voix à chaque phrase ajouterait ce chargement à la latence
    de chacune. `fournisseurs()` reste, lui, fraîchement construit — son
    contrat est de ne rien charger."""
    return partager(synthese_choisie())


def partager(choisie: Any) -> Any:
    """La même voix, déjà chargée si elle l'est : la clé est (nom, débit)."""
    debit = getattr(choisie, "_debit", 1.0)
    cle = (choisie.get_name(), debit)
    if cle not in _partages:
        _partages.clear()
        _partages[cle] = choisie
    return _partages[cle]


_whisper: WhisperLocal | None = None


def transcription_partagee() -> WhisperLocal:
    """Un seul Whisper chargé par processus — neuf secondes par connexion
    d'écoute seraient neuf secondes de silence avant chaque conversation."""
    global _whisper
    if _whisper is None:
        _whisper = WhisperLocal()
    return _whisper
