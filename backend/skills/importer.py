r"""Importer une Skill tierce — GitHub ou agentskills.io — par la quarantaine
de Hermes OS, puis par la porte d'Aegis (§9.3 Lot D, item 24).

## Ce que la pose ordinaire ne regardait pas

`installation.installer` transmet un identifiant au runtime et relit le
disque : Hermes OS ne voit **rien** du contenu avant la pose. L'humain
approuve un nom — `owner/repo/skills/x` — sans savoir si ce dossier porte
un `SKILL.md`, trois scripts shell, un lien symbolique vers `~/.ssh`, ou
des outils que l'agent n'a pas. Le scanner de l'agent juge ensuite, avec
ses propres règles, et G-35 a mesuré qu'il laisse passer un verdict
`dangerous` quand la source est `builtin`.

## Ce que ce module fait, et dans quel ordre

1. **Examiner, en quarantaine.** L'archive est téléchargée dans l'état de
   Hermes OS (`<racine>/quarantaine/<id>`), jamais chez l'agent. Chaque
   membre passe les gardes avant d'être écrit : lien symbolique ou dur
   refusé, sortie d'arborescence (`..`, chemin absolu, lecteur Windows)
   refusée, membre spécial refusé, taille et nombre de fichiers bornés.
   Les scripts sont **exclus par défaut** (`inclure_scripts=False`).
2. **Rendre l'examen** : frontmatter, fichiers gardés avec leur SHA-256,
   scripts exclus, outils traduits vers ceux de l'agent, outils inconnus
   — nommés, jamais devinés (`tool_translator.py`).
3. **Installer**, sur demande, par `installation.installer` — la même
   porte Aegis que toute pose, avec l'empreinte de l'examen dans les
   discriminants. L'accord humain couvre ces octets-là.
4. **Confronter** ce que l'agent a posé à ce qui a été examiné, fichier
   par fichier. L'agent retélécharge lui-même depuis sa source (il n'a
   pas de source « dossier local », mesuré sur `skills.manage` le
   2026-10-01) : entre l'examen et la pose, l'amont peut avoir bougé.
   Un écart est dit, et la Skill tombe en `empreinte_divergente`.

## Pourquoi un script exclu bloque la pose au lieu d'être retiré

Hermes OS n'écrit pas chez l'agent : il ne peut donc pas retirer un
script de ce que l'agent pose. L'agent, lui, pose le dossier entier. Une
exclusion qui ne tiendrait que dans la quarantaine serait un mensonge à
l'écran — « scripts exclus » au-dessus d'un dossier qui les porte. Tant
que l'examen a exclu un script, l'installation est donc refusée ; la
rouvrir demande l'option nommée `inclure_scripts`, sous un nouvel examen
dont l'empreinte, donc l'approbation, n'est pas la même.

## Ce qui n'est pas une boucle agentique

Rien ici ne raisonne ni ne choisit : une archive, des règles, un rapport.
La primitive est reprise d'OpenJarvis (`skills/importer.py`, commit
52659ca), la boucle et l'écriture directe dans les Skills non.
"""
from __future__ import annotations

import hashlib
import io
import json
import logging
import re
import shutil
import stat
import tarfile
import threading
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any, Optional
from urllib.parse import urlparse

import httpx
import yaml

from backend.skills import tool_translator

logger = logging.getLogger("hermes_os.skills.importer")

SOURCE_GITHUB = "github"
SOURCE_AGENTSKILLS = "agentskills"

#: Les seuls hôtes d'où une archive peut venir. Une liste, pas un motif :
#: accepter « tout HTTPS » ferait de cette route un client HTTP générique
#: que l'agent, qui détient le jeton d'API (item 11), pourrait pointer
#: sur n'importe quoi.
HOTE_GITHUB = "codeload.github.com"
HOTES_AGENTSKILLS = frozenset({"agentskills.io", "www.agentskills.io"})

#: Les bornes. Une Skill est du texte : les plus grosses du magasin de
#: l'agent tiennent sous 200 Kio. Dix fois plus laisse la marge des
#: `references/`, et arrête une archive-bombe avant qu'elle remplisse le
#: disque.
LIMITE_TELECHARGEMENT = 10 * 1024 * 1024
LIMITE_FICHIER = 1024 * 1024
LIMITE_TOTALE = 5 * 1024 * 1024
LIMITE_FICHIERS = 200

