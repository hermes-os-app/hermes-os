r"""La clé Ed25519 locale de l'opérateur (§9.3 Lot C, item 14).

## Pourquoi une signature, alors qu'une empreinte existe déjà

`skills/gouvernance.py` recalcule l'empreinte qu'a enregistrée l'agent, et
`skills/provenance.py` celle du `.bundled_manifest`. Les deux répondent à
« ces octets sont-ils ceux qu'on a enregistrés ? ». Aucune ne répond à
« **qui** les a enregistrés ? » : le manifeste et le verrou sont écrits par
l'agent, dans son propre dossier, et quiconque peut modifier une Skill peut
réécrire son empreinte à côté. Une empreinte prouve l'intégrité par rapport
à une référence ; elle ne dit rien de l'autorité de la référence.

Une signature ajoute ce qui manquait : une référence que seul le détenteur
de la clé peut produire. Ce module ne porte que la clé et les deux gestes
qu'elle permet — signer, vérifier. Ce qui est signé, et ce qu'on en
conclut, appartient à `skills/security.py`.

## Où vit la clé, et ce qu'on lui refuse

`~/.config/hermes-os/skills_ed25519`, à côté du jeton d'API (item 11) :
hors du dépôt, hors de la racine d'état (une sauvegarde de l'état ne doit
pas emporter la clé qui en certifie le contenu), jamais sous `~/.hermes`
qui appartient à l'agent. Créée en 0600 par `O_EXCL` : deux créations
concurrentes ne peuvent pas s'écraser l'une l'autre, et il n'existe aucun
instant où le fichier est lisible par un autre utilisateur.

Elle n'est **créée qu'à la première signature**, jamais à la lecture.
Lister les Skills ne doit pas fabriquer une identité : une clé née d'un
`GET` aurait « signé » un jour sans qu'aucun humain l'ait décidé. Et aucune
route ne la sert — seule l'empreinte de la clé publique sort d'ici.

## Ce qu'elle ne protège pas

L'agent tourne sous le même utilisateur Unix. Un processus de cet
utilisateur peut lire la clé, et 0600 ne l'en empêche pas : la garde contre
lui est la liste des fichiers sensibles que ses outils de fichiers
refusent (item 15). Dit ici plutôt que tu : une signature locale certifie
contre tout ce qui ne peut pas lire ce fichier, pas au-delà.
"""
from __future__ import annotations

import base64
import hashlib
import os
from pathlib import Path
from typing import Optional

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)


class CleIllisible(RuntimeError):
    """Le fichier de clé existe mais ne contient pas une clé Ed25519.

    Jamais remplacée en silence : régénérer une clé illisible invaliderait
    toutes les signatures existantes sans que personne ne l'ait décidé.
    """


def chemin_cle() -> Path:
    """`HERMES_SKILLS_KEY_FILE`, sinon `$XDG_CONFIG_HOME/hermes-os/skills_ed25519`.

    La variable existe pour les tests — la suite ne doit jamais créer une
    clé dans le vrai `~/.config` — et pour un opérateur qui range ses clés
    ailleurs.
    """
    explicite = os.environ.get("HERMES_SKILLS_KEY_FILE", "").strip()
    if explicite:
        return Path(explicite).expanduser()
    base = (os.environ.get("XDG_CONFIG_HOME", "").strip()
            or str(Path.home() / ".config"))
    return Path(base) / "hermes-os" / "skills_ed25519"


def _lire(chemin: Path) -> Ed25519PrivateKey:
    try:
        cle = serialization.load_pem_private_key(chemin.read_bytes(),
                                                 password=None)
    except (ValueError, TypeError) as exc:
        raise CleIllisible(f"{chemin} : {exc}") from exc
    if not isinstance(cle, Ed25519PrivateKey):
        raise CleIllisible(f"{chemin} : pas une clé Ed25519")
    return cle


def cle_privee(creer: bool = False,
               chemin: Optional[Path] = None) -> Optional[Ed25519PrivateKey]:
    """La clé de l'opérateur, ou `None` si elle n'existe pas et `creer` est faux.

    `creer=True` n'est passé que par un geste de signature.
    """
    chemin = chemin or chemin_cle()
    if chemin.is_file():
        return _lire(chemin)
    if not creer:
        return None
    chemin.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(chemin.parent, 0o700)
    except OSError:
        pass
    cle = Ed25519PrivateKey.generate()
    octets = cle.private_bytes(serialization.Encoding.PEM,
                               serialization.PrivateFormat.PKCS8,
                               serialization.NoEncryption())
    try:
        fd = os.open(chemin, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        # Créée entre le test et l'ouverture par un appel concurrent :
        # c'est la sienne qui fait foi, pas une seconde clé.
        return _lire(chemin)
    with os.fdopen(fd, "wb") as f:
        f.write(octets)
    os.chmod(chemin, 0o600)
    return cle


def _publique_brute(publique: Ed25519PublicKey) -> bytes:
    return publique.public_bytes(serialization.Encoding.Raw,
                                 serialization.PublicFormat.Raw)


def empreinte_publique(publique: Ed25519PublicKey) -> str:
    """Ce qui identifie une clé sans la révéler : `ed25519:` + 16 hex."""
    return "ed25519:" + hashlib.sha256(_publique_brute(publique)).hexdigest()[:16]


def cle_publique(chemin: Optional[Path] = None) -> Optional[Ed25519PublicKey]:
    """La clé publique de l'opérateur, sans jamais créer la clé."""
    privee = cle_privee(creer=False, chemin=chemin)
    return privee.public_key() if privee else None


def signer(message: bytes, chemin: Optional[Path] = None) -> tuple[str, str]:
    """Signer `message`. Rend `(signature base64, empreinte de la clé)`.

    Crée la clé si c'est la première signature.
    """
    privee = cle_privee(creer=True, chemin=chemin)
    assert privee is not None
    signature = privee.sign(message)
    return (base64.b64encode(signature).decode("ascii"),
            empreinte_publique(privee.public_key()))


def verifier(message: bytes, signature_b64: str,
             publique: Ed25519PublicKey) -> bool:
    """Vrai si et seulement si `signature_b64` signe `message` sous `publique`.

    Un base64 malformé est une signature invalide, pas une exception : la
    vérification est appelée sur des fichiers qu'un tiers a pu toucher.
    """
    try:
        signature = base64.b64decode(signature_b64.encode("ascii"),
                                     validate=True)
        publique.verify(signature, message)
        return True
    except (InvalidSignature, ValueError, UnicodeEncodeError):
        return False


__all__ = ["CleIllisible", "chemin_cle", "cle_privee", "cle_publique",
           "empreinte_publique", "signer", "verifier"]
