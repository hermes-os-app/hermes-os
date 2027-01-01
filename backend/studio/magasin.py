"""Le catalogue du Studio : des modèles et des LoRA que ses étapes savent charger, et seulement eux (l'opérateur, 2026-12-31).

« Compatible » ne se lit pas sur le nom d'un dépôt : l'en-tête d'un fichier donne le nom et la forme de chaque tenseur, et tient dans
ses premiers kilo-octets. Il se lit à distance, avant de télécharger dix gigaoctets : une LoRA de Flux rangée chez Krea est refusée là."""
from __future__ import annotations

import hashlib
import io
import json
import logging
import os
import re
import shutil
import struct
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Iterable, Optional

from backend.candidats.catalogue import pour_adultes
from backend.core import etat
from backend.studio import emplacements, profil_leger, workflows

logger = logging.getLogger("hermes_os.studio.magasin")
GIO = 1024**3
RESERVE_DISQUE = 20 * GIO
HUB, CIVITAI = "https://huggingface.co", "https://civitai.com/api/v1"
MODELE, LORA = "modele", "lora"
DOSSIERS = {MODELE: "diffusion_models", LORA: "loras"}
#: Le sous-dossier de ce que ce catalogue a reçu : `reglages.py` le propose, et rien d'autre ne s'y supprime.
RANGE = "catalogue"


class MagasinRefuse(ValueError):
    """Dit à l'opérateur tel quel."""


class CompteDemande(MagasinRefuse):
    """La page de l'auteur veut un compte : la personne télécharge elle-même, puis range (`ranger`)."""


@dataclass(frozen=True)
class Famille:
    id: str
    nom: str
    sert: str
    #: Le workflow dont les fichiers font tourner cette famille.
    workflow: str
    licence: tuple[str, str]
    #: Les modèles d'origine, tels que Hugging Face et Civitai les nomment.
    bases: tuple[str, ...]
    bases_lora: tuple[str, ...]
    civitai: str
    condition: str = ""
    #: Les versions que le graphe du Studio ne sait pas conduire, d'après leur nom.
    ecarte: str = ""


_H3 = ("Sa licence interdit d'utiliser ce modèle et ce qu'il crée dans l'Union européenne, au Royaume-Uni, en Corée du Sud et aux États-Unis, sans "
       "accord écrit de MiniMax (api@minimax.io).")
FAMILLES: dict[str, Famille] = {f.id: f for f in (
    Famille("krea2", "Krea 2", "les images, les retouches et les décors", "krea2_image", profil_leger.LICENCE_KREA,
            ("krea/Krea-2-Turbo",), ("krea/Krea-2-Turbo", "krea/Krea-2-Raw"), "Krea 2",
            "Gratuite sous 1 million de dollars de revenus par an, avec un filtre de contenu : relis chaque image avant de la publier."),
    Famille("ltx", "LTX 2.5", "les vidéos avec le son, Europe comprise", "ltx_video", profil_leger.LTX, ("Lightricks/LTX-2.5",), ("Lightricks/LTX-2.5",), "LTXV 2.5",
            "Gratuite sous 10 millions de dollars de revenus par an. Tu dois dire qu'une vidéo est créée par IA, et laisser ses marques d'origine.",
            r"^(?!.*distill).*\bdev\b"),
    Famille("h3", "MiniMax H3", "les vidéos avec le son et des personnages en référence", "h3_brouillon", profil_leger.H3, ("MiniMaxAI/MiniMax-H3",),
            ("MiniMaxAI/MiniMax-H3",), "MiniMax H3", _H3, r"fl2va|h3[-_]?image"),
    Famille("h3_image", "MiniMax H3 Image", "les images clés, avec des planches en référence", "h3_image_cle", profil_leger.H3, ("MiniMaxAI/MiniMax-H3-Image",),
            ("MiniMaxAI/MiniMax-H3-Image",), "MiniMax H3 Image", _H3, r"fl2va|ref2va"),
)}


# ── L'en-tête d'un fichier ───────────────────────────────────────────────────

