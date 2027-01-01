"""Installer un moteur vocal — depuis le manifeste, et nulle part ailleurs.

## Ce que ça interdit

- **Aucune source venue d'une saisie.** Le dépôt, la révision et les fichiers
  viennent de `config/voice_engines.yaml` ; la route ne reçoit qu'un
  identifiant de moteur, vérifié contre ce manifeste.
- **Aucune installation d'un moteur non autorisé** (`installable: false`).
- **Aucune empreinte inventée.** Tant que le manifeste ne porte pas de
  `revision`/`sha256`, le moteur est « non épinglé » : on refuse, sauf
  `accepter_non_epingle` (accord explicite). On enregistre alors les sha256
  *réellement reçus* dans `installation.json` — la preuve de ce qui est
  sur disque, pas une promesse.
- **Aucune activation à moitié faite.** Le téléchargement va dans un dossier
  temporaire voisin ; il n'est renommé en `poids/` (atomique, même volume)
  qu'après contrôle. Une annulation ou un échec le supprime.
- **Une installation à la fois**, et une installation « en cours » que plus
  aucun processus ne porte se relit `interrompu`, pas `en_cours`.

Ce module télécharge des **poids**. Il ne construit pas l'environnement
Python du moteur (torch ROCm) : cette étape reste à mesurer sur la carte et
est annoncée `environnement: non_prepare`, jamais supposée.
"""
from __future__ import annotations

import functools
import hashlib
import json
import os
import shutil
import tempfile
import threading
from pathlib import Path
from typing import Any, Callable

import yaml

from backend.core import etat
from backend.core.ecriture_atomique import ecrire_texte
from backend.voice.profils import maintenant

MANIFESTE = Path(__file__).resolve().parents[2] / "config" / "voice_engines.yaml"
#: Espace laissé libre en plus de la taille attendue, pour que l'installation
#: n'asphyxie pas le disque du système.
MARGE_DISQUE_OCTETS = 5 * 1024**3
#: Sans taille déclarée au manifeste (non épinglé), on exige au moins ceci.
DISQUE_MIN_SANS_TAILLE = 20 * 1024**3

Telechargeur = Callable[[str, "str | None", Path, threading.Event], None]


class InstallationRefusee(RuntimeError):
    """Le refus se montre tel quel à l'opérateur."""


class InstallationAnnulee(RuntimeError):
    pass


_verrou = threading.Lock()
_annulation = threading.Event()
_en_cours: str | None = None


def manifeste() -> dict[str, Any]:
    return yaml.safe_load(MANIFESTE.read_text(encoding="utf-8")).get("moteurs", {})


def _moteur(moteur_id: str) -> dict[str, Any]:
    m = manifeste().get(moteur_id)
    if m is None:
        raise InstallationRefusee(f"moteur inconnu : {moteur_id}")
    return m


def dossier_moteur(moteur_id: str) -> Path:
    # `resoudre_racine` : voir `profils.dossier_bibliotheque`.
    return etat.resoudre_racine() / "voix" / "moteurs" / moteur_id


def _fichier_etat(moteur_id: str) -> Path:
    return dossier_moteur(moteur_id) / "installation.json"


def epingle(m: dict[str, Any]) -> bool:
    """Épinglé = chaque jeu de poids a une révision **et** des fichiers avec sha256."""
    poids = m.get("poids") or []
    return bool(poids) and all(
        p.get("revision") and p.get("fichiers") and all(f.get("sha256") for f in p["fichiers"])
        for p in poids)


def environnement_pret(m: dict[str, Any]) -> str:
    """`pret` si l'interpréteur du venv dédié du manifeste existe, sinon `non_prepare` — jamais supposé."""
    from backend.core import etat
    from backend.core.venvs import python_de

    dossier = (m.get("environnement") or {}).get("dossier")
    if not dossier:
        return "non_prepare"
    return "pret" if python_de(etat.resoudre_racine() / dossier).is_file() else "non_prepare"


