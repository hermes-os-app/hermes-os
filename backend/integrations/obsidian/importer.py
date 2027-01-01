"""Import an existing Obsidian vault's notes into Hermes OS's
`KnowledgeGraph` — HOS-2026-09-26, mega-prompt §10 (PR #10g).

Adapter, never a source of truth (règle posée à la création du paquet, voir `ARCHITECTURE.md`):
Hermes OS's own graph stays authoritative and keeps working with this
module absent. It only *reads* a configured vault directory and reflects
each note as a `node_type="obsidian"` node — a type
`backend/memory/neural_core_graph.py` already renders — with
`relation="links_to"` edges for `[[wikilinks]]` that resolve to another
note in the same vault. It never writes back into the vault.

`import_vault()` is idempotent: each note's node_id is derived from its
path relative to the vault root, so a re-import upserts the same node
rather than duplicating it, and an edge is only added when the exact
(source, target, relation) triple isn't already in the graph.
"""
from __future__ import annotations

import logging
import os
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Callable

from backend.memory.knowledge_graph import KnowledgeGraph
from backend.memory.memory_models import KnowledgeNode

if TYPE_CHECKING:
    from backend.memory.synchro import Element, EtatSynchro

#: `[[Note]]`, `[[Note|Alias]]`, `[[Note#Heading]]`, `[[Note#Heading|Alias]]`
#: — captures only the note title, never the heading anchor or alias text.
_WIKILINK = re.compile(r"\[\[([^\]|#]+)(?:#[^\]|]*)?(?:\|[^\]]*)?\]\]")
_FRONTMATTER = re.compile(r"\A---\n(.*?)\n---\n", re.DOTALL)
#: `#tag` en ligne, jamais un titre (`# Titre` a une espace après `#`).
_TAG = re.compile(r"(?<![\w/#&])#([A-Za-z\u00C0-\u024F_][\w/\-]*)")
#: Morceaux de code : un `#include` n'est pas un tag.
_CODE = re.compile(r"```.*?```|`[^`\n]*`", re.DOTALL)

logger = logging.getLogger(__name__)


class ObsidianVaultNotConfiguredError(RuntimeError):
    """OBSIDIAN_VAULT_PATH is unset or doesn't point at a real directory —
    an honest, expected state (most installs have no vault), never
    silently skipped."""


def vault_path() -> Path | None:
    """The configured vault root, or None when unset. Same shape as
    `backend/voice/locale.py::dossier_des_voix()` — an unconfigured
    optional integration is a real state, not an error, until something
    tries to use it."""
    raw = os.environ.get("OBSIDIAN_VAULT_PATH")
    return Path(raw) if raw else None


@dataclass(frozen=True)
class ImportSummary:
    notes_imported: int
    links_resolved: int
    links_unresolved: int
    #: Notes dont le contenu a été indexé pour la recherche (2026-09-27) ;
    #: 0 quand aucun indexeur n'est fourni.
    notes_indexed: int = 0
    #: Notes dont l'indexation a échoué (service d'embedding absent…) :
    #: dites, jamais avalées — le graphe, lui, est importé quand même.
    notes_not_indexed: int = 0
    #: Synchronisation incrémentale (Lot B, item 9) : notes déjà à jour,
    #: non ré-embarquées, et notes disparues du vault, retirées de l'index.
    notes_unchanged: int = 0
    notes_removed: int = 0
    #: La passe s'est arrêtée (service d'embedding tombé) : la suivante
    #: reprend où celle-ci s'est arrêtée, et rien n'a été retiré.
    interrupted: bool = False


def _title_of(path: Path) -> str:
    return path.stem


def _strip_frontmatter(text: str) -> str:
    return _FRONTMATTER.sub("", text, count=1)


def lire_frontmatter(text: str) -> dict:
    """Le frontmatter YAML d'une note, ou `{}`. Jeté jusqu'au 2026-10-16 :
    les tags, le projet et l'identifiant `hos_id` d'une note n'atteignaient
    ni le graphe ni l'index. `safe_load` seulement, et un YAML invalide
    n'empêche pas d'importer la note."""
    m = _FRONTMATTER.match(text)
    if not m:
        return {}
    try:
        import yaml

        meta = yaml.safe_load(m.group(1))
    except Exception:  # noqa: BLE001 - YAML de l'opérateur, pas une erreur d'import
        logger.debug("frontmatter illisible", exc_info=True)
        return {}
    return meta if isinstance(meta, dict) else {}


