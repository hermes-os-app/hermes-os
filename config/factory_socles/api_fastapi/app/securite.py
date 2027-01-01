"""Mots de passe hachés (PBKDF2, bibliothèque standard) et jetons opaques : aucune dépendance de plus."""
from __future__ import annotations

import hashlib
import hmac
import secrets

ITERATIONS = 200_000


def hacher(mot_de_passe: str) -> str:
    sel = secrets.token_hex(16)
    empreinte = hashlib.pbkdf2_hmac("sha256", mot_de_passe.encode(), bytes.fromhex(sel), ITERATIONS).hex()
    return f"pbkdf2_sha256${ITERATIONS}${sel}${empreinte}"


def verifier(mot_de_passe: str, stocke: str) -> bool:
    try:
        _, iterations, sel, empreinte = stocke.split("$")
        calcule = hashlib.pbkdf2_hmac("sha256", mot_de_passe.encode(), bytes.fromhex(sel), int(iterations)).hex()
    except ValueError:
        return False
    return hmac.compare_digest(calcule, empreinte)


def nouveau_jeton() -> str:
    return secrets.token_urlsafe(32)
