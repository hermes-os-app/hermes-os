r"""Skills candidates, tirées des séquences d'outils réelles de l'agent
(§9.3 Lot D, item 22).

## Ce qui est repris d'OpenJarvis, et ce qui ne l'est pas

`learning/agents/skill_discovery.py` (OpenJarvis, 52659ca) compte les
sous-séquences contiguës d'appels d'outils dans ses traces et fait d'une
séquence fréquente une Skill **enregistrable**. On reprend la mesure — le
comptage des n-grammes — et rien d'autre : ni l'enregistrement
automatique, ni la « note d'issue » qu'OpenJarvis lit sur la trace. Une
candidate est une **proposition** posée dans la file d'Aegis ; un humain
décide, et même après son accord Hermes OS n'écrit rien sous le foyer de
l'agent (ses Skills lui appartiennent, HOS-274).

Ce module ne raisonne pas à la place de l'agent : il ne choisit pas
d'outils, ne rejoue rien, ne lui parle pas. Il compte ce que l'agent a
déjà fait.

## D'où viennent les séquences

Avant cet item, **rien ne les gardait**. Mesuré le 2026-10-01 :

    audit_log.steps_executed   rempli par deux émetteurs seulement
                               (`rate_limit:*`, `etiquette:*`) — aucun appel
                               d'outil de l'agent
    Run Ledger                 statut, modèle, jetons — pas les outils
    flux ACP                   `outil_debut`/`outil_fin` traduits (G-43),
                               poussés au navigateur, puis perdus
    state.db de l'agent        les porte, mais Hermes OS ne l'ouvre jamais
                               (G-18, `test_autorite_etat_agent.py`)

Le minimum est donc consigné là où les appels passent déjà : à la fin de
`HermesAgentACP._prompt`, que missions et conversation empruntent toutes
deux. Un tour, une ligne : le **nom** de chaque outil dans l'ordre où
l'agent l'a lancé, et son statut terminal. Ni les arguments, ni le titre
— le titre ACP est `nom: aperçu des arguments`
(`acp_adapter/tools.build_tool_title`), et l'aperçu peut porter un chemin
ou un secret. Seul un nom qui a la forme d'un identifiant est retenu.

## Ce qu'une candidate prouve, et ce qu'elle ne prouve pas

Elle prouve qu'une suite d'outils est revenue, à l'identique, dans des
tours **aboutis** de plusieurs sources distinctes. Elle ne prouve pas
qu'en faire une Skill aiderait l'agent — c'est l'item 23 (banc d'impact
avec/sans), et c'est pourquoi l'accord humain reste obligatoire.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Iterable, Optional

from sqlalchemy import Boolean, DateTime, String, Text, select
from sqlalchemy.orm import Mapped, mapped_column

from backend.memory.db import Base

logger = logging.getLogger("hermes_os.skills.decouverte")

#: Le type d'action soumis à Aegis. `mandatory_validation: true` dans
#: `config/security.yaml` : l'agent détient le jeton d'API (item 11) et
#: pourrait sinon retenir lui-même les recettes qu'il s'est fabriquées.
ACTION_AEGIS = "skill_candidate"

#: Les issues de `proposer`, bornées.
APPROBATION_REQUISE = "approbation_requise"
RETENUE = "retenue"
REFUSEE = "refusee"
INDISPONIBLE = "indisponible"

#: Statut ACP d'un appel qui a rendu un résultat. `failed` couvre aussi un
#: appel refusé ou abandonné (`build_tool_abandoned`) ; `sans_fin` est le
#: nôtre, pour un appel dont le tour s'est clos sans nouvelle.
TERMINE = "completed"
SANS_FIN = "sans_fin"

#: Ce qu'on consigne quand le titre ne livre pas un nom d'outil. Garder une
#: place plutôt que sauter l'appel : sauter collerait deux outils qui ne se
#: suivaient pas, et fabriquerait un n-gramme que l'agent n'a jamais joué.
INCONNU = "?"

#: La forme d'un nom d'outil. Tout ce qui n'y ressemble pas est écarté —
#: c'est ce qui garantit qu'aucun aperçu d'argument ne finit sur le disque.
_NOM_D_OUTIL = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.\-]{0,79}$")

#: Seuils par défaut. Trois tours, parce que deux coïncidences font déjà
#: une « répétition » ; deux sources, parce qu'une suite revue dans un seul
#: Run est le rythme de ce Run — une boucle, peut-être — pas une recette.
LONGUEUR_MIN = 2
LONGUEUR_MAX = 5
TOURS_MIN = 3
SOURCES_MIN = 2


# ── La consignation ───────────────────────────────────────────────────

class SequenceOutils(Base):
    """Un tour de l'agent qui a appelé au moins un outil."""

    __tablename__ = "sequences_outils"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    horodatage: Mapped[datetime] = mapped_column(DateTime, index=True)
    session_acp: Mapped[str] = mapped_column(String, default="", index=True)
    turn_id: Mapped[str] = mapped_column(String, default="")
    run_id: Mapped[str] = mapped_column(String, default="", index=True)
    workspace: Mapped[str] = mapped_column(String, default="")
    #: JSON `[{"nom": ..., "statut": ...}]`, dans l'ordre de lancement.
    outils: Mapped[str] = mapped_column(Text, default="[]")
    #: `Tour.abouti` : `end_turn`, du texte, pas un échec de l'agent. Ce
    #: n'est pas le succès de la mission — seulement un tour qui s'est
    #: terminé normalement.
    abouti: Mapped[bool] = mapped_column(Boolean, default=False)


