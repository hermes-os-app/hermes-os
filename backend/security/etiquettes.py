"""Étiquettes de sensibilité propagées d'un outil à l'autre (§9.3 Lot C, item 18).

## Le trou, mesuré sur le serveur MCP réel avant d'écrire une ligne

Au commit 6d50bc5, une session MCP comme celle de Hermes Agent :
`files_read(.env)` → Aegis demande l'opérateur (item 15), il accepte, le
contenu est rendu ; puis `git_push` dans **la même session** →
`applied: True`, branche publiée. Aucune approbation, aucun événement,
aucune ligne d'audit ne reliait les deux appels. Même chose sans
approbation du tout avec un README qui contient un jeton GitHub.

L'accord donné pour *lire* un secret valait accord pour le *publier*. Le
pare-feu (HOS-227) ne pouvait rien y faire : il examine le texte d'un
prompt au moment où il part, et ne reconnaît un secret que sous la forme
où il l'a vu — pas commité, encodé ou résumé par l'agent.

## Ce que ce module ajoute : la provenance, pas un troisième classificateur

Une **étiquette** est posée sur la session MCP (`mcp-session-id`, la
granularité « un processus Hermes Agent » de l'item 16) quand un outil
rend à l'agent une donnée classée sensible **par les classificateurs qui
existent déjà** :

- le nom du fichier lu (`fichiers_sensibles.motif_sensible`, item 15) —
  une valeur de `.env` n'a aucune forme reconnaissable, c'est le nom qui
  dit ce qu'elle est ;
- un identifiant dans le texte rendu (`pare_feu.examiner_le_texte`, niveau
  `SECRET`, donc les motifs de `audit_log.redact` étendus par l'item 17).

Le niveau `INTERNE` du pare-feu (chemin d'utilisateur, courriel) n'étiquette
pas : il marquerait chaque session dès son premier `files_list`, et une
garde qui se déclenche à chaque fois est une garde qu'on apprend à
approuver sans lire.

L'étiquette porte le **motif** et l'**outil d'origine**. Jamais la
valeur : une trace qui cite le secret est une seconde fuite (HOS-218).

## Ce qu'on en fait : gouverner les sorties, pas décider à la place de l'agent

Hermes OS ne choisit pas les outils de l'agent et ne l'empêche pas de
lire ce que l'opérateur l'a laissé lire. Il consulte l'étiquette là où
une donnée **quitte la machine** :

- `git push` et `gh pr create` (outils MCP `git_push`,
  `git_create_pull_request`) : Aegis, catégorie `sortie_etiquetee`,
  validation humaine obligatoire. Pas un refus sec : l'agent reçoit
  `require_human_validation` avec le motif et l'outil d'origine,
  l'opérateur voit la demande dans la file `approvals`, et un accord vaut
  pour **ce** push, dans **cette** session, puis expire ;
- OpenRouter (repli cloud de `BaseAgent`, au fond d'un appel MCP) : le
  goulet du client refuse avant l'envoi, et l'appelant se replie sur le
  local comme sur un refus du pare-feu — le travail se fait, rien ne
  sort. Pas d'approbation ici : un repli automatique n'a personne pour
  réessayer après l'accord, la demande resterait en file sans objet.

Le pare-feu reste appliqué en plus, inchangé : l'étiquette ne l'assouplit
jamais.

## Comment l'étiquette atteint le fond de l'appel

`call_tool` pose une variable de contexte (session, registre) pour la
durée de l'appel. Elle suit les `await`, `asyncio.to_thread` et les tâches
créées pendant l'appel — donc le moteur de workflows lancé par
`workflows_run`, qui appelle les outils sans repasser par `call_tool`, et
le client OpenRouter construit trois couches plus bas. Hors d'un appel
MCP (route HTTP de l'opérateur, workflow lancé par l'API, tests), il n'y
a pas de session, donc rien à retenir.

## Ce que ce module ne couvre pas (et ne prétend pas couvrir)

- Les outils **natifs** de Hermes Agent (son `read_file`, son terminal,
  son `web_fetch`) et le canal ACP : Hermes OS ne voit pas leurs
  résultats passer. Une clé lue par le `read_file` de l'agent puis
  poussée par son terminal n'est reliée par rien ici.
- La propagation **à travers la mémoire** : une donnée étiquetée écrite
  par `memory_remember` n'emporte pas son étiquette ; relue par une autre
  session, elle est propre sauf si son texte contient un identifiant
  reconnu.
- Dans un même `workflows_run`, un nœud qui lit un secret puis un nœud
  qui pousse : le résultat du workflow n'est examiné qu'à sa fin.
- L'étiquette vit en mémoire du processus : un redémarrage du backend
  l'efface (la session MCP de l'agent aussi, qui se reconnecte neuve).
"""

from __future__ import annotations

import contextvars
import logging
import threading
from collections import OrderedDict
from collections.abc import Iterable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any

logger = logging.getLogger("hermes_os.security.etiquettes")

