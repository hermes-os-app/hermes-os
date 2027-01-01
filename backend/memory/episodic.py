"""Long-term memory store — cahier des charges §11.2, §24.3 (memory_long).

Rules from §11.5 applied here: every entry is dated automatically
(created_at), duplicates are rejected by content hash (not full semantic
dedup — that needs the ChromaDB side, see semantic.py), and deletion is
explicit (delete_memory), never implicit.
"""
from __future__ import annotations

import hashlib
import uuid
from datetime import UTC, datetime

from sqlalchemy import DateTime, Float, String, Text, or_, select
from sqlalchemy.orm import Mapped, Session, mapped_column

from backend.memory.confiance import Origine
from backend.memory.db import Base


class MemoryEntry(Base):
    __tablename__ = "memory_long"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    project_id: Mapped[str | None] = mapped_column(String, nullable=True, index=True)
    type: Mapped[str] = mapped_column(String, index=True)
    content: Mapped[str] = mapped_column(Text)
    content_hash: Mapped[str] = mapped_column(String, index=True)
    tags: Mapped[str] = mapped_column(String, default="")  # comma-separated
    #: Metadonnee libre fournie par l'ecrivain (HOS-249 l'a mesuree :
    #: stockee, rendue, **jamais comparee**). Ce n'est pas une provenance
    #: et elle n'autorise rien — c'est l'agent qui l'ecrit, et un champ
    #: ecrit par celui qu'on filtre ne peut pas porter le filtre.
    confidence: Mapped[float] = mapped_column(Float, default=1.0)
    created_at: Mapped[datetime] = mapped_column(DateTime)

    # ── Provenance (HOS-249) ─────────────────────────────────────────
    #: Les quatre colonnes qui portent `backend.memory.confiance.Provenance`.
    #: Nullables : une ligne ecrite avant ce jalon n'en a aucune, et
    #: `provenance_de()` la traite alors comme `INCONNUE` — donc en
    #: quarantaine. C'est le sens de lecture qui protege, et il ne fallait
    #: rien inventer pour l'obtenir.
    #:
    #: **Aucune de ces colonnes n'est ecrite par l'agent.** Elles sont
    #: construites par Hermes OS a partir du chemin d'appel : un agent qui
    #: pourrait se declarer `HUMAIN` sortirait de quarantaine tout seul.
    origine: Mapped[str | None] = mapped_column(String, nullable=True, index=True)
    source: Mapped[str | None] = mapped_column(String, nullable=True)
    promu_par: Mapped[str | None] = mapped_column(String, nullable=True)
    verifie_le: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    # ── Cycle de vie (Lot F, politique mémoire de l'opérateur §1, §5, §8) ──
    #: Une mémoire obsolète **reste** : elle explique une décision passée
    #: et l'évolution des préférences (politique §5). Ce qui change est
    #: qu'elle ne pilote plus rien — le chemin agent l'écarte, la console
    #: la montre. Nullable : `None` vaut `actif`, si bien que les lignes
    #: antérieures restent en vigueur sans migration de données.
    etat: Mapped[str | None] = mapped_column(String, nullable=True, index=True)
    #: Date au-delà de laquelle l'information n'est plus vraie (une version
    #: de bibliothèque, une règle temporaire). Passée, l'agent ne la lit plus.
    valide_jusqu_a: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    #: Version à laquelle l'information se rapporte, quand elle en a une.
    version: Mapped[str | None] = mapped_column(String, nullable=True)
    #: L'entrée qui la remplace : la chaîne se relit dans les deux sens,
    #: pour répondre à « qu'est-ce qui a changé, et pourquoi ».
    remplace_par: Mapped[str | None] = mapped_column(String, nullable=True, index=True)
    #: Dernière lecture par un agent. Distincte de `verifie_le`, qui dit
    #: qu'un humain a confirmé : être relue ne prouve pas qu'elle est vraie.
    utilise_le: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    @property
    def en_vigueur(self) -> bool:
        return est_en_vigueur(self.etat, self.valide_jusqu_a)

    @property
    def provenance(self):
        """La provenance de cette entree, reconstruite depuis ses colonnes.

        Nommee `provenance` parce que c'est l'attribut que
        `confiance.provenance_de()` cherche en premier : la meme fonction
        sert donc le chemin MCP et le Context Relay, sans seconde
        politique.

        Une ligne sans `origine` rend une `Provenance()` par defaut —
        `INCONNUE`, quarantaine. Les quatre entrees historiques sont dans
        ce cas, et le restent.
        """
        import dataclasses

        from backend.memory.confiance import Confiance, Origine, Provenance

        if not self.origine:
            return Provenance()
        try:
            origine = Origine(self.origine)
        except ValueError:          # une origine ecrite par une version
            return Provenance()      # ulterieure : prudence, pas confiance

        # La meme fabrique qu'a l'ecriture : la confiance se derive de
        # l'origine, elle ne se relit pas d'une colonne. Une colonne de
        # confiance serait modifiable sans changer l'origine — c'est-a-dire
        # promouvable sans acteur.
        base = Provenance.depuis(origine, self.source or "")
        if self.promu_par:
            return dataclasses.replace(
                base, confiance=Confiance.FIABLE,
                promu_par=self.promu_par, verifie_le=self.verifie_le)
        return base