def formes(tete: bytes) -> dict[str, list[int]]:
    """Nom → forme de chaque tenseur. `EOFError` : l'en-tête est plus long que ce qui a été lu."""
    if tete[:4] == b"GGUF":
        from backend.runtime.gguf_metadata import _read_string, _read_value

        f = io.BytesIO(tete)
        try:
            f.seek(8)
            n, paires = struct.unpack("<QQ", f.read(16))
            for _ in range(paires):
                _read_string(f)
                _read_value(f, struct.unpack("<I", f.read(4))[0])
            d = {}
            for _ in range(n):
                nom = _read_string(f)
                dims, = struct.unpack("<I", f.read(4))
                d[nom] = list(struct.unpack(f"<{dims}Q", f.read(8 * dims)))[::-1]
                if len(f.read(12)) < 12:
                    raise EOFError
            return d
        except struct.error as exc:
            raise EOFError from exc
    taille = struct.unpack("<Q", tete[:8])[0] if len(tete) >= 8 else 0
    if not 2 <= taille < 100 * 1024**2 or tete[8:9] != b"{":
        raise MagasinRefuse("ce fichier n'est ni un safetensors ni un GGUF")
    if len(tete) < 8 + taille:
        raise EOFError
    return {k: list(v.get("shape") or []) for k, v in json.loads(tete[8:8 + taille]).items() if k != "__metadata__"}


def reconnaitre(noms: Iterable[str]) -> tuple[Optional[str], str]:
    """(famille, genre) d'après les noms des tenseurs. Relevés le 2026-12-31 sur les fichiers que le Studio emploie."""
    noms = list(noms)
    tout = "\n".join(noms)
    if re.search(r"\.(q_weight|smooth_scale|w_scale)$", tout, re.M):
        raise MagasinRefuse("ce modèle est compressé dans un format (SVDQuant) que le Studio ne sait pas charger : prends une version GGUF, INT8 ou FP8")
    if re.search(r"_weight_qdata$|transformer_blocks\.\d+\.(attn\.to_|ff\.net)", tout, re.M) and "attn1" not in tout:
        raise MagasinRefuse("ce fichier est écrit pour la bibliothèque Diffusers, que ComfyUI ne lit pas : cherche la version « ComfyUI » du même modèle")
    # La part, pas la présence : un modèle entier peut porter quelques couches « lora » pour corriger sa compression.
    petites = sum(bool(re.search(r"lora_|lokr_|loha_|hada_|dora_scale|\.alpha$|\.diff(_b)?$", n)) for n in noms)
    genre = LORA if petites * 2 > len(noms) else MODELE
    if re.search(r"(audio|video)_embeddings_connector|transformer_blocks[._]\d+[._](audio_|video_to|attn[12])", tout):
        return "ltx", genre
    if re.search(r"(^|[._])blocks[._]\d+[._](attn[._](qkv|out)_proj|mlp[._]fc[12]|adaln_proj)\b|(^|_)blocks_\d+_(attn_(qkv|out)_proj|mlp_fc[12])", tout, re.M):
        # Les deux H3 ont le même corps ; seule la vidéo projette du son. Une LoRA ne le dit pas toujours.
        return ("h3" if "audio_" in tout else "h3_image" if genre == MODELE else "h3"), genre
    if re.search(r"blocks[._]\d+[._]attn[._](wq|wk|wv|wo|gate)\b|blocks_\d+_attn_(wq|wk|wv|wo)|text_fusion|img_in\.lora", tout):
        return "krea2", genre
    return None, genre


def _tete_distante(url: str, octets: int) -> bytes:
    import httpx

    try:
        with httpx.stream("GET", url, headers={"Range": f"bytes=0-{octets - 1}"}, timeout=60, follow_redirects=True) as r:
            if r.status_code in (401, 403):
                raise CompteDemande("l'auteur demande un compte et ton accord : télécharge ce fichier depuis sa page")
            r.raise_for_status()
            if "text/html" in r.headers.get("content-type", ""):
                raise CompteDemande("l'auteur demande un compte : télécharge ce fichier depuis sa page")
            lu = bytearray()
            for bloc in r.iter_bytes(1 << 16):
                lu += bloc
                if len(lu) >= octets:
                    break
            return bytes(lu[:octets])
    except httpx.HTTPError as exc:
        raise MagasinRefuse("ce fichier ne répond pas : réessaie plus tard") from exc