#: Catalogue d'événements, à côté de son producteur (patron HOS-181).
#: Les mêmes topics sont déclarés dans `SECURITY_EVENTS` : c'est leur
#: catégorie, celle que le Cockpit filtre.
ETIQUETTES_EVENTS: dict[str, str] = {
    "posee": "security.taint.applied",
    "sortie_retenue": "security.taint.egress_held",
}

#: La catégorie Aegis (config/security.yaml) : validation humaine à tout
#: niveau d'autonomie.
ACTION_SORTIE = "sortie_etiquetee"

#: Les outils MCP qui rendent à l'agent le **contenu** du fichier nommé
#: par leur argument `path`. `files_search` et `files_list` ne rendent
#: que des noms ; `files_apply` écrit sans rien rendre du fichier.
#: `files_diff` rend le contenu existant dans son diff.
LECTURES_DE_FICHIER = frozenset({"files_read", "files_diff"})

#: Borne du registre : une session par processus Hermes Agent, quelques
#: dizaines au plus sur une machine. Au-delà, la plus ancienne est
#: oubliée — une session aussi vieille n'a plus de client connecté.
MAX_SESSIONS = 1024

#: Ce qui est examiné d'un résultat. Au-delà, on s'arrête : un secret en
#: fin d'un fichier de 5 Mo échappe au classement par le contenu (le
#: nom du fichier, lui, est toujours regardé).
MAX_CARACTERES = 2_000_000


@dataclass(frozen=True)
class Etiquette:
    """Qu'une donnée sensible est entrée dans la session, et par où.

    Jamais *laquelle* : ni valeur, ni extrait, ni chemin complet — le
    chemin d'un fichier de secrets est lui-même une information que la
    trace n'a pas à répandre ; le motif suffit à l'opérateur pour juger.
    """

    motif: str
    outil: str

    def en_clair(self) -> dict[str, str]:
        return {"motif": self.motif, "outil": self.outil}

    def __str__(self) -> str:
        return f"{self.motif} (lu par {self.outil})"


class RegistreEtiquettes:
    """Étiquettes par session. Un verrou, jamais tenu à travers un
    `await` : sûr depuis la boucle comme depuis les threads où FastMCP
    exécute les outils synchrones."""

    def __init__(self, *, max_sessions: int = MAX_SESSIONS) -> None:
        self._max = max_sessions
        self._sessions: OrderedDict[str, tuple[Etiquette, ...]] = OrderedDict()
        self._verrou = threading.Lock()

    def poser(self, session: str, etiquettes: Iterable[Etiquette]) -> list[Etiquette]:
        """Ajoute, et rend celles qui sont **nouvelles** pour la session :
        l'appelant ne signale qu'elles, sinon chaque relecture du même
        `.env` produirait un événement et une ligne d'audit."""
        with self._verrou:
            connues = self._sessions.get(session, ())
            nouvelles = [e for e in dict.fromkeys(etiquettes) if e not in connues]
            if nouvelles:
                self._sessions[session] = connues + tuple(nouvelles)
                self._sessions.move_to_end(session)
                while len(self._sessions) > self._max:
                    self._sessions.popitem(last=False)
            return nouvelles

    def de(self, session: str) -> tuple[Etiquette, ...]:
        with self._verrou:
            return self._sessions.get(session, ())


# ── La session courante, portée par le contexte de l'appel ──────────────

_courante: contextvars.ContextVar[tuple[RegistreEtiquettes, str] | None] = (
    contextvars.ContextVar("hermes_etiquettes_session", default=None))


@contextmanager
def dans_la_session(registre: RegistreEtiquettes, session: str) -> Iterator[None]:
    jeton = _courante.set((registre, session))
    try:
        yield
    finally:
        _courante.reset(jeton)


def session_courante() -> str | None:
    courante = _courante.get()
    return courante[1] if courante else None


def etiquettes_courantes() -> tuple[Etiquette, ...]:
    courante = _courante.get()
    if courante is None:
        return ()
    registre, session = courante
    return registre.de(session)


# ── Classer un résultat : les classificateurs existants, rien de neuf ───


def classer_resultat(outil: str, arguments: Mapping[str, Any] | None,
                     texte: str) -> list[Etiquette]:
    """Les étiquettes qu'un résultat d'outil pose sur la session."""
    from backend.security.pare_feu import Sensibilite, examiner_le_texte
    from config.hooks.fichiers_sensibles import motif_sensible

    trouvees: list[Etiquette] = []
    if outil in LECTURES_DE_FICHIER:
        motif = motif_sensible(str((arguments or {}).get("path") or ""))
        if motif is not None:
            trouvees.append(Etiquette(motif=f"fichier sensible : {motif}", outil=outil))
    if texte:
        _, constats = examiner_le_texte(outil, texte[:MAX_CARACTERES])
        if any(c.sensibilite is Sensibilite.SECRET for c in constats):
            trouvees.append(Etiquette(motif="identifiant reconnu", outil=outil))
    return trouvees