#: Les trois états de la politique mémoire (§1). `actif` est aussi la
#: valeur de `None`.
ETATS = ("actif", "obsolete", "historique")


def est_en_vigueur(etat: str | None, valide_jusqu_a: datetime | None,
                   maintenant: datetime | None = None) -> bool:
    """Une mémoire qui peut encore piloter un comportement."""
    if etat not in (None, "actif"):
        return False
    if valide_jusqu_a is None:
        return True
    maintenant = maintenant or datetime.now(UTC)
    limite = valide_jusqu_a if valide_jusqu_a.tzinfo else valide_jusqu_a.replace(tzinfo=UTC)
    return limite > maintenant


def _hash(content: str) -> str:
    return hashlib.sha256(content.strip().encode("utf-8")).hexdigest()


def add_memory(
    session: Session,
    *,
    type_: str,
    content: str,
    tags: list[str] | None = None,
    confidence: float = 1.0,
    project_id: str | None = None,
    provenance: "object | None" = None,
) -> MemoryEntry:
    """Adds an entry, or returns the existing one if the same content
    (exact match) was already stored under the same type *and project*
    (§11.5) — the same fact remembered for two different projects is two
    entries, not a dedup hit across them."""
    content_hash = _hash(content)
    existing = session.execute(
        select(MemoryEntry).where(
            MemoryEntry.type == type_,
            MemoryEntry.content_hash == content_hash,
            MemoryEntry.project_id == project_id,
        )
    ).scalar_one_or_none()
    if existing is not None:
        return existing

    entry = MemoryEntry(
        id=str(uuid.uuid4()),
        project_id=project_id,
        type=type_,
        content=content,
        content_hash=content_hash,
        tags=",".join(tags or []),
        confidence=confidence,
        created_at=datetime.now(UTC),
        # HOS-249 : `provenance` est un objet construit par l'appelant
        # **Hermes OS**, jamais des champs libres. Absent, l'entree reste
        # sans origine declaree — donc `INCONNUE`, donc en quarantaine.
        #
        # La colonne porte explicitement "inconnue", pas `None` : `None`
        # fait prendre le chemin « ligne d'avant HOS-249 » de
        # `MemoryEntry.provenance` (`if not self.origine: return
        # Provenance()`), qui ignore `promu_par` sans condition — une
        # entree jamais promouvable, meme par un humain nomme. "inconnue"
        # est une origine comme une autre : en quarantaine par defaut
        # (`ORIGINES_DE_CONFIANCE` ne la contient pas), mais promouvable.
        origine=getattr(getattr(provenance, "origine", None), "value", None)
        or Origine.INCONNUE.value,
        source=getattr(provenance, "source", None) or None,
        promu_par=getattr(provenance, "promu_par", None),
        verifie_le=getattr(provenance, "verifie_le", None),
    )
    session.add(entry)
    session.commit()
    session.refresh(entry)
    return entry


