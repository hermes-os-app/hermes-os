"""Les modèles du palier de cette machine : les proposer, et ne télécharger que ceux qui sont acceptés un par un.

    .venv/bin/python -m installer.modeles                  # la liste : taille, licence, déjà là ou non
    .venv/bin/python -m installer.modeles --telecharger    # une question par fichier

Lancé par l'installeur dans `.venv` : le catalogue est en YAML, que la bibliothèque standard ne lit pas. Aucun modèle
n'est livré avec Hermes OS, et aucun n'arrive sans que sa licence ait été montrée : c'est elle que l'utilisateur accepte.
"""
from __future__ import annotations

import argparse
import hashlib
import http.client
import os
import shutil
import ssl
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Optional

import yaml

from backend.runtime.paliers import Flotte, proposer
from backend.runtime.resources.materiel import GIO, detecter

from .langue import langue, tr
from .systeme import RACINE

DEPOT = "https://huggingface.co/{depot}/resolve/main/{fichier}"
_BLOC = 8 * 1024 * 1024
#: Ces deux modèles ont leur propre service, hors du catalogue llama.cpp : leur fichier est nommé dans le lanceur shell
#: (`packaging/omarchy/hermes-os-embedding`, `hermes-os-resume`), et ici. Un test tient les deux ensemble.
FICHIERS_DES_SERVICES = {"granite-embedding-r2-311m": "granite-embedding-r2-311m-Q8_0.gguf",
                         "lfm3-1.7b-agents": "LFM3-1.7B-Q8_0.gguf"}


@dataclass(frozen=True)
class Fichier:
    """Un fichier du catalogue, avec ce qu'il faut pour le demander et pour le juger à l'arrivée."""

    local: str
    modele: str
    roles: tuple[str, ...]
    licence: str
    lien: str
    commercial: str
    depot: str = ""
    distant: str = ""
    octets: int = 0
    sha256: str = ""
    #: Le dossier propre à l'entrée (`gguf_dir`) ; vide : le dossier commun des modèles.
    a_part: str = ""

    @property
    def url(self) -> str:
        return DEPOT.format(depot=self.depot, fichier=self.distant) if self.depot else ""


def _yaml(fichier: Path) -> Any:
    # Le lecteur en C, dix fois plus rapide : la page d'installation relit ces fichiers une trentaine de fois (2026-12-28).
    return yaml.load(fichier.read_text(encoding="utf-8"), Loader=getattr(yaml, "CSafeLoader", yaml.SafeLoader))


def releve(racine: Path = RACINE) -> list[dict[str, Any]]:
    return _yaml(racine / "config" / "licences.yaml")["modeles"]


def fichiers(flotte: Flotte, *, racine: Path = RACINE) -> list[Fichier]:
    """Les fichiers de la flotte, sans doublon : un même GGUF sert souvent plusieurs rôles. Projecteurs compris."""
    catalogue = _yaml(racine / "config" / "models.yaml").get("llamacpp") or {}
    par_tag = {t: m for m in releve(racine) for t in m["tags"]}
    roles: dict[str, list[str]] = {}
    for c in flotte.choix:
        if c.modele:
            roles.setdefault(c.modele, []).append(c.role)
    trouves: dict[str, Fichier] = {}
    for tag, tenus in roles.items():
        entree, licence = catalogue.get(tag) or {"gguf": FICHIERS_DES_SERVICES.get(tag)}, par_tag.get(tag) or {}
        sources = licence.get("fichiers") or {}
        for local in filter(None, (entree.get("gguf"), entree.get("mmproj"))):
            deja, source = trouves.get(local), sources.get(local) or {}
            trouves[local] = Fichier(
                local=local, modele=str(licence.get("nom") or tag), roles=tuple(dict.fromkeys([*(deja.roles if deja else ()), *tenus])),
                licence=str(licence.get("licence") or "non trouvée"), lien=str(licence.get("lien") or ""),
                commercial=str(licence.get("commercial") or "à vérifier"), depot=str(source.get("depot") or ""),
                distant=str(source.get("fichier") or ""), octets=int(source.get("octets") or 0), sha256=str(source.get("sha256") or ""),
                a_part=str(entree.get("gguf_dir") or ""))
    return list(trouves.values())


