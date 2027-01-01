"""Télécharger un candidat et le mesurer, une fois, sur la carte de cette machine.

Un essai court, pas une qualification : il répond à « vaut-il un vrai banc ? ». Le modèle passe sur son propre
llama-server, sur un port libre : `LlamaServerManager` arrêterait celui qui sert, et tuerait un occupant de son port."""
from __future__ import annotations

import json
import re
import shutil
import socket
import struct
import subprocess
import time
from contextlib import AbstractContextManager
from pathlib import Path
from typing import Any, Callable, Optional

from backend.candidats.fiche import FRAGMENT, GIO, HUB, ouvrir

#: La fenêtre d'un appel d'agent (`AGENTIC_MIN_CONTEXT`) : l'essai mesure ce que l'emploi servira, pas une version allégée.
FENETRE = 65_536
#: Le SSD garde cette place quoi qu'il arrive.
RESERVE_DISQUE = 20 * GIO
OUTIL = {"type": "function", "function": {"name": "lire_fichier", "description": "Lire un fichier du projet",
                                          "parameters": {"type": "object", "properties": {"chemin": {"type": "string"}}, "required": ["chemin"]}}}


class EssaiImpossible(RuntimeError):
    """Dit à l'opérateur tel quel."""


class OuvertureRefusee(EssaiImpossible):
    """llama.cpp s'est arrêté avant d'être prêt."""


def telecharger(depot: str, morceaux: list[str], octets: int, dossier: Path, progres: Callable[[int], None] = lambda n: None,
                adresses: Optional[dict[str, str]] = None) -> Path:
    """Les fichiers dans `dossier`, repris là où ils s'étaient arrêtés. Rend le premier morceau, celui que llama.cpp ouvre."""
    dossier.mkdir(parents=True, exist_ok=True)
    deja = sum((dossier / Path(m).name).stat().st_size for m in morceaux if (dossier / Path(m).name).is_file())
    if shutil.disk_usage(dossier).free - (octets - deja) < RESERVE_DISQUE:
        raise EssaiImpossible(f"pas assez de place : {octets / GIO:.1f} Go à écrire et 20 Go à garder libres")
    for m in morceaux:
        cible = dossier / Path(m).name
        if cible.is_file():
            continue
        partiel = cible.with_name(cible.name + ".partiel")
        debut = partiel.stat().st_size if partiel.is_file() else 0
        with ouvrir((adresses or {}).get(m) or f"{HUB}/{depot}/resolve/main/{m}", debut) as r:
            with partiel.open("ab" if r.status_code == 206 else "wb") as f:
                for bloc in r.iter_bytes(1 << 20):
                    f.write(bloc)
                    progres(len(bloc))
        with partiel.open("rb") as f:
            if f.read(4) != b"GGUF":
                partiel.unlink()
                raise EssaiImpossible("le fichier reçu n'est pas un modèle GGUF")
        partiel.rename(cible)
    return dossier / Path(morceaux[0]).name


def _port_libre() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _demander(base: str, corps: dict[str, Any], delai: float = 240) -> dict[str, Any]:
    import httpx

    r = httpx.post(f"{base}/v1/chat/completions", json={"temperature": 0, "cache_prompt": False, **corps}, timeout=delai)
    r.raise_for_status()
    return r.json()


def _texte(d: dict[str, Any]) -> str:
    return str(d["choices"][0]["message"].get("content") or "")


def _json_de(texte: str) -> Any:
    m = re.search(r"\{.*?\}", texte, re.S)
    try:
        return json.loads(m[0]) if m else None
    except ValueError:
        return None


