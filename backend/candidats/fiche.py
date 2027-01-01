"""La fiche d'un modèle repéré : existe-t-il en GGUF, quelle licence, tient-il sur cette carte.

« Tient » est une estimation, sur la taille du fichier seul : la fenêtre de contexte s'ajoute, et son coût dépend du motif
d'attention du modèle, que la fiche ne connaît pas. L'essai tranche ; la fiche évite seulement de télécharger pour rien."""
from __future__ import annotations

import re
import shutil
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Callable, Iterable, Iterator, Optional
from urllib.parse import urlparse

HUB = "https://huggingface.co"
GIO = 1024**3
#: Laissé au bureau, à la fenêtre de contexte et aux tampons du moteur.
MARGE_OCTETS = int(2.5 * GIO)
FRAGMENT = re.compile(r"-(\d{5})-of-(\d{5})\.gguf$", re.I)
#: Ce qui accompagne un modèle sans en être un : tour de vision, matrice d'importance, tête de brouillon.
ANNEXES = r"mmproj|imatrix|\bmtp-|\bdflash|\bdraft|\beagle|\blora\b|\badapter\b"
#: Laissé au PC quand une partie du modèle vit dans sa mémoire.
RAM_DU_PC = 6 * GIO
QUANT = re.compile(r"((?:UD-)?(?:I?Q\d(?:_[A-Z0-9]+)*|BF16|F16|F32))", re.I)
LICENCES_LIBRES = {"apache-2.0", "mit", "bsd-3-clause", "bsd-2-clause", "cc-by-4.0", "cc0-1.0", "openrail", "gemma", "llama3.3"}

Lire = Callable[[str, dict[str, Any]], Any]


class FicheImpossible(RuntimeError):
    """Dit à l'opérateur tel quel."""


def _filtrer(params: dict[str, Any]) -> dict[str, Any]:
    """Les mots cherchés ont le droit de partir : même autorité que `web_search._filtrer`.

    La recherche du catalogue se tape au clavier (2026-12-31) : une clé ou un chemin personnel collé par erreur n'a rien à
    faire chez Hugging Face, et une recherche caviardée ne serait plus celle demandée.
    """
    from backend.security import pare_feu

    if mots := str(params.get("search") or ""):
        decision = pare_feu.examiner([{"role": "user", "content": mots}])
        if not decision.envoyable or decision.messages[0].get("content") != mots:
            raise FicheImpossible("cette recherche ne part pas : elle contient une donnée personnelle ou un secret")
    return params


def _lire_hub(chemin: str, params: dict[str, Any]) -> Any:
    import httpx

    params = _filtrer(params)
    try:
        r = httpx.get(f"{HUB}{chemin}", params=params, timeout=30, follow_redirects=True)
    except httpx.HTTPError as exc:
        raise FicheImpossible("Hugging Face ne répond pas : réessaie plus tard") from exc
    if r.status_code == 404:
        raise FicheImpossible("ce dépôt n'existe pas sur Hugging Face")
    if r.status_code in (401, 403):
        raise FicheImpossible("ce dépôt demande un compte Hugging Face et l'accord de l'auteur")
    r.raise_for_status()
    return r.json()


def nom_de_recherche(sujet: str) -> str:
    """`https://huggingface.co/a/b` ou « Nemotron Labs Dory 2.0 (4B) » → ce que le moteur de recherche comprend."""
    s = re.sub(r"^https?://huggingface\.co/", "", sujet.strip())
    return re.sub(r"\s+", " ", re.sub(r"[()«»\"',;:]", " ", s)).strip()[:120]


def chercher(sujet: str, lire: Lire = _lire_hub) -> list[dict[str, Any]]:
    """Les dépôts GGUF qui portent ce nom, les plus téléchargés d'abord."""
    nom = nom_de_recherche(sujet)
    if not nom:
        raise FicheImpossible("donne le nom d'un modèle")
    trouves = lire("/api/models", {"search": nom, "filter": "gguf", "sort": "downloads", "limit": 8})
    if not trouves and " " in nom:
        # Le moteur cherche la chaîne telle quelle : « Nemotron Labs Dory 2.0 » ne trouve pas « Nemotron-Labs-Dory2.0 ».
        mots = [m for m in nom.split() if not re.fullmatch(r"[\d.]+|\d+[bB]", m)]
        trouves = lire("/api/models", {"search": " ".join(mots[:3]), "filter": "gguf", "sort": "downloads", "limit": 8})
    return [{"depot": m["id"], "telechargements": int(m.get("downloads") or 0)} for m in trouves or []]