def destination(dossier: Path, f: Fichier) -> Path:
    """Le nom vient du catalogue : il ne doit pas pouvoir écrire ailleurs que dans le dossier des modèles."""
    dossier = Path(f.a_part).expanduser() if f.a_part else dossier
    cible = (dossier / f.local).resolve()
    if not cible.is_relative_to(dossier.resolve()):
        raise ValueError(f"{f.local} sort du dossier des modèles")
    return cible


def present(f: Fichier, dossier: Path) -> bool:
    cible = destination(dossier, f)
    return cible.is_file() and (not f.octets or cible.stat().st_size == f.octets)


# ── Télécharger ────────────────────────────────────────────────────────────

class TelechargementRefuse(RuntimeError):
    """Le fichier reçu n'est pas celui qui était annoncé, ou la place manque."""


#: Secondes avant chaque nouvel essai, tant que rien n'arrive. Un seul octet reçu remet le compte à zéro.
ATTENTES_S = (5, 15, 30, 60, 120, 300)


def _coupure(exc: BaseException) -> bool:
    """Le réseau, pas nous : ni un arrêt demandé, ni un disque plein, ni une adresse qui n'existe pas."""
    if isinstance(exc, urllib.error.HTTPError):
        return exc.code in (408, 429) or exc.code >= 500
    return isinstance(exc, (urllib.error.URLError, http.client.HTTPException, ConnectionError, TimeoutError, ssl.SSLError, _Incomplet))


class _Incomplet(Exception):
    pass


def telecharger(f: Fichier, dossier: Path, *, url: Optional[str] = None, avancer: Callable[[int, int], None] = lambda fait, total: None,
                ouvrir: Callable[..., Any] = urllib.request.urlopen, dormir: Callable[[float], None] = time.sleep) -> Path:
    """`_recevoir`, repris seul quand la connexion coupe : un modèle de 20 Go arrive rarement d'une traite (2026-12-27)."""
    partiel = destination(dossier, f)
    partiel = partiel.with_name(partiel.name + ".partiel")
    echecs, recu = 0, partiel.stat().st_size if partiel.is_file() else 0
    while True:
        try:
            return _recevoir(f, dossier, url=url, avancer=avancer, ouvrir=ouvrir)
        except Exception as exc:  # noqa: BLE001 — trié par `_coupure`, relancé sinon
            maintenant = partiel.stat().st_size if partiel.is_file() else 0
            echecs, recu = (0 if maintenant > recu else echecs), maintenant
            if not _coupure(exc) or echecs >= len(ATTENTES_S):
                if isinstance(exc, _Incomplet):
                    raise TelechargementRefuse(str(exc)) from exc
                raise
            for _ in range(ATTENTES_S[echecs]):
                avancer(maintenant, f.octets)  # lève si l'utilisateur a demandé l'arrêt
                dormir(1)
            echecs += 1


def _recevoir(f: Fichier, dossier: Path, *, url: Optional[str], avancer: Callable[[int, int], None], ouvrir: Callable[..., Any]) -> Path:
    """Reprend un téléchargement interrompu, vérifie taille et empreinte, puis seulement donne au fichier son vrai nom :
    un modèle coupé qui porterait le bon nom serait chargé."""
    cible = destination(dossier, f)
    cible.parent.mkdir(parents=True, exist_ok=True)
    partiel = cible.with_name(cible.name + ".partiel")
    fait = partiel.stat().st_size if partiel.is_file() else 0
    if f.octets and fait > f.octets:
        partiel.unlink()
        fait = 0
    if f.octets and shutil.disk_usage(cible.parent).free < f.octets - fait + GIO:
        raise TelechargementRefuse(f"pas assez de place dans {cible.parent} : {(f.octets - fait) / GIO:.1f} Gio à recevoir")
    if not f.octets or fait < f.octets:
        requete = urllib.request.Request(url or f.url, headers={"User-Agent": "installer", **({"Range": f"bytes={fait}-"} if fait else {})})
        with ouvrir(requete, timeout=60) as reponse:
            # Un serveur qui ignore `Range` répond 200 et renvoie tout : ajouter à la suite donnerait un fichier corrompu.
            reprise = fait and reponse.status == 206
            fait = fait if reprise else 0
            with partiel.open("ab" if reprise else "wb") as sortie:
                while bloc := reponse.read(_BLOC):
                    sortie.write(bloc)
                    fait += len(bloc)
                    avancer(fait, f.octets)
    if f.octets and fait != f.octets:
        raise _Incomplet(f"{f.local} : {fait} octets reçus, {f.octets} attendus. Relancer reprend où il s'est arrêté.")
    if f.sha256:
        with partiel.open("rb") as entree:
            if hashlib.file_digest(entree, "sha256").hexdigest() != f.sha256:
                partiel.unlink()
                raise TelechargementRefuse(f"{f.local} : empreinte différente de celle relevée, fichier supprimé")
    os.replace(partiel, cible)
    return cible