def verifier(url: str, famille: str, genre: str, lire: Callable[[str, int], bytes] = _tete_distante) -> None:
    """Refuse avant de télécharger ce que l'étape ne saurait pas charger."""
    for octets in (1 << 20, 1 << 25):
        try:
            noms = formes(lire(url, octets))
            break
        except EOFError:
            continue
    else:
        raise MagasinRefuse("l'en-tête de ce fichier ne se lit pas")
    vue, quoi = reconnaitre(noms)
    if vue is None:
        raise MagasinRefuse(f"ce fichier n'est pas fait pour {FAMILLES[famille].nom} : ses couches ne sont pas les siennes")
    # Une LoRA de H3 ne dit pas toujours si elle vise l'image ou la vidéo : le choix de la personne tranche.
    if vue != famille and not (quoi == LORA and {vue, famille} == {"h3", "h3_image"}):
        raise MagasinRefuse(f"ce fichier est fait pour {FAMILLES[vue].nom}, pas pour {FAMILLES[famille].nom}")
    if quoi != genre:
        raise MagasinRefuse("c'est une LoRA, pas un modèle entier" if quoi == LORA else "c'est un modèle entier, pas une LoRA")


# ── Chercher ─────────────────────────────────────────────────────────────────

def _filtrer(params: dict[str, Any]) -> dict[str, Any]:
    """Les mots tapés dans la recherche passent le pare-feu avant Hugging Face ou Civitai, comme ceux de l'Arsenal."""
    from backend.security import pare_feu

    if mots := str(params.get("search") or params.get("query") or ""):
        decision = pare_feu.examiner([{"role": "user", "content": mots}])
        if not decision.envoyable or decision.messages[0].get("content") != mots:
            raise MagasinRefuse("cette recherche ne part pas : elle contient une donnée personnelle ou un secret")
    return params


def _json(url: str, params: dict[str, Any]) -> Any:
    import httpx

    params = _filtrer(params)
    try:
        r = httpx.get(url, params=params, timeout=30, follow_redirects=True)
        r.raise_for_status()
        return r.json()
    except (httpx.HTTPError, ValueError) as exc:
        raise MagasinRefuse(f"{'Civitai' if 'civitai' in url else 'Hugging Face'} ne répond pas : réessaie plus tard") from exc


def chercher(famille: str, genre: str, texte: str = "", source: str = "hub", nombre: int = 24, lire: Callable[[str, dict[str, Any]], Any] = _json) -> list[dict[str, Any]]:
    f = _famille(famille)
    if source == "civitai":
        p: dict[str, Any] = {"types": "LORA" if genre == LORA else "Checkpoint", "baseModels": f.civitai, "sort": "Most Downloaded", "nsfw": "false", "limit": min(nombre, 60)}
        if texte.strip():
            p["query"] = texte.strip()[:80]
        return [_de_civitai(m) for m in lire(f"{CIVITAI}/models", p).get("items") or [] if not m.get("nsfw") and m.get("modelVersions")]
    relation, bases = ("adapter", f.bases_lora) if genre == LORA else ("quantized", f.bases)
    vus: dict[str, dict[str, Any]] = {}
    for base in bases:
        p = {"filter": f"base_model:{relation}:{base}", "sort": "downloads", "limit": min(nombre, 60)}
        if texte.strip():
            p["search"] = texte.strip()[:80]
        for m in lire(f"{HUB}/api/models", p) or []:
            if re.search(r"mlx|mflux", m["id"], re.I):
                continue  # Le format des Mac, que ComfyUI ne lit pas.
            if pour_adultes(m, texte):
                continue
            tags = m.get("tags") or []
            vus.setdefault(m["id"], {"source": "hub", "id": m["id"], "nom": m["id"].split("/")[-1], "auteur": m["id"].split("/")[0],
                                     "telechargements": int(m.get("downloads") or 0), "ferme": bool(m.get("gated")), "adresse": f"{HUB}/{m['id']}",
                                     "licence": next((t[8:] for t in tags if t.startswith("license:")), "non indiquée"), "commercial": None, "mots": []})
    return sorted(vus.values(), key=lambda x: -x["telechargements"])[:nombre]


def _de_civitai(m: dict[str, Any]) -> dict[str, Any]:
    v = m["modelVersions"][0]
    usages = m.get("allowCommercialUse") or []
    return {"source": "civitai", "id": str(m["id"]), "nom": m["name"], "auteur": (m.get("creator") or {}).get("username") or "", "licence": "Civitai",
            "telechargements": int((m.get("stats") or {}).get("downloadCount") or 0), "ferme": v.get("availability") not in (None, "Public"),
            "commercial": "Image" in usages or "Sell" in usages, "mots": [t for t in v.get("trainedWords") or [] if t][:6], "adresse": f"https://civitai.com/models/{m['id']}"}