def epreuves(base: str, demander: Callable[..., dict[str, Any]] = _demander) -> list[dict[str, Any]]:
    """Cinq questions dont la réponse se vérifie sans juge. La réponse brute est gardée : un échec se relit avant d'y croire."""
    dire = lambda t: [{"role": "user", "content": t}]  # noqa: E731
    long = " ".join(f"Ligne {i} : le dossier {i * 7 % 997} est rangé dans l'armoire {i % 13}." for i in range(620))
    coupe = len(long) * 2 // 5
    cas: list[tuple[str, dict[str, Any], Callable[[dict[str, Any]], bool]]] = [
        ("Répond en français", {"messages": dire("Explique en deux phrases à quoi sert un index dans une base de données."), "max_tokens": 1500},
         lambda d: len(re.findall(r"\b(?:le|la|les|une?|des|est|pour|dans)\b", _texte(d).lower())) >= 5),
        ("Rend un JSON exact", {"messages": dire('Réponds uniquement par un objet JSON avec les clés "ville" et "habitants" (nombre entier) pour : Lyon compte 520 000 habitants.'), "max_tokens": 1500},
         lambda d: (lambda o: isinstance(o, dict) and o.get("ville") == "Lyon" and o.get("habitants") == 520000)(_json_de(_texte(d)))),
        ("Raisonne juste", {"messages": dire("Trois rendus durent 45 minutes au total. A dure deux fois plus que B. C dure 5 minutes de plus que A. Combien de minutes dure C ? Termine par le nombre seul."), "max_tokens": 2500},
         lambda d: re.findall(r"\d+", _texte(d))[-1:] == ["21"]),
        ("Appelle un outil", {"messages": dire("Lis le fichier src/main.py du projet."), "tools": [OUTIL], "max_tokens": 1500},
         lambda d: any(a["function"]["name"] == "lire_fichier" and "src/main.py" in str(a["function"]["arguments"]) for a in d["choices"][0]["message"].get("tool_calls") or [])),
        ("Retrouve un détail loin dans un texte", {"messages": dire(f"{long[:coupe]} Le code du coffre est 48213. {long[coupe:]}\n\nQuel est le code du coffre ? Réponds par le code seul."), "max_tokens": 1500},
         lambda d: "48213" in _texte(d)),
    ]
    sortie = []
    for nom, corps, juste in cas:
        t = time.monotonic()
        try:
            d = demander(base, corps)
            coupee = d["choices"][0].get("finish_reason") == "length"
            sortie.append({"nom": nom, "reussi": juste(d), "coupee": coupee, "duree_s": round(time.monotonic() - t, 1), "reponse": (_texte(d) or json.dumps(d["choices"][0]["message"].get("tool_calls") or "", ensure_ascii=False))[:400]})
        except Exception as exc:  # noqa: BLE001 - une épreuve en panne est un résultat
            sortie.append({"nom": nom, "reussi": False, "coupee": False, "duree_s": round(time.monotonic() - t, 1), "reponse": f"{type(exc).__name__} : {exc}"[:400]})
    return sortie


def _reserver(octets: int, modele: str = "") -> AbstractContextManager[Any]:
    from backend.studio.arbitrage import carte_reservee
    from backend.studio.comfyui import ComfyUI

    return carte_reservee(octets, attente_max_s=600, sonde_residents=lambda: ["comfyui"], decharge=lambda _: ComfyUI().liberer(),
                          pour=("candidat", modele, "essai d'un modèle du catalogue"))


def _occupation() -> Optional[int]:
    from backend.runtime.resources.vram_physique import occupation_physique_octets

    return occupation_physique_octets()


def cause_du_refus(journal: str) -> str:
    """La première erreur du journal : la dernière dit seulement que le serveur s'arrête."""
    lignes = [l for l in journal.splitlines() if re.search(r"error|failed|unknown", l, re.I)]
    return re.sub(r"^[\d.]+ [EWID] ", "", lignes[0]).strip()[:200] if lignes else "arrêt immédiat, sans message"


def fenetre_de(modele: Path) -> tuple[int, Optional[int]]:
    """(celle de l'essai, celle que le modèle annonce)."""
    from backend.runtime.gguf_metadata import read_metadata

    try:
        natives = [v for k, v in read_metadata(modele, keys=("context_length",)).items() if k.endswith(".context_length") and isinstance(v, int)]
    except (OSError, ValueError, KeyError, struct.error):  # en-tête illisible : llama.cpp dira pourquoi
        natives = []
    return min(FENETRE, natives[0]) if natives else FENETRE, natives[0] if natives else None