#: Ce qui est un script, et donc exclu par défaut. Liste explicite : un
#: exécutable se reconnaît aussi à son bit `x` ou à son `#!`, testés à part.
EXTENSIONS_SCRIPTS = frozenset({
    ".sh", ".bash", ".zsh", ".fish", ".ksh", ".py", ".pyw", ".js", ".mjs",
    ".cjs", ".ts", ".rb", ".pl", ".php", ".lua", ".ps1", ".psm1", ".bat",
    ".cmd", ".vbs", ".exe", ".bin", ".so", ".dll", ".dylib", ".jar", ".appimage",
})
DOSSIERS_SCRIPTS = frozenset({"scripts", "bin"})

#: Pourquoi un import est refusé. Bornés : un test et un écran les
#: distinguent sans lire une phrase.
SOURCE_INVALIDE = "source_invalide"
HOTE_REFUSE = "hote_refuse"
PARE_FEU = "pare_feu"
TELECHARGEMENT = "telechargement"
TROP_GROS = "trop_gros"
TROP_DE_FICHIERS = "trop_de_fichiers"
LIEN_SYMBOLIQUE = "lien_symbolique"
SORTIE_D_ARBORESCENCE = "sortie_d_arborescence"
MEMBRE_SPECIAL = "membre_special"
ARCHIVE_ILLISIBLE = "archive_illisible"
SKILL_MD_ABSENT = "skill_md_absent"
FRONTMATTER_INVALIDE = "frontmatter_invalide"
EXAMEN_INTROUVABLE = "examen_introuvable"
QUARANTAINE_ALTEREE = "quarantaine_alteree"
SCRIPTS_EXCLUS = "scripts_exclus"

# Statuts rendus.
EXAMINEE = "examinee"
REFUSE = "refuse"
IMPORTEE = "importee"
DIVERGENTE = "divergente"

#: Le niveau de confiance d'une Skill importée, posée et conforme à son
#: examen. Déclaré ici, lu par `skills/security.py`.
CONFIANCE_IMPORTEE = "importee_non_signee"

#: Déclaré pour la liste blanche de l'EventHub : un topic absent est jeté.
SKILLS_IMPORT_EVENTS = {
    "examinee": "skills.import.examinee",
    "refusee": "skills.import.refusee",
    "resultat": "skills.import.resultat",
}

_ID = re.compile(r"^[0-9a-f]{16}$")
_DEPOT = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})/[A-Za-z0-9._-]{1,100}$")
_SEGMENT = re.compile(r"^[A-Za-z0-9._-]{1,100}$")
_REF = re.compile(r"^[A-Za-z0-9._/-]{1,100}$")
_NOM_SKILL = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")


class ImportRefuse(Exception):
    def __init__(self, motif: str, raison: str) -> None:
        super().__init__(raison)
        self.motif = motif
        self.raison = raison


@dataclass(frozen=True)
class Source:
    type: str
    url: str
    #: Ce que l'agent recevra dans `skills.manage install` : sa propre
    #: syntaxe d'identifiant (`owner/repo/chemin` pour son GitHubSource,
    #: l'URL pour son UrlSource).
    identifiant_agent: str
    #: Le sous-dossier de l'archive qui est la Skill. `None` : l'URL est
    #: directement le `SKILL.md`.
    chemin: Optional[str]
    description: dict

    def as_dict(self) -> dict:
        return {"type": self.type, "url": self.url,
                "identifiant_agent": self.identifiant_agent,
                **self.description}


# ── La source ─────────────────────────────────────────────────────────

def _chemin_relatif_sur(brut: str) -> str:
    """Un chemin de dépôt, segment par segment. `..`, `.`, absolu : refusé."""
    brut = (brut or "").strip().strip("/")
    if not brut:
        return ""
    segments = brut.split("/")
    for s in segments:
        if s in {".", ".."} or not _SEGMENT.match(s):
            raise ImportRefuse(SOURCE_INVALIDE,
                               f"segment de chemin refusé : {s!r}")
    return "/".join(segments)