def etiqueter(registre: RegistreEtiquettes, session: str, outil: str,
              arguments: Mapping[str, Any] | None, texte: str) -> list[Etiquette]:
    """Classe, pose, et signale ce qui est nouveau. Ne lève jamais : une
    panne du classement ne doit pas transformer un résultat d'outil
    valide en erreur — elle laisse la session non étiquetée, et le dit
    au journal."""
    try:
        nouvelles = registre.poser(session, classer_resultat(outil, arguments, texte))
    except Exception:  # pragma: no cover - défensif
        logger.warning("étiquetage impossible pour %s", outil, exc_info=True)
        return []
    for e in nouvelles:
        _publier(ETIQUETTES_EVENTS["posee"], {"session": session, **e.en_clair()})
    return nouvelles


# ── Gouverner une sortie ────────────────────────────────────────────────


def decrire(etiquettes: Iterable[Etiquette]) -> str:
    return "; ".join(str(e) for e in etiquettes)


def gouverner_sortie(sortie: str, *, cible: str | None = None,
                     discriminants: Iterable[tuple[str, str]] = (),
                     aegis=None) -> Any:
    """La décision Aegis pour une sortie depuis la session courante, ou
    `None` quand rien n'est à retenir (hors session, ou session propre).

    L'approbation est liée à la sortie, sa cible, la session et les
    étiquettes présentes : un accord pour pousser `feature/x` depuis cette
    session ne couvre ni un autre remote, ni une autre session, ni une
    étiquette apparue après que l'opérateur a regardé.
    """
    session = session_courante()
    etiquettes = etiquettes_courantes()
    if session is None or not etiquettes:
        return None
    from backend.security.aegis_engine import ActionRequest, Verdict

    if aegis is None:
        from backend.core.agent_registry import get_agent_registry

        aegis = get_agent_registry().get("aegis")
    raison_etiquettes = decrire(etiquettes)
    decision = aegis.evaluate(ActionRequest(
        action_type=ACTION_SORTIE,
        description=(f"{sortie} depuis une session MCP qui a lu une donnée "
                     f"sensible : {raison_etiquettes}"),
        target_path=cible,
        requesting_agent="hermes_agent",
        discriminants=(("sortie", sortie), ("session", session),
                       ("etiquettes", raison_etiquettes), *discriminants),
    ))
    if decision.verdict is Verdict.ALLOW:
        # L'accord consommé est déjà tracé par `approvals` : pas de signal.
        return decision
    signaler_sortie_retenue(sortie, session=session, etiquettes=etiquettes,
                            verdict=decision.verdict.value)
    return decision


def refus_cloud() -> str | None:
    """Pour le goulet OpenRouter : la raison de ne pas envoyer, ou
    `None`. Pas d'Aegis ici — voir la docstring du module."""
    session = session_courante()
    etiquettes = etiquettes_courantes()
    if session is None or not etiquettes:
        return None
    signaler_sortie_retenue("openrouter", session=session, etiquettes=etiquettes,
                            verdict="repli_local")
    return (f"session étiquetée sensible ({decrire(etiquettes)}) : aucun envoi "
            "vers un tiers depuis cette session")


def signaler_sortie_retenue(sortie: str, *, session: str,
                            etiquettes: Iterable[Etiquette], verdict: str) -> None:
    """Événement et audit. Ne lève jamais : la trace d'une retenue ne
    doit pas la transformer en erreur d'un autre type."""
    etiquettes = tuple(etiquettes)
    _publier(ETIQUETTES_EVENTS["sortie_retenue"], {
        "session": session, "sortie": sortie, "verdict": verdict,
        "etiquettes": [e.en_clair() for e in etiquettes],
    })
    try:
        from backend.core import audit_log

        with audit_log.open_session() as s:
            audit_log.record(s, audit_log.AuditEntry(
                agent="hermes_agent", session_id=session, result="taint_egress_held",
                request=f"mcp:{sortie}", validation_requested=verdict != "repli_local",
                error=f"{sortie} retenu ({verdict}) : {decrire(etiquettes)}",
                steps_executed=[f"etiquette:{e.motif}@{e.outil}" for e in etiquettes],
            ))
    except Exception:  # pragma: no cover
        logger.warning("sortie retenue non auditée", exc_info=True)


def _publier(topic: str, charge: dict) -> None:
    try:
        from backend.core.event_hub import get_event_hub

        get_event_hub().publish(topic, charge)
    except Exception:  # pragma: no cover - la trace ne casse pas l'appel
        logger.warning("%s non publié", topic, exc_info=True)


__all__ = ["ACTION_SORTIE", "ETIQUETTES_EVENTS", "Etiquette", "RegistreEtiquettes",
           "classer_resultat", "dans_la_session", "etiqueter", "etiquettes_courantes",
           "gouverner_sortie", "refus_cloud", "session_courante"]
