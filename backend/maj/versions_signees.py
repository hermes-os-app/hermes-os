"""Les versions publiées par l'auteur de Hermes OS, et la preuve qu'elles viennent de lui.

La source est une adresse gardée dans `paquet.json` : son PC, derrière un lien secret (`backend/maj/publication.py`, qui ne part
jamais dans le paquet). Il peut être éteint : ce n'est pas une panne, on réessaie plus tard.

L'adresse ne prouve rien. La fiche d'une version est signée (Ed25519) par une clé qui ne quitte pas le PC de l'auteur, et sa moitié
publique est livrée avec le code. Sans signature valable, la version n'existe pas : ni proposée, ni téléchargée.
"""
from __future__ import annotations

import base64
import binascii
import json
from pathlib import Path
from typing import Callable, Optional

RACINE = Path(__file__).resolve().parents[2]
CLE_PUBLIQUE = RACINE / "config" / "publication_cle_publique.txt"
NOM_FICHE = "derniere.json"
NOM_PAQUET = "HermesOS-code.zip"


class SignatureInvalide(ValueError):
    pass


def cle_publique(fichier: Optional[Path] = None) -> bytes:
    return base64.b64decode((fichier or CLE_PUBLIQUE).read_text(encoding="ascii").strip(), validate=True)


def ouvrir(enveloppe: object, cle: bytes) -> dict:
    """La fiche contenue dans `{"fiche": "<json>", "signature": "<base64>"}`. C'est le texte exact qui est signé, pas sa relecture."""
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

    try:
        texte = enveloppe["fiche"]  # type: ignore[index]
        Ed25519PublicKey.from_public_bytes(cle).verify(base64.b64decode(enveloppe["signature"], validate=True), texte.encode("utf-8"))  # type: ignore[index]
    except (InvalidSignature, KeyError, TypeError, AttributeError, binascii.Error, ValueError) as exc:
        raise SignatureInvalide("cette version n'est pas signée par l'auteur de Hermes OS : elle est ignorée") from exc
    fiche = json.loads(texte)
    if not (isinstance(fiche.get("sha256"), str) and len(fiche["sha256"]) == 64 and fiche.get("version") and int(fiche.get("taille") or 0) > 0):
        raise SignatureInvalide("fiche de version incomplète")
    return fiche


def derniere(source: str, *, lire: Callable[[str], object], cle: Optional[bytes] = None) -> dict:
    source = source.rstrip("/")
    fiche = ouvrir(lire(f"{source}/{NOM_FICHE}"), cle or cle_publique())
    return {**fiche, "adresse": f"{source}/{fiche['version']}.zip"}