def tags_de(text: str, meta: dict) -> list[str]:
    brut = meta.get("tags") or meta.get("tag") or []
    if isinstance(brut, str):
        brut = re.split(r"[,\s]+", brut)
    tags = {str(t).lstrip("#").strip() for t in brut if str(t).strip()}
    corps = _CODE.sub(" ", _strip_frontmatter(text))
    tags.update(m.group(1) for m in _TAG.finditer(corps))
    return sorted(t for t in tags if t)


def _wikilink_targets(text: str) -> list[str]:
    return [m.group(1).strip() for m in _WIKILINK.finditer(text)]


def _node_id_for(rel_path: Path, vault_id: str | None = None) -> str:
    # Sans `vault_id`, l'identifiant d'origine : deux vaults portant la
    # même note `Index.md` se marchaient dessus, d'où le préfixe dès qu'un
    # registre de vaults existe.
    if vault_id:
        return f"obsidian:{vault_id}:{rel_path.as_posix()}"
    return f"obsidian:{rel_path.as_posix()}"


def _cache(rel: Path) -> bool:
    """`.obsidian/`, `.trash/`, tout dossier ou fichier caché : la
    configuration et la corbeille d'Obsidian ne sont pas des notes."""
    return any(part.startswith(".") for part in rel.parts)


def _gabarit(rel: Path) -> bool:
    """Les fichiers de service que Hermes OS pose dans son coffre. Un gabarit vide (« # Titre ») ressemble un peu à tout :
    il était servi comme connaissance à une question de calcul (2026-12-24)."""
    from backend.knowledge.rendu import DOSSIERS, GABARITS

    return rel.parent.as_posix() == DOSSIERS["systeme"] and rel.name in GABARITS


def _iter_notes(root: Path) -> list[Path]:
    notes = []
    for path in sorted(root.rglob("*.md")):
        rel = path.relative_to(root)
        if _cache(rel) or _gabarit(rel):
            continue
        resolved = path.resolve()
        # A vault can contain a symlink pointing outside itself — imported
        # either way would misattribute foreign content to this vault's
        # provenance. Same "trust nothing outside the declared root"
        # reasoning as `_path_within()` in threat_detector.py.
        if resolved.is_relative_to(root):
            notes.append(resolved)
    return notes


def _resoudre(cible: str, source_rel: Path, par_titre: dict[str, list[Path]],
              par_chemin: dict[str, Path]) -> Path | None:
    """`[[Titre]]` → la note visée. Avec un chemin (`[[dossier/Titre]]`),
    le chemin tranche ; sinon, entre homonymes, la note la plus proche de
    la source dans l'arborescence — Obsidian fait de même, et prendre la
    dernière lue (comme avant le 2026-10-16) reliait au hasard."""
    cle = cible.lower().removesuffix(".md")
    if "/" in cle:
        return par_chemin.get(cle)
    candidats = par_titre.get(cle) or []
    if len(candidats) <= 1:
        return candidats[0] if candidats else None

    def proximite(p: Path) -> tuple[int, int, str]:
        commun = 0
        for a, b in zip(source_rel.parent.parts, p.parent.parts):
            if a != b:
                break
            commun += 1
        return (-commun, len(p.parts), p.as_posix())
    return sorted(candidats, key=proximite)[0]


def _dates_de(path: Path, meta: dict) -> "tuple[datetime | None, datetime | None]":
    """Dates d'une note pour le Neural Core (2026-11-13) : celle que l'export
    a écrite (`maj`, `jour`) quand elle existe, sinon le fichier. Une note
    personnelle n'a que son fichier ; c'est sa vraie date de modification."""
    def lire(v) -> "datetime | None":
        if v is None:
            return None
        try:
            d = datetime.fromisoformat(str(v).replace("Z", "+00:00"))
        except ValueError:
            return None
        return d if d.tzinfo else d.replace(tzinfo=timezone.utc)

    try:
        fichier = datetime.fromtimestamp(path.stat().st_mtime, timezone.utc)
    except OSError:
        fichier = None
    maj = lire(meta.get("maj")) or fichier
    return lire(meta.get("jour")) or maj, maj