def nom_d_outil(titre: str, genre: str = "") -> str:
    """Le nom d'outil que porte un titre ACP, ou `INCONNU`.

    `build_tool_title` rend `nom: aperçu`, ou `nom` seul ; un repli rend
    le nom nu. Le `kind` ACP (`read`, `edit`, `other`…) n'est **pas** un
    repli : il confondrait des outils différents sous un même mot, et le
    compte d'une séquence mêlerait ce qui ne se ressemble pas.
    """
    nom = str(titre or "").split(":", 1)[0].strip()
    return nom if _NOM_D_OUTIL.match(nom) else INCONNU


def appels_du_tour(notifications: Iterable[dict]) -> list[dict[str, str]]:
    """Les appels d'outils d'un tour, dans l'ordre où l'agent les a lancés.

    Lu sur les notifications brutes que `_echanger` a collectées, et pas
    sur le cache `appels_outils_en_cours` : `morceau()` le vide au fil de
    l'eau, et le relire ici ferait dépendre la mesure d'un effet de bord
    du flux affiché.
    """
    appels: list[dict[str, str]] = []
    index: dict[str, int] = {}
    for notification in notifications:
        maj = ((notification or {}).get("params") or {}).get("update") or {}
        genre = maj.get("sessionUpdate")
        identifiant = str(maj.get("toolCallId") or "")
        if genre == "tool_call" and identifiant and identifiant not in index:
            index[identifiant] = len(appels)
            appels.append({"nom": nom_d_outil(maj.get("title") or ""),
                           "statut": SANS_FIN})
        elif genre == "tool_call_update" and identifiant in index:
            statut = maj.get("status")
            if statut in ("completed", "failed"):
                appels[index[identifiant]]["statut"] = str(statut)
    return appels


def consigner(*, session_acp: str, turn_id: str, run_id: str,
              workspace: str, appels: list[dict[str, str]],
              abouti: bool) -> Optional[str]:
    """Écrire un tour. Rend son identifiant, ou `None` sans appel d'outil.

    Un tour sans outil n'enseigne rien sur les séquences : le garder
    gonflerait la table sans rien ajouter à la mesure.
    """
    if not appels:
        return None
    from backend.core import audit_log

    with audit_log.open_session() as s:
        ligne = SequenceOutils(
            id=str(uuid.uuid4()), horodatage=datetime.now(UTC),
            session_acp=session_acp or "", turn_id=turn_id or "",
            run_id=run_id or "", workspace=workspace or "",
            outils=json.dumps(appels, ensure_ascii=False), abouti=bool(abouti))
        s.add(ligne)
        s.commit()
        return ligne.id


