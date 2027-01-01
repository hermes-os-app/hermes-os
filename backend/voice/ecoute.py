"""L'écoute continue : détection de parole, mot d'éveil, énoncés (Voice 2.0).

## Ce qui manquait

Jusqu'au 2026-09-27, un tour vocal avait les bornes de l'enregistrement :
l'opérateur ouvrait et fermait le micro. Le registre des capacités le
disait (`ON_DISK_NOT_WIRED`) — Silero VAD et openWakeWord étaient sur le
disque, `onnxruntime` dans `.venv` (tiré par faster-whisper), et rien ne
les appelait. Pas de mains libres, pas d'interruption en parlant.

## Pourquoi côté serveur

Le navigateur envoie des trames PCM 16 kHz par WebSocket et ce module
décide. Un VAD dans le navigateur aurait demandé `onnxruntime-web`, une
nouvelle dépendance, pour un modèle que le serveur exécute déjà en
0,063 ms par trame de 32 ms — mesuré le 2026-09-27, soit 0,2 % d'un cœur.
Et un seuil d'énergie maison aurait confondu un ventilateur avec une voix.

## Ce que la mesure a donné (2026-09-27)

Silero VAD sur une phrase Supertonic encadrée de silence et de bruit :
probabilité max 0,012 dans le silence, 0,096 dans un bruit blanc faible,
0,763 en moyenne pendant la parole. Les pauses entre phrases durent 10 à
12 trames (~350 ms) : d'où une fin d'énoncé à 800 ms de silence, pas
moins — plus court, chaque virgule couperait l'opérateur.

openWakeWord `hey_mycroft` : 1,0 sur « Hey Mycroft » (deux voix), 0,94
quand la phrase continue, 0,0 sur deux phrases françaises.

## Le filtre qui compte le plus

Whisper à qui l'on donne du silence **invente** — « Sous-titres réalisés
par la communauté d'Amara.org » est un classique en français. Aucun énoncé
n'atteint Whisper sans que le VAD y ait entendu au moins 250 ms de parole.
"""
from __future__ import annotations

import logging
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

logger = logging.getLogger("hermes_os.voice")

FREQUENCE = 16000
#: Silero v5 à 16 kHz : 512 échantillons par trame, plus 64 de contexte
#: repris de la trame précédente (contrat du modèle).
TRAME = 512
CONTEXTE = 64
MS_PAR_TRAME = TRAME * 1000 // FREQUENCE  # 32

SEUIL_DEBUT = 0.5
SEUIL_FIN = 0.35
#: Une toux, un clic de souris ne doivent ni ouvrir un énoncé ni
#: interrompre l'Assistant.
PAROLE_MIN_MS = 250
#: Mesuré : les pauses entre phrases durent ~350 ms.
SILENCE_FIN_MS = 800
#: Ce qui précède la détection, gardé pour ne pas couper la première
#: syllabe — le VAD confirme la parole après qu'elle a commencé.
#: 2026-11-04 : il la confirme 400 à 500 ms après son début. À 320 ms, 100 à 180 ms de la phrase manquaient, et « Note que… »
#: a perdu son premier mot, donc sa commande : la note n'a pas été prise. Du silence en trop ne coûte rien.
PRE_ROLL_MS = 640
ENONCE_MAX_S = 30
#: Après le mot d'éveil, combien attendre qu'une phrase commence.
ATTENTE_APRES_EVEIL_S = 8
SEUIL_EVEIL = 0.5


