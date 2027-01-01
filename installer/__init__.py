"""Installer package for Hermes OS (HOS-062)."""

import os
from pathlib import Path

# Un Windows neuf n'a presque aucun certificat racine : il les ajoute au premier site visité par ses propres outils, jamais par Python,
# et tout téléchargement échouait (« unable to get local issuer certificate », 2026-12-25). Le `.exe` livre les siens ; ils s'ajoutent à
# ceux de Windows et passent aux programmes lancés d'ici, backend compris.
_CERTIFICATS = Path(__file__).resolve().parents[1] / "outils" / "cacert.pem"
if os.name == "nt" and _CERTIFICATS.is_file():
    os.environ.setdefault("SSL_CERT_FILE", str(_CERTIFICATS))

# Lancés depuis PowerShell 7, même à travers un autre programme, nos `powershell.exe` héritaient de ses dossiers de modules : celui de Windows
# n'y trouve plus `Get-FileHash` ni `Get-AuthenticodeSignature`, et Hermes Agent ne s'installait pas (2027-01-01). Sans la variable, il remet les siens.
if os.name == "nt":
    os.environ.pop("PSModulePath", None)

if os.name == "nt":
    from .emplacement import charger as _charger

    _charger(os.environ)

__all__ = [
    "SystemDetector",
    "SystemInfo",
    "HardwareProfile",
]


def __getattr__(nom: str):
    # À la demande : la mise à jour tourne depuis une copie de `installer/` seul, sans `backend`, que ces modules importent.
    # Chargés d'office, ils l'arrêtaient à sa première ligne (2026-12-25).
    from importlib import import_module

    if nom in ("SystemDetector", "SystemInfo"):
        return getattr(import_module(".system_detector", __name__), nom)
    if nom == "HardwareProfile":
        return import_module(".hardware_profile", __name__).HardwareProfile
    raise AttributeError(nom)
