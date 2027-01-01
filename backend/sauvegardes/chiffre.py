"""Chiffrer la copie qui part sur l'autre disque : gpg s'il est installé, sinon `cryptography`, déjà dépendance du projet.

gpg d'abord parce que la copie doit s'ouvrir sans Hermes OS, sur une machine neuve, avec la seule clé notée ailleurs.
`age` n'est pas utilisé : il ne prend une phrase qu'au clavier, et exigerait une paire de clés à conserver."""
from __future__ import annotations

import hashlib
import os
import secrets
import shutil
import struct
import subprocess
import tempfile
from contextlib import contextmanager
from pathlib import Path
from typing import BinaryIO, Iterator

_BLOC = 1024 ** 2
_ENTETE = b"HOSC1"


class ChiffrementImpossible(RuntimeError):
    """Dit à l'opérateur tel quel."""


def fichier_de_cle() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config"
    return Path(base) / "hermes-os" / "cle-sauvegardes.txt"


def creer_la_cle() -> Path:
    """La clé, créée une fois. Jamais remplacée : les copies déjà faites ne s'ouvriraient plus."""
    f = fichier_de_cle()
    f.parent.mkdir(parents=True, exist_ok=True)
    try:
        fd = os.open(f, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        return f
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # 32 signes, sans 0/O ni 1/I : elle se recopie à la main
    with os.fdopen(fd, "w", encoding="ascii") as sortie:
        sortie.write("-".join("".join(secrets.choice(alphabet) for _ in range(5)) for _ in range(10)) + "\n")
    return f


def _cle() -> Path:
    f = fichier_de_cle()
    if not f.is_file():
        raise ChiffrementImpossible(f"La clé des sauvegardes est absente : {f}")
    return f


def extension() -> str:
    # Sous Windows, le gpg livré avec Git lit « C:\… » comme un nom de dossier et échoue : le chiffrement intégré suffit.
    return ".gpg" if os.name != "nt" and shutil.which("gpg") else ".hos"


@contextmanager
def _gpg(*args: str, **flux: object) -> Iterator[subprocess.Popen]:
    """Un gpg sans trousseau : son dossier est temporaire, celui de l'opérateur n'est ni lu ni écrit."""
    with tempfile.TemporaryDirectory(prefix="hos-gpg-") as maison, tempfile.TemporaryFile() as erreurs:
        p = subprocess.Popen(["gpg", "--batch", "--yes", "--quiet", "--homedir", maison, "--pinentry-mode", "loopback",
                              "--passphrase-file", str(_cle()), *args], stderr=erreurs, **flux)  # type: ignore[call-overload]
        try:
            yield p
        except BaseException:
            p.kill()
            p.wait()
            raise
        for f in (p.stdin, p.stdout):
            if f:
                f.close()
        if p.wait():
            erreurs.seek(0)
            raise ChiffrementImpossible("gpg a échoué : " + erreurs.read(400).decode(errors="replace").strip())


@contextmanager
def chiffrer(sortie: Path) -> Iterator[BinaryIO]:
    if sortie.name.removesuffix(".partiel").endswith(".gpg"):
        with _gpg("--cipher-algo", "AES256", "--compress-algo", "none", "--output", str(sortie), "--symmetric",
                  stdin=subprocess.PIPE) as p:
            yield p.stdin
        return
    with open(sortie, "wb") as f:
        e = _Ecrivain(f)
        yield e  # type: ignore[misc]
        e.finir()


@contextmanager
def dechiffrer(entree: Path) -> Iterator[BinaryIO]:
    """Lire jusqu'au bout avant de sortir : c'est à la fin que l'intégrité du fichier entier est vérifiée."""
    if entree.name.endswith(".gpg"):
        with _gpg("--decrypt", str(entree), stdout=subprocess.PIPE) as p:
            yield p.stdout
            while p.stdout.read(_BLOC):
                pass
        return
    with open(entree, "rb") as f:
        lecteur = _Lecteur(f)
        yield lecteur  # type: ignore[misc]
        while lecteur.read(_BLOC):
            pass


# ── Sans gpg : AES-256-GCM par blocs numérotés, le dernier marqué ──────

def _aes(prefixe: bytes, secret: bytes | None = None):
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    # La clé porte déjà 250 bits de hasard : une dérivation lente n'y ajouterait rien.
    aes = AESGCM(secret or hashlib.sha256(_cle().read_bytes().strip()).digest())
    return aes, lambda n: prefixe + struct.pack(">I", n)


class _Ecrivain:
    #: `secret` : une clé dérivée d'une phrase (la valise), à la place de la clé des sauvegardes.
    def __init__(self, f: BinaryIO, secret: bytes | None = None) -> None:
        self._f, self._n, self._reste, prefixe = f, 0, bytearray(), os.urandom(8)
        self._aes, self._nonce = _aes(prefixe, secret)
        f.write(_ENTETE + prefixe)

    def _poser(self, clair: bytes, dernier: bytes) -> None:
        c = self._aes.encrypt(self._nonce(self._n), clair, dernier)
        self._f.write(dernier + struct.pack(">I", len(c)) + c)
        self._n += 1

    def write(self, b: bytes) -> int:
        self._reste += b
        while len(self._reste) > _BLOC:
            self._poser(bytes(self._reste[:_BLOC]), b"\0")
            del self._reste[:_BLOC]
        return len(b)

    def finir(self) -> None:
        self._poser(bytes(self._reste), b"\1")


class _Lecteur:
    def __init__(self, f: BinaryIO, secret: bytes | None = None) -> None:
        tete = f.read(len(_ENTETE) + 8)
        if tete[:len(_ENTETE)] != _ENTETE:
            raise ChiffrementImpossible("Ce fichier n'est pas une copie chiffrée de Hermes OS.")
        self._f, self._n, self._reste, self._fini = f, 0, bytearray(), False
        self._aes, self._nonce = _aes(tete[len(_ENTETE):], secret)

    def read(self, n: int = -1) -> bytes:
        from cryptography.exceptions import InvalidTag

        while not self._fini and (n < 0 or len(self._reste) < n):
            tete = self._f.read(5)
            if len(tete) < 5:
                raise ChiffrementImpossible("La copie chiffrée est tronquée.")
            try:
                self._reste += self._aes.decrypt(self._nonce(self._n), self._f.read(struct.unpack(">I", tete[1:])[0]), tete[:1])
            except InvalidTag as exc:
                raise ChiffrementImpossible("La copie chiffrée est abîmée, ou la clé n'est pas la bonne.") from exc
            self._n, self._fini = self._n + 1, tete[:1] == b"\1"
        n = len(self._reste) if n < 0 else n
        rendu = bytes(self._reste[:n])
        del self._reste[:n]
        return rendu