def commande(modele: Path, port: int, fenetre: int, kv: str, images: Optional[Path] = None, besoin_gio: float = 0) -> list[str]:
    """La même que celle de l'emploi (`placement: auto`) : llama.cpp mesure la place et laisse le reste au processeur."""
    from backend.core.config import get_settings
    from backend.runtime.moteur import placement

    r = get_settings()
    return [r.llamacpp_binary, "-m", str(modele), "--host", "127.0.0.1", "--port", str(port), "-c", str(fenetre), "-fit", "on", "-fitt", "1024",
            "-fitc", str(fenetre), *placement(r.llamacpp_binary, r.llamacpp_device, besoin_gio), "-fa", "on" if kv != "f16" else "auto", "-ctk", kv, "-ctv", kv,
            "--jinja", "-np", "1", "--no-webui", *(["--mmproj", str(images)] if images else [])]


def mesurer(modele: Path, journal: Path, *, images: Optional[Path] = None,
            reserver: Optional[Callable[[int], AbstractContextManager[Any]]] = None) -> dict[str, Any]:
    """Le cache en 8 bits d'abord, qui prend moitié moins de place ; en pleine précision si cette architecture le refuse."""
    reserver = reserver or (lambda octets: _reserver(octets, modele.stem))
    from backend.runtime.resources.materiel import detecter

    place = detecter().place_gio()
    fenetre, native = fenetre_de(modele)
    morceaux = modele.parent.glob(FRAGMENT.sub("-*-of-*.gguf", modele.name)) if FRAGMENT.search(modele.name) else [modele]
    octets = sum(f.stat().st_size for f in morceaux) + (images.stat().st_size if images else 0)
    besoin = int(min(octets + 2 * GIO, max(1.0, place - 1) * GIO))
    for kv in ("q8_0", "f16"):
        try:
            m = _mesurer(modele, journal, commande=lambda port: commande(modele, port, fenetre, kv, images, octets / GIO + 2), besoin=besoin, reserver=reserver)
            return {**m, "kv": kv, "fenetre": fenetre, "fenetre_native": native, "place_gio": round(place, 1), "images": images.name if images else None}
        except OuvertureRefusee:
            if kv == "f16":
                raise
    raise AssertionError("inatteignable")


def _mesurer(modele: Path, journal: Path, *, commande: Callable[[int], list[str]], besoin: int,
             reserver: Callable[[int], AbstractContextManager[Any]]) -> dict[str, Any]:
    import httpx

    with reserver(besoin) as place:
        if not place.obtenu:
            raise EssaiImpossible(f"la carte est prise : {place.detail}")
        avant, port = _occupation(), _port_libre()
        base = f"http://127.0.0.1:{port}"
        t = time.monotonic()
        with journal.open("w") as j:
            p = subprocess.Popen(commande(port), stdout=j, stderr=subprocess.STDOUT)
            try:
                while True:
                    if p.poll() is not None:
                        cause = cause_du_refus(journal.read_text(errors="replace", encoding="utf-8"))
                        raise OuvertureRefusee(f"llama.cpp n'a pas pu ouvrir ce modèle : {cause}")
                    if time.monotonic() - t > 600:
                        raise EssaiImpossible("le modèle n'est pas prêt après 10 minutes")
                    try:
                        if httpx.get(f"{base}/health", timeout=2).status_code == 200:
                            break
                    except httpx.HTTPError:
                        pass
                    time.sleep(1)
                charge_s = round(time.monotonic() - t, 1)
                apres = _occupation()
                d = _demander(base, {"messages": [{"role": "user", "content": "Écris une fonction Python qui trie une liste de films par durée, puis explique-la."}], "max_tokens": 600})
                vitesses = d.get("timings") or {}
                notes = epreuves(base)
            finally:
                p.terminate()
                try:
                    p.wait(20)
                except subprocess.TimeoutExpired:
                    p.kill()
                    p.wait()
    return {"charge_s": charge_s, "ecriture_tok_s": round(float(vitesses.get("predicted_per_second") or 0), 1),
            "carte_gio": round((apres - avant) / GIO, 2) if apres is not None and avant is not None else None, "epreuves": notes}


def verdict(m: dict[str, Any]) -> str:
    reussies = sum(1 for e in m["epreuves"] if e["reussi"])
    vite = m["ecriture_tok_s"]
    if reussies == len(m["epreuves"]) and vite >= 15:
        return "À passer au banc complet"
    if reussies >= 3 and vite >= 8:
        return "Moyen : regarde ses réponses avant de décider"
    return "Trop lent ici" if vite < 8 else "Pas assez fiable"