def import_vault(
    vault: Path, graph: KnowledgeGraph,
    indexer: "Callable[[str, str, dict], int] | None" = None,
    *,
    synchro: "EtatSynchro | None" = None,
    supprimer: "Callable[[str], object] | None" = None,
    vault_id: str | None = None,
    genre: str = "personnel",
) -> ImportSummary:
    """`indexer` (2026-09-27) : l'import ne remplissait que le graphe —
    titres et liens. Le *contenu* des notes n'atteignait jamais l'index
    documentaire que lisent `/research`, l'outil mémoire de l'Assistant et
    Hermes Agent : un vault importé était visible et introuvable. Fourni,
    `indexer(doc_id, texte, métadonnées)` (en production
    `EchoAgent.index_document`) reçoit chaque note sans son frontmatter,
    sous un identifiant stable — un ré-import réécrit les mêmes morceaux.

    `synchro` (Lot B, item 9) : sans lui, chaque import ré-embarquait
    tout le vault, plusieurs secondes de CPU par note, pour une seule
    note modifiée. Avec, seules les notes changées sont ré-indexées, les
    notes disparues sont retirées de l'index (`supprimer`), et un import
    interrompu reprend où il s'est arrêté.
    """
    root = vault.resolve()
    if not root.is_dir():
        raise ObsidianVaultNotConfiguredError(f"{root} is not a directory")

    notes = _iter_notes(root)

    rels = {path: path.relative_to(root) for path in notes}
    contents: dict[Path, str] = {}
    metas: dict[Path, dict] = {}
    par_titre: dict[str, list[Path]] = {}
    par_chemin: dict[str, Path] = {}
    for path in notes:
        rel = rels[path]
        contents[path] = path.read_text(encoding="utf-8", errors="replace")
        metas[path] = lire_frontmatter(contents[path])
        par_titre.setdefault(_title_of(path).lower(), []).append(rel)
        par_chemin[rel.with_suffix("").as_posix().lower()] = rel

    for path in notes:
        rel = rels[path]
        meta = metas[path]
        proprietes = {
            "path": rel.as_posix(), "vault": root.name,
            "provenance": "obsidian_import",
            "tags": tags_de(contents[path], meta),
            "vault_genre": genre,
        }
        if vault_id:
            proprietes["vault_id"] = vault_id
        for cle in ("hos_id", "hos_type", "hos_nature", "projet"):
            if isinstance(meta.get(cle), (str, int)):
                proprietes[cle] = str(meta[cle])
        cree_le, maj_le = _dates_de(path, meta)
        graph.add_node(KnowledgeNode(
            node_id=_node_id_for(rel, vault_id), node_type="obsidian", label=_title_of(path),
            properties=proprietes, created_at=cree_le, updated_at=maj_le,
        ))

    # Une note disparue du vault quitte aussi le graphe (Lot B) : seules
    # les notes de **ce** vault sont concernées, jamais un autre import.
    presents = {_node_id_for(rels[path], vault_id) for path in notes}
    for node in graph.find_nodes(node_type="obsidian"):
        props = node.properties or {}
        meme_vault = (props.get("vault_id") == vault_id if vault_id
                      else props.get("vault") == root.name and not props.get("vault_id"))
        if meme_vault and node.node_id not in presents:
            graph.remove_node(node.node_id)

    resolved = 0
    unresolved = 0
    existing_edges = {
        (e.source_id, e.target_id, e.relation) for e in graph.get_all_edges()
    }

    def arete(a: str, b: str, relation: str) -> None:
        if (a, b, relation) not in existing_edges:
            graph.add_edge(a, b, relation=relation)
            existing_edges.add((a, b, relation))

    for path in notes:
        rel = rels[path]
        source_id = _node_id_for(rel, vault_id)
        body = _strip_frontmatter(contents[path])
        for target_title in _wikilink_targets(body):
            cible = _resoudre(target_title, rel, par_titre, par_chemin)
            if cible is None:
                unresolved += 1
                continue
            target_id = _node_id_for(cible, vault_id)
            if target_id == source_id:
                continue  # a self-link is resolved but not a graph edge
            resolved += 1
            arete(source_id, target_id, "links_to")
        # Une note du vault Hermes OS se rattache à ce qu'elle projette
        # (mission, conversation…) quand le graphe connaît ce nœud : la
        # provenance se lit alors dans le Neural Core.
        hos_id = str(metas[path].get("hos_id") or "")
        if hos_id:
            for candidat in (hos_id, hos_id.replace("conv:", "conversation:", 1),
                             hos_id.replace("projet:", "project:", 1)):
                if candidat != source_id and graph.get_node(candidat):
                    arete(source_id, candidat, "projette")
                    break

    indexed = not_indexed = unchanged = removed = 0
    interrupted = False
    if indexer is not None and synchro is not None:
        bilan = synchro.synchroniser(
            f"obsidian:{root}", _elements(root, notes, vault_id, genre, metas, contents),
            indexer=_arret_si_service_tombe(indexer),
            supprimer=supprimer or (lambda _id: None))
        indexed, not_indexed = bilan.ajoutes + bilan.modifies, len(bilan.echecs)
        unchanged, removed, interrupted = bilan.inchanges, bilan.supprimes, bilan.interrompue
    elif indexer is not None:
        for path in notes:
            rel = rels[path]
            node_id = _node_id_for(rel, vault_id)
            body = _strip_frontmatter(contents[path]).strip()
            if not body:
                continue
            try:
                indexer(node_id, body, _meta_de(root, rel, path, vault_id, genre,
                                                metas[path], contents[path]))
                indexed += 1
            except Exception:
                not_indexed += 1

    return ImportSummary(
        notes_imported=len(notes), links_resolved=resolved,
        links_unresolved=unresolved, notes_indexed=indexed,
        notes_not_indexed=not_indexed, notes_unchanged=unchanged,
        notes_removed=removed, interrupted=interrupted,
    )