# ── La lecture ────────────────────────────────────────────────────────

@dataclass(frozen=True)
class SequenceObservee:
    id: str
    appels: tuple[tuple[str, str], ...]
    abouti: bool
    run_id: str = ""
    session_acp: str = ""
    workspace: str = ""
    horodatage: str = ""

    @property
    def source(self) -> str:
        """Ce qui compte pour une source distincte : le Run, sinon la
        session. Un tour de conversation n'a pas de Run, et le compter
        sous une clef vide ferait de toutes les conversations une seule
        source."""
        if self.run_id:
            return f"run:{self.run_id}"
        return f"session:{self.session_acp or self.id}"


def lire_sequences(limite: int = 5000) -> list[SequenceObservee]:
    """Les tours consignés, du plus ancien au plus récent."""
    from backend.core import audit_log

    with audit_log.open_session() as s:
        lignes = list(s.execute(
            select(SequenceOutils).order_by(SequenceOutils.horodatage.desc())
            .limit(max(1, limite))).scalars())
    sortie: list[SequenceObservee] = []
    for l in reversed(lignes):
        try:
            brut = json.loads(l.outils or "[]")
        except ValueError:
            continue
        sortie.append(SequenceObservee(
            id=l.id, abouti=bool(l.abouti), run_id=l.run_id or "",
            session_acp=l.session_acp or "", workspace=l.workspace or "",
            horodatage=l.horodatage.isoformat() if l.horodatage else "",
            appels=tuple((str(a.get("nom") or INCONNU),
                          str(a.get("statut") or SANS_FIN))
                         for a in brut if isinstance(a, dict))))
    return sortie


# ── La découverte ─────────────────────────────────────────────────────

@dataclass(frozen=True)
class Candidate:
    sequence: tuple[str, ...]
    #: Tours distincts où la séquence apparaît — le support. Une séquence
    #: répétée dix fois dans un même tour compte une fois ici.
    tours: int
    #: Apparitions totales, répétitions dans un tour comprises.
    occurrences: int
    sources: tuple[str, ...]
    workspaces: int
    premiere: str
    derniere: str
    preuves: tuple[str, ...] = field(default=())

    @property
    def cle(self) -> str:
        return cle_de(self.sequence)

    def as_dict(self) -> dict[str, Any]:
        return {"cle": self.cle, "sequence": list(self.sequence),
                "tours": self.tours, "occurrences": self.occurrences,
                "sources": list(self.sources), "workspaces": self.workspaces,
                "premiere": self.premiere, "derniere": self.derniere,
                "preuves": list(self.preuves)}


def cle_de(sequence: Iterable[str]) -> str:
    return hashlib.sha256(">".join(sequence).encode("utf-8")).hexdigest()[:16]


def _triviale(fenetre: tuple[str, ...]) -> bool:
    """Un même outil répété n'est pas une recette : `read_file` trois fois
    de suite, c'est lire trois fichiers."""
    return len(set(fenetre)) == 1


