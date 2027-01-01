"""Un PDF ou un document Word joint au chat : son texte, jamais son binaire (2026-12-23).

Le chat refusait ces fichiers (« seuls le texte et le code sont acceptés ») alors que leur lecteur existait depuis le
début (`backend/documents/extractor.py`) : ses deux bibliothèques n'avaient jamais été installées, et rien dans le chat
ne l'appelait.

Trois cas, tous rendus sous la même forme, un texte à placer devant le message :

- un document court part en entier ;
- un long document n'y met que son début, et son texte complet est déposé dans `assets/documents/` du projet, que l'agent
  lit par morceaux. 100 pages collées dans un message feraient relire toute la conversation à chaque tour ;
- un PDF scanné n'a pas de texte : ses pages passent par le modèle de lecture local (`ocr`), sous bail, une à la fois.
"""
from __future__ import annotations

import asyncio
import base64
import logging
import os
import subprocess
import tempfile
import zipfile
from io import BytesIO
from pathlib import Path
from typing import Any, Awaitable, Callable

from backend.runs.pieces_jointes import DELAI_ATTENTE_BAIL_S, PieceRefusee, _decoder, _nom_sur

logger = logging.getLogger("hermes_os.conversation.documents")

SUFFIXES = (".pdf", ".docx")
MAX_OCTETS = 25 * 1024 * 1024
#: Un .docx est une archive : 25 Mo compressés peuvent en ouvrir des milliers.
MAX_OCTETS_DECOMPRESSES = 300 * 1024 * 1024
#: Environ 10 000 jetons, une dizaine de pages.
MAX_DANS_LE_MESSAGE = 40_000
#: Quelques secondes par page, et le modèle de lecture prend la place de celui du chat pendant ce temps.
MAX_PAGES_SCANNEES = 12
#: Le grand côté attendu par LightOnOCR.
COTE_PAGE_PX = 1540
DELAI_PAGE_S = 120.0
DOSSIER_RELATIF = Path("assets") / "documents"

LirePage = Callable[[str], Awaitable[str]]


def _extraire(nom: str, brut: bytes) -> tuple[str, int]:
    """Le texte et le nombre de pages (ou de paragraphes)."""
    from backend.documents.extractor import MissingExtractorDependencyError, extract_text

    if nom.lower().endswith(".docx"):
        try:
            taille = sum(i.file_size for i in zipfile.ZipFile(BytesIO(brut)).infolist())
        except zipfile.BadZipFile as exc:
            raise PieceRefusee(f"{nom} n'est pas un document Word lisible") from exc
        if taille > MAX_OCTETS_DECOMPRESSES:
            raise PieceRefusee(f"{nom} contient {taille / 1e6:.0f} Mo une fois ouvert, c'est trop")
    try:
        document = extract_text(nom, data=brut)
    except MissingExtractorDependencyError as exc:
        raise PieceRefusee(f"lecture des documents non installée ({exc})") from exc
    except Exception as exc:  # noqa: BLE001 — un fichier abîmé ou protégé est refusé avec sa raison
        protege = "crypt" in f"{type(exc).__name__} {exc}".lower()
        raise PieceRefusee(f"{nom} est protégé par un mot de passe" if protege
                           else f"{nom} est illisible ({type(exc).__name__})") from exc
    return document.text.strip(), document.units


def pages_en_images(brut: bytes, maximum: int = MAX_PAGES_SCANNEES) -> list[str]:
    """Les premières pages d'un PDF en PNG base64, par `pdftoppm` (poppler)."""
    with tempfile.TemporaryDirectory(prefix="hermes-scan-") as dossier:
        source = Path(dossier) / "source.pdf"
        source.write_bytes(brut)
        if os.name == "nt":  # poppler n'existe pas ici : le lecteur PDF de Windows dessine les pages (2026-12-28)
            from backend.core import bureau_windows

            try:
                pages = bureau_windows.pages_en_images(source, Path(dossier), maximum, COTE_PAGE_PX)
            except (OSError, subprocess.SubprocessError) as exc:
                raise PieceRefusee(f"PDF scanné dont les pages ne s'ouvrent pas ({type(exc).__name__})") from exc
            return [base64.b64encode(p.read_bytes()).decode() for p in pages]
        try:
            subprocess.run(["pdftoppm", "-png", "-l", str(maximum), "-scale-to", str(COTE_PAGE_PX),
                            str(source), str(Path(dossier) / "page")],
                           check=True, capture_output=True, timeout=120)
        except FileNotFoundError as exc:
            raise PieceRefusee("PDF scanné, et `pdftoppm` (paquet poppler) n'est pas installé") from exc
        except subprocess.SubprocessError as exc:
            raise PieceRefusee(f"PDF scanné dont les pages ne s'ouvrent pas ({type(exc).__name__})") from exc
        return [base64.b64encode(p.read_bytes()).decode() for p in sorted(Path(dossier).glob("page*.png"))]


