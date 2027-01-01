"""Pocket TTS (Kyutai) : le moteur qui *parle* avec les voix que Qwen3-TTS a *créées*.

## Le partage des rôles (décision opérateur du 2026-10-15, `docs/INTEGRATIONS.md`)

Qwen3-TTS crée une voix (conception par description, ou clonage) et en tire un
**audio de référence**, rangé dans le profil (`profils.poser_reference`). Il est
lent (35 à 115 s par phrase sur CPU, mesuré) et ne sert jamais le chat vocal.
Pocket TTS, léger et CPU, lit cet audio de référence, en tire une **empreinte de
voix** (`rendus/pocket_tts.safetensors`) puis parle avec : seul l'audio voyage
entre les deux moteurs, jamais des paramètres internes.

Le rendu d'un profil est la pièce qui manquait : `profils.rendus[moteur]` existait
(`a_preparer`, `pret`, `erreur`), personne ne l'alimentait, et `contextes` répondait
`profil_applique: false` faute de moteur qui lise un profil.

## Ce que ce module garantit

* Une voix `profil/<id>` n'est « disponible » que si le moteur est installé **et**
  si l'empreinte du profil est `pret` et présente. Sinon `choisir_synthese`
  prend une autre voix prête en le disant (`X-Hermes-Repli`), jamais en silence.
* Une voix `pocket/<nom>` est une voix toute faite de Kyutai : elle sert les installations neuves, qui n'ont pas
  encore créé de profil. Depuis le retrait de Supertonic (2026-12-28), c'est le seul moteur qui parle.
* Le worker est résident (chargement ~secondes, une fois), arrêté après
  `INACTIVITE_S` sans demande : 0 de VRAM, mais de la RAM qu'on ne garde pas pour rien.
* Une réponse sans fichier audio est un échec, pas un succès (`GenerationEchouee`).
"""
from __future__ import annotations

import atexit
import json
import logging
import os
import queue
import re
import subprocess
import tempfile
import threading
from pathlib import Path
from typing import Any

from backend.core import etat
from backend.security.sous_processus import GROUPE_PROPRE, environnement_minimal, terminer_groupe
from backend.voice import installation, profils, vitesse
from backend.voice.text_to_speech import TextToSpeechProvider

logger = logging.getLogger("hermes_os.voice")

MOTEUR = "pocket_tts"
SCRIPT = Path(__file__).with_name("_pocket_tts_worker.py")
FICHIER_EMPREINTE = "pocket_tts.safetensors"
#: Un modèle par langue, et la voix toute faite qui la parle sans accent.
DOSSIER_DE_LANGUE = {"fr": "french", "en": "english"}
VOIX_TOUTE_FAITE = {"fr": "estelle", "en": "alba"}
#: Livrées avec Hermes OS : Kyutai publie l'enregistrement de Fabieng (CC0), pas son empreinte, et la tirer demande le
#: modèle de clonage, que les autres machines n'ont pas.
VOIX_LIVREES = Path(__file__).with_name("voix")
VOIX_EN_PLUS = {"fr": ("fabieng",), "en": ()}
_NOM = re.compile(r"^[a-z][a-z0-9_]{0,40}$")
#: Le chargement du modèle (219 Mo) puis une phrase ; la création d'une empreinte lit tout l'échantillon.
DELAI_CHARGEMENT_S = 180.0
DELAI_REQUETE_S = 120.0
#: Au-delà, le worker s'arrête : il ne sert qu'aux voix de profil, pas à chaque phrase du chat.
INACTIVITE_S = 600.0


class MoteurIndisponible(RuntimeError):
    """Refus avant tout calcul (moteur absent, empreinte pas prête) — pas un échec du modèle."""


class GenerationEchouee(RuntimeError):
    pass


def python_worker() -> Path:
    # Chemin absolu de l'interpréteur du venv dédié — jamais `sys.executable`, dont `.venv` n'a ni torch ni
    # pocket-tts (voir `qwen3tts.python_worker`).
    return etat.resoudre_racine() / "venvs" / "pocket-tts" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def _modele_present(poids: Path) -> bool:
    return bool(_langues_de(poids))


def _langues_de(poids: Path) -> list[str]:
    return [code for code, nom in DOSSIER_DE_LANGUE.items()
            if any((poids / jeu / "languages" / nom / "model.safetensors").is_file() for jeu in ("synthese", "clonage"))]


def langues() -> list[str]:
    """Les langues dont le modèle est sur cette machine, le français d'abord."""
    return _langues_de(dossier_poids())