def fichiers(famille: str, genre: str, source: str, id_: str, lire: Callable[[str, dict[str, Any]], Any] = _json) -> list[dict[str, Any]]:
    """Les fichiers d'une ligne, du plus léger au plus lourd, avec l'adresse et l'empreinte que la réception vérifiera."""
    _famille(famille)
    trouves = []
    if source == "civitai":
        if not id_.isdigit():
            raise MagasinRefuse("cette page n'existe pas")
        for v in (lire(f"{CIVITAI}/models/{id_}", {}).get("modelVersions") or [])[:6]:
            if v.get("baseModel") != FAMILLES[famille].civitai:
                continue
            for x in v.get("files") or []:
                if x.get("type") == "Model" and str(x.get("name", "")).lower().endswith((".safetensors", ".gguf")):
                    trouves.append({"nom": x["name"], "octets": int(float(x.get("sizeKB") or 0) * 1024), "sha256": str((x.get("hashes") or {}).get("SHA256") or "").lower(),
                                    "url": x["downloadUrl"], "version": v.get("name") or ""})
    else:
        if not re.fullmatch(r"[\w.-]+/[\w.-]+", id_):
            raise MagasinRefuse("ce dépôt n'existe pas")
        for s in lire(f"{HUB}/api/models/{id_}", {"blobs": "true"}).get("siblings") or []:
            nom = str(s.get("rfilename") or "")
            if not nom.lower().endswith((".safetensors", ".gguf")) or re.search(r"(^|/)(vae|text_encoders?|clip|audio|latent_upscale)|encoder|mmproj|-\d{5}-of-|(^|/)\d+\.safetensors$", nom, re.I):
                continue
            trouves.append({"nom": nom, "octets": int(s.get("size") or 0), "sha256": str((s.get("lfs") or {}).get("sha256") or ""),
                            "url": f"{HUB}/{id_}/resolve/main/{nom}", "version": ""})
    mini, maxi = (200 * 1024**2, 80 * GIO) if genre == MODELE else (100_000, 12 * GIO)
    # Le Studio charge un modèle entier en GGUF ou en safetensors réduit : en pleine précision, il dépasse la mémoire du PC.
    refus = r"bf16|fp16|fp32|nvfp4" + (f"|{FAMILLES[famille].ecarte}" if FAMILLES[famille].ecarte else "")
    return sorted((t for t in trouves if mini <= t["octets"] <= maxi and not (genre == MODELE and re.search(refus, t["nom"].rsplit("/", 1)[-1], re.I))),
                  key=lambda t: t["octets"])[:40]


def _famille(id_: str) -> Famille:
    if id_ not in FAMILLES:
        raise MagasinRefuse("cette famille n'existe pas")
    return FAMILLES[id_]


# ── Recevoir ─────────────────────────────────────────────────────────────────

_verrou = threading.Lock()
_en_cours: dict[str, dict[str, Any]] = {}


def _registre() -> Path:
    return etat.chemin("studio", "catalogue.json")


