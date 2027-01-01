"""Images jointes à une exécution (mission ou objectif).

Hermes Agent ne voit pas d'image : le modèle qui le sert n'a pas de
projecteur vision, et l'outil `analyze_image` qu'expose le serveur MCP
attend du base64 que l'agent devrait fabriquer lui-même. Joindre une image
à une mission voulait donc dire, jusqu'ici, la décrire à la main dans le
texte — ou l'oublier.

Ce module fait ce qu'un système d'exploitation fait d'un fichier qu'on lui
confie, et rien de plus :

1. il **dépose** l'image dans le workspace du projet, sous
   `assets/images/`, où les outils de fichier de l'agent la trouvent ;
2. il la fait **décrire** par Hermes Eyes (rôle `vision`), sous bail comme
   toute inférence, pour que l'agent sache ce qu'elle montre ;
3. il **annexe** à la demande la liste des fichiers, leur taille en pixels
   et leur description, et écrit le même inventaire dans
   `assets/images/IMAGES.md`.

Il ne décide pas où l'image va dans le résultat : c'est le travail de
l'agent. Une description manquée (modèle indisponible, délai) est dite
comme telle dans l'annexe — jamais remplacée par une description inventée.

Le dépôt a lieu **avant** l'instantané de workspace de la mission : les
images ne comptent donc pas comme travail de l'agent
(`backend/mission/verification.py`).
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import io
import logging
import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from pydantic import BaseModel

logger = logging.getLogger("hermes_os.runs.pieces_jointes")

DOSSIER_RELATIF = "assets/images"
MAX_IMAGES = 12
#: Décodé. Une photo de téléphone tient sous 10 Mo ; au-delà, c'est
#: presque toujours une image qu'aucun site ne servirait telle quelle.
MAX_OCTETS = 10 * 1024 * 1024
#: Par image. Le chargement du modèle vision compte dans la première.
DELAI_DESCRIPTION_S = 240.0
#: Combien attendre que la carte se libère quand un autre bail la tient.
DELAI_ATTENTE_BAIL_S = 180.0

_FORMATS = {"PNG": "png", "JPEG": "jpg", "WEBP": "webp", "GIF": "gif"}

PROMPT_DESCRIPTION = (
    "Décris cette image pour quelqu'un qui doit l'intégrer dans un site web "
    "sans pouvoir la voir. En français, en 4 à 6 phrases : ce qu'elle "
    "montre, le texte lisible (cité mot pour mot), les couleurs dominantes "
    "(avec des codes hexadécimaux approximatifs), l'ambiance, et l'usage qui "
    "lui conviendrait (logo, bannière principale, capture d'interface, "
    "fond, illustration de section…)."
)

#: Pour une image jointe à une conversation : pas de site à construire, une
#: question à éclairer — la description doit tenir lieu de vue au modèle.
PROMPT_DESCRIPTION_CHAT = (
    "Décris cette image pour un assistant qui doit répondre à une question "
    "à son sujet sans pouvoir la voir. En français, précisément : ce qu'elle "
    "montre, tout le texte lisible cité mot pour mot (code, messages "
    "d'erreur, chiffres compris), la disposition des éléments, et ce qui "
    "semble anormal ou important."
)


class ImageJointe(BaseModel):
    nom: str
    #: Base64 brut ou URI `data:image/...;base64,` — le navigateur produit
    #: le second avec `FileReader.readAsDataURL`.
    donnees_b64: str


class PieceRefusee(ValueError):
    """Une image jointe illisible, trop grosse, ou en trop."""


@dataclass
class ImageDeposee:
    chemin_relatif: str
    chemin_absolu: Path
    format: str
    largeur: int
    hauteur: int
    octets: int
    description: Optional[str] = None
    #: Pourquoi il n'y a pas de description, quand il n'y en a pas.
    raison: str = ""
    modele: str = ""

    def to_dict(self) -> dict:
        return {"chemin": self.chemin_relatif, "format": self.format,
                "largeur": self.largeur, "hauteur": self.hauteur,
                "octets": self.octets, "description": self.description,
                "raison": self.raison, "modele": self.modele}


def _decoder(donnees: str) -> bytes:
    if donnees.startswith("data:"):
        _, _, donnees = donnees.partition(",")
    try:
        return base64.b64decode(donnees, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise PieceRefusee(f"contenu base64 invalide : {exc}") from exc


def _nom_sur(nom: str) -> str:
    """Un nom de fichier sans chemin, sans accent, sans surprise pour HTML."""
    base = Path(nom.replace("\\", "/")).name
    base = base.rsplit(".", 1)[0] if "." in base else base
    base = unicodedata.normalize("NFKD", base).encode("ascii", "ignore").decode()
    base = re.sub(r"[^A-Za-z0-9_-]+", "-", base).strip("-_").lower()
    return base[:60] or "image"


def deposer(images: list[ImageJointe], racine: str | Path) -> list[ImageDeposee]:
    """Valide et écrit les images sous `<racine>/assets/images/`.

    Tout ou rien : une image refusée lève avant la première écriture, pour
    qu'une demande à moitié déposée ne parte jamais.
    """
    from PIL import Image, UnidentifiedImageError

    if len(images) > MAX_IMAGES:
        raise PieceRefusee(f"{len(images)} images jointes — {MAX_IMAGES} au plus")
    racine = Path(racine).resolve()
    if not racine.is_dir():
        raise PieceRefusee(f"le workspace {str(racine)!r} n'existe pas")
    dossier = (racine / DOSSIER_RELATIF).resolve()
    if racine not in dossier.parents:
        raise PieceRefusee("dossier d'images hors du workspace")

    lues: list[tuple[str, bytes, str, int, int]] = []
    for image in images:
        brut = _decoder(image.donnees_b64)
        if len(brut) > MAX_OCTETS:
            raise PieceRefusee(
                f"{image.nom} : {len(brut) / 1e6:.1f} Mo — {MAX_OCTETS // (1024 * 1024)} Mo au plus")
        try:
            with Image.open(io.BytesIO(brut)) as img:
                fmt = img.format or ""
                largeur, hauteur = img.size
                img.verify()
        except (UnidentifiedImageError, OSError, SyntaxError) as exc:
            raise PieceRefusee(f"{image.nom} n'est pas une image lisible ({exc})") from exc
        if fmt not in _FORMATS:
            raise PieceRefusee(f"{image.nom} : format {fmt or 'inconnu'} non pris en charge "
                               f"({', '.join(sorted(_FORMATS))})")
        lues.append((image.nom, brut, fmt, largeur, hauteur))

    dossier.mkdir(parents=True, exist_ok=True)
    deposees: list[ImageDeposee] = []
    for nom, brut, fmt, largeur, hauteur in lues:
        base, ext = _nom_sur(nom), _FORMATS[fmt]
        cible, n = dossier / f"{base}.{ext}", 2
        while cible.exists():
            cible, n = dossier / f"{base}-{n}.{ext}", n + 1
        cible.write_bytes(brut)
        deposees.append(ImageDeposee(
            chemin_relatif=cible.relative_to(racine).as_posix(), chemin_absolu=cible,
            format=fmt, largeur=largeur, hauteur=hauteur, octets=len(brut)))
    return deposees


async def _decrire_une(image: ImageDeposee, contexte: str,
                       prompt: str = PROMPT_DESCRIPTION, tache: str | None = None) -> None:
    from backend.core.agent_registry import get_agent_registry

    eyes = get_agent_registry().get("hermes_eyes")
    b64 = base64.b64encode(image.chemin_absolu.read_bytes()).decode()

    async def _tout() -> tuple[str, str]:
        # `tache` n'est transmis que s'il change de rôle : l'appel ordinaire reste celui d'avant.
        decision, flux = await eyes.analyze([b64], prompt=prompt, context=contexte, **({"tache": tache} if tache else {}))
        return "".join([morceau async for morceau in flux]).strip(), decision.model

    from backend.runtime.execution_lease import BailRefuse

    # Le bail d'un agent n'attend que 10 s, calibré pour un tour de chat.
    # Mesuré le 2026-10-07 : une routine de l'agent a pris llama-server
    # entre la 4ᵉ et la 5ᵉ image, et le logo partait sans description. Une
    # description avant départ peut attendre qu'elle rende la carte.
    echeance = asyncio.get_running_loop().time() + DELAI_ATTENTE_BAIL_S
    try:
        while True:
            try:
                texte, modele = await asyncio.wait_for(_tout(), timeout=DELAI_DESCRIPTION_S)
                break
            except BailRefuse:
                if asyncio.get_running_loop().time() >= echeance:
                    raise
                await asyncio.sleep(10)
    except asyncio.TimeoutError:
        image.raison = f"Hermes Eyes n'a pas répondu en {DELAI_DESCRIPTION_S:.0f} s"
        return
    except Exception as exc:  # noqa: BLE001 — dite dans l'annexe, jamais avalée
        logger.warning("description de %s impossible : %s", image.chemin_relatif, exc)
        image.raison = f"Hermes Eyes indisponible ({type(exc).__name__}: {exc})"[:300]
        return
    if not texte:
        image.raison = "Hermes Eyes a rendu une description vide"
        return
    image.description, image.modele = texte, modele


async def decrire(images: list[ImageDeposee], demande: str,
                  prompt: str = PROMPT_DESCRIPTION) -> None:
    """Une à la fois : le rôle vision occupe à lui seul presque toute la
    carte, et deux descriptions concurrentes se disputeraient le bail."""
    contexte = f"L'image accompagne cette demande :\n{demande[:1500]}"
    for image in images:
        await _decrire_une(image, contexte, prompt)


def annexe(images: list[ImageDeposee]) -> str:
    """Le texte ajouté à la demande — et le contenu de `IMAGES.md`."""
    lignes = [
        "## Images fournies par l'opérateur",
        "",
        f"{len(images)} image(s) ont été déposées dans le workspace, sous "
        f"`{DOSSIER_RELATIF}/`. Elles doivent être utilisées dans le résultat, "
        "par leur chemin relatif, là où elles servent la demande. "
        f"L'inventaire est aussi dans `{DOSSIER_RELATIF}/IMAGES.md`.",
    ]
    if any(image.description for image in images):
        # Run 6 du 2026-10-07 : faute de vision, l'agent a converti le logo
        # en base64 et l'a affiché dans son terminal — ~30 000 caractères
        # versés dans sa propre fenêtre de contexte, sans rien en apprendre.
        lignes += ["", "Ces descriptions tiennent lieu de vue : le modèle qui "
                   "exécute la tâche ne lit pas les images. Ne pas les ouvrir, "
                   "les convertir ni les afficher (base64, hexdump…) — ce "
                   "contenu binaire remplirait la fenêtre de contexte sans "
                   "rien apprendre."]
    for image in images:
        lignes += ["", f"### `{image.chemin_relatif}`",
                   f"{image.format}, {image.largeur}×{image.hauteur} px, "
                   f"{image.octets / 1024:.0f} Ko."]
        if image.description:
            lignes.append(f"Description (Hermes Eyes, {image.modele}) : {image.description}")
        else:
            lignes.append(f"Pas de description : {image.raison or 'non demandée'}.")
    return "\n".join(lignes)


def ecrire_inventaire(images: list[ImageDeposee], racine: str | Path) -> Path:
    cible = Path(racine).resolve() / DOSSIER_RELATIF / "IMAGES.md"
    cible.write_text(annexe(images) + "\n", encoding="utf-8")
    return cible


async def joindre(images: list[ImageJointe], racine: str | Path, demande: str,
                  *, decrire_images: bool = True) -> tuple[str, list[ImageDeposee]]:
    """Dépose, décrit, inventorie. Rend la demande augmentée de l'annexe."""
    deposees = await asyncio.to_thread(deposer, images, racine)
    if decrire_images:
        await decrire(deposees, demande)
    await asyncio.to_thread(ecrire_inventaire, deposees, racine)
    return f"{demande}\n\n{annexe(deposees)}", deposees