def dossier_bibliotheque() -> Path:
    """Là où l'installateur range les poids : sur le disque que la personne a choisi pour ses modèles."""
    from backend.voice.locale import dossier_des_modeles

    return dossier_des_modeles() / "PocketTTS"


def dossier_poids() -> Path:
    ici, bibliotheque = installation.dossier_moteur(MOTEUR) / "poids", dossier_bibliotheque()
    return bibliotheque if not _modele_present(ici) and _modele_present(bibliotheque) else ici


def statut() -> tuple[str, str]:
    manque = []
    if not python_worker().is_file():
        manque.append("environnement Python (`venvs/pocket-tts`) non préparé")
    if installation.lire_etat(MOTEUR)["statut"] != "installe" and not _modele_present(dossier_bibliotheque()):
        manque.append("poids non installés")
    if manque:
        return "dependance_manquante", " ; ".join(manque)
    return "non_verifie", "installé, jamais synthétisé sur cette machine"


def _options_echantillonnage() -> dict[str, str]:
    """Les réglages de l'opérateur (`reglages_moteurs`), passés au worker qui les fixe au chargement."""
    from backend.voice import reglages_moteurs

    r = reglages_moteurs.lire(MOTEUR)
    return {"HERMES_POCKET_TEMP": str(r["temperature"]), "HERMES_POCKET_EOS": str(r["seuil_fin"]),
            "HERMES_POCKET_PAS": str(int(r["pas_echantillonneur"]))}


def _suivre(flux: Any, lignes: queue.Queue[str]) -> None:
    """Un fil plutôt que `selectors` : Windows ne sait pas attendre un tube avec `select`. La ligne vide dit la fin."""
    try:
        for ligne in flux:
            lignes.put(ligne)
    except (OSError, ValueError):
        pass
    lignes.put("")


