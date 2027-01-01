"""Écrire dans le vault Hermes OS, et nulle part ailleurs.

Trois refus, chacun pour une raison :

- **hors du vault** : un chemin relatif absolu, vide, ou qui contient `..`
  est refusé avant toute résolution ;
- **lien symbolique** : chaque composant, du vault jusqu'au fichier, est
  examiné par `lstat`. Un lien posé dans le vault (par l'opérateur, par un
  plugin Obsidian, par l'agent) ferait sortir l'écriture du vault sans que
  le chemin textuel le montre ;
- **vault en lecture seule** : seul un `Vault` dont `ecriture` est vrai
  est accepté — le vault personnel de l'opérateur ne l'est jamais.

Et un refus de prudence : une note **modifiée à la main** (empreinte
présente ≠ dernière empreinte écrite) n'est jamais écrasée. Le nouveau
rendu est déposé à côté, en `.hos-nouveau.md`, et la note passe
`conflit`. Une note **supprimée** à la main n'est pas recréée : elle passe
`ignoree`. Dans les deux cas, c'est l'opérateur qui décide.
"""
from __future__ import annotations

import hashlib
import os
import stat
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from backend.core.ecriture_atomique import ecrire_octets
from backend.knowledge.vaults import Vault

SUFFIXE_CONFLIT = ".hos-nouveau.md"
MODE_NOTE = 0o644


class EcritureRefusee(PermissionError):
    """L'écriture sortirait du vault Hermes OS, ou viserait un vault en
    lecture seule."""


@dataclass(frozen=True)
class Issue:
    statut: str          # ecrite | inchangee | conflit | supprimee
    empreinte: str | None
    chemin: str


def empreinte(octets: bytes) -> str:
    return hashlib.sha256(octets).hexdigest()


def _relatif_sur(relatif: str) -> PurePosixPath:
    p = PurePosixPath(relatif)
    if not relatif or p.is_absolute() or "\\" in relatif or any(
            part in ("", ".", "..") for part in p.parts):
        raise EcritureRefusee(f"chemin refusé : {relatif!r}")
    if any(part.startswith(".") for part in p.parts):
        # `.obsidian/`, `.trash/` : la configuration d'Obsidian n'est
        # jamais une cible.
        raise EcritureRefusee(f"chemin caché refusé : {relatif!r}")
    return p


def _verifier_composants(racine: Path, relatif: PurePosixPath, *, creer: bool) -> Path:
    if not racine.is_absolute():
        raise EcritureRefusee("racine de vault non absolue")
    try:
        st = os.lstat(racine)
    except FileNotFoundError:
        if not creer:
            # Vault pas encore créé : la note est simplement absente.
            return racine.joinpath(*relatif.parts)
        racine.mkdir(parents=True, exist_ok=True)
        st = os.lstat(racine)
    if stat.S_ISLNK(st.st_mode) or not stat.S_ISDIR(st.st_mode):
        raise EcritureRefusee(f"la racine du vault n'est pas un dossier réel : {racine}")
    courant = racine
    for part in relatif.parts[:-1]:
        courant = courant / part
        try:
            st = os.lstat(courant)
        except FileNotFoundError:
            if not creer:
                return racine.joinpath(*relatif.parts)
            os.mkdir(courant, 0o755)
            st = os.lstat(courant)
        if stat.S_ISLNK(st.st_mode):
            raise EcritureRefusee(f"lien symbolique dans le chemin : {courant}")
        if not stat.S_ISDIR(st.st_mode):
            raise EcritureRefusee(f"pas un dossier : {courant}")
    cible = courant / relatif.parts[-1]
    try:
        st = os.lstat(cible)
        if stat.S_ISLNK(st.st_mode):
            raise EcritureRefusee(f"la note est un lien symbolique : {cible}")
        if not stat.S_ISREG(st.st_mode):
            raise EcritureRefusee(f"la note n'est pas un fichier : {cible}")
    except FileNotFoundError:
        pass
    return cible


#: Windows n'a pas `O_NOFOLLOW` : le `lstat` de `_verifier_composants` y reste seul, et chaque écriture dans le coffre levait
#: (2026-12-25). Sans `O_BINARY`, il traduirait les fins de ligne, et la note paraîtrait modifiée par l'utilisateur.
_SANS_LIEN = getattr(os, "O_NOFOLLOW", 0)
_BRUT = getattr(os, "O_BINARY", 0)


def lire_octets(vault: Vault, relatif: str) -> bytes | None:
    """Lire une note sans suivre de lien : `O_NOFOLLOW` sur le fichier,
    `lstat` sur chaque dossier."""
    cible = _verifier_composants(vault.racine, _relatif_sur(relatif), creer=False)
    try:
        fd = os.open(cible, os.O_RDONLY | _SANS_LIEN | _BRUT)
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise EcritureRefusee(f"lecture refusée : {cible} ({exc})") from exc
    with os.fdopen(fd, "rb") as f:
        return f.read()


def _ecrire(vault: Vault, relatif: str, contenu: bytes) -> None:
    cible = _verifier_composants(vault.racine, _relatif_sur(relatif), creer=True)
    ecrire_octets(cible, contenu, mode=MODE_NOTE)
    # Contrôle a posteriori : le fichier écrit est bien sous la racine
    # réelle du vault (une course entre `lstat` et l'écriture se verrait).
    reel = cible.resolve()
    if vault.racine.resolve() not in reel.parents:
        raise EcritureRefusee(f"écriture hors du vault détectée : {reel}")


def ecrire_note(vault: Vault, relatif: str, contenu: str, *,
                empreinte_ecrite: str | None, simulation: bool = False) -> Issue:
    """`empreinte_ecrite` : ce que Hermes OS a écrit la dernière fois
    (journal), `None` si jamais écrit."""
    if not vault.ecriture:
        raise EcritureRefusee(f"vault en lecture seule : {vault.chemin}")
    octets = contenu.encode("utf-8")
    nouvelle = empreinte(octets)
    present = lire_octets(vault, relatif)
    if present is None:
        if empreinte_ecrite is not None:
            return Issue("supprimee", empreinte_ecrite, relatif)
        if not simulation:
            _ecrire(vault, relatif, octets)
        return Issue("ecrite", nouvelle, relatif)
    actuelle = empreinte(present)
    if actuelle == nouvelle:
        return Issue("inchangee", nouvelle, relatif)
    if empreinte_ecrite is None or actuelle != empreinte_ecrite:
        cote = relatif[:-3] + SUFFIXE_CONFLIT
        if not simulation and lire_octets(vault, cote) != octets:
            _ecrire(vault, cote, octets)
        return Issue("conflit", empreinte_ecrite, relatif)
    if not simulation:
        _ecrire(vault, relatif, octets)
    return Issue("ecrite", nouvelle, relatif)


def forcer_note(vault: Vault, relatif: str, contenu: str) -> Issue:
    """Résolution explicite d'un conflit par l'opérateur : « prendre le
    rendu de Hermes OS ». Jamais appelé par l'export."""
    if not vault.ecriture:
        raise EcritureRefusee(f"vault en lecture seule : {vault.chemin}")
    octets = contenu.encode("utf-8")
    _ecrire(vault, relatif, octets)
    cote = vault.racine / (relatif[:-3] + SUFFIXE_CONFLIT)
    try:
        if not cote.is_symlink():
            cote.unlink()
    except FileNotFoundError:
        pass
    return Issue("ecrite", empreinte(octets), relatif)