def source_depuis(demande: dict) -> Source:
    """Valider une demande de source. Rien ne part avant ce point."""
    if not isinstance(demande, dict):
        raise ImportRefuse(SOURCE_INVALIDE, "la source doit être un objet")
    type_ = str(demande.get("type") or "").strip()
    if type_ == SOURCE_GITHUB:
        depot = str(demande.get("depot") or "").strip()
        if not _DEPOT.match(depot) or ".." in depot:
            raise ImportRefuse(SOURCE_INVALIDE,
                               f"dépôt GitHub invalide : {depot!r} "
                               "(attendu owner/repo)")
        chemin = _chemin_relatif_sur(str(demande.get("chemin") or ""))
        ref = str(demande.get("ref") or "").strip() or "HEAD"
        if (not _REF.match(ref) or ".." in ref or ref.startswith(("-", "/"))
                or ref.endswith("/")):
            raise ImportRefuse(SOURCE_INVALIDE, f"ref invalide : {ref!r}")
        return Source(
            type=SOURCE_GITHUB,
            url=f"https://{HOTE_GITHUB}/{depot}/tar.gz/{ref}",
            identifiant_agent=f"{depot}/{chemin}",
            chemin=chemin,
            description={"depot": depot, "chemin": chemin, "ref": ref})
    if type_ == SOURCE_AGENTSKILLS:
        url = str(demande.get("url") or "").strip()
        try:
            p = urlparse(url)
        except ValueError as exc:
            raise ImportRefuse(SOURCE_INVALIDE, f"URL illisible : {exc}") from exc
        if p.scheme != "https":
            raise ImportRefuse(HOTE_REFUSE, "seul https est accepté")
        if (p.hostname or "").lower() not in HOTES_AGENTSKILLS or p.port:
            raise ImportRefuse(HOTE_REFUSE,
                               f"hôte non autorisé : {p.hostname!r} "
                               f"(autorisés : {sorted(HOTES_AGENTSKILLS)})")
        if (p.query or p.fragment or p.username or p.password
                or not p.path.endswith("/SKILL.md")
                or ".." in p.path.split("/")):
            raise ImportRefuse(SOURCE_INVALIDE,
                               "l'URL doit désigner directement un SKILL.md, "
                               "sans requête ni fragment")
        return Source(type=SOURCE_AGENTSKILLS, url=url, identifiant_agent=url,
                      chemin=None, description={"url": url})
    raise ImportRefuse(SOURCE_INVALIDE,
                       f"type de source inconnu : {type_!r} "
                       f"(attendus : {SOURCE_GITHUB}, {SOURCE_AGENTSKILLS})")


# ── Le réseau, gouverné ───────────────────────────────────────────────

def _filtrer(url: str) -> str:
    """L'URL telle qu'elle a le droit de partir.

    Même autorité que `web_search._filtrer` : `pare_feu.examiner`. Ce qui
    sort ici est une URL — un nom de dépôt, un chemin, une ref — écrite
    par l'opérateur ou par l'agent qui détient le jeton d'API. Une ref qui
    porte un secret ou un chemin personnel ne part pas. Et une URL
    **caviardée** ne part pas non plus : ce ne serait plus la même
    ressource, et télécharger autre chose que ce qui a été demandé
    fausserait l'examen.
    """
    from backend.security import pare_feu

    decision = pare_feu.examiner([{"role": "user", "content": url}])
    if not decision.envoyable:
        raise ImportRefuse(PARE_FEU, f"pare-feu de données : {decision.raison}")
    if decision.messages[0].get("content") != url:
        raise ImportRefuse(PARE_FEU,
                           "pare-feu de données : l'URL porte un fragment "
                           f"sensible ({decision.resume()})")
    return url


def _transport() -> Optional[httpx.BaseTransport]:
    """`None` en production. Les tests y branchent un `MockTransport` :
    aucun octet ne sort pendant la suite."""
    return None