async def _lire_page(image: str) -> str:
    from backend.core.agent_registry import get_agent_registry
    from backend.runtime.execution_lease import BailRefuse

    async def _tout() -> str:
        _, flux = await get_agent_registry().get("hermes_ocr").extract([image])
        return "".join([morceau async for morceau in flux]).strip()

    echeance = asyncio.get_running_loop().time() + DELAI_ATTENTE_BAIL_S
    while True:
        try:
            return await asyncio.wait_for(_tout(), timeout=DELAI_PAGE_S)
        except BailRefuse:
            if asyncio.get_running_loop().time() >= echeance:
                raise
            await asyncio.sleep(5)


async def _lire_scan(nom: str, brut: bytes, lire_page: LirePage) -> tuple[str, int]:
    images = await asyncio.to_thread(pages_en_images, brut)
    morceaux, lues = [], 0
    for numero, image in enumerate(images, start=1):
        try:
            texte = await lire_page(image)
        except Exception as exc:  # noqa: BLE001 — la page manquante est dite dans le texte, jamais inventée
            logger.warning("page %d de %s non lue : %s", numero, nom, exc)
            morceaux.append(f"[Page {numero} non lue : {type(exc).__name__}]")
            continue
        lues += bool(texte)
        morceaux.append(f"[Page {numero}]\n{texte or '(vide)'}")
    if not lues:
        raise PieceRefusee(f"{nom} est un scan, et aucune page n'a pu être lue")
    return "\n\n".join(morceaux), lues


def _deposer(nom: str, texte: str, racine: str | Path) -> str:
    racine = Path(racine).resolve()
    dossier = (racine / DOSSIER_RELATIF).resolve()
    if not racine.is_dir() or racine not in dossier.parents:
        raise PieceRefusee("dossier de documents hors du projet")
    dossier.mkdir(parents=True, exist_ok=True)
    base = _nom_sur(nom)
    cible, n = dossier / f"{base}.txt", 2
    while cible.exists() and cible.read_text(encoding="utf-8", errors="replace") != texte:
        cible, n = dossier / f"{base}-{n}.txt", n + 1
    cible.write_text(texte, encoding="utf-8")
    return cible.relative_to(racine).as_posix()


async def lire(nom: str, donnees_b64: str, racine: str | Path, *, lire_page: LirePage = _lire_page) -> dict[str, Any]:
    """Le texte d'un document joint, prêt à partir dans un message. Lève `PieceRefusee` avec une raison affichable."""
    nom = Path(nom.replace("\\", "/")).name
    if not nom.lower().endswith(SUFFIXES):
        raise PieceRefusee(f"{nom} : seuls les PDF et les documents Word (.docx) passent par ici")
    brut = _decoder(donnees_b64)
    if len(brut) > MAX_OCTETS:
        raise PieceRefusee(f"{nom} fait {len(brut) / 1e6:.0f} Mo, {MAX_OCTETS // 1024 ** 2} Mo au plus")
    texte, unites = await asyncio.to_thread(_extraire, nom, brut)
    note, scan = "", False
    if not texte:
        if not nom.lower().endswith(".pdf"):
            raise PieceRefusee(f"{nom} ne contient aucun texte")
        scan = True
        texte, lues = await _lire_scan(nom, brut, lire_page)
        note = f"{lues} page{'s' if lues > 1 else ''} lue{'s' if lues > 1 else ''} sur {unites} (document scanné)"
    total, chemin = len(texte), None
    if total > MAX_DANS_LE_MESSAGE:
        chemin = await asyncio.to_thread(_deposer, nom, texte, racine)
        texte = (texte[:MAX_DANS_LE_MESSAGE].rstrip()
                 + f"\n[Début seulement : {MAX_DANS_LE_MESSAGE} caractères sur {total}. Texte complet dans `{chemin}`, "
                   "à lire par morceaux si la demande porte sur la suite.]")
    return {"nom": nom, "contenu": texte, "unites": unites, "caracteres": total, "chemin": chemin,
            "scan": scan, "note": note}