def _licence(tags: list[str], carte: dict[str, Any]) -> dict[str, Any]:
    nom = str(carte.get("license_name") or carte.get("license") or next((t[8:] for t in tags if t.startswith("license:")), "") or "")
    return {"nom": nom or "non indiquée", "libre": True if nom.lower() in LICENCES_LIBRES else None}


def place_de(octets: int, vram: Optional[int], ram: Optional[int]) -> Optional[str]:
    """`carte` : tout y tient. `partage` : le reste vit dans la mémoire du PC, plus lent. `trop` : ni l'un ni l'autre."""
    if vram is None and ram is None:
        return None
    if octets <= (vram or 0) - MARGE_OCTETS:
        return "carte"
    return "partage" if octets <= max(0, (vram or 0) - MARGE_OCTETS) + max(0, (ram or 0) - RAM_DU_PC) else "trop"


def moteur_connait(architecture: str, binaire: str) -> Optional[bool]:
    return moteur_connait_toutes({architecture}, binaire).get(architecture)


#: (bibliothèque, date, architecture) → réponse : relire 100 Mo à chaque page du catalogue se sentirait.
_reponses: dict[tuple[str, int, str], Optional[bool]] = {}


def moteur_connait_toutes(architectures: Iterable[str], binaire: str) -> dict[str, Optional[bool]]:
    """Le llama.cpp installé sait-il ouvrir ces architectures ? `None` quand on ne peut pas le lire.

    Ses noms d'architecture sont écrits tels quels dans la bibliothèque. Un modèle du jour a souvent besoin d'un moteur du
    jour : Nemotron Dory 2.0, repéré le 2026-12-22, aurait coûté 7,7 Go pour un refus à l'ouverture."""
    voulues = {a for a in architectures if a}
    b = Path(shutil.which(binaire) or binaire)
    if not voulues or not b.is_file():
        return {}
    b = b.resolve()
    cle = (str(b), b.stat().st_mtime_ns)
    manquent = {a for a in voulues if (*cle, a) not in _reponses}
    if manquent:
        lisible, trouvees = False, set()
        for f in (b, *(x for d in (b.parent, b.parent.parent / "lib") for x in d.glob("*llama.*") if x.is_file())):
            contenu = f.read_bytes() if f.stat().st_size < 400 * 1024**2 else b""
            trouvees |= {a for a in manquent if f"\0{a}\0".encode() in contenu}
            lisible = lisible or b"\0qwen2moe\0" in contenu
        _reponses.update({(*cle, a): True if a in trouvees else (False if lisible else None) for a in manquent})
    return {a: _reponses[(*cle, a)] for a in voulues}


def _groupes(fichiers: Iterable[tuple[str, int, str]]) -> list[dict[str, Any]]:
    """(nom, octets, adresse) → un modèle par ligne, ses morceaux réunis, le plus gros d'abord."""
    groupes: dict[str, dict[str, Any]] = {}
    for nom, taille, adresse in fichiers:
        if not nom.lower().endswith(".gguf") or not taille or re.search(ANNEXES, nom, re.I):
            continue
        g = groupes.setdefault(FRAGMENT.sub(".gguf", nom), {"nom": FRAGMENT.sub(".gguf", nom), "morceaux": [], "octets": 0, "adresses": {}})
        g["morceaux"].append(nom)
        g["octets"] += taille
        if adresse:
            g["adresses"][nom] = adresse
    return sorted(groupes.values(), key=lambda x: -x["octets"])