def recus() -> dict[str, dict[str, Any]]:
    """Chemin relatif à `models` → d'où il vient."""
    try:
        return json.loads(_registre().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _noter(changer: Callable[[dict[str, dict[str, Any]]], Any]) -> None:
    with _verrou:
        d = recus()
        changer(d)
        t = _registre().with_suffix(".tmp")
        t.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
        t.replace(_registre())


def _modeles() -> Path:
    d = emplacements.modeles_comfy()
    if not d or not os.path.isdir(d):
        raise MagasinRefuse("le Studio n'est pas installé sur ce PC")
    return Path(d)


def _telecharger(url: str, cible: Path, octets: int, sha256: str, progres: Callable[[int], None]) -> None:
    """Repris où il s'était arrêté, relu en entier avant d'entrer dans le dossier de ComfyUI."""
    import httpx

    cible.parent.mkdir(parents=True, exist_ok=True)
    partiel = cible.with_name(cible.name + ".partiel")
    debut = partiel.stat().st_size if partiel.is_file() else 0
    if shutil.disk_usage(cible.parent).free - (octets - debut) < RESERVE_DISQUE:
        raise MagasinRefuse(f"pas assez de place : {octets / GIO:.1f} Go à écrire et 20 Go à garder libres")
    if debut < octets or not octets:
        with httpx.stream("GET", url, headers={"Range": f"bytes={debut}-"} if debut else {}, timeout=60, follow_redirects=True) as r:
            r.raise_for_status()
            repris = r.status_code == 206
            progres(debut if repris else 0)
            with partiel.open("ab" if repris else "wb") as f:
                for bloc in r.iter_bytes(1 << 20):
                    f.write(bloc)
                    progres(len(bloc))
    if sha256:
        h = hashlib.sha256()
        with partiel.open("rb") as f:
            while bloc := f.read(1 << 22):
                h.update(bloc)
        if h.hexdigest() != sha256.lower():
            partiel.unlink()
            raise MagasinRefuse("le fichier reçu n'est pas celui annoncé : recommence")
    partiel.replace(cible)


def _lancer(cle: str, nom: str, octets: int, travail: Callable[[Callable[[int], None]], None]) -> None:
    with _verrou:
        if (vu := _en_cours.get(cle)) and vu["etat"] == "cours":
            raise MagasinRefuse("ce fichier arrive déjà")
        suivi = _en_cours[cle] = {"cle": cle, "nom": nom, "octets": octets, "recu": 0, "etat": "cours", "erreur": None, "le": time.time()}

    def progres(n: int) -> None:
        suivi["recu"] += n

    def fil() -> None:
        try:
            travail(progres)
            suivi["etat"] = "fini"
        except Exception as exc:  # noqa: BLE001 - l'échec se dit à l'écran
            logger.warning("catalogue du Studio : %s", cle, exc_info=True)
            suivi.update(etat="echec", erreur=str(exc) if isinstance(exc, MagasinRefuse) else "la réception s'est arrêtée : relance-la, elle reprendra où elle en est")
    threading.Thread(target=fil, daemon=True, name="catalogue-studio").start()


def _choisir(famille: str, genre: str, source: str, id_: str, nom: str, accord: bool) -> tuple[dict[str, Any], str, Path]:
    """(le fichier annoncé par sa source, son chemin sous `models`, sa place) : l'adresse vient de la source, jamais de l'écran."""
    f = _famille(famille)
    if genre not in DOSSIERS:
        raise MagasinRefuse("ni un modèle ni une LoRA")
    if not accord:
        raise MagasinRefuse(f"lis et accepte d'abord la licence de {f.nom}")
    x = next((x for x in fichiers(famille, genre, source, id_) if x["nom"] == nom), None)
    if x is None:
        raise MagasinRefuse("ce fichier n'est plus proposé")
    propre = re.sub(r"[^\w.+-]+", "_", x["nom"].rsplit("/", 1)[-1])
    rel = f"{DOSSIERS[genre]}/{RANGE}/{famille}/{propre}"
    cible = _modeles() / rel
    if cible.is_file():
        raise MagasinRefuse("ce fichier est déjà là")
    return x, rel, cible


def _note_de(famille: str, genre: str, source: str, id_: str, x: dict[str, Any], rel: str) -> None:
    turbo = genre == LORA or bool(re.search(TURBO, rel.rsplit("/", 1)[-1], re.I))
    _noter(lambda d: d.update({rel: {"famille": famille, "genre": genre, "source": source, "id": id_, "octets": x["octets"], "le": time.time(), "turbo": turbo}}))


def recevoir(famille: str, genre: str, source: str, id_: str, nom: str, accord: bool) -> dict[str, Any]:
    x, rel, cible = _choisir(famille, genre, source, id_, nom, accord)
    verifier(x["url"], famille, genre)

    def travail(progres: Callable[[int], None]) -> None:
        _telecharger(x["url"], cible, x["octets"], x["sha256"], progres)
        _note_de(famille, genre, source, id_, x, rel)
    _lancer(rel, cible.name, x["octets"], travail)
    return vue()


def ranger(famille: str, genre: str, source: str, id_: str, nom: str, accord: bool) -> dict[str, Any]:
    """Un fichier que la personne a téléchargé elle-même, parce que sa page demande un compte : repris dans ses téléchargements."""
    from backend.sauvegardes.valise import dossier_de_sortie

    x, rel, cible = _choisir(famille, genre, source, id_, nom, accord)
    lieu = dossier_de_sortie()
    base = Path(x["nom"].rsplit("/", 1)[-1])
    # « modele (1).safetensors » : le navigateur renomme un deuxième téléchargement.
    depose = next((p for p in sorted(lieu.glob(f"*{base.suffix}"), key=lambda p: -p.stat().st_mtime)
                   if re.fullmatch(re.escape(base.stem) + r"( ?\(\d+\))?", p.stem) and p.is_file()), None)
    if depose is None:
        raise MagasinRefuse(f"« {base.name} » n'est pas dans {lieu} : télécharge-le depuis sa page, puis reviens ici")
    if x["octets"] and abs(depose.stat().st_size - x["octets"]) > 2048:
        raise MagasinRefuse("son téléchargement n'est pas terminé, ou ce n'est pas la même version")

    def lire(_url: str, octets: int) -> bytes:
        with depose.open("rb") as f:
            return f.read(octets)
    verifier(x["url"], famille, genre, lire)

    def travail(progres: Callable[[int], None]) -> None:
        cible.parent.mkdir(parents=True, exist_ok=True)
        partiel = cible.with_name(cible.name + ".partiel")
        h = hashlib.sha256()
        with depose.open("rb") as f, partiel.open("wb") as g:
            while bloc := f.read(1 << 22):
                h.update(bloc)
                g.write(bloc)
                progres(len(bloc))
        if x["sha256"] and h.hexdigest() != x["sha256"].lower():
            partiel.unlink()
            raise MagasinRefuse("ce fichier n'est pas celui que sa page annonce : télécharge-le à nouveau")
        partiel.replace(cible)
        depose.unlink(missing_ok=True)
        _note_de(famille, genre, source, id_, x, rel)
    _lancer(rel, cible.name, x["octets"], travail)
    return vue()


#: Un modèle H3 qui se rend en quatre pas le dit dans son nom ; un autre a besoin de la LoRA Turbo (`reglages.finir`).
TURBO = r"turbo|cuit|fusion|\dstep|distill|lightx2v"


def manque(famille: str) -> list[profil_leger.Modele]:
    """Ce que l'installeur sait poser et que le workflow de cette famille attend encore."""
    connus = {m.fichier: m for m in (*profil_leger.MODELES, *profil_leger.MODELES_LTX)}
    absents = workflows.manquants(workflows._charger(_famille(famille).workflow))
    return [connus[a] for a in absents if a in connus]


def completer(famille: str, accord: bool) -> dict[str, Any]:
    """Tout ce qui manque pour que l'étape fonctionne, à la suite."""
    f = _famille(famille)
    if not accord:
        raise MagasinRefuse(f"lis et accepte d'abord la licence de {f.nom}")
    absents = manque(famille)
    if not absents:
        raise MagasinRefuse("rien ne manque")
    racine = _modeles()

    def travail(progres: Callable[[int], None]) -> None:
        for m in absents:
            cible = racine / m.dossier / m.fichier
            if not cible.is_file():
                _telecharger(f"{HUB}/{m.depot}/resolve/main/{m.chemin}", cible, m.octets, m.sha256, progres)
    _lancer(famille, f.nom, sum(m.octets for m in absents), travail)
    return vue()


def retirer(rel: str) -> dict[str, Any]:
    """Seulement ce que ce catalogue a reçu : les autres fichiers de ComfyUI ne lui appartiennent pas."""
    if rel not in recus():
        raise MagasinRefuse("ce fichier ne vient pas du catalogue")
    (_modeles() / rel).unlink(missing_ok=True)
    _noter(lambda d: d.pop(rel, None))
    return vue()


def vue() -> dict[str, Any]:
    """Les familles, ce qui leur manque, ce qui est là et ce qui arrive."""
    try:
        racine: Optional[Path] = _modeles()
    except MagasinRefuse:
        racine = None
    proposes = workflows.catalogue()
    familles = []
    for f in FAMILLES.values():
        fiche = proposes.get(f.workflow)
        if fiche is None:
            continue
        absents = manque(f.id) if racine and fiche["pret"] is False else []
        familles.append({"id": f.id, "nom": f.nom, "sert": f.sert, "licence": {"nom": f.licence[0], "lien": f.licence[1]}, "condition": f.condition,
                         "pret": fiche["pret"], "manque_octets": sum(m.octets for m in absents), "manque": [m.fichier for m in absents]})
    la = [{"rel": rel, **r} for rel, r in recus().items() if racine and (racine / rel).is_file()]
    return {"installe": racine is not None, "familles": familles, "recus": sorted(la, key=lambda r: -r["le"]),
            "arrivees": sorted((dict(s) for s in _en_cours.values()), key=lambda s: -s["le"])}