def lire_etat(moteur_id: str) -> dict[str, Any]:
    m = _moteur(moteur_id)
    base = {"moteur": moteur_id, "nom": m.get("nom", moteur_id),
            "installable": bool(m.get("installable")), "epingle": epingle(m),
            "statut": "non_installe", "journal": [], "empreintes": {},
            "environnement": "non_prepare"}
    try:
        lu = json.loads(_fichier_etat(moteur_id).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return base
    base.update(lu)
    # Le manifeste fait foi, pas l'état écrit à l'installation : épinglé après coup (2026-10-28), il restait « non épinglé ».
    base["epingle"] = epingle(m)
    # Idem pour l'environnement : écrit « non_prepare » à l'installation des poids, jamais relu. Pocket TTS et Qwen3-TTS
    # parlaient avec leur venv et l'écran disait « environnement Python : non préparé » (vu le 2026-10-29).
    base["environnement"] = environnement_pret(m)
    if base["statut"] == "en_cours" and _en_cours != moteur_id:
        base["statut"] = "interrompu"
    return base


def _ecrire_etat(moteur_id: str, **champs: Any) -> dict[str, Any]:
    e = lire_etat(moteur_id)
    e.update(champs)
    e["modifie_le"] = maintenant()
    ecrire_texte(_fichier_etat(moteur_id), json.dumps(e, ensure_ascii=False, indent=2))
    return e


def _journal(moteur_id: str, ligne: str) -> None:
    e = lire_etat(moteur_id)
    _ecrire_etat(moteur_id, journal=(e["journal"] + [f"{maintenant()} {ligne}"])[-200:])


def sha256(chemin: Path) -> str:
    h = hashlib.sha256()
    with chemin.open("rb") as f:
        for bloc in iter(lambda: f.read(1 << 20), b""):
            h.update(bloc)
    return h.hexdigest()


def annuler() -> bool:
    """Demander l'arrêt de l'installation en cours ; `False` s'il n'y en a pas."""
    if _en_cours is None:
        return False
    _annulation.set()
    return True


def telecharger_hf(depot: str, revision: str | None, cible: Path, annulation: threading.Event,
                   motifs: list[str] | None = None) -> None:
    """Le téléchargeur réel. Isolé pour que les tests n'aient pas de réseau.

    `motifs` : sans lui, `kyutai/pocket-tts` ramènerait toutes les langues (plusieurs Gio) pour en lire une."""
    from huggingface_hub import snapshot_download
    from huggingface_hub.errors import GatedRepoError

    if annulation.is_set():
        raise InstallationAnnulee()
    try:
        snapshot_download(repo_id=depot, revision=revision, local_dir=str(cible), allow_patterns=motifs)
    except GatedRepoError as e:
        # Un dépôt « gated » se débloque sur le site, avec le compte de l'opérateur : ni ce code ni Claude
        # ne peuvent accepter ses conditions à sa place.
        raise InstallationRefusee(
            f"{depot} exige d'accepter ses conditions d'accès sur https://huggingface.co/{depot} "
            "puis une connexion Hugging Face sur cette machine (`hf auth login`)") from e


def installer(moteur_id: str, *, accepter_non_epingle: bool = False,
              telecharger: Telechargeur = telecharger_hf) -> dict[str, Any]:
    """Télécharger, contrôler, puis activer les poids. Bloquant : l'appelant
    (route) le lance dans un fil et suit `lire_etat`."""
    global _en_cours
    m = _moteur(moteur_id)
    if not m.get("installable"):
        raise InstallationRefusee(f"{m.get('nom', moteur_id)} n'est pas autorisé à l'installation")
    if not epingle(m) and not accepter_non_epingle:
        raise InstallationRefusee(
            "révision et empreintes non épinglées dans le manifeste : "
            "confirmez l'installation « non épinglée » pour continuer")
    if not _verrou.acquire(blocking=False):
        raise InstallationRefusee(f"une installation est déjà en cours ({_en_cours})")
    try:
        _en_cours = moteur_id
        _annulation.clear()
        racine = dossier_moteur(moteur_id)
        racine.mkdir(parents=True, exist_ok=True)
        attendu = sum(int(f.get("taille", 0)) for p in m.get("poids", []) for f in p.get("fichiers", []))
        besoin = attendu + MARGE_DISQUE_OCTETS if attendu else DISQUE_MIN_SANS_TAILLE
        libre = shutil.disk_usage(racine).free
        if libre < besoin:
            raise InstallationRefusee(
                f"espace disque insuffisant : {libre / 1024**3:.1f} Gio libres, "
                f"{besoin / 1024**3:.1f} Gio exigés")
        _ecrire_etat(moteur_id, statut="en_cours", erreur=None, debut=maintenant(),
                     epingle=epingle(m), journal=[])
        temporaire = Path(tempfile.mkdtemp(dir=racine, prefix=".installation-"))
        try:
            empreintes: dict[str, str] = {}
            for jeu in m.get("poids", []):
                if _annulation.is_set():
                    raise InstallationAnnulee()
                cible = temporaire / jeu["id"]
                cible.mkdir()
                _journal(moteur_id, f"téléchargement de {jeu['depot']}")
                # Les motifs ne concernent que le téléchargeur réel : les faux des tests gardent leur signature.
                dl = (functools.partial(telecharger_hf, motifs=jeu["motifs"])
                      if jeu.get("motifs") and telecharger is telecharger_hf else telecharger)
                try:
                    dl(jeu["depot"], jeu.get("revision"), cible, _annulation)
                except InstallationRefusee as e:
                    # Un jeu `optionnel` (poids de clonage, dépôt à conditions d'accès) qui se refuse ne bloque pas
                    # le reste : le journal dit ce qui manque, et le moteur sait ensuite ce qu'il ne peut pas faire.
                    if not jeu.get("optionnel"):
                        raise
                    _journal(moteur_id, f"jeu « {jeu['id']} » ignoré : {e}")
                    shutil.rmtree(cible, ignore_errors=True)
                    continue
                if _annulation.is_set():
                    raise InstallationAnnulee()
                reels = {p.relative_to(cible).as_posix(): p
                         for p in sorted(cible.rglob("*")) if p.is_file() and not p.is_symlink()
                         and ".cache" not in p.relative_to(cible).parts}
                if not reels:
                    raise InstallationRefusee(f"{jeu['depot']} : aucun fichier reçu")
                for rel, p in reels.items():
                    empreintes[f"{jeu['id']}/{rel}"] = sha256(p)
                for f in jeu.get("fichiers", []):
                    cle = f"{jeu['id']}/{f['chemin']}"
                    if cle not in empreintes:
                        raise InstallationRefusee(f"fichier attendu absent : {cle}")
                    if f.get("sha256") and empreintes[cle] != f["sha256"]:
                        raise InstallationRefusee(f"sha256 incorrect : {cle}")
            poids = racine / "poids"
            ancien = racine / "poids.ancien"
            shutil.rmtree(ancien, ignore_errors=True)
            if poids.exists():
                os.replace(poids, ancien)
            os.replace(temporaire, poids)
            shutil.rmtree(ancien, ignore_errors=True)
            _journal(moteur_id, "poids activés")
            return _ecrire_etat(moteur_id, statut="installe", empreintes=empreintes,
                                fin=maintenant(), epingle=epingle(m))
        except BaseException as e:
            shutil.rmtree(temporaire, ignore_errors=True)
            annule = isinstance(e, InstallationAnnulee)
            _ecrire_etat(moteur_id, statut="annule" if annule else "erreur",
                         erreur=None if annule else f"{type(e).__name__}: {e}", fin=maintenant())
            raise
    finally:
        _en_cours = None
        _verrou.release()