class _Worker:
    """Le processus résident : une requête à la fois, redémarré s'il est mort."""

    def __init__(self, interpreteur: Path | None = None, script: Path | None = None,
                 poids: Path | None = None, langue: str = "fr") -> None:
        self._langue = langue
        self._interpreteur, self._script, self._poids = interpreteur, script, poids
        self._verrou = threading.Lock()
        self._proc: subprocess.Popen | None = None
        self._minuteur: threading.Timer | None = None
        self._lignes: queue.Queue[str] = queue.Queue()
        self.clonage = False

    def _lire_ligne(self, delai: float) -> dict[str, Any]:
        assert self._proc is not None
        try:
            ligne = self._lignes.get(timeout=delai)
        except queue.Empty:
            raise GenerationEchouee(f"le worker n'a pas répondu en {delai:.0f} s") from None
        if not ligne:
            raise GenerationEchouee(f"le worker s'est arrêté (code {self._proc.poll()})")
        try:
            return json.loads(ligne)
        except ValueError as e:
            raise GenerationEchouee(f"réponse illisible du worker : {ligne[:200]!r}") from e

    def _demarrer(self) -> None:
        python = self._interpreteur or python_worker()
        poids = self._poids or dossier_poids()
        if not python.is_file() or not poids.is_dir():
            raise MoteurIndisponible("Pocket TTS n'est pas prêt : " + statut()[1])
        self._proc = subprocess.Popen(
            [str(python), "-I", "-X", "utf8", str(self._script or SCRIPT)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, text=True, encoding="utf-8", bufsize=1,
            env=environnement_minimal({"HERMES_POCKET_POIDS": str(poids), "HERMES_POCKET_LANGUE": DOSSIER_DE_LANGUE[self._langue],
                                       **_options_echantillonnage()}),
            **GROUPE_PROPRE)
        self._lignes = queue.Queue()
        threading.Thread(target=_suivre, args=(self._proc.stdout, self._lignes), daemon=True, name="pocket-tts").start()
        try:
            pret = self._lire_ligne(DELAI_CHARGEMENT_S)
        except BaseException:
            self.arreter_sans_verrou()
            raise
        if not pret.get("ok") or not pret.get("pret"):
            self.arreter_sans_verrou()
            raise GenerationEchouee(str(pret.get("erreur", "chargement sans message")))
        self.clonage = bool(pret.get("clonage"))

    def reveiller(self) -> None:
        with self._verrou:
            if self._proc is None or self._proc.poll() is not None:
                self._demarrer()
            self._armer()

    def _armer(self) -> None:
        if self._minuteur:
            self._minuteur.cancel()
        self._minuteur = threading.Timer(INACTIVITE_S, self.arreter)
        self._minuteur.daemon = True
        self._minuteur.start()

    def appeler(self, requete: dict[str, Any], delai: float = DELAI_REQUETE_S) -> dict[str, Any]:
        with self._verrou:
            if self._minuteur:
                self._minuteur.cancel()
            if self._proc is None or self._proc.poll() is not None:
                self._demarrer()
            assert self._proc is not None and self._proc.stdin is not None
            try:
                self._proc.stdin.write(json.dumps(requete, ensure_ascii=False) + "\n")
                self._proc.stdin.flush()
                reponse = self._lire_ligne(delai)
            except (BrokenPipeError, GenerationEchouee):
                # Un worker qui ne répond plus ne reçoit pas la requête suivante : on le tue, il repartira.
                self.arreter_sans_verrou()
                raise
            finally:
                self._armer()
            return reponse

    def arreter_sans_verrou(self) -> None:
        if self._proc is not None:
            terminer_groupe(self._proc)
            self._proc = None

    def arreter(self) -> None:
        with self._verrou:
            if self._minuteur:
                self._minuteur.cancel()
            self.arreter_sans_verrou()


_worker = _Worker()
#: Un programme à part, démarré à la première phrase anglaise seulement : personne ne paie deux modèles en mémoire pour rien.
_worker_anglais = _Worker(langue="en")


def _worker_de(langue: str) -> _Worker:
    return _worker_anglais if langue == "en" else _worker


def arreter() -> None:
    _worker.arreter()
    _worker_anglais.arreter()


atexit.register(arreter)


def reveiller() -> None:
    if statut()[0] != "dependance_manquante" and langues():
        _worker_de(langues()[0]).reveiller()


def chemin_empreinte(profil_id: str) -> Path:
    return profils.chemin_rendu(profil_id, FICHIER_EMPREINTE)


def preparer_rendu(profil_id: str, *, worker: _Worker | None = None) -> dict[str, Any]:
    """Tirer de l'audio de référence d'un profil l'empreinte que Pocket TTS lit, et le noter dans le profil.

    Aucun échec n'est caché : le rendu passe `erreur` avec la cause, ou `a_preparer` quand c'est le moteur qui
    manque (rien n'a été tenté). Le profil garde sa référence dans tous les cas."""
    p = profils.lire(profil_id)
    ref = profils.chemin_reference(profil_id)
    if ref is None:
        return profils.marquer_rendu(profil_id, MOTEUR, "a_preparer", "aucun échantillon de référence")
    etat_m, detail = statut()
    if etat_m == "dependance_manquante" and worker is None:
        return profils.marquer_rendu(profil_id, MOTEUR, "a_preparer", f"Pocket TTS indisponible : {detail}")
    sortie = chemin_empreinte(profil_id)
    sortie.unlink(missing_ok=True)
    try:
        r = (worker or _worker).appeler({"operation": "exporter", "reference": str(ref), "sortie": str(sortie)})
    except (GenerationEchouee, MoteurIndisponible) as e:
        return profils.marquer_rendu(profil_id, MOTEUR, "erreur", str(e)[:300])
    if not r.get("ok"):
        return profils.marquer_rendu(profil_id, MOTEUR, "erreur", str(r.get("erreur", "échec sans message"))[:300])
    if not sortie.is_file() or sortie.stat().st_size == 0:
        # Un « ok » sans fichier est un faux succès : on ne le répète pas.
        return profils.marquer_rendu(profil_id, MOTEUR, "erreur", "le worker annonce un succès mais aucune empreinte n'existe")
    logger.info("Pocket TTS : empreinte du profil %s prête (%s)", p["id"], p.get("nom", ""))
    return profils.marquer_rendu(profil_id, MOTEUR, "pret", f"empreinte tirée de la référence en {r.get('temps_s', '?')} s")


def rendu_pret(profil_id: str) -> bool:
    try:
        p = profils.lire(profil_id)
    except profils.ProfilErreur:
        return False
    r = (p.get("rendus") or {}).get(MOTEUR) or {}
    f = profils.chemin_rendu(profil_id, FICHIER_EMPREINTE)
    return r.get("statut") == "pret" and f.is_file() and f.stat().st_size > 0


def profils_prets() -> list[dict[str, Any]]:
    """Les profils dont Pocket TTS peut parler, au format de `preferences.voix_serveur()`."""
    voix = []
    for p in profils.lister():
        if rendu_pret(p["id"]):
            voix.append({"id": f"profil/{p['id']}", "famille": "profil", "nom": p.get("nom") or p["id"],
                         "debit_reglable": True})
    return voix


def chemin_voix_toute_faite(nom: str, langue: str = "fr") -> Path | None:
    if not _NOM.match(nom) or langue not in langues():
        return None
    dossier = DOSSIER_DE_LANGUE[langue]
    return next((f for f in (dossier_poids() / "synthese" / "languages" / dossier / "embeddings" / f"{nom}.safetensors",
                             VOIX_LIVREES / dossier / f"{nom}.safetensors") if f.is_file()), None)


def noms_toutes_faites(langue: str) -> list[str]:
    """La voix de base, celles livrées, puis celles ajoutées depuis le catalogue (`catalogue_voix`)."""
    dossier = dossier_poids() / "synthese" / "languages" / DOSSIER_DE_LANGUE[langue] / "embeddings"
    ajoutees = sorted(f.stem for f in dossier.glob("*.safetensors"))
    return [n for n in dict.fromkeys((VOIX_TOUTE_FAITE[langue], *VOIX_EN_PLUS[langue], *ajoutees)) if chemin_voix_toute_faite(n, langue)]


def voix_pretes() -> list[dict[str, Any]]:
    """Tout ce qui peut parler maintenant : les voix de l'opérateur, puis la voix toute faite."""
    if statut()[0] == "dependance_manquante":
        return []
    return profils_prets() + [{"id": f"pocket/{nom}", "famille": "pocket", "nom": nom.replace("_", " ").title(), "debit_reglable": True}
                              for nom in dict.fromkeys(n for langue in langues() for n in noms_toutes_faites(langue))]


def langue_par_defaut() -> str:
    """Le français, sauf sur une machine où seul l'anglais est installé."""
    return "en" if langues() == ["en"] else "fr"


class PocketTtsLocal(TextToSpeechProvider):
    """Parler avec la voix d'un profil (`profil/<id>`) ou une voix toute faite (`pocket/<nom>`). Ne charge rien tant
    qu'on ne synthétise pas."""

    def __init__(self, voix: str, *, famille: str = "profil", debit: float = 1.0,
                 worker: _Worker | None = None) -> None:
        self._voix, self._famille, self._debit = voix, famille, debit
        self._worker = worker

    def _empreinte(self, langue: str = "fr") -> Path | None:
        """Une empreinte ne vaut que pour le modèle qui l'a faite : celles des profils sont françaises."""
        if self._famille == "pocket":
            return chemin_voix_toute_faite(self._voix, langue)
        return chemin_empreinte(self._voix) if langue == "fr" and rendu_pret(self._voix) else None

    def voix_pour(self, langue: str) -> tuple[str, Path] | None:
        """(langue parlée, empreinte). Une voix qui ne parle pas cette langue la laisse à la voix toute faite qui la parle."""
        for code in dict.fromkeys([langue, *langues(), "fr"]):
            if code in DOSSIER_DE_LANGUE:
                empreinte = self._empreinte(code) or (
                    chemin_voix_toute_faite(VOIX_TOUTE_FAITE[code], code) if code == langue else None)
                if empreinte:
                    return code, empreinte
        return None

    def is_available(self) -> bool:
        if self._worker is None and statut()[0] == "dependance_manquante":
            return False
        return any(self._empreinte(code) for code in DOSSIER_DE_LANGUE)

    def get_name(self) -> str:
        return f"{self._famille}/{self._voix}"

    def get_voices(self, language: str = "fr") -> list[str]:
        return [self._voix] if self.is_available() else []

    def synthesize(self, text: str, voice: str = "default", language: str = "fr") -> bytes:
        if not self.is_available():
            raise MoteurIndisponible(f"la voix {self.get_name()} n'est pas prête pour Pocket TTS")
        code, empreinte = self.voix_pour((language or "fr")[:2].lower()) or ("fr", chemin_empreinte(self._voix))
        with tempfile.TemporaryDirectory(prefix="pocket-tts-") as d:
            sortie = Path(d) / "sortie.wav"
            r = (self._worker or _worker_de(code)).appeler({
                "operation": "synthetiser", "voix": str(empreinte),
                "texte": text, "sortie": str(sortie)})
            if not r.get("ok"):
                raise GenerationEchouee(str(r.get("erreur", "échec sans message")))
            if not sortie.is_file() or sortie.stat().st_size == 0:
                raise GenerationEchouee("le worker annonce un succès mais aucun audio n'existe")
            return vitesse.appliquer(sortie.read_bytes(), self._debit)