class ProjetInconnu(ValueError):
    """Un `project_id` qui ne resout vers aucun projet (HOS-249).

    Refuser plutot que rendre une liste vide : une liste vide se lit
    « ce projet n'a rien memorise », un refus se lit « ce projet n'existe
    pas ». Confondre les deux laisse un agent croire qu'il travaille dans
    un projet vide alors qu'il s'est trompe de cle.

    C'est le contrat qu'Aegis applique deja au meme parametre :
    `REQUIRE_HUMAN_VALIDATION` sur un `project_id` non resolu, « don't
    fail open on the unexpected ».
    """


def portee_de_l_agent(stmt, project_id: str | None):
    """La portee que voit un agent, appliquee au niveau du stockage.

    Trois regles, et la premiere est celle qui manquait (HOS-249) :

    * `project_id=None` → **le niveau permanent seul** (§12), jamais tous
      les projets. `project_memory.permanent_memory` avait deja nomme le
      danger : « la confusion des deux niveaux est precisement la facon
      dont une decision prise pour un projet finit lue comme une regle
      globale » ;
    * un projet nomme → **ce projet et le permanent**. Le permanent est
      visible de partout, c'est ce qui le rend permanent ;
    * un projet inconnu → l'appelant leve `ProjetInconnu` avant d'arriver
      ici.

    Au contrat de stockage, pas dans l'appelant : une convention que
    chaque appelant reapplique est une convention qu'un appelant oubliera.
    """
    if project_id is None:
        return stmt.where(MemoryEntry.project_id.is_(None))
    return stmt.where(or_(MemoryEntry.project_id == project_id,
                          MemoryEntry.project_id.is_(None)))


def list_memories(
    session: Session, *, type_: str | None = None, project_id: str | None = None
) -> list[MemoryEntry]:
    stmt = select(MemoryEntry).order_by(MemoryEntry.created_at.desc())
    if type_:
        stmt = stmt.where(MemoryEntry.type == type_)
    if project_id is not None:
        stmt = stmt.where(MemoryEntry.project_id == project_id)
    return list(session.execute(stmt).scalars())


def _termes(query: str) -> list[str]:
    """Les mots qui portent la question. Chaque terme est cherché en
    sous-chaîne et en OU : « un », « a » ou « ? » faisaient donc répondre
    presque chaque souvenir à presque chaque question — mesuré le
    2026-09-30, « L'utilisateur a un second écran… » (fait extrait, §9.3
    Lot B) sortait à 0,9 pour « Pourquoi un agent ne charge-t-il pas… ? »."""
    from backend.memory.index_lexical import _MOTS_VIDES

    termes = []
    for t in (query or "").split():
        t = t.strip("?!.,;:«»\"'()")
        if len(t) >= 3 and t.lower() not in _MOTS_VIDES:
            termes.append(t)
    return termes