def _meta_de(root: Path, rel: Path, path: Path, vault_id: str | None = None,
             genre: str = "personnel", meta: dict | None = None, texte: str = "") -> dict:
    """Métadonnées scalaires (Chroma refuse les listes) : de quoi dire
    d'où vient un passage — vault, chemin, `hos_id` — et à qui il est
    visible (`project_id` du frontmatter `projet`).

    `origine` est toujours `document` : une note, même écrite par Hermes
    OS, contient du texte d'agent et de l'opérateur ; elle est servie comme
    donnée non fiable, jamais comme consigne (amendement du 2026-10-16)."""
    meta = meta or {}
    d = {"source": f"obsidian/{rel.as_posix()}", "vault": root.name,
         "title": _title_of(path), "format": "markdown", "chemin": rel.as_posix(),
         "origine": "document", "vault_genre": genre}
    # « confidentialite: personnel — jamais vers le cloud » dans l'en-tête : la note reste cherchable par l'opérateur, et
    # n'atteint aucun agent (`recherche.est_confidentiel`).
    if str(meta.get("confidentialite") or "").strip():
        d["confidentiel"] = True
    if vault_id:
        d["vault_id"] = vault_id
    tags = tags_de(texte, meta) if texte else []
    if tags:
        d["tags"] = ",".join(tags)
    for cle in ("hos_id", "hos_type", "hos_nature"):
        if isinstance(meta.get(cle), (str, int)):
            d[cle] = str(meta[cle])
    if isinstance(meta.get("projet"), (str, int)) and str(meta["projet"]).strip():
        d["project_id"] = str(meta["projet"]).strip()
    return d


def _elements(root: Path, notes: list[Path], vault_id: str | None = None,
              genre: str = "personnel", metas: dict | None = None,
              contents: dict | None = None) -> "list[Element]":
    from backend.memory.synchro import element_de_fichier

    metas, contents = metas or {}, contents or {}

    def lecteur(path: Path):
        return lambda: _strip_frontmatter(
            path.read_text(encoding="utf-8", errors="replace")).strip()

    return [element_de_fichier(path, _node_id_for(path.relative_to(root), vault_id),
                               _meta_de(root, path.relative_to(root), path, vault_id, genre,
                                        metas.get(path), contents.get(path, "")),
                               lecteur(path))
            for path in notes if not _telemetrie(metas.get(path))]


def _telemetrie(meta: dict | None) -> bool:
    """Lisible dans le vault, inutile à retrouver : « Agent avg duration high: 1001445ms » faisait 1 067 notes sur 2 183 de l'index,
    et la table de routage du jour 100 Ko réembarqués à chaque mission (2026-11-06). Sorties de l'index, jamais du graphe."""
    meta = meta or {}
    return meta.get("hos_type") == "evolution" or str(meta.get("hos_id") or "").startswith("routage:")


def _arret_si_service_tombe(indexer):
    """Service d'embedding injoignable : chaque note suivante attendrait
    son propre délai pour échouer pareil. On arrête la passe ; la suivante
    reprendra ici."""
    from backend.embeddings.client import EmbeddingServiceError
    from backend.memory.synchro import ArretSynchro

    def indexer_ou_arret(element_id: str, texte: str, meta: dict) -> int:
        try:
            return indexer(element_id, texte, meta)
        except EmbeddingServiceError as exc:
            raise ArretSynchro(str(exc)) from exc
    return indexer_ou_arret
