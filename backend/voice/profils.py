"""La bibliothèque de profils vocaux.

## Contrat à deux couches

Un profil porte une **référence** (l'audio d'origine, sa transcription, d'où
il vient) et des **rendus** par moteur (`rendus[moteur]` : `a_preparer`,
`pret` ou `erreur`). Les paramètres internes d'un moteur ne se transfèrent
pas à un autre : seul l'audio de référence voyage, et chaque moteur en tire
sa propre représentation de la voix. C'est ce qui permet qu'une voix créée
avec un moteur lourd serve ensuite au chat avec un moteur léger.

## Ce que ce module garantit

- **L'identifiant est un UUID**, jamais dérivé du nom : un nom de profil ne
  peut donc pas devenir un chemin (`../../x`).
- **Aucun chemin ne sort de la bibliothèque** : l'identifiant est validé,
  le dossier résolu doit rester sous la racine, un lien symbolique est refusé.
- **Écriture atomique** (`core/ecriture_atomique`) : un `profil.json`
  tronqué ne se relit jamais comme « aucun profil ».
- **Le clonage exige un consentement attesté et horodaté** ; sans lui, la
  création échoue au lieu de le supposer.
- **On ne supprime pas ce qui sert** : le profil par défaut, ou un profil
  cité par un contexte, refuse la suppression.
- **Un audio se valide sur ses octets** (en-tête WAV décodé, durée, taille,
  silence), jamais sur son extension.

Rien ici ne charge de modèle ni ne parle à un moteur : ce module range des
fichiers et dit la vérité sur eux.
"""
from __future__ import annotations

import io
import json
import re
import shutil
import uuid
import wave
import zipfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

from backend.core import etat
from backend.core.ecriture_atomique import ecrire_octets, ecrire_texte

SCHEMA = 1
ORIGINES = ("predefinie", "description", "echantillon")
STATUTS_RENDU = ("a_preparer", "pret", "erreur")

#: Bornes d'un échantillon de référence. Moins de 3 s ne porte pas assez de
#: timbre pour un clonage ; au-delà de 60 s on ne gagne rien et on paie en
#: transcription.
DUREE_MIN_S = 3.0
DUREE_MAX_S = 60.0
TAILLE_MAX_OCTETS = 20 * 1024 * 1024
#: Un échantillon dont le niveau efficace est sous ce seuil (sur 32768) est
#: du silence ou presque : le refuser vaut mieux que cloner du bruit.
RMS_MIN = 40.0
TAILLE_ARCHIVE_MAX = 40 * 1024 * 1024

_ID = re.compile(r"^[0-9a-f]{32}$")
_NOM_MAX = 80
_DESC_MAX = 2000
_TRANSCRIPTION_MAX = 4000


class ProfilErreur(ValueError):
    """Base des refus : le message est montrable tel quel à l'opérateur."""


class ProfilIntrouvable(ProfilErreur):
    pass


class ConsentementRequis(ProfilErreur):
    pass


class AudioInvalide(ProfilErreur):
    pass


class SuppressionRefusee(ProfilErreur):
    pass


class ArchiveInvalide(ProfilErreur):
    pass


@dataclass(frozen=True)
class MesureAudio:
    duree_s: float
    echantillonnage: int
    canaux: int
    rms: float


def maintenant() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def dossier_bibliotheque() -> Path:
    # `resoudre_racine` et non `racine()` : ce dernier est mis en cache pour
    # le processus, et un test (ou une instance de prévisualisation) qui pose
    # `HERMES_DATA_DIR` écrirait quand même dans la racine réelle.
    d = etat.resoudre_racine() / "voix" / "profils"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _dossier(profil_id: str) -> Path:
    """Le dossier d'un profil — ou un refus. Le seul endroit où un
    identifiant venu de l'extérieur devient un chemin."""
    if not isinstance(profil_id, str) or not _ID.fullmatch(profil_id):
        raise ProfilIntrouvable("identifiant de profil invalide")
    racine = dossier_bibliotheque()
    d = racine / profil_id
    if d.is_symlink():
        raise ProfilIntrouvable("profil refusé : lien symbolique")
    if d.exists() and d.resolve().parent != racine.resolve():
        raise ProfilIntrouvable("profil hors de la bibliothèque")
    return d


