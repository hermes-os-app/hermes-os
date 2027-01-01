"""Identifier une action, indépendamment de la façon dont on l'a écrite (HOS-224)."""

from __future__ import annotations

import hashlib
import json
import ntpath
import os
from pathlib import Path, PurePosixPath
from typing import Any, Mapping

SEPARATEUR = "\x1f"


def canoniser_chemin(chemin: str | None) -> str:
    """Return one canonical representation for one logical path.

    Native paths are resolved with the current OS. Windows-looking absolute
    paths are canonicalized with Windows semantics even when Hermes runs on
    Linux, so approvals remain stable when the same action crosses runtimes.
    On POSIX, an all-backslash absolute spelling is also treated as a
    Windows-style re-encoding of the same path. This covers clients that
    rewrite `/tmp/x.txt` as `\\TMP\\X.TXT` without inventing a drive letter.
    Normal Linux paths keep Linux case sensitivity and backslash semantics.
    """
    if not chemin:
        return ""

    brut = str(chemin)
    est_windows = (
        len(brut) >= 3
        and brut[1] == ":"
        and brut[2] in ("/", "\\")
    )
    est_reencode_windows_posix = (
        os.name != "nt"
        and "\\" in brut
        and "/" not in brut
        and brut.startswith("\\")
    )
    if est_windows or est_reencode_windows_posix:
        texte = ntpath.normpath(brut).replace("\\", "/")
        return ntpath.normcase(texte).replace("\\", "/")

    try:
        texte = str(Path(brut).resolve())
    except (OSError, RuntimeError, ValueError):
        texte = os.path.normpath(brut)
    texte = os.path.normcase(texte)
    texte = texte.replace(os.sep, "/")
    if os.altsep:
        texte = texte.replace(os.altsep, "/")
    return texte


def canoniser_discriminants(discriminants: Mapping[str, Any] | None) -> str:
    if not discriminants:
        return ""
    return json.dumps(
        {str(k): discriminants[k] for k in sorted(discriminants)},
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        default=str,
    )


def empreinte(
    action_type: str,
    target_path: str | None = None,
    *,
    discriminants: Mapping[str, Any] | None = None,
) -> str:
    brut = SEPARATEUR.join([
        (action_type or "").strip().lower(),
        canoniser_chemin(target_path),
        canoniser_discriminants(discriminants),
    ])
    return hashlib.sha256(brut.encode("utf-8")).hexdigest()


def couvre(racine: str, chemin: str) -> bool:
    """Return whether ``chemin`` is inside ``racine`` after canonicalization."""
    if not racine or not chemin:
        return False
    a, b = canoniser_chemin(racine), canoniser_chemin(chemin)
    if not a or not b:
        return False
    p_racine, p_chemin = PurePosixPath(a), PurePosixPath(b)
    return p_chemin == p_racine or p_racine in p_chemin.parents


__all__ = ["SEPARATEUR", "canoniser_chemin", "canoniser_discriminants", "couvre", "empreinte"]