def search_memories(
    session: Session,
    query: str,
    *,
    limit: int = 5,
    type_: str | None = None,
    project_id: str | None = None,
) -> list[MemoryEntry]:
    """Text search over what ``add_memory`` actually stored (HOS-086).

    ``memory_remember``/``memory_search`` looked like one round trip and were
    two unrelated stores: remember wrote a MemoryEntry row here, while search
    queried the *document* vector index, so a freshly remembered fact was
    never findable — the failure the user reported as
    ``memory_remember → OK, memory_search → []``.

    Deliberately a LIKE scan over content and tags rather than an embedding
    lookup: these rows are short, explicitly-written facts, they are not
    embedded anywhere today, and inventing a second vector index for them is
    exactly the parallel-memory duplication this system is trying to shed.
    Semantic retrieval over *documents* stays where it already is.
    """
    terms = _termes(query)
    if not terms:
        return []
    stmt = select(MemoryEntry).order_by(MemoryEntry.created_at.desc())
    if type_:
        stmt = stmt.where(MemoryEntry.type == type_)
    if project_id is not None:
        stmt = stmt.where(MemoryEntry.project_id == project_id)
    # Any term may match (OR): a caller searching "hermes deployment port"
    # should still find a memory that only mentions the port.
    stmt = stmt.where(
        or_(*[MemoryEntry.content.ilike(f"%{t}%") for t in terms]
            + [MemoryEntry.tags.ilike(f"%{t}%") for t in terms])
    )
    rows = list(session.execute(stmt).scalars())
    # Rank by how many distinct terms a row actually matches, so an exact hit
    # outranks an incidental one-word overlap; recency breaks ties via the
    # ORDER BY above (Python's sort is stable).
    lowered = [t.lower() for t in terms]

    def _score(entry: MemoryEntry) -> int:
        haystack = f"{entry.content or ''} {entry.tags or ''}".lower()
        return sum(1 for t in lowered if t in haystack)

    rows.sort(key=_score, reverse=True)
    return rows[:limit]


def search_pour_agent(
    session: Session,
    query: str,
    *,
    limit: int = 5,
    project_id: str | None = None,
) -> list[MemoryEntry]:
    """La recherche telle qu'un **agent** la voit (HOS-249).

    Deux choses de plus que `search_memories`, et une seule raison pour
    les deux : ce que l'agent lit revient dans son raisonnement.

    1. **La portee** — `portee_de_l_agent` : `None` rend le permanent
       seul, un projet nomme rend ce projet et le permanent. Jamais tous
       les projets ;
    2. **La quarantaine** — `confiance.filtrer`, la meme fonction que le
       Context Relay. Une entree sans provenance est `INCONNUE`, donc
       ecartee. Ecrire un second filtre pour MCP aurait cree deux
       politiques de securite, ce que ce depot refuse partout ailleurs.

    `search_memories` reste inchangee pour les lectures **systeme** — la
    console, les rapports — qui ont le droit de tout voir. Ce sont deux
    droits differents, pas deux implementations du meme.
    """
    from backend.memory.confiance import filtrer

    terms = _termes(query)
    if not terms:
        return []
    stmt = select(MemoryEntry).order_by(MemoryEntry.created_at.desc())
    stmt = portee_de_l_agent(stmt, project_id)
    stmt = stmt.where(
        or_(*[MemoryEntry.content.ilike(f"%{t}%") for t in terms]
            + [MemoryEntry.tags.ilike(f"%{t}%") for t in terms])
    )
    rows = list(session.execute(stmt).scalars())
    lowered = [t.lower() for t in terms]

    def _score(entry: MemoryEntry) -> int:
        haystack = f"{entry.content or ''} {entry.tags or ''}".lower()
        return sum(1 for t in lowered if t in haystack)

    # Lot F (politique §3, §5, §9) : une mémoire obsolète, historique ou
    # expirée ne pilote plus rien ; à pertinence égale, **le projet passe
    # avant le permanent** (une règle posée pour ce projet y prévaut) et
    # une mémoire confirmée récemment avant une ancienne.
    rows = [r for r in rows if r.en_vigueur]

    def _fraicheur(entry: MemoryEntry) -> float:
        repere = entry.verifie_le or entry.created_at
        if repere is None:
            return 0.0
        if repere.tzinfo is None:
            repere = repere.replace(tzinfo=UTC)
        return repere.timestamp()

    rows.sort(key=lambda e: (_score(e), e.project_id is not None, _fraicheur(e)),
              reverse=True)
    # Le filtre apres le classement et **avant** la coupe : filtrer apres
    # `[:limit]` rendrait moins de resultats que demande alors que des
    # entrees valides attendaient derriere une quarantainee.
    retenues = filtrer(rows)[:limit]
    if retenues:
        maintenant = datetime.now(UTC)
        for entree in retenues:
            entree.utilise_le = maintenant
        session.commit()
        from backend.memory import trace_service

        trace_service.enregistrer(session, query, [e.id for e in retenues])
    return retenues