def _telecharger(url: str, destination: Path) -> int:
    """Télécharger `url` dans `destination`, borné. Rend la taille.

    Pas de redirection suivie : l'hôte vérifié serait sinon celui de la
    première réponse, pas celui qui sert les octets.
    """
    url = _filtrer(url)
    total = 0
    with httpx.Client(timeout=30.0, follow_redirects=False,
                      transport=_transport()) as client:
        with client.stream("GET", url,
                           headers={"User-Agent": "HermesOS-skill-import"}) as r:
            if r.status_code != 200:
                raise ImportRefuse(TELECHARGEMENT,
                                   f"HTTP {r.status_code} sur {url}")
            with destination.open("wb") as f:
                for bloc in r.iter_bytes():
                    total += len(bloc)
                    if total > LIMITE_TELECHARGEMENT:
                        raise ImportRefuse(
                            TROP_GROS, "téléchargement au-delà de "
                            f"{LIMITE_TELECHARGEMENT} octets")
                    f.write(bloc)
    return total


# ── La quarantaine ────────────────────────────────────────────────────

def _racine_quarantaine() -> Path:
    from backend.core import etat

    return etat.chemin("quarantaine", "skills")


def _dossier_examen(id_: str) -> Path:
    if not _ID.match(id_ or ""):
        raise ImportRefuse(EXAMEN_INTROUVABLE, f"identifiant d'examen invalide : {id_!r}")
    return _racine_quarantaine() / id_


def _ecrire_dans(racine: Path, rel: str, octets: bytes) -> None:
    """Écrire un fichier gardé. Jamais exécutable, jamais hors de `racine`.

    La garde de chemin a déjà eu lieu sur le nom du membre ; celle-ci
    tient sur le chemin **résolu**, au cas où une future source
    contournerait la première.
    """
    cible = racine.joinpath(*rel.split("/"))
    base = racine.resolve()
    if not cible.resolve().is_relative_to(base):
        raise ImportRefuse(SORTIE_D_ARBORESCENCE, f"hors quarantaine : {rel}")
    cible.parent.mkdir(parents=True, exist_ok=True)
    cible.write_bytes(octets)
    cible.chmod(0o644)


def _nom_sur(nom: str) -> PurePosixPath:
    """Le nom d'un membre, ou un refus s'il sort de l'arborescence."""
    if (not nom or nom.startswith(("/", "\\")) or "\\" in nom
            or re.match(r"^[A-Za-z]:", nom) or "\x00" in nom):
        raise ImportRefuse(SORTIE_D_ARBORESCENCE, f"chemin absolu : {nom!r}")
    parties = [p for p in nom.split("/") if p not in {"", "."}]
    if ".." in parties:
        raise ImportRefuse(SORTIE_D_ARBORESCENCE,
                           f"remontée d'arborescence : {nom!r}")
    return PurePosixPath(*parties) if parties else PurePosixPath(".")


def _est_script(rel: str, octets: bytes, mode: int) -> bool:
    chemin = PurePosixPath(rel)
    return (chemin.parts[0] in DOSSIERS_SCRIPTS
            or chemin.suffix.lower() in EXTENSIONS_SCRIPTS
            or bool(mode & 0o111)
            or octets.startswith(b"#!"))


