"""Parcourir les modèles sans quitter Hermes OS : Hugging Face, et ce qui dort déjà sur le disque (demandé le 2026-12-31).

Hugging Face dit pour chaque dépôt le nombre de paramètres, l'architecture et le gabarit de conversation : de quoi estimer la
place avant d'ouvrir une fiche. L'estimation vaut pour une version à 4 bits, la plus courante ; la fiche donne les vraies tailles."""
from __future__ import annotations

import os
import re
import time
from pathlib import Path
from typing import Any, Optional

from backend.candidats import fiche
from backend.candidats.fiche import GIO, Lire, _lire_hub

TRIS = {"tendance": "trendingScore", "telecharges": "downloads", "recents": "lastModified", "aimes": "likes"}
GENRES = {"tous": "gguf,conversational", "images": "gguf,conversational,image-text-to-text", "code": "gguf,conversational,code"}
#: Octets par paramètre d'une version à 4 bits, tables d'attention comprises.
Q4 = 0.58
CACHE_S = 600
#: Le contenu pour adultes ne s'affiche qu'à qui l'écrit dans sa recherche : un catalogue s'ouvre aussi devant un enfant.
_ADULTE = re.compile(r"nsfw|not-for-all-audiences|porn|hentai|xxx|erotic|lewd|\bnud(?:e|ity)\b|\bsexy?\b", re.I)
_CHAMPS = ("gguf", "tags", "pipeline_tag", "downloads", "likes", "lastModified", "gated", "cardData")
_vus: dict[tuple, tuple[float, list[dict[str, Any]]]] = {}


def pour_adultes(m: dict[str, Any], texte: str = "") -> bool:
    """Vrai pour un dépôt à cacher : son nom ou ses étiquettes le disent, et la recherche ne le demande pas."""
    return not _ADULTE.search(texte) and any(_ADULTE.search(re.sub(r"[-_/.]", " ", x) if x != "not-for-all-audiences" else x) for x in (m["id"], *(m.get("tags") or [])))


def parcourir(texte: str = "", tri: str = "tendance", genre: str = "tous", nombre: int = 24, *, vram: Optional[int] = None,
              ram: Optional[int] = None, binaire: str = "", lire: Lire = _lire_hub) -> list[dict[str, Any]]:
    cle = (texte.strip().lower(), tri, genre, nombre, vram, ram)
    garde = _vus.get(cle)
    if lire is _lire_hub and garde and time.monotonic() - garde[0] < CACHE_S:
        return garde[1]
    params: dict[str, Any] = {"filter": GENRES.get(genre, GENRES["tous"]), "sort": TRIS.get(tri, TRIS["tendance"]),
                              "limit": max(6, min(nombre, 96)), "expand[]": list(_CHAMPS)}
    if texte.strip():
        params["search"] = fiche.nom_de_recherche(texte)
    trouves = [_ligne(m, vram, ram) for m in lire("/api/models", params) or [] if not pour_adultes(m, texte)]
    connues = fiche.moteur_connait_toutes({l["architecture"] for l in trouves}, binaire) if binaire else {}
    for l in trouves:
        l["connue"] = connues.get(l["architecture"])
    _vus[cle] = (time.monotonic(), trouves)
    return trouves


def _ligne(m: dict[str, Any], vram: Optional[int], ram: Optional[int]) -> dict[str, Any]:
    g = m.get("gguf") or {}
    gabarit, parametres = str(g.get("chat_template") or ""), int(g.get("total") or 0)
    # Un dépôt qui ne publie que du plus serré (2 ou 3 bits) annonce un fichier plus petit que l'estimation.
    estime = int(parametres * Q4)
    octets = min(estime, int(g.get("totalFileSize") or 0) or estime)
    return {"depot": m["id"], "telechargements": int(m.get("downloads") or 0), "aimes": int(m.get("likes") or 0), "maj": m.get("lastModified"),
            "ferme": bool(m.get("gated")), "architecture": str(g.get("architecture") or ""), "parametres": parametres or None,
            "fenetre": g.get("context_length"), "licence": fiche._licence(m.get("tags") or [], m.get("cardData") or {}),
            "outils": "tools" in gabarit, "reflexion": bool(re.search(r"enable_thinking|<think>|reasoning_", gabarit)),
            "images": m.get("pipeline_tag") == "image-text-to-text", "gio": round(octets / GIO, 1) if octets else None, "au_moins": octets < estime * 0.9,
            "place": fiche.place_de(octets, vram, ram) if octets else None, "adresse": f"{fiche.HUB}/{m['id']}"}


def _dossiers() -> list[Path]:
    from backend.core.config import get_settings

    m = Path.home()
    voulus = [Path(get_settings().llamacpp_gguf_dir).expanduser(), m / ".lmstudio" / "models", m / ".cache" / "lm-studio" / "models",
              m / ".cache" / "llama.cpp", Path(os.environ.get("HF_HOME") or m / ".cache" / "huggingface") / "hub"]
    return [d for d in voulus if d.is_dir()]


def sur_le_disque() -> list[dict[str, Any]]:
    """Les GGUF reçus par un autre logiciel (LM Studio, llama.cpp, Hugging Face) ou posés à la main, que le catalogue n'emploie pas."""
    from backend.core.config import load_models_config

    connus = {Path(str(e.get(c))).name for e in (load_models_config().get("llamacpp") or {}).values() for c in ("gguf", "mmproj", "brouillon") if e.get(c)}
    vus: dict[Path, dict[str, Any]] = {}
    for d in _dossiers():
        for f in d.rglob("*.gguf"):
            if f.name in connus or re.search(fiche.ANNEXES + "|embed|rerank", f.name, re.I) or not f.is_file() or f.stat().st_size < 50 * 1024**2:
                continue
            debut = fiche.FRAGMENT.search(f.name)
            if debut and int(debut[1]) != 1:
                continue
            morceaux = sorted(f.parent.glob(fiche.FRAGMENT.sub("-*-of-*.gguf", f.name))) if debut else [f]
            vus.setdefault(f.resolve(), {"chemin": str(f), "nom": f.name, "gio": round(sum(x.stat().st_size for x in morceaux) / GIO, 1),
                                         "morceaux": [str(x) for x in morceaux]})
    return sorted(vus.values(), key=lambda x: x["nom"].lower())