def _trames(ms: int) -> int:
    return max(1, ms // MS_PAR_TRAME)


def dossier_vad() -> Path:
    from backend.voice.locale import dossier_des_modeles

    return dossier_des_modeles() / "VAD"


def dossier_eveil() -> Path:
    from backend.voice.locale import dossier_des_modeles

    return dossier_des_modeles() / "WakeWord"


def vad_disponible() -> bool:
    return (dossier_vad() / "silero_vad.onnx").is_file()


def eveil_disponible() -> bool:
    d = dossier_eveil()
    return all((d / f).is_file() for f in
               ("melspectrogram.onnx", "embedding_model.onnx", "hey_mycroft.onnx"))


class DetecteurDeParole:
    """Silero VAD, une trame de 512 échantillons à la fois."""

    _session: Any = None

    def __init__(self) -> None:
        import numpy as np

        if DetecteurDeParole._session is None:
            import onnxruntime as ort

            options = ort.SessionOptions()
            # Une trame toutes les 32 ms : un seul fil suffit largement, et
            # plusieurs fils disputeraient le CPU à Whisper et Pocket TTS.
            options.intra_op_num_threads = 1
            options.inter_op_num_threads = 1
            DetecteurDeParole._session = ort.InferenceSession(
                str(dossier_vad() / "silero_vad.onnx"), sess_options=options,
                providers=["CPUExecutionProvider"])
        self._etat = np.zeros((2, 1, 128), dtype=np.float32)
        self._contexte = np.zeros((1, CONTEXTE), dtype=np.float32)
        self._sr = np.array(FREQUENCE, dtype=np.int64)

    def probabilite(self, trame: Any) -> float:
        import numpy as np

        entree = np.concatenate([self._contexte, trame.reshape(1, -1)], axis=1)
        sortie, self._etat = self._session.run(
            None, {"input": entree, "state": self._etat, "sr": self._sr})
        self._contexte = entree[:, -CONTEXTE:]
        return float(sortie[0, 0])


class DetecteurDEveil:
    """openWakeWord : mel → embedding → classifieur, par blocs de 80 ms.

    Le modèle attend des échantillons à l'échelle int16 (pas [-1, 1]) et
    un mel transformé `x/10 + 2` — contrat de l'amont, vérifié par la
    mesure ci-dessus plutôt que supposé."""

    BLOC = 1280
    _sessions: tuple[Any, Any, Any] | None = None

    def __init__(self) -> None:
        import numpy as np

        if DetecteurDEveil._sessions is None:
            import onnxruntime as ort

            d = dossier_eveil()
            options = ort.SessionOptions()
            options.intra_op_num_threads = 1
            DetecteurDEveil._sessions = tuple(
                ort.InferenceSession(str(d / f), sess_options=options,
                                     providers=["CPUExecutionProvider"])
                for f in ("melspectrogram.onnx", "embedding_model.onnx", "hey_mycroft.onnx"))
        self._attente = np.zeros(0, dtype=np.float32)
        self.reinitialiser()

    def reinitialiser(self) -> None:
        import numpy as np

        self._tampon = np.zeros(0, dtype=np.float32)
        self._mels = np.ones((76, 32), dtype=np.float32)
        self._embeddings = np.zeros((16, 96), dtype=np.float32)
        #: Embeddings réels dans la fenêtre. Mesuré le 2026-09-27 : tant
        #: que la fenêtre contient encore ses zéros initiaux, le classifieur
        #: rend 0,998 sur une phrase française — un éveil fantôme au
        #: démarrage et juste après chaque détection. Aucun score n'est
        #: donc rendu avant 16 embeddings frais (1,28 s d'audio).
        self._frais = 0

    def pousser(self, echantillons: Any) -> float:
        """Le meilleur score des blocs complétés par ces échantillons."""
        import numpy as np

        mel, emb, classifieur = self._sessions
        self._attente = np.concatenate([self._attente, echantillons * 32767.0])
        meilleur = 0.0
        while len(self._attente) >= self.BLOC:
            bloc, self._attente = self._attente[:self.BLOC], self._attente[self.BLOC:]
            self._tampon = np.concatenate([self._tampon, bloc])[-(self.BLOC + 480):]
            if len(self._tampon) < self.BLOC + 480:
                continue
            m = mel.run(None, {"input": self._tampon[None]})[0].squeeze() / 10 + 2
            self._mels = np.concatenate([self._mels, m[-8:]])[-76:]
            e = emb.run(None, {"input_1": self._mels[None, :, :, None]})[0].reshape(96)
            self._embeddings = np.concatenate([self._embeddings[1:], e[None]])
            self._frais += 1
            if self._frais < len(self._embeddings):
                continue
            score = float(classifieur.run(None, {"onnx::Flatten_0": self._embeddings[None]})[0][0, 0])
            meilleur = max(meilleur, score)
        return meilleur


@dataclass
class Segmenteur:
    """Des probabilités par trame aux bornes d'un énoncé.

    Sans modèle, sans socket : une machine à états sur des nombres, pour
    être testée sur des séquences exactes plutôt que sur de l'audio."""

    #: Trames de parole qui, dans un énoncé ouvert, confirment une voix. 0 : pas d'événement.
    confirmation_trames: int = 0
    #: Le silence qui clôt un énoncé, en trames. 0 : `SILENCE_FIN_MS`.
    silence_fin_trames: int = 0
    #: Le silence où l'énoncé est peut-être fini : assez pour lancer la transcription en avance. 0 : pas d'événement.
    pause_trames: int = 0
    en_parole: bool = False
    _candidates: int = 0
    _voisees: int = 0
    #: La longueur de l'énoncé à la dernière pause, tant qu'aucune parole n'a repris depuis.
    _a_la_pause: int = 0
    _silence: int = 0
    _pre: deque = field(default_factory=lambda: deque(maxlen=_trames(PRE_ROLL_MS)))
    _enonce: list = field(default_factory=list)

    def pousser(self, trame: Any, p: float) -> list[dict[str, Any]]:
        if not self.en_parole:
            self._pre.append(trame)
            if p >= SEUIL_DEBUT:
                self._candidates += 1
            elif p < SEUIL_FIN:
                self._candidates = 0
            if self._candidates >= _trames(PAROLE_MIN_MS):
                self.en_parole = True
                self._silence = 0
                self._voisees = self._candidates
                self._enonce = list(self._pre)
                self._pre.clear()
                return [{"type": "debut_parole"}]
            return []

        self._enonce.append(trame)
        self._silence = self._silence + 1 if p < SEUIL_FIN else 0
        confirmee: list[dict[str, Any]] = []
        if self._silence == 0:
            self._a_la_pause = 0
        elif self._silence == self.pause_trames:
            self._a_la_pause = len(self._enonce)
            confirmee = [{"type": "pause_parole", "enonce": list(self._enonce)}]
        if p >= SEUIL_DEBUT:
            self._voisees += 1
            if self._voisees == self.confirmation_trames:
                confirmee = [*confirmee, {"type": "parole_confirmee"}]
        trop_long = len(self._enonce) >= ENONCE_MAX_S * 1000 // MS_PAR_TRAME
        if self._silence >= (self.silence_fin_trames or _trames(SILENCE_FIN_MS)) or trop_long:
            return [*confirmee, self._clore(tronque=trop_long)]
        return confirmee

    def enonce_courant(self) -> list:
        return self._enonce if self.en_parole else []

    def _clore(self, tronque: bool) -> dict[str, Any]:
        # Le silence final n'apporte rien à Whisper ; on en garde ~200 ms.
        garde = len(self._enonce) - max(0, self._silence - _trames(200))
        enonce = self._enonce[:garde]
        apres_pause = bool(self._a_la_pause)
        self.reinitialiser()
        return {"type": "fin_parole", "enonce": enonce, "tronque": tronque, "apres_pause": apres_pause}

    def reinitialiser(self) -> None:
        self.en_parole = False
        self._candidates = 0
        self._voisees = 0
        self._a_la_pause = 0
        self._silence = 0
        self._pre.clear()
        self._enonce = []


MODES = ("mains_libres", "appui", "eveil")


class Ecoute:
    """Une connexion d'écoute : des octets PCM en entrée, des événements
    en sortie. Le WebSocket n'est qu'un transport autour.

    Trois modes :
    * `mains_libres` — chaque énoncé détecté est rendu ;
    * `appui` — l'opérateur maintient le bouton, l'énoncé est ce qu'il a
      tenu ; le VAD ne sert qu'à refuser un appui sans parole ;
    * `eveil` — rien n'est rendu avant le mot d'éveil, puis un énoncé.
    """

    def __init__(self, mode: str = "mains_libres", *, vad: Any = None,
                 eveil: Any = None, confirmation_ms: int = 0, silence_fin_ms: int = 0,
                 pause_ms: int = 0) -> None:
        import numpy as np

        self.mode = mode if mode in MODES else "mains_libres"
        self._vad = vad or DetecteurDeParole()
        self._eveil = eveil
        self._segmenteur = Segmenteur(confirmation_trames=_trames(confirmation_ms) if confirmation_ms else 0,
                                      silence_fin_trames=_trames(silence_fin_ms) if silence_fin_ms else 0,
                                      pause_trames=_trames(pause_ms) if pause_ms else 0)
        self._reste = np.zeros(0, dtype=np.float32)
        self._appui: list | None = None
        self._parole_pendant_appui = 0
        self._eveille_jusqua: float = 0.0
        self._horloge = 0.0  # secondes d'audio reçues : l'horloge de l'écoute
        #: La dernière trame, mesurée : crête, énergie, décision du VAD —
        #: ce que le HUD du bureau affiche (backend/voice/hud.py).
        self.niveau: tuple[float, float, bool] = (0.0, 0.0, False)

    @property
    def ecoute_ouverte(self) -> bool:
        """Le micro est-il réellement écouté ? Faux en attente du mot
        d'éveil : l'opérateur n'a encore rien demandé, et le HUD n'a pas à
        s'afficher pour un micro qui ne fait que guetter un mot."""
        if self._appui is not None or self.mode != "eveil":
            return True
        return self._horloge <= self._eveille_jusqua or self._segmenteur.en_parole

    @property
    def parole_entendue(self) -> bool:
        """Le VAD a-t-il entendu une voix dans l'énoncé en cours ?

        Seule condition pour transcrire un sous-titre provisoire. Mesuré le
        2026-09-27 : en appui, un provisoire lancé sur la seule durée tenue
        — 0,3 s de silence puis le début d'une phrase — est revenu
        « Sous-titres réalisés par la communauté d'Amara.org »."""
        if self._appui is not None:
            return self._parole_pendant_appui >= _trames(PAROLE_MIN_MS)
        return self._segmenteur.en_parole

    def enonce_courant(self) -> Any:
        import numpy as np

        trames = self._appui if self._appui is not None else self._segmenteur.enonce_courant()
        return np.concatenate(trames) if trames else np.zeros(0, dtype=np.float32)

    def changer_mode(self, mode: str) -> None:
        if mode in MODES:
            self.mode = mode
            self._segmenteur.reinitialiser()
            self._eveille_jusqua = 0.0

    def appuyer(self) -> None:
        self._appui = []
        self._parole_pendant_appui = 0
        self._segmenteur.reinitialiser()

    def relacher(self) -> list[dict[str, Any]]:
        trames, self._appui = self._appui, None
        if not trames:
            return [{"type": "rien", "raison": "appui vide"}]
        if self._parole_pendant_appui < _trames(PAROLE_MIN_MS):
            # Whisper, lui, aurait « entendu » quelque chose.
            return [{"type": "rien", "raison": "aucune parole détectée"}]
        return [{"type": "fin_parole", "enonce": trames, "tronque": False}]

    def pousser(self, pcm16: bytes) -> list[dict[str, Any]]:
        import numpy as np

        entree = np.frombuffer(pcm16[: len(pcm16) - len(pcm16) % 2], dtype="<i2")
        self._reste = np.concatenate([self._reste, entree.astype(np.float32) / 32768.0])
        evenements: list[dict[str, Any]] = []
        while len(self._reste) >= TRAME:
            trame, self._reste = self._reste[:TRAME], self._reste[TRAME:]
            self._horloge += TRAME / FREQUENCE
            evenements.extend(self._trame(trame))
        return evenements

    def _trame(self, trame: Any) -> list[dict[str, Any]]:
        import numpy as np

        p = self._vad.probabilite(trame)
        self.niveau = (float(np.max(np.abs(trame))), float(np.sqrt(np.mean(trame * trame))),
                       p >= SEUIL_DEBUT)

        if self._appui is not None:
            if len(self._appui) < 2 * ENONCE_MAX_S * 1000 // MS_PAR_TRAME:
                self._appui.append(trame)
            if p >= SEUIL_DEBUT:
                self._parole_pendant_appui += 1
            return []

        if self.mode == "appui":
            # Micro ouvert sans bouton tenu : on écoute quand même, pour
            # l'interruption — un opérateur qui parle par-dessus l'Assistant
            # doit pouvoir le faire taire sans chercher le bouton.
            evts = self._segmenteur.pousser(trame, p)
            return [e for e in evts if e["type"] == "debut_parole"]

        if self.mode == "eveil" and self._horloge > self._eveille_jusqua:
            if self._segmenteur.en_parole:
                pass  # l'énoncé ouvert après l'éveil va jusqu'à sa fin
            else:
                score = self._eveil.pousser(trame) if self._eveil else 0.0
                if score >= SEUIL_EVEIL:
                    self._eveil.reinitialiser()
                    self._segmenteur.reinitialiser()
                    self._eveille_jusqua = self._horloge + ATTENTE_APRES_EVEIL_S
                    return [{"type": "eveil", "score": round(score, 3)}]
                return []

        evts = self._segmenteur.pousser(trame, p)
        if self.mode == "eveil" and any(e["type"] == "fin_parole" for e in evts):
            self._eveille_jusqua = 0.0  # un énoncé par éveil
        return evts