class DejaPromue(ValueError):
    """Une memoire deja sortie de quarantaine (HOS-250).

    Refuser plutot que reecrire : une seconde promotion ecraserait le nom
    du premier promoteur et sa date, c'est-a-dire la trace de la decision
    qu'on veut justement pouvoir relire apres coup.
    """


def promouvoir(session: Session, memory_id: str, *, par: str) -> MemoryEntry:
    """Sortir une memoire de quarantaine, en nommant qui l'a decide.

    ## Ce que la promotion ne fait pas

    Elle **ne change pas l'origine**. Une memoire ecrite par l'agent
    reste `AGENT` pour toujours : c'est le fait historique, et l'effacer
    rendrait impossible de repondre a « d'ou venait cette information ? »
    apres coup.

    Ce qui change est la **confiance**, et `Provenance` separait deja les
    deux — `origine` dit d'ou ca vient, `confiance` dit ce qu'on en fait.
    Il n'y avait donc aucune colonne a inventer : `promu_par` renseigne
    suffit a faire basculer la seconde en laissant la premiere intacte.

    ## Pourquoi elle leve plutot que de rendre `False`

    `MemoryManager.promouvoir()` annoncait un succes sans rien ecrire
    (HOS-249 l'a mesure : `AttributeError` avalee, puis
    `memory.promoted` publie). Une promotion qui ne promeut pas est pire
    qu'une absence de promotion : elle fait croire qu'une memoire est
    validee. Ici, un echec est une exception, et l'appelant ne peut pas
    le confondre avec un succes.

    ## Atomicite

    L'ecriture est commitee, puis la ligne est **relue** : le succes est
    conditionne a l'etat constate, pas a l'absence d'erreur.
    """
    from datetime import UTC as _UTC

    if not par or not par.strip():
        # La regle de `Provenance.promouvoir` : « une promotion sans
        # acteur nomme n'est pas une promotion ». Appliquee ici aussi,
        # pour que la persistance ne soit pas une porte plus permissive
        # que l'objet.
        from backend.memory.confiance import PromotionRefusee

        raise PromotionRefusee(
            "une promotion doit nommer qui l'a decidee : sans acteur, on "
            "ne peut pas revenir sur la decision apres coup")

    entree = session.get(MemoryEntry, memory_id)
    if entree is None:
        raise KeyError(memory_id)
    if entree.promu_par:
        raise DejaPromue(
            f"memoire {memory_id!r} deja promue par {entree.promu_par!r} "
            f"le {entree.verifie_le}")

    entree.promu_par = par.strip()
    entree.verifie_le = datetime.now(_UTC)
    session.commit()
    session.refresh(entree)

    # Le succes se constate, il ne se suppose pas.
    from backend.memory.confiance import provenance_de

    if provenance_de(entree).en_quarantaine:
        raise RuntimeError(
            f"promotion de {memory_id!r} non effective : la memoire est "
            "toujours en quarantaine apres ecriture")
    return entree


def get_memory(session: Session, memory_id: str) -> MemoryEntry | None:
    return session.get(MemoryEntry, memory_id)


class EtatInconnu(ValueError):
    """Un état hors de `ETATS`."""