def _membres_de_la_skill(archive: bytes, chemin: str
                         ) -> list[tuple[str, bytes, int]]:
    """Les fichiers de la Skill dans une archive tar.gz GitHub, gardés.

    Une archive de dépôt a une racine `repo-<ref>/` : elle est retirée.
    Seuls les membres sous `chemin` constituent la Skill ; mais un nom qui
    sort de l'arborescence refuse **toute** l'archive, où qu'il soit — une
    archive qui en porte un est hostile, et rien d'autre en elle n'est
    digne de foi.
    """
    try:
        tar = tarfile.open(fileobj=io.BytesIO(archive), mode="r:gz")
        membres = tar.getmembers()
    except (tarfile.TarError, OSError, EOFError) as exc:
        raise ImportRefuse(ARCHIVE_ILLISIBLE, f"archive illisible : {exc}") from exc

    prefixe = PurePosixPath(*chemin.split("/")) if chemin else None
    fichiers: list[tuple[str, bytes, int]] = []
    total = 0
    for m in membres:
        nom = _nom_sur(m.name)
        if len(nom.parts) < 2 and not m.isdir():
            continue  # un fichier à la racine de l'archive (pax global…)
        dans_depot = PurePosixPath(*nom.parts[1:]) if len(nom.parts) > 1 \
            else PurePosixPath(".")
        if prefixe is None:
            rel = dans_depot
        else:
            try:
                rel = dans_depot.relative_to(prefixe)
            except ValueError:
                # Hors de la Skill. Un lien qui serait un ANCÊTRE de la
                # Skill la redirigerait tout entière : refusé aussi.
                if (m.issym() or m.islnk()) and prefixe.is_relative_to(dans_depot):
                    raise ImportRefuse(LIEN_SYMBOLIQUE,
                                       f"lien sur un parent de la Skill : {m.name}")
                continue
        if m.issym() or m.islnk():
            raise ImportRefuse(LIEN_SYMBOLIQUE,
                               f"lien refusé : {rel.as_posix()} -> {m.linkname}")
        if m.isdir():
            continue
        if not m.isreg():
            raise ImportRefuse(MEMBRE_SPECIAL,
                               f"membre spécial refusé : {rel.as_posix()}")
        if len(fichiers) >= LIMITE_FICHIERS:
            raise ImportRefuse(TROP_DE_FICHIERS,
                               f"plus de {LIMITE_FICHIERS} fichiers")
        flux = tar.extractfile(m)
        # La taille de l'en-tête n'est pas crue : on lit, borné.
        octets = flux.read(LIMITE_FICHIER + 1) if flux else b""
        if len(octets) > LIMITE_FICHIER:
            raise ImportRefuse(TROP_GROS,
                               f"{rel.as_posix()} dépasse {LIMITE_FICHIER} octets")
        total += len(octets)
        if total > LIMITE_TOTALE:
            raise ImportRefuse(TROP_GROS,
                               f"la Skill dépasse {LIMITE_TOTALE} octets")
        fichiers.append((rel.as_posix(), octets, m.mode))
    return fichiers


# ── Le SKILL.md ───────────────────────────────────────────────────────

def lire_skill_md(texte: str) -> tuple[dict, str, str]:
    """`(frontmatter, texte du frontmatter, corps)`. Lève si l'en-tête
    manque ou n'a ni `name` ni `description` — l'agent ne pourrait pas
    la nommer, et `registre.lire` non plus."""
    if not texte.startswith("---"):
        raise ImportRefuse(FRONTMATTER_INVALIDE, "SKILL.md sans frontmatter")
    reste = texte[3:].lstrip("\r\n")
    fin = re.search(r"^---\s*$", reste, flags=re.MULTILINE)
    if fin is None:
        raise ImportRefuse(FRONTMATTER_INVALIDE, "frontmatter non fermé")
    brut, corps = reste[:fin.start()], reste[fin.end():].lstrip("\r\n")
    try:
        fm = yaml.safe_load(brut)
    except yaml.YAMLError as exc:
        raise ImportRefuse(FRONTMATTER_INVALIDE, f"YAML invalide : {exc}") from exc
    if not isinstance(fm, dict):
        raise ImportRefuse(FRONTMATTER_INVALIDE, "frontmatter non structuré")
    for champ in ("name", "description"):
        if not isinstance(fm.get(champ), str) or not fm[champ].strip():
            raise ImportRefuse(FRONTMATTER_INVALIDE, f"champ `{champ}` absent")
    return fm, brut, corps


def _sha(octets: bytes) -> str:
    return hashlib.sha256(octets).hexdigest()


def _empreinte(fichiers: dict[str, str]) -> str:
    """Une empreinte de l'ensemble (chemin, SHA-256), ordonnée par chaîne
    — la même règle d'ordre que `gouvernance.empreinte`."""
    h = hashlib.sha256()
    for rel in sorted(fichiers):
        h.update(rel.encode("utf-8") + b"\x00" + fichiers[rel].encode() + b"\n")
    return h.hexdigest()


# ── L'examen ──────────────────────────────────────────────────────────

def _tracer(cle: str, charge: dict) -> None:
    try:
        from backend.core.event_hub import get_event_hub

        get_event_hub().publish(SKILLS_IMPORT_EVENTS[cle], charge)
    except Exception:  # noqa: BLE001 - la trace ne décide de rien
        logger.debug("trace %s impossible", cle, exc_info=True)