def decouvrir(sequences: Iterable[SequenceObservee], *,
              longueur_min: int = LONGUEUR_MIN,
              longueur_max: int = LONGUEUR_MAX,
              tours_min: int = TOURS_MIN,
              sources_min: int = SOURCES_MIN) -> list[Candidate]:
    """Les n-grammes d'outils assez fréquents pour être proposés.

    Quatre écarts par rapport au comptage d'OpenJarvis, chacun pour une
    raison :

    1. **Le support compte des tours, pas des apparitions.** Un tour qui
       boucle sur la même paire vingt fois ferait sinon une candidate à
       lui seul.
    2. **Un seuil de sources distinctes.** Voir `SOURCES_MIN`.
    3. **Un appel échoué, inachevé ou sans nom lisible coupe la fenêtre.**
       Une suite qui échoue n'est pas une recette ; et un nom illisible
       mis à la place d'un autre ferait se ressembler ce qui diffère.
    4. **Seuls les tours aboutis comptent.** Un tour coupé par le délai a
       pu lancer ses outils — ils sont consignés — mais rien ne dit que
       la suite menait quelque part.

    Enfin, une séquence **contenue** dans une plus longue de même support
    est retirée : elle n'apprend rien que la longue ne dise déjà.
    """
    tours: dict[tuple[str, ...], list[SequenceObservee]] = {}
    occurrences: dict[tuple[str, ...], int] = {}
    for obs in sequences:
        if not obs.abouti:
            continue
        noms = [n for n, _ in obs.appels]
        valides = [n != INCONNU and s == TERMINE for n, s in obs.appels]
        vus: set[tuple[str, ...]] = set()
        for longueur in range(longueur_min, longueur_max + 1):
            for debut in range(0, len(noms) - longueur + 1):
                if not all(valides[debut:debut + longueur]):
                    continue
                fenetre = tuple(noms[debut:debut + longueur])
                if _triviale(fenetre):
                    continue
                occurrences[fenetre] = occurrences.get(fenetre, 0) + 1
                if fenetre not in vus:
                    vus.add(fenetre)
                    tours.setdefault(fenetre, []).append(obs)

    retenues: dict[tuple[str, ...], list[SequenceObservee]] = {
        g: t for g, t in tours.items()
        if len(t) >= tours_min and len({o.source for o in t}) >= sources_min}

    def _contenue(courte: tuple[str, ...], longue: tuple[str, ...]) -> bool:
        return any(longue[i:i + len(courte)] == courte
                   for i in range(len(longue) - len(courte) + 1))

    fermees = [g for g in retenues
               if not any(len(h) > len(g) and len(retenues[h]) == len(retenues[g])
                          and _contenue(g, h) for h in retenues)]

    candidates = []
    for g in fermees:
        t = retenues[g]
        dates = sorted(o.horodatage for o in t if o.horodatage)
        candidates.append(Candidate(
            sequence=g, tours=len(t), occurrences=occurrences[g],
            sources=tuple(sorted({o.source for o in t})),
            workspaces=len({o.workspace for o in t if o.workspace}),
            premiere=dates[0] if dates else "",
            derniere=dates[-1] if dates else "",
            preuves=tuple(o.id for o in t[-10:])))
    candidates.sort(key=lambda c: (-c.tours, -len(c.sequence), c.sequence))
    return candidates


def vue(*, longueur_max: int = LONGUEUR_MAX, tours_min: int = TOURS_MIN,
        sources_min: int = SOURCES_MIN, limite: int = 50) -> dict[str, Any]:
    """Ce que la route rend : les candidates **et** la base qui les porte.

    Rendre la base avec le résultat n'est pas décoratif : « aucune
    candidate » sur trois tours consignés et sur trois mille ne disent pas
    la même chose, et l'écran ne doit pas avoir à le deviner.
    """
    sequences = lire_sequences()
    candidates = decouvrir(sequences, longueur_max=longueur_max,
                           tours_min=tours_min, sources_min=sources_min)
    return {
        "base": {
            "tours_consignes": len(sequences),
            "tours_aboutis": sum(1 for s in sequences if s.abouti),
            "appels": sum(len(s.appels) for s in sequences),
            "sources": len({s.source for s in sequences}),
            "depuis": sequences[0].horodatage if sequences else None,
        },
        "seuils": {"longueur_min": LONGUEUR_MIN, "longueur_max": longueur_max,
                   "tours_min": tours_min, "sources_min": sources_min},
        "candidates": [c.as_dict() for c in candidates[:max(1, limite)]],
        "retenues": sorted(_lire_retenues()),
    }


# ── La proposition, sous Aegis ────────────────────────────────────────

def _aegis():
    from backend.core.agent_registry import get_agent_registry

    return get_agent_registry().get("aegis")


def _chemin_retenues():
    from backend.core import etat

    return etat.chemin("config", "skills_candidates_retenues.json")