# ── Proposer ───────────────────────────────────────────────────────────────

def dossier_modeles() -> Path:
    from backend.core.config import get_settings

    return Path(get_settings().llamacpp_gguf_dir).expanduser()


def _oui(question: str) -> bool:
    return sys.stdin.isatty() and input(f"{tr(question)} [{'o' if langue() == 'fr' else 'y'}/N] ").strip().lower() in ("o", "oui", "y", "yes")


def main(argv: Optional[list[str]] = None, *, flotte: Optional[Flotte] = None, dossier: Optional[Path] = None,
         accepter: Callable[[str], bool] = _oui, recevoir: Callable[..., Path] = telecharger) -> int:
    p = argparse.ArgumentParser(prog="installer.modeles", description=__doc__.splitlines()[0])
    p.add_argument("--telecharger", "--download", dest="telecharger", action="store_true", help=tr("proposer chaque fichier manquant, un par un"))
    args = p.parse_args(argv)
    flotte, dossier = flotte or proposer(detecter()), dossier or dossier_modeles()
    liste = fichiers(flotte)
    print(tr(f"Palier {flotte.palier.libelle} — modèles dans {dossier}"))
    absents = [f for f in liste if not present(f, dossier)]
    for f in liste:
        etat = "présent" if f not in absents else f"{f.octets / GIO:.1f} Gio" if f.url else "à fournir, source non trouvée"
        print(f"  {f.modele}{' : ' if langue() == 'fr' else ': '}{tr(etat)}")
        print(tr(f"    {f.local}, pour {', '.join(f.roles)}\n    licence {f.licence} (usage commercial : {f.commercial}) {f.lien}"))
    a_calibrer = [c.role for c in flotte.choix if not c.modele]
    if a_calibrer:
        print(tr(f"  À calibrer sur cette machine, aucun modèle mesuré n'y tient : {', '.join(a_calibrer)}"))
    offerts = [f for f in absents if f.url]
    if not args.telecharger:
        if offerts:
            print(tr(f"\n{len(offerts)} fichier(s) absents, {sum(f.octets for f in offerts) / GIO:.1f} Gio. Rien n'est téléchargé. "
                  "Pour choisir : python -m installer modeles --telecharger"))
        return 0
    echecs = 0
    for f in offerts:
        if not accepter(f"Télécharger {f.local} ({f.octets / GIO:.1f} Gio) depuis huggingface.co/{f.depot} et accepter sa licence ({f.licence}) ?"):
            print(tr(f"  laissé : {f.local}"))
            continue
        try:
            recevoir(f, dossier, avancer=_progression)
            print(tr(f"\n  reçu et vérifié ({'taille et empreinte' if f.sha256 else 'taille seulement'}) : {f.local}"))
        except (TelechargementRefuse, OSError, urllib.error.URLError) as erreur:
            echecs += 1
            print(tr(f"\n  échec : {erreur}"), file=sys.stderr)
    return 1 if echecs else 0


def _progression(fait: int, total: int) -> None:
    if sys.stdout.isatty() and total:
        print(f"\r  {fait / GIO:6.2f} / {total / GIO:.2f} Gio", end="", flush=True)


if __name__ == "__main__":
    raise SystemExit(main())