def _refus(exc: ImportRefuse, source: Optional[dict] = None) -> dict:
    _tracer("refusee", {"motif": exc.motif, "raison": exc.raison,
                        "source": source or {}})
    return {"statut": REFUSE, "motif": exc.motif, "raison": exc.raison}


def examiner(demande: dict, *, inclure_scripts: bool = False) -> dict:
    """Télécharger une Skill en quarantaine, la garder, la décrire.

    N'écrit que sous `<racine d'état>/quarantaine/skills/<id>`. Un refus
    efface ce qui a été écrit : une quarantaine à moitié remplie ne doit
    pas pouvoir être installée plus tard.
    """
    try:
        source = source_depuis(demande)
    except ImportRefuse as exc:
        return _refus(exc)

    id_ = uuid.uuid4().hex[:16]
    dossier = _dossier_examen(id_)
    try:
        dossier.mkdir(parents=True)
        brut = dossier / "telechargement"
        _telecharger(source.url, brut)
        octets = brut.read_bytes()
        brut.unlink()
        if source.chemin is None:
            membres = [("SKILL.md", octets, 0o644)]
            if len(octets) > LIMITE_FICHIER:
                raise ImportRefuse(TROP_GROS, f"SKILL.md dépasse {LIMITE_FICHIER} octets")
        else:
            membres = _membres_de_la_skill(octets, source.chemin)
        rapport = _garder(dossier, source, membres, inclure_scripts)
    except ImportRefuse as exc:
        shutil.rmtree(dossier, ignore_errors=True)
        return _refus(exc, source.as_dict())
    except (OSError, httpx.HTTPError) as exc:
        shutil.rmtree(dossier, ignore_errors=True)
        return _refus(ImportRefuse(TELECHARGEMENT, f"{type(exc).__name__}: {exc}"),
                      source.as_dict())
    rapport = {"id": id_, **rapport}
    (dossier / "examen.json").write_text(
        json.dumps(rapport, ensure_ascii=False, indent=2, sort_keys=True),
        encoding="utf-8")
    _tracer("examinee", {"id": id_, "nom": rapport["nom"],
                         "installable": rapport["installable"]})
    return {"statut": EXAMINEE, **rapport}


def _garder(dossier: Path, source: Source, membres: list, inclure_scripts: bool
            ) -> dict:
    gardes, exclus = {}, []
    for rel, octets, mode in membres:
        if rel != "SKILL.md" and _est_script(rel, octets, mode) and not inclure_scripts:
            exclus.append(rel)
            continue
        _ecrire_dans(dossier / "source", rel, octets)
        gardes[rel] = _sha(octets)
    if "SKILL.md" not in gardes:
        raise ImportRefuse(SKILL_MD_ABSENT, "aucun SKILL.md à la racine de la Skill")

    texte = (dossier / "source" / "SKILL.md").read_bytes().decode("utf-8", "replace")
    fm, _brut, corps = lire_skill_md(texte)
    outils = tool_translator.traduire_outils(fm.get("allowed-tools"))
    corps_traduit, corps_traductions = tool_translator.traduire_corps(corps)

    # La version traduite reste en quarantaine, à côté de la source : c'est
    # ce que l'écran montre et ce que le brief résume. L'agent pose, lui,
    # les octets d'origine (voir l'en-tête du module).
    fm_traduit = dict(fm)
    if "allowed-tools" in fm:
        fm_traduit["allowed-tools"] = " ".join(outils.outils)
    traduite = ("---\n" + yaml.safe_dump(fm_traduit, sort_keys=False,
                                         allow_unicode=True)
                + "---\n\n" + corps_traduit)
    _ecrire_dans(dossier / "traduite", "SKILL.md", traduite.encode("utf-8"))

    nom_agent = (source.chemin.rsplit("/", 1)[-1] if source.chemin
                 else str(fm["name"]).strip())
    raisons = []
    if exclus:
        raisons.append(
            f"{len(exclus)} script(s) exclu(s) ; l'agent pose le dossier "
            "entier et Hermes OS ne peut pas les retirer — réexaminer avec "
            "inclure_scripts pour les accepter en connaissance de cause")
    if not _NOM_SKILL.match(nom_agent.lower()):
        raisons.append(f"nom de Skill refusé par l'agent : {nom_agent!r}")
    return {
        "source": source.as_dict(),
        "nom": str(fm["name"]).strip(),
        "nom_agent": nom_agent,
        "description": str(fm["description"]).strip(),
        "inclure_scripts": inclure_scripts,
        "fichiers": gardes,
        "scripts_exclus": sorted(exclus),
        "empreinte": _empreinte(gardes),
        "outils": outils.as_dict(),
        "corps_traductions": corps_traductions,
        "installable": not raisons,
        "raisons": raisons,
        "confiance": CONFIANCE_IMPORTEE,
        "examinee_le": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }


def lire_examen(id_: str) -> dict:
    dossier = _dossier_examen(id_)
    try:
        return json.loads((dossier / "examen.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ImportRefuse(EXAMEN_INTROUVABLE, f"examen {id_} introuvable") from exc


def _fichiers_du_dossier(racine: Path) -> dict[str, str]:
    return {p.relative_to(racine).as_posix(): _sha(p.read_bytes())
            for p in racine.rglob("*") if p.is_file() and not p.is_symlink()}


# ── L'installation ────────────────────────────────────────────────────

def installer_examen(id_: str) -> dict[str, Any]:
    """Poser une Skill examinée, par la porte d'Aegis d'`installation`.

    Aucune écriture chez l'agent avant l'accord : `installation.installer`
    rend `approbation_requise` et ne transmet rien tant qu'un humain n'a
    pas approuvé **cet examen** (id et empreinte en discriminants).
    """
    from backend.skills import installation

    try:
        examen = lire_examen(id_)
        dossier = _dossier_examen(id_)
        # La quarantaine vit dans l'état de Hermes OS, que l'agent peut
        # atteindre. Ce qui est approuvé doit être ce qui a été examiné.
        if _fichiers_du_dossier(dossier / "source") != examen["fichiers"]:
            raise ImportRefuse(QUARANTAINE_ALTEREE,
                               "la quarantaine ne porte plus les octets examinés")
        if not examen.get("installable"):
            motif = SCRIPTS_EXCLUS if examen.get("scripts_exclus") else SOURCE_INVALIDE
            raise ImportRefuse(motif, " ; ".join(examen.get("raisons") or []))
    except ImportRefuse as exc:
        return _refus(exc)

    outils = examen.get("outils") or {}
    resume = (f"Import skill {examen['nom']} from {examen['source'].get('type')} "
              f"{examen['source'].get('identifiant_agent')} — UNSIGNED, "
              f"sha256 {examen['empreinte'][:12]}, {len(examen['fichiers'])} files, "
              f"scripts {'INCLUDED' if examen.get('inclure_scripts') else 'none'}, "
              f"unknown tools: {', '.join(outils.get('inconnus') or []) or 'none'}")
    resultat = installation.installer(
        examen["source"]["identifiant_agent"],
        examen={"id": id_, "empreinte": examen["empreinte"],
                "scripts": "inclus" if examen.get("inclure_scripts") else "exclus",
                "confiance": CONFIANCE_IMPORTEE, "description": resume})
    if resultat.get("statut") != installation.POSEE:
        return resultat

    confrontation = _confronter(examen, resultat)
    _inscrire(examen, resultat, confrontation)
    statut = IMPORTEE if confrontation["conforme"] else DIVERGENTE
    _tracer("resultat", {"id": id_, "skill": resultat.get("skill"),
                         "statut": statut})
    return {**resultat, "statut": statut, "import": confrontation,
            "confiance": (CONFIANCE_IMPORTEE if confrontation["conforme"]
                          else "empreinte_divergente")}


def _confronter(examen: dict, resultat: dict) -> dict:
    """Ce que l'agent a posé, fichier par fichier, contre l'examen.

    Un fichier posé que l'examen n'a pas gardé — un script exclu, un
    fichier apparu en amont depuis — ou des octets différents : écart.
    Un fichier examiné que l'agent n'a pas posé (il saute les fichiers
    cachés) est rendu, sans être un écart : il n'est pas chez l'agent.
    """
    from backend.skills.registre import racine_des_competences

    chemin = (resultat.get("verifiee") or {}).get("chemin") or resultat.get("skill") or ""
    dossier = racine_des_competences() / chemin
    try:
        poses = _fichiers_du_dossier(dossier)
    except OSError as exc:
        return {"conforme": False, "ecarts": [f"dossier illisible : {exc}"],
                "non_poses": []}
    attendus = examen["fichiers"]
    ecarts = []
    for rel, sha in sorted(poses.items()):
        if rel not in attendus:
            ecarts.append(f"{rel} : posé par l'agent, absent de l'examen")
        elif attendus[rel] != sha:
            ecarts.append(f"{rel} : octets différents de ceux examinés")
    return {"conforme": not ecarts, "ecarts": ecarts,
            "non_poses": sorted(set(attendus) - set(poses))}


# ── Le registre des imports, chez Hermes OS ───────────────────────────

_verrou = threading.Lock()


def _chemin_registre() -> Path:
    from backend.core import etat

    return etat.chemin("config", "skills_importees.json")


def registre_des_imports() -> dict[str, dict]:
    """Les Skills posées par import, par nom de dossier chez l'agent. Un
    registre illisible rend `{}` **et le dit** : un import qui ne serait
    plus reconnu retomberait sur le niveau de sa provenance."""
    try:
        brut = json.loads(_chemin_registre().read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, json.JSONDecodeError):
        logger.error("registre des imports illisible : %s", _chemin_registre(),
                     exc_info=True)
        return {}
    return brut if isinstance(brut, dict) else {}


def _inscrire(examen: dict, resultat: dict, confrontation: dict) -> None:
    nom = str(resultat.get("skill") or examen["nom_agent"])
    outils = examen.get("outils") or {}
    with _verrou:
        registre = registre_des_imports()
        registre[nom] = {
            "examen": examen["id"], "source": examen["source"],
            "empreinte_examen": examen["empreinte"],
            "conforme_a_l_examen": confrontation["conforme"],
            "ecarts": confrontation["ecarts"],
            "traduits": {**(examen.get("corps_traductions") or {}),
                         **(outils.get("traduits") or {})},
            "inconnus": outils.get("inconnus") or [],
            "importee_le": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        }
        chemin = _chemin_registre()
        tmp = chemin.with_suffix(".tmp")
        tmp.write_text(json.dumps(registre, ensure_ascii=False, indent=2,
                                  sort_keys=True), encoding="utf-8")
        tmp.replace(chemin)


def rappel_pour_brief(noms_presents: set[str], plafond: int = 10) -> str:
    """La traduction des outils, dite à l'agent là où Hermes OS lui parle
    des Skills. Le `SKILL.md` posé garde les noms de l'auteur (Hermes OS
    n'écrit pas chez l'agent) : sans cette ligne, « appelle `Bash` »
    désignerait un outil qu'il n'a pas."""
    lignes = []
    for nom, entree in sorted(registre_des_imports().items()):
        if nom not in noms_presents or not entree.get("conforme_a_l_examen"):
            continue
        traduits = entree.get("traduits") or {}
        inconnus = entree.get("inconnus") or []
        if not traduits and not inconnus:
            continue
        morceau = ", ".join(f"{a} = {b}" for a, b in sorted(traduits.items()))
        if inconnus:
            morceau += (("; " if morceau else "")
                        + "sans equivalent chez toi : " + ", ".join(inconnus))
        lignes.append(f"{nom} ({morceau})")
    if not lignes:
        return ""
    return ("\nCOMPETENCES IMPORTEES — ecrites pour un autre agent ; leurs noms "
            "d'outils designent les tiens : " + " ; ".join(lignes[:plafond]) + ".")


__all__ = ["CONFIANCE_IMPORTEE", "ImportRefuse", "SKILLS_IMPORT_EVENTS",
           "examiner", "installer_examen", "lire_examen", "lire_skill_md",
           "rappel_pour_brief", "registre_des_imports", "source_depuis"]