def changer_etat(session: Session, entree: MemoryEntry, etat: str, *,
                 remplace_par: str | None = None) -> MemoryEntry:
    """Passer une mémoire à `etat`, relu après écriture."""
    if etat not in ETATS:
        raise EtatInconnu(f"état {etat!r} inconnu (attendu : {', '.join(ETATS)})")
    entree.etat = None if etat == "actif" else etat
    if remplace_par is not None:
        entree.remplace_par = remplace_par
    session.commit()
    session.refresh(entree)
    return entree


def modifier(session: Session, entree: MemoryEntry, *, content: str | None = None,
             type_: str | None = None, tags: list[str] | None = None,
             provenance: "object | None" = None) -> tuple[MemoryEntry, MemoryEntry]:
    """Remplacer une mémoire sans perdre l'ancienne (politique §5, §8, §11).

    La nouvelle valeur est une **nouvelle entrée** ; l'ancienne passe en
    `historique` et pointe vers elle. Réécrire la ligne en place effacerait
    exactement ce que la politique demande de garder : ce qui a changé.

    `provenance` est celle de l'auteur de la modification, posée par
    l'appelant (la route de l'opérateur : `HUMAIN`). Une modification
    humaine d'une mémoire d'agent ne la laisse donc pas en quarantaine :
    c'est l'opérateur qui écrit désormais.
    """
    nouveau_type = type_ or entree.type
    nouveau_contenu = entree.content if content is None else content
    nouveaux_tags = tags if tags is not None else [t for t in entree.tags.split(",") if t]
    if (nouveau_type == entree.type and _hash(nouveau_contenu) == entree.content_hash
            and ",".join(nouveaux_tags) == entree.tags):
        raise ValueError("rien ne change : la nouvelle valeur est identique à l'ancienne")
    nouvelle = add_memory(
        session, type_=nouveau_type, content=nouveau_contenu, tags=nouveaux_tags,
        confidence=entree.confidence, project_id=entree.project_id, provenance=provenance)
    if nouvelle.id == entree.id:
        # Seuls les tags changent : le dédoublonnage par contenu rend la
        # ligne elle-même. L'ancienne valeur est alors figée dans une copie
        # historique, et la ligne vivante garde son identifiant.
        copie = MemoryEntry(
            id=str(uuid.uuid4()), project_id=entree.project_id, type=entree.type,
            content=entree.content, content_hash=entree.content_hash, tags=entree.tags,
            confidence=entree.confidence, created_at=entree.created_at,
            origine=entree.origine, source=entree.source, promu_par=entree.promu_par,
            verifie_le=entree.verifie_le, version=entree.version,
            valide_jusqu_a=entree.valide_jusqu_a, etat="historique", remplace_par=entree.id)
        session.add(copie)
        entree.tags = ",".join(nouveaux_tags)
        session.commit()
        session.refresh(copie)
        session.refresh(entree)
        return copie, entree
    nouvelle.version = entree.version
    nouvelle.valide_jusqu_a = entree.valide_jusqu_a
    if nouvelle.etat is not None:        # un doublon exact, déjà remplacé un jour
        nouvelle.etat = None
    session.commit()
    ancienne = changer_etat(session, entree, "historique", remplace_par=nouvelle.id)
    session.refresh(nouvelle)
    return ancienne, nouvelle


def versions_precedentes(session: Session, memory_id: str) -> list[MemoryEntry]:
    """Toutes les entrées qu'une mémoire a remplacées, de proche en proche."""
    trouvees: list[MemoryEntry] = []
    vues = {memory_id}
    frontiere = [memory_id]
    while frontiere:
        rows = list(session.execute(
            select(MemoryEntry).where(MemoryEntry.remplace_par.in_(frontiere))).scalars())
        frontiere = [r.id for r in rows if r.id not in vues]
        vues.update(frontiere)
        trouvees.extend(r for r in rows if r.id in frontiere)
    return trouvees


def delete_memory(session: Session, memory_id: str) -> bool:
    entry = session.get(MemoryEntry, memory_id)
    if entry is None:
        return False
    session.delete(entry)
    session.commit()
    return True