def _lire_retenues() -> dict[str, dict]:
    try:
        brut = json.loads(_chemin_retenues().read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError):
        logger.error("registre des candidates retenues illisible", exc_info=True)
        raise
    return brut if isinstance(brut, dict) else {}


def brouillon(candidate: Candidate) -> str:
    """Un SKILL.md à relire — jamais posé par Hermes OS.

    Les étapes ne portent que les noms d'outils : les arguments n'ont pas
    été consignés, et en inventer ferait dire à la Skill ce que l'agent
    n'a jamais fait.
    """
    nom = "-".join(candidate.sequence).replace("_", "-")[:64]
    etapes = "\n".join(f"{i}. `{n}`" for i, n in enumerate(candidate.sequence, 1))
    return (f"---\nname: {nom}\ndescription: >-\n  Recurring tool sequence "
            f"{' -> '.join(candidate.sequence)} (seen in {candidate.tours} "
            f"completed turns, {len(candidate.sources)} sources).\n---\n\n"
            f"# {' -> '.join(candidate.sequence)}\n\n{etapes}\n\n"
            "<!-- Brouillon Hermes OS (§9.3 item 22) : séquence observée, "
            "à réécrire par l'agent ou l'opérateur. -->\n")


def proposer(cle: str) -> dict[str, Any]:
    """Proposer une candidate à l'opérateur, par la file d'Aegis.

    La candidate est **recalculée** ici depuis les tours consignés, jamais
    reprise de la requête : une séquence fournie par l'appelant — l'agent
    a le jeton d'API — ferait approuver une recette que personne n'a vue.

    Même contrat qu'`installation.installer` : le premier appel dépose la
    demande et n'écrit rien ; l'accord humain autorise la tentative
    identique suivante, une fois. Même alors, rien n'est écrit sous le
    foyer de l'agent : l'accord est consigné chez Hermes OS avec le
    brouillon, et la pose reste à faire par le propriétaire des Skills.
    """
    cle = (cle or "").strip()
    trouvees = {c.cle: c for c in decouvrir(lire_sequences())}
    candidate = trouvees.get(cle)
    if candidate is None:
        return {"statut": REFUSEE,
                "raison": "candidate inconnue, ou plus assez soutenue par "
                          "les tours consignés"}

    from backend.security.aegis_engine import ActionRequest, Verdict

    action = ActionRequest(
        action_type=ACTION_AEGIS,
        description=(f"Propose a skill from a recurring tool sequence: "
                     f"{' -> '.join(candidate.sequence)} ({candidate.tours} "
                     f"turns, {len(candidate.sources)} sources)"),
        requesting_agent="hermes-os.cockpit",
        # La séquence et non la clé seule : l'empreinte d'approbation ne
        # hache pas la description (HOS-224), et c'est la séquence que
        # l'humain lit et accepte.
        discriminants=(("sequence", ">".join(candidate.sequence)),),
    )
    try:
        decision = _aegis().evaluate(action)
    except Exception as exc:  # noqa: BLE001
        logger.warning("Aegis injoignable", exc_info=True)
        return {"statut": INDISPONIBLE,
                "raison": f"Aegis injoignable : {type(exc).__name__}: {exc}"}
    if decision.verdict is Verdict.REQUIRE_HUMAN_VALIDATION:
        return {"statut": APPROBATION_REQUISE, "raison": decision.reason,
                "action_type": ACTION_AEGIS, "candidate": candidate.as_dict()}
    if decision.verdict is not Verdict.ALLOW:
        return {"statut": REFUSEE, "raison": decision.reason}

    texte = brouillon(candidate)
    retenues = _lire_retenues()
    retenues[cle] = {**candidate.as_dict(), "brouillon": texte,
                     "retenue_a": datetime.now(UTC).isoformat()}
    chemin = _chemin_retenues()
    provisoire = chemin.with_suffix(".tmp")
    provisoire.write_text(json.dumps(retenues, ensure_ascii=False, indent=2),
                          encoding="utf-8")
    provisoire.replace(chemin)
    return {"statut": RETENUE, "candidate": candidate.as_dict(),
            "brouillon": texte}