def _fichier(profil_id: str) -> Path:
    return _dossier(profil_id) / "profil.json"


def _nettoyer_nom(nom: Any) -> str:
    nom = " ".join(str(nom or "").split())
    if not nom:
        raise ProfilErreur("le profil doit avoir un nom")
    return nom[:_NOM_MAX]


def _ecrire(p: dict[str, Any]) -> None:
    p["modifie_le"] = maintenant()
    ecrire_texte(_fichier(p["id"]), json.dumps(p, ensure_ascii=False, indent=2))


def lire(profil_id: str) -> dict[str, Any]:
    fichier = _fichier(profil_id)
    try:
        brut = json.loads(fichier.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ProfilIntrouvable(f"profil {profil_id} introuvable") from None
    except (OSError, ValueError) as e:
        raise ProfilIntrouvable(f"profil {profil_id} illisible : {e}") from e
    if not isinstance(brut, dict) or brut.get("id") != profil_id:
        raise ProfilIntrouvable(f"profil {profil_id} : contenu incohérent")
    return brut


def lister() -> list[dict[str, Any]]:
    """Les profils lisibles, par date de création. Un dossier corrompu est
    sauté — il ne doit pas cacher les autres — mais reste sur le disque."""
    profils: list[dict[str, Any]] = []
    for d in sorted(dossier_bibliotheque().iterdir()):
        if not d.is_dir() or d.is_symlink() or not _ID.fullmatch(d.name):
            continue
        try:
            profils.append(lire(d.name))
        except ProfilErreur:
            continue
    return sorted(profils, key=lambda p: (p.get("cree_le", ""), p["id"]))


def identifiant_par_defaut() -> str | None:
    return next((p["id"] for p in lister() if p.get("par_defaut")), None)


def creer(*, nom: str, origine: str, description: str = "",
          consentement: bool = False, attestant: str = "",
          voix_predefinie: str = "") -> dict[str, Any]:
    if origine not in ORIGINES:
        raise ProfilErreur(f"origine inconnue : {origine}")
    if origine == "echantillon" and not consentement:
        raise ConsentementRequis(
            "le clonage d'une voix exige d'attester que la personne y consent")
    if origine == "predefinie" and not voix_predefinie:
        raise ProfilErreur("un profil prédéfini nomme sa voix (`famille/nom`)")
    pid = uuid.uuid4().hex
    horodatage = maintenant()
    profil: dict[str, Any] = {
        "schema": SCHEMA, "id": pid, "nom": _nettoyer_nom(nom), "origine": origine,
        "description": str(description or "")[:_DESC_MAX],
        "voix_predefinie": voix_predefinie, "par_defaut": False,
        "consentement": ({"atteste": True, "horodatage": horodatage,
                          "attestant": str(attestant or "")[:_NOM_MAX]}
                         if origine == "echantillon" else None),
        "reference": None, "rendus": {}, "cree_le": horodatage,
    }
    _dossier(pid).mkdir(parents=True)
    _ecrire(profil)
    return profil


def renommer(profil_id: str, nom: str) -> dict[str, Any]:
    p = lire(profil_id)
    p["nom"] = _nettoyer_nom(nom)
    _ecrire(p)
    return p


def definir_defaut(profil_id: str) -> dict[str, Any]:
    cible = lire(profil_id)
    for p in lister():
        if p["id"] != profil_id and p.get("par_defaut"):
            p["par_defaut"] = False
            _ecrire(p)
    cible["par_defaut"] = True
    _ecrire(cible)
    return cible


def mesurer_wav(octets: bytes) -> MesureAudio:
    """Décoder l'en-tête et les trames : taille, format, durée, niveau.

    Seul le WAV PCM est accepté — c'est ce que produisent les moteurs, et le
    seul format qu'on sache valider sans dépendance ajoutée. Un autre format
    est refusé avec ce motif, pas converti en silence."""
    if len(octets) > TAILLE_MAX_OCTETS:
        raise AudioInvalide(f"échantillon trop gros ({len(octets) // 1024} Kio, "
                            f"max {TAILLE_MAX_OCTETS // 1024} Kio)")
    try:
        with wave.open(io.BytesIO(octets)) as w:
            canaux, largeur, fs, n = w.getnchannels(), w.getsampwidth(), w.getframerate(), w.getnframes()
            trames = w.readframes(n)
    except (wave.Error, EOFError) as e:
        raise AudioInvalide(f"WAV PCM illisible ({e}) — seul le WAV est accepté") from e
    if largeur != 2:
        raise AudioInvalide(f"WAV {8 * largeur} bits non pris en charge (16 bits attendus)")
    if fs <= 0 or n <= 0:
        raise AudioInvalide("échantillon vide")
    duree = n / fs
    if duree < DUREE_MIN_S:
        raise AudioInvalide(f"échantillon trop court ({duree:.1f} s, min {DUREE_MIN_S:.0f} s)")
    if duree > DUREE_MAX_S:
        raise AudioInvalide(f"échantillon trop long ({duree:.0f} s, max {DUREE_MAX_S:.0f} s)")
    import array
    import math
    pcm = array.array("h")
    pcm.frombytes(trames[: len(trames) - len(trames) % 2])
    rms = math.sqrt(sum(s * s for s in pcm) / len(pcm)) if len(pcm) else 0.0
    if rms < RMS_MIN:
        raise AudioInvalide("échantillon silencieux : aucun signal exploitable")
    return MesureAudio(round(duree, 2), fs, canaux, round(rms, 1))


def poser_reference(profil_id: str, wav: bytes, *, transcription: str = "",
                    origine_moteur: str = "") -> dict[str, Any]:
    """Attacher l'audio de référence. Invalide les rendus : ils dérivaient de
    l'ancienne référence, ils repassent à `a_preparer`."""
    p = lire(profil_id)
    mesure = mesurer_wav(wav)
    ecrire_octets(_dossier(profil_id) / "reference.wav", wav)
    p["reference"] = {
        "fichier": "reference.wav", "transcription": str(transcription or "")[:_TRANSCRIPTION_MAX],
        "origine_moteur": origine_moteur, "duree_s": mesure.duree_s,
        "echantillonnage": mesure.echantillonnage, "rms": mesure.rms,
        "pose_le": maintenant(),
    }
    p["rendus"] = {m: {"statut": "a_preparer", "detail": "référence modifiée"} for m in p["rendus"]}
    _ecrire(p)
    return p


def chemin_reference(profil_id: str) -> Path | None:
    p = lire(profil_id)
    if not p.get("reference"):
        return None
    f = _dossier(profil_id) / "reference.wav"
    return f if f.is_file() and not f.is_symlink() else None


def effacer_reference(profil_id: str) -> dict[str, Any]:
    """Supprimer la source audio (choix de l'opérateur) ; le profil reste, ses
    rendus déjà prêts aussi — mais plus aucun ne pourra être refait."""
    p = lire(profil_id)
    (_dossier(profil_id) / "reference.wav").unlink(missing_ok=True)
    p["reference"] = None
    _ecrire(p)
    return p


def chemin_rendu(profil_id: str, nom: str) -> Path:
    """Où un moteur range ce qu'il a tiré de la référence (par exemple l'empreinte de voix de Pocket TTS).

    `nom` est un nom de fichier fixe, jamais une saisie : le dossier `rendus/` appartient au profil et part avec
    lui à la suppression ; l'export ZIP ne l'emporte pas (voir `exporter`)."""
    d = _dossier(profil_id) / "rendus"
    d.mkdir(parents=True, exist_ok=True)
    return d / nom


def marquer_rendu(profil_id: str, moteur: str, statut: str, detail: str = "") -> dict[str, Any]:
    if statut not in STATUTS_RENDU:
        raise ProfilErreur(f"statut de rendu inconnu : {statut}")
    p = lire(profil_id)
    p["rendus"][moteur] = {"statut": statut, "detail": detail, "le": maintenant()}
    _ecrire(p)
    return p


def dupliquer(profil_id: str, nom: str = "") -> dict[str, Any]:
    """Copie sous un nouvel UUID. Le consentement suit la référence copiée ;
    les rendus ne suivent pas (ils appartiennent à un moteur et à une voix)."""
    src = lire(profil_id)
    copie = dict(src)
    pid = uuid.uuid4().hex
    copie.update(id=pid, nom=_nettoyer_nom(nom or f"{src['nom']} (copie)"),
                 par_defaut=False, cree_le=maintenant(),
                 rendus={m: {"statut": "a_preparer", "detail": "copie"} for m in src["rendus"]})
    _dossier(pid).mkdir(parents=True)
    ref = chemin_reference(profil_id)
    if ref:
        shutil.copyfile(ref, _dossier(pid) / "reference.wav")
    _ecrire(copie)
    return copie


def supprimer(profil_id: str, *, references: Iterable[str] = ()) -> None:
    """Supprimer un profil — sauf s'il sert encore.

    `references` : les identifiants cités ailleurs (contextes de la passe 3).
    Le refus nomme la raison ; il n'y a pas de suppression forcée."""
    p = lire(profil_id)
    if p.get("par_defaut"):
        raise SuppressionRefusee("c'est le profil par défaut : choisissez-en un autre d'abord")
    if profil_id in set(references):
        raise SuppressionRefusee("ce profil est utilisé par un contexte vocal")
    d = _dossier(profil_id)
    # `rendus/` est un sous-dossier : l'ancienne boucle `unlink` y aurait échoué (IsADirectoryError).
    shutil.rmtree(d)


# ── échange ─────────────────────────────────────────────────────────

def exporter(profil_id: str) -> bytes:
    """Archive ZIP `profil.json` + `reference.wav`. Les rendus ne sont pas
    exportés : ils se refont depuis la référence, sur la machine qui importe."""
    p = lire(profil_id)
    p = {**p, "rendus": {}, "par_defaut": False}
    sortie = io.BytesIO()
    with zipfile.ZipFile(sortie, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("profil.json", json.dumps(p, ensure_ascii=False, indent=2))
        ref = chemin_reference(profil_id)
        if ref:
            z.writestr("reference.wav", ref.read_bytes())
    return sortie.getvalue()


def importer(archive: bytes) -> dict[str, Any]:
    """Importer une archive **sans lui faire confiance** : seuls les deux
    noms attendus sont lus, la taille décompressée est bornée, l'identifiant
    est regénéré (celui de l'archive n'est jamais réutilisé) et l'audio est
    revalidé. Un clonage sans consentement dans l'archive est refusé."""
    if len(archive) > TAILLE_ARCHIVE_MAX:
        raise ArchiveInvalide("archive trop grosse")
    try:
        z = zipfile.ZipFile(io.BytesIO(archive))
    except zipfile.BadZipFile as e:
        raise ArchiveInvalide("archive illisible") from e
    with z:
        noms = {i.filename: i for i in z.infolist()}
        if "profil.json" not in noms or not set(noms) <= {"profil.json", "reference.wav"}:
            raise ArchiveInvalide("contenu inattendu : seuls profil.json et reference.wav sont admis")
        if any(i.file_size > TAILLE_MAX_OCTETS for i in noms.values()):
            raise ArchiveInvalide("fichier trop gros dans l'archive")
        try:
            src = json.loads(z.read("profil.json"))
        except ValueError as e:
            raise ArchiveInvalide("profil.json illisible") from e
        wav = z.read("reference.wav") if "reference.wav" in noms else None
    if not isinstance(src, dict):
        raise ArchiveInvalide("profil.json n'est pas un objet")
    origine = src.get("origine")
    consent = src.get("consentement") or {}
    if origine == "echantillon" and not consent.get("atteste"):
        raise ConsentementRequis("l'archive clone une voix sans consentement attesté")
    try:
        p = creer(nom=src.get("nom"), origine=origine, description=src.get("description", ""),
                  consentement=bool(consent.get("atteste")), attestant=consent.get("attestant", ""),
                  voix_predefinie=str(src.get("voix_predefinie", "")))
    except ProfilErreur as e:
        raise ArchiveInvalide(str(e)) from e
    if wav is not None:
        try:
            p = poser_reference(p["id"], wav,
                                transcription=(src.get("reference") or {}).get("transcription", ""),
                                origine_moteur=(src.get("reference") or {}).get("origine_moteur", ""))
        except AudioInvalide:
            supprimer(p["id"])
            raise
    return p