def _choix(groupes: list[dict[str, Any]], vram: Optional[int], ram: Optional[int]) -> tuple[list[dict[str, Any]], Optional[str]]:
    fichiers = []
    for g in groupes:
        q = QUANT.search(g["nom"].rsplit("/", 1)[-1])
        place = place_de(g["octets"], vram, ram)
        fichiers.append({**g, "morceaux": sorted(g["morceaux"]), "gio": round(g["octets"] / GIO, 2), "quant": q[1].upper() if q else "",
                         "tient": None if place is None else place == "carte", "place": place})
    if not fichiers:
        raise FicheImpossible("aucun fichier GGUF ici")
    # Le plus gros qui tient, sans dépasser le 8 bits : au-delà, la qualité ne se mesure plus et la vitesse baisse. Rien ne tient
    # sur la carte : le plus petit de ceux qui se partagent avec la mémoire du PC.
    tiennent = [f for f in fichiers if f["tient"]]
    conseille = next((f for f in tiennent if not re.match(r"BF16|F16|F32", f["quant"])), tiennent[-1] if tiennent else None)
    conseille = conseille or next((f for f in reversed(fichiers) if f["place"] == "partage"), None)
    return fichiers, conseille["nom"] if conseille else None


def _adresse_publique(url: str) -> None:
    """Un lien collé ne doit pas servir à interroger la box ou un autre service de la maison."""
    import ipaddress
    import socket

    hote = urlparse(url).hostname or ""
    try:
        ips = {i[4][0] for i in socket.getaddrinfo(hote, 443, type=socket.SOCK_STREAM)}
    except OSError as exc:
        raise FicheImpossible(f"site introuvable : {hote}") from exc
    if any(not ipaddress.ip_address(i).is_global for i in ips):
        raise FicheImpossible("cette adresse n'est pas sur Internet")


@contextmanager
def ouvrir(url: str, debut: int = 0, fin: str = "", delai: float = 60) -> Iterator[Any]:
    """Lit une adresse collée par la personne. Chaque redirection est contrôlée : un lien public peut renvoyer vers la box."""
    import httpx

    entetes = {"Range": f"bytes={debut}-{fin}"} if debut or fin else {}
    with httpx.Client(follow_redirects=True, timeout=delai, event_hooks={"request": [lambda q: _adresse_publique(str(q.url))]}) as c:
        with c.stream("GET", url, headers=entetes) as r:
            r.raise_for_status()
            yield r


def _json(url: str) -> Any:
    import httpx

    try:
        r = httpx.get(url, timeout=30, follow_redirects=True, headers={"Accept": "application/vnd.github+json"})
    except httpx.HTTPError as exc:
        raise FicheImpossible("GitHub ne répond pas : réessaie plus tard") from exc
    if r.status_code == 404:
        raise FicheImpossible("ce dépôt n'existe pas sur GitHub")
    if r.status_code in (403, 429):
        raise FicheImpossible("GitHub limite les demandes sans compte : réessaie dans une heure")
    r.raise_for_status()
    return r.json()


def _taille(url: str) -> int:
    import httpx

    try:
        # Quatre octets demandés plutôt qu'un `HEAD`, que plusieurs hébergeurs refusent.
        with ouvrir(url, fin="3", delai=30) as r:
            if next(r.iter_bytes(4), b"")[:4] != b"GGUF":
                raise FicheImpossible("ce lien ne mène pas à un fichier GGUF")
            return int((r.headers.get("content-range") or "").rpartition("/")[2] or r.headers.get("content-length") or 0)
    except httpx.HTTPError as exc:
        raise FicheImpossible("ce lien ne répond pas") from exc


def depuis_une_adresse(adresse: str) -> Optional[tuple[str, str]]:
    """L'adresse d'une page ou d'un fichier → (genre, valeur) : `hub` auteur/modèle, `github` auteur/dépôt, `lien` un fichier."""
    a = adresse.strip()
    if m := re.match(r"(?:https?://)?(?:www\.)?(?:huggingface\.co|hf\.co)/([\w.-]+/[\w.-]+)", a):
        return "hub", m[1]
    if a.startswith("https://") and re.search(r"\.gguf(\?|$)", a, re.I):
        return "lien", a
    if m := re.match(r"(?:https?://)?(?:www\.)?github\.com/([\w.-]+/[\w.-]+)", a):
        return "github", re.sub(r"\.git$", "", m[1])
    return ("hub", a) if re.fullmatch(r"[\w.-]+/[\w.-]+", a) else None


def fiche_d_ailleurs(genre: str, valeur: str, vram: Optional[int], ram: Optional[int] = None, lire_json: Callable[[str], Any] = _json,
                     taille: Callable[[str], int] = _taille) -> dict[str, Any]:
    """Un modèle publié dans les versions d'un dépôt GitHub, ou un lien direct. L'architecture se lit une fois le fichier reçu."""
    if genre == "github":
        base = f"https://api.github.com/repos/{valeur}"
        licence = ((lire_json(base) or {}).get("license") or {}).get("spdx_id") or ""
        trouves = [(a["name"], int(a.get("size") or 0), a["browser_download_url"]) for v in lire_json(f"{base}/releases?per_page=10") or [] for a in v.get("assets") or []]
        if not any(n.lower().endswith(".gguf") for n, _, _ in trouves):
            raise FicheImpossible("ce dépôt GitHub ne publie aucun fichier GGUF dans ses versions : cherche plutôt le modèle sur Hugging Face")
        page = f"https://github.com/{valeur}"
    else:
        nom = urlparse(valeur).path.rsplit("/", 1)[-1]
        trouves, licence, page = [(nom, taille(valeur), valeur)], "", valeur
    fichiers, conseille = _choix(_groupes(trouves), vram, ram)
    return {"depot": valeur if genre == "github" else urlparse(valeur).hostname, "licence": _licence([], {"license": "" if licence == "NOASSERTION" else licence}),
            "ferme": False, "architecture": "", "connue": None, "fenetre": None, "fichiers": fichiers, "conseille": conseille, "adresse": page, "images": None,
            "outils": None, "source": genre}


def fiche_du_disque(f: dict[str, Any], vram: Optional[int], ram: Optional[int] = None, binaire: str = "") -> dict[str, Any]:
    """Un fichier déjà là (`catalogue.sur_le_disque`) : tout se lit dans son en-tête."""
    from backend.runtime.gguf_metadata import read_metadata

    tetes = read_metadata(f["chemin"], keys=("general.architecture", "general.license", "context_length", "chat_template"))
    architecture = str(tetes.get("general.architecture") or "")
    fichiers, _ = _choix([{"nom": f["nom"], "morceaux": [Path(m).name for m in f["morceaux"]], "octets": sum(Path(m).stat().st_size for m in f["morceaux"]),
                           "chemin": f["chemin"]}], vram, ram)
    return {"depot": str(Path(f["chemin"]).parent), "licence": _licence([], {"license": tetes.get("general.license")}), "ferme": False, "architecture": architecture,
            "connue": moteur_connait(architecture, binaire) if binaire else None, "fenetre": tetes.get(f"{architecture}.context_length"), "fichiers": fichiers,
            "conseille": f["nom"], "adresse": "", "images": None, "outils": "tools" in str(tetes.get("tokenizer.chat_template") or ""), "source": "disque"}


def fiche(depot: str, vram_octets: Optional[int], lire: Lire = _lire_hub, binaire: str = "", ram_octets: Optional[int] = None) -> dict[str, Any]:
    if not re.fullmatch(r"[\w.-]+/[\w.-]+", depot):
        raise FicheImpossible("nom de dépôt attendu : auteur/modèle")
    m = lire(f"/api/models/{depot}", {"blobs": "true"})
    tous = [(str(s.get("rfilename") or ""), int(s.get("size") or 0), "") for s in m.get("siblings") or []]
    fichiers, conseille = _choix(_groupes(tous), vram_octets, ram_octets)
    # La tour de vision la plus légère : celle en pleine précision pèse le double sans rien lire de mieux.
    tours = sorted((o, n) for n, o, _ in tous if re.search(r"mmproj.*\.gguf$", n, re.I) and o)
    gabarit = str((m.get("gguf") or {}).get("chat_template") or "")
    architecture = str((m.get("gguf") or {}).get("architecture") or "")
    return {"depot": depot, "licence": _licence(m.get("tags") or [], m.get("cardData") or {}), "ferme": bool(m.get("gated")),
            "architecture": architecture, "connue": moteur_connait(architecture, binaire) if binaire else None, "fenetre": (m.get("gguf") or {}).get("context_length"),
            "fichiers": fichiers, "conseille": conseille, "adresse": f"{HUB}/{depot}", "source": "hub",
            "images": {"nom": tours[0][1], "gio": round(tours[0][0] / GIO, 2), "octets": tours[0][0]} if tours else None, "outils": "tools" in gabarit if gabarit else None}
