"""Une session d'agent par mission, pas une par tâche (HOS-138).

`hermes_agent_cli.py` ouvre et jette un processus **à chaque appel**. Une
mission de vingt tâches, c'est vingt agents qui ne se sont jamais rencontrés.
Ce module tient une session ACP ouverte pour toute la durée d'une mission, et
c'est ce qui rend enfin atteignables les fonctions que l'agent possède déjà :
compression de contexte, revue de fond après chaque tour, curator, mémoire.

## Ce que ce module ne fait pas

Il ne raisonne pas, ne choisit pas d'outils, ne décompose rien. Il tient une
porte ouverte et note qui est passé. Tout ce qui ressemblerait à une seconde
boucle agentique appartient à Hermes Agent — c'est la règle qui prime, et
elle a déjà été violée une fois (voir
`backend/tests/test_hermes_agent_is_the_brain.py`).

## Le contexte n'est pas envoyé deux fois

Le mode jetable reconstruit tout l'historique à chaque appel, parce qu'il
parle à un processus amnésique. Ici l'agent tient son propre historique :
lui renvoyer l'historique complet le compterait deux fois et gaspillerait la
fenêtre qu'on cherche justement à ménager. Le premier tour porte donc le
contexte de mission, les suivants ne portent que ce qui est nouveau.

Mesuré le 2026-08-21 : code mémorisé au tour 1 restitué au tour 3, fichier
écrit et relu **sur le disque**. Sur huit tours, l'agent déclare 22,3 % de
sa fenêtre consommée — une mission longue a donc de la marge, et la
compression prend le relais au-delà de 75 %.

## Pourquoi un plafond

Chaque session est un processus Python complet — 56 plugins découverts au
démarrage — et toutes tapent le même Ollama, sur 16 Go de VRAM. Sans
plafond, une rafale de missions ouvrirait autant d'agents que de missions.
Le plafond ne dégrade rien : au-delà, l'appelant retombe sur le mode
jetable, en le disant.
"""
from __future__ import annotations

import logging
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Any, Optional

from backend.core.verrou_partage import VerrouPartage
from backend.ral.adapters.hermes_agent_acp import (
    DELAI_TOUR_S,
    HermesAgentACP,
    Tour,
)

logger = logging.getLogger("hermes_os.ral.sessions")

#: Au-delà, on retombe sur le mode jetable plutôt que d'ouvrir un processus
#: de plus.
#:
#: Le chiffre valait 4 et était posé au jugé — le commentaire d'origine le
#: disait : « un garde-fou, pas une mesure ». Mesuré depuis, six sessions
#: ouvertes simultanément sur cette machine :
#:
#:     220 Mio par session (219,2 à 220,2 — remarquablement stable)
#:     1 318 Mio au total pour six
#:     latence d'un tour : 20,7 s pour les deux premières,
#:                         24,7 s pour les deux dernières (+19 %)
#:
#: La RAM n'est donc pas la contrainte, et la contention reste modeste.
#: **La vraie limite est ailleurs** : toutes ces sessions parlent au même
#: Ollama, qui ne tient qu'un modèle à la fois
#: (`OLLAMA_MAX_LOADED_MODELS=1`). Six missions réclamant six modèles
#: différents feraient s'évincer les poids en boucle — un coût qui ne se
#: voit pas dans les chiffres ci-dessus, parce qu'elles employaient toutes
#: le même modèle.
#:
#: D'où six et non davantage : la mesure autorise plus, l'éviction non.
PLAFOND_SESSIONS = 6

#: Combien de tours consecutifs sans aboutir avant de cesser de refaire la
#: meme experience.
#:
#: Mesure du 2026-08-23, campagne Projet360 §7. Le budget d'un tour etait a
#: 3600 s et Qwen3.8-27B, sur une boucle agentique a contexte long, ne rend
#: pas la main dedans. Le journal montre quatre tours a la seconde pres :
#:
#:     03:47:59  harnais : tour non abouti (stop='')
#:     04:47:59  harnais : tour non abouti (stop='')
#:     05:47:59  harnais : tour non abouti (stop='')
#:     06:47:59  harnais : tour non abouti (stop='')
#:
#: Quatre heures — 59 % de la nuit — pour zero livrable, a rejouer une
#: experience dont le resultat etait connu des la deuxieme. Le defaut n'est
#: pas la lenteur du modele : c'est que personne ne comptait les repetitions.
#:
#: Deux, et pas un : un premier tour perdu peut etre une coupure reseau
#: (l'agent a bien vu des `APIConnectionError` cette nuit-la). Un second, sur
#: la meme session et le meme modele, est une reproduction.
PLAFOND_TOURS_PERDUS = 2

#: Une mission qui ne s'est pas manifestée depuis une demi-heure a
#: probablement échoué sans le dire. Sans cette purge, son processus agent
#: survivrait au serveur qui l'a lancé.
TTL_INACTIVITE_S = 1800.0

#: Une conversation quittée rend son agent plus tôt (~400 Mio, plus ses serveurs d'outils) : la session se reprend depuis
#: le disque au message suivant. Ouverte d'avance et jamais servie, plus tôt encore.
TTL_CONVERSATION_S = 900.0
TTL_PREPAREE_S = 300.0

#: Avant une tâche, compresser la session quand sa dernière requête pèse
#: plus que cette part de la fenêtre du **prochain** modèle — le seuil même
#: de l'agent (`compression.threshold` 0.5). L'agent compresse seul en
#: cours de tour, mais pas au premier appel d'un tour (estimation jugée
#: bruitée, compression différée au comptage réel) : c'est précisément là
#: que la session « site vitrine » du 2026-10-07 a débordé, en passant
#: d'ornith (196 608) au 27B (65 536) avec 44 000 jetons d'historique.
#:
#: Relevé à 0,7 après le run 8 du même jour : à 0,5, la compression partait
#: à ~39 000 jetons et rendait **plus** qu'elle ne recevait (~29 700 →
#: ~36 400, 315 s), l'agent reconstruisant au passage un prompt système
#: deux fois plus long (21 815 → 43 632 caractères). Le socle — prompt
#: système, schémas d'outils — ne se compresse pas ; sous 70 % d'une
#: fenêtre de 64k il reste ~19 000 jetons pour travailler. Le cas qui a
#: débordé (49 789 / 65 536, 76 %) reste couvert.
SEUIL_COMPRESSION = 0.7
DELAI_COMPRESSION_S = 600.0
#: Une note de progression du modèle au plus toutes les N secondes.
PERIODE_PROGRESSION_S = 30.0


def cle_de_session(runtime_ctx: dict) -> str:
    """Sur quoi la continuité doit porter : le projet, sinon la mission.

    Une mission par section, c'est une session par section — et la section 4
    ignore alors tout de ce qu'a fait la section 3. Or c'est exactement le
    cas d'usage : `derouler_cahier.py` lance les 26 sections d'un cahier
    comme autant d'objectifs successifs **sur le même dossier**, donc sur le
    même Project. Grouper par projet donne la continuité à toute la campagne.

    Deux missions concurrentes sur un même projet partagent alors leur
    session. Ce n'est pas un accident : leurs tours restent sérialisés par
    le verrou de session, et travailler sur le même workspace en sachant ce
    que l'autre y a fait vaut mieux que l'ignorer. La fenêtre se remplit
    plus vite, et c'est la compression de l'agent qui prend le relais — la
    raison même pour laquelle elle a été rendue atteignable.

    Sans projet, on retombe sur la mission : une mission isolée n'a rien à
    partager avec personne.

    **Portée explicite** (Software Factory, 2026-10-16) : une mission qui
    déclare `portee_session` (métadonnée de mission) l'emporte sur le projet.
    Deux travaux indépendants de la Factory sur un même projet ne partagent
    pas l'historique de l'agent, et ses relecteurs ne lisent pas la session
    du constructeur — la continuité entre eux passe par l'état persisté et le
    contexte préparé, pas par une conversation commune. Les campagnes et
    cahiers, qui ne la posent pas, gardent la session de projet.
    """
    portee = str(runtime_ctx.get("portee_session") or "").strip()
    if portee:
        return f"travail:{portee}"
    projet = str(runtime_ctx.get("project_id") or "").strip()
    if projet:
        return f"projet:{projet}"
    mission = str(runtime_ctx.get("mission_id") or "").strip()
    return f"mission:{mission}" if mission else ""


def porte_sur_une_mission_seule(cle: str) -> bool:
    """La clé est-elle propre à une seule mission ?

    Décide qui a le droit de fermer la session à la fin d'une mission. Une
    session de projet survit à la mission qui l'a ouverte — la fermer
    reviendrait à jeter le contexte juste avant la section suivante, soit
    précisément l'amnésie qu'on corrige.
    """
    return cle.startswith("mission:")


def _role_de_la_cle(cle: str) -> str:
    """Le rôle d'une clé de session `travail:<id>:<RÔLE>[:<tâche>]` — le troisième segment. Une session par tâche d'un
    plan ajoute un segment : lire le dernier prenait l'identifiant de tâche pour le rôle, et la session perdait ses
    outils refusés et ses suites retirées sans un message."""
    segments = cle.split(":")
    role = segments[2] if len(segments) >= 3 else ""
    # La session partagée du cadrage (`orchestrateur.CADRAGE`) porte les droits de ses rôles, tous trois en lecture. Sans cela, elle
    # n'en avait aucun : le rédacteur de spec a écrit `SPEC.md` et le travail s'est bloqué (m2, 2026-11-06).
    return "SPEC_WRITER" if role == "CADRAGE" else role


def _outils_refuses(cle: str) -> tuple[str, ...]:
    """Les outils qu'une session de rôle de la Factory ne doit pas pouvoir appeler.

    La portée est `travail:<id>:<RÔLE>` (`factory/orchestrateur._portee`). La
    réparation reprend la session du constructeur, qui écrit. Tout doute — clé
    d'une autre forme, rôle inconnu, registre illisible — n'impose rien : la
    session reste comme avant. Le mode Plan du chat n'est pas un rôle : il refuse les
    écritures, le dossier passe en lecture seule (`HERMES_OS_WORKSPACE_LECTURE_SEULE`)."""
    from backend.conversation.harnais import SUFFIXE_AUDIT, SUFFIXE_PLAN

    if cle.endswith((SUFFIXE_PLAN, SUFFIXE_AUDIT)):
        from backend.factory.roles import OUTILS_D_ECRITURE

        return (*OUTILS_D_ECRITURE, "delegate_task")
    if not cle.startswith("travail:"):
        return ()
    try:
        from backend.factory.roles import registre

        role = registre().roles.get(_role_de_la_cle(cle))
        return role.outils_refuses if role is not None else ()
    except Exception:  # noqa: BLE001
        return ()


def _sans_memoire(cle: str) -> bool:
    """Un rôle de la Factory ne lit pas la mémoire de l'opérateur ; une tâche Jarvis, si (même portée que `_outils_refuses`)."""
    from backend.conversation.ephemere import PREFIXE as EPHEMERE

    if EPHEMERE in cle:
        return True  # ni lue ni nourrie : un souvenir retenu survivrait à la conversation
    if not cle.startswith("travail:"):
        return False
    try:
        from backend.factory.roles import registre

        role = registre().roles.get(_role_de_la_cle(cle))
        return role is not None and role.declenchement != "jarvis"
    except Exception:  # noqa: BLE001
        return False


def _toolsets_desactives(cle: str, workspace: str = "") -> tuple[str, ...]:
    """Les suites d'outils retirées de la requête d'un rôle de la Factory (même portée que `_outils_refuses`).

    Le cadrage d'un projet neuf perd aussi la lecture (`Role.toolsets_pour`). La session du cadrage est ouverte une
    fois pour ses trois rôles, qui la partagent : le disque est lu à l'ouverture, quand aucun n'a encore rien rendu."""
    if not cle.startswith("travail:"):
        return ()
    try:
        from backend.factory.roles import ROLES_DE_CADRAGE, registre

        role = registre().roles.get(_role_de_la_cle(cle))
        if role is None:
            return ()
        neuf = False
        if workspace and role.id in ROLES_DE_CADRAGE:
            from backend.factory.orchestrateur import projet_neuf

            neuf = projet_neuf(workspace)
        return role.toolsets_pour(projet_neuf=neuf)
    except Exception:  # noqa: BLE001
        return ()


def portee_de_mission(mission_id: str) -> str:
    """La portée de session déclarée par une mission, ou `""`.

    Lue dans `Mission.metadata["portee_session"]` du registre des missions.
    Ne lève jamais : une mission introuvable garde le comportement d'avant."""
    if not mission_id:
        return ""
    try:
        from backend.mission import routes as mission_routes

        mission = mission_routes.get_mission_by_id(mission_id)
        return str((getattr(mission, "metadata", None) or {}).get("portee_session") or "")
    except Exception:  # pragma: no cover - registre absent hors backend
        return ""


@dataclass
class _Entree:
    client: HermesAgentACP
    workspace: str
    tours: int = 0
    derniere_activite: float = 0.0
    #: Tours en cours : une session qui sert un tour n'est jamais évincée.
    en_tour: int = 0
    #: Empreintes des objectifs de mission que cette session a déjà reçus en
    #: entier. Une session neuve — ou rouverte — repart vide : elle les
    #: recevra de nouveau, jamais un simple rappel de ce qu'elle n'a pas vu.
    objectifs: set = field(default_factory=set)
    #: Pression estimée juste avant un `/compress`, en attente d'être
    #: confrontée à celle du tour suivant (`_mesurer_compression`).
    compression_avant: int = 0
    #: Une compression dont l'effet n'a pas été constaté : au prochain
    #: dépassement, la session repart à neuf au lieu de recompresser.
    compression_inefficace: bool = False
    #: Ouverte sans rien reprendre : tant qu'elle n'a pas servi, l'agent n'en garde rien sur son disque.
    neuve: bool = False


class SessionsDeMission:
    """Le registre. Une clé de mission, une session vivante."""

    def __init__(self, *, plafond: int = PLAFOND_SESSIONS,
                 ttl_s: float = TTL_INACTIVITE_S,
                 fabrique: Any = None, horloge: Any = None) -> None:
        self._entrees: dict[str, _Entree] = {}
        # Indexe par cle de travail, pas par session :
        # voir `noter` pour la mesure qui l'a impose.
        self._tours_perdus: dict[str, int] = {}
        # Cles dont la session doit repartir neuve au prochain tour.
        self._a_renouveler: set[str] = set()
        # Cles dont le processus doit etre relance -- session reprise --
        # au prochain tour (§9.4 : une cle d'API a change).
        self._a_recharger: set[str] = set()
        self._plafond = plafond
        self._ttl = ttl_s
        # Injectable pour que les tests n'aient pas à lancer un agent réel.
        self._fabrique = fabrique or (lambda: HermesAgentACP())
        # Injectable aussi : `time.monotonic` a une résolution d'environ
        # 15 ms sous Windows. Un test qui dormait 10 ms pour provoquer une
        # purge passait seul et échouait dans la suite complète — il
        # mesurait le tick du système, pas la règle d'expiration.
        self._horloge = horloge or time.monotonic
        # Le Dialogue, les travaux et leur clôture vivent dans trois boucles : `asyncio.Lock` n'en réveille qu'une (`verrou_partage`).
        self._verrou = VerrouPartage()
        # Les identifiants de session **survivent a la fermeture de la
        # session**, pas au redemarrage du backend : ce dictionnaire vit en
        # memoire, et une instance neuve le trouve vide (mesure G-29). Ce
        # qu'il apporte reste reel — l'agent persiste ses sessions sur
        # disque, donc garder l'identifiant permet de reprendre le contexte
        # apres un processus d'agent mort, et sans cela un agent qui meurt a
        # la section 18 d'un cahier emporte toute la campagne.
        #
        # La correction porte sur une phrase qui affirmait aussi la survie
        # « apres un redemarrage du backend ». Elle etait fausse, et G-29
        # est alle chercher ici une clef de jointure Run <-> Skill : batir
        # dessus aurait pris une table volatile pour une trace durable.
        self._identifiants: dict[str, str] = {}
        self._condamnes: deque[str] = deque(maxlen=64)

    # -- interrogation ------------------------------------------------

    def sessions_ouvertes(self) -> int:
        return len(self._entrees)

    def connait(self, cle: str) -> bool:
        return cle in self._entrees

    def objectif_transmis(self, cle: str, empreinte: str) -> bool:
        entree = self._entrees.get(cle)
        return bool(entree and empreinte in entree.objectifs)

    def noter_objectif(self, cle: str, empreinte: str) -> None:
        entree = self._entrees.get(cle)
        if entree is not None:
            entree.objectifs.add(empreinte)

    def tours_de(self, cle: str) -> int:
        entree = self._entrees.get(cle)
        return entree.tours if entree else 0

    def commandes_de(self, cle: str) -> list[dict]:
        """Les slash commands annoncees par la session de cette cle, `[]`
        si aucune session n'est ouverte — jamais une erreur (HOS-138 bis) :
        pas de session ouverte veut dire pas de menu a montrer, pas un
        echec a signaler."""
        entree = self._entrees.get(cle)
        return entree.client.commandes() if entree else []

    def identifiant_de(self, cle: str) -> str:
        """L'identifiant de session d'agent tenu pour cette clé, `""` sinon.

        Survit à la fermeture (reprise), pas au redémarrage du backend :
        c'est ce qui permet à l'appelant de savoir si l'agent a déjà vu un
        échange — même identifiant, même historique côté agent.
        """
        return self._identifiants.get(cle, "")

    def tours_perdus_de(self, cle: str) -> int:
        """Combien de tours consecutifs cette cle vient de perdre.

        Lu par l'executeur avant d'engager un tour : une clé qui a deja
        perdu `PLAFOND_TOURS_PERDUS` tours ne merite pas qu'on lui confie le
        meme budget avec le meme modele une fois de plus.
        """
        return self._tours_perdus.get(cle, 0)

    async def sessions_actives(self) -> list[dict[str, Any]]:
        """Snapshot public, minimal et cohérent des sessions ACP vivantes.

        Le verrou protège le snapshot contre les ouvertures/fermetures
        concurrentes et la purge intervient avant la lecture. Aucun objet
        mutable du registre ne franchit cette frontière : seulement la clé
        de travail et des métriques opérateur.
        """
        async with self._verrou:
            await self._purger()
            maintenant = self._horloge()
            return [
                {
                    "cle": cle,
                    "tours": entree.tours,
                    "inactivite_s": max(
                        0.0, maintenant - entree.derniere_activite
                    ),
                }
                for cle, entree in self._entrees.items()
            ]

    async def interrompre(self, cle: str) -> bool:
        """Demande au tour vivant de cette cle de s'arreter (G-24).

        Rend `True` quand une session vivante existait et que l'ordre lui a
        ete emis — **pas** que le tour s'est arrete. La distinction compte :
        `session/cancel` est une notification sans reponse, et l'agent rend
        silencieusement pour une session qu'il ne connait plus.

        Sans session vivante, rend `False` plutot que de laisser croire a
        une interruption : c'est le faux controle que G-23 a mesure sur le
        Gateway, et il n'a pas a renaitre ici.
        """
        entree = self._entrees.get(cle)
        if entree is None:
            return False
        return await entree.client.annuler()

    async def orienter(self, cle: str, texte: str) -> bool:
        """Glisse une consigne dans le tour vivant de cette clé (`HermesAgentACP.orienter`). Faux : aucun tour en vol."""
        entree = self._entrees.get(cle)
        return False if entree is None else bool(await entree.client.orienter(texte))

    def noter(self, cle: str, abouti: bool) -> int:
        """Enregistrer l'issue d'un tour, et rendre le compte des echecs.

        Le registre ne peut pas la deduire seul : `tour()` rend un `Tour`
        non abouti sans lever, exactement comme il rend un tour normal. La
        difference est dans le champ `abouti`, que seul l'appelant regarde.

        ## Pourquoi ce compte ne vit pas dans `_Entree`

        Il y a vecu, une demi-journee, et c'etait faux. Mesure sur la
        campagne du 2026-08-23 :

            harnais : tour non abouti sur projet:6ac40a63 [0 d'affilee]

        Zero apres une perte : l'entree avait deja disparu. Les sessions
        sont fermees et rouvertes en permanence — a la fin de chaque noeud
        de mission (`graph_executor`, en tache detachee), et chaque fois
        que le processus de l'agent meurt. Un compteur porte par l'entree
        se remet donc a zero entre deux tentatives.

        **Et c'est exactement le cas qu'il devait attraper** : les quatre
        tours perdus de §7 la nuit precedente ont chacun eu une session
        neuve. La regle n'aurait pas joue une seule fois.

        Le compte est donc indexe par la **cle**, qui designe le travail —
        un projet, une mission — et non la session qui l'a servi. C'est le
        meme choix que les identifiants de session, conserves a la
        fermeture pour la meme raison : ce qui dure est le travail, pas le
        processus.
        """
        if not cle:
            return 0
        perdus = 0 if abouti else self._tours_perdus.get(cle, 0) + 1
        if abouti:
            self._tours_perdus.pop(cle, None)
        else:
            self._tours_perdus[cle] = perdus
        return perdus

    # -- cycle de vie -------------------------------------------------

    def _evincable(self) -> Optional[str]:
        """La session de conversation à fermer pour faire place, s'il y en a.

        Depuis le 2026-10-01, une conversation sans projet a sa propre
        session (`conversation:{id}`). Sans éviction, six conversations
        ouvertes dans la demi-heure rempliraient le plafond et renverraient
        les missions au mode jetable. On ferme donc la moins récemment
        active — jamais une mission ni un projet, jamais une session en plein
        tour. Rien n'est perdu : l'identifiant est gardé, et l'agent reprend
        la session depuis son disque (`session/resume`) au tour suivant.

        Les sessions `travail:*` (Factory) inactives cèdent aussi, après les
        conversations : banc du 2026-10-31, six sessions de travaux annulés ou
        bloqués tenaient le plafond, le SPEC_WRITER d'un travail neuf était
        écarté du harnais et classé « bloque ressource ».
        """
        for prefixe in ("conversation:", "travail:"):
            candidates = [(e.derniere_activite, c) for c, e in self._entrees.items()
                          if c.startswith(prefixe) and e.en_tour == 0]
            if candidates:
                return min(candidates)[1]
        return None

    def _delai_de(self, cle: str, entree: _Entree) -> float:
        if not cle.startswith("conversation:"):
            return self._ttl
        return min(self._ttl, TTL_CONVERSATION_S if entree.tours else TTL_PREPAREE_S)

    async def balayer(self) -> int:
        """La purge, sans attendre qu'une autre session s'ouvre : la dernière conversation du soir gardait son agent
        toute la nuit. Rend le nombre de sessions fermées."""
        async with self._verrou:
            avant = len(self._entrees)
            await self._purger()
            return avant - len(self._entrees)

    async def _purger(self) -> None:
        """Ferme ce qui ne s'est pas manifesté depuis son délai, jamais une session en plein tour : un tour peut durer
        plus que le délai."""
        maintenant = self._horloge()
        expirees = [cle for cle, e in self._entrees.items()
                    if not e.en_tour and maintenant - e.derniere_activite > self._delai_de(cle, e)]
        for cle in expirees:
            logger.info("session de mission %s purgée (inactive)", cle)
            await self._fermer_sans_verrou(cle)

    async def _fermer_sans_verrou(self, cle: str) -> None:
        entree = self._entrees.pop(cle, None)
        if entree is None:
            return
        if entree.neuve and not entree.tours and not entree.en_tour:
            # Ouverte d'avance, jamais servie : l'agent n'enregistre pas une session vide. Reprise ensuite par son identifiant, elle répondait
            # « refusal » à chaque question : cinq minutes avant la première suffisaient à rendre une conversation muette (2026-12-28).
            self._identifiants.pop(cle, None)
        try:
            await entree.client.fermer()
        except Exception:  # noqa: BLE001 - une fermeture ne casse rien
            logger.debug("fermeture de la session %s", cle, exc_info=True)

    def a_repartir_a_neuf(self, cle: str) -> None:
        """Demander une session neuve au prochain tour.

        Poser une intention plutot que fermer tout de suite : la decision
        est prise dans du code synchrone (`_apres_des_tours_perdus`) et la
        fermeture est asynchrone. Les melanger obligerait l'un des deux a
        changer de nature pour une raison qui ne lui appartient pas.
        """
        if cle:
            self._a_renouveler.add(cle)

    def doit_repartir_a_neuf(self, cle: str) -> bool:
        """La demande a-t-elle ete posee ? La consommer en le disant.

        Consommee et non lue : sans cela, la meme demande relancerait une
        session neuve a chaque tour suivant, et la continuite ne
        reviendrait jamais — le defaut que HOS-165 avait justement produit.
        """
        pose = cle in self._a_renouveler
        self._a_renouveler.discard(cle)
        return pose

    async def repartir_a_neuf(self, cle: str) -> None:
        """Fermer la session **et oublier son identifiant**.

        `fermer` seul ne suffit pas : les identifiants survivent
        deliberement a la fermeture, pour qu'un agent mort en pleine
        campagne reprenne son contexte au lieu de tout perdre. C'est le bon
        comportement dans le cas general, et exactement le mauvais ici — la
        reouverture ferait `session/resume` sur la meme session saturee.

        Ce que cette methode fait donc en plus : elle retire l'identifiant,
        pour que la prochaine ouverture soit une session **neuve**.
        """
        async with self._verrou:
            await self._fermer_sans_verrou(cle)
            self._identifiants.pop(cle, None)
        self._tours_perdus.pop(cle, None)
        self._a_renouveler.discard(cle)
        logger.info("session %s repartie a neuf (contexte sature)", cle)

    def recharger_au_prochain_tour(self) -> None:
        """Une clé d'API a changé (§9.4) : chaque processus d'agent ouvert
        sera relancé à son prochain tour, **en reprenant sa session**.

        L'agent lit `~/.hermes/.env` au démarrage de son processus, jamais
        après. Sans ceci, une clé saisie dans l'interface restait sans effet
        sur toute conversation déjà ouverte — jusqu'à la purge d'inactivité,
        une demi-heure plus tard — et une clé retirée restait en service.
        Au prochain tour plutôt que tout de suite : une session en plein
        tour ne se coupe pas sous l'opérateur.
        """
        self._a_recharger.update(self._entrees)

    async def fermer(self, cle: str) -> None:
        """À appeler quand une mission se termine, quelle qu'en soit l'issue."""
        async with self._verrou:
            await self._fermer_sans_verrou(cle)

    async def fermer_prefixe(self, prefixe: str) -> None:
        """Ferme toute session dont la clé commence par `prefixe` (les sessions par tâche d'un travail)."""
        async with self._verrou:
            for cle in [c for c in self._entrees if c.startswith(prefixe)]:
                await self._fermer_sans_verrou(cle)

    async def fermer_projet(self, project_id: str) -> None:
        """Fin de campagne : libère la session qui traversait les missions.

        Une session de projet ne se ferme pas à la fin d'une mission — c'est
        tout son intérêt. Sans ce point de sortie, elle attendrait la purge
        d'inactivité, soit une demi-heure de processus retenu après le
        dernier travail utile.
        """
        await self.fermer(f"projet:{project_id}")

    async def fermer_tout(self) -> None:
        async with self._verrou:
            for cle in list(self._entrees):
                await self._fermer_sans_verrou(cle)

    def condamner(self, prefixe: str) -> None:
        """Plus aucune session sous ce préfixe : le travail est annulé.

        Ouvrir une session prend une minute. Annulé pendant ce temps, un travail n'a rien à interrompre ni à fermer, et
        sa session s'ouvrait ensuite pour de bon : un agent vivant, sans personne pour le lire (2026-11-05)."""
        self._condamnes.append(prefixe)

    def _condamnee(self, cle: str) -> bool:
        return any(cle.startswith(p) for p in self._condamnes)

    async def _ouvrir(self, cle: str, workspace: str) -> _Entree:
        """Ouvre — ou **reprend** — la session de cette clé."""
        if self._condamnee(cle):
            raise RuntimeError(f"session {cle} : travail annulé")
        client = self._fabrique()
        # Toute inférence de la session passe par le relais de Hermes OS
        # (`backend/runtime/relais_agent.py`) : réglage de raisonnement du
        # tour, et bail pour ce que l'agent lance hors de tout tour.
        from backend.runtime import relais_agent

        client.point_d_acces = relais_agent.point_d_acces(cle)
        client.outils_refuses = _outils_refuses(cle)
        client.toolsets_desactives = _toolsets_desactives(cle, workspace)
        client.sans_memoire = _sans_memoire(cle)
        # Le coffre et le code de l'opérateur se lisent depuis le chat, jamais depuis un modèle en ligne : ce qu'il
        # lirait partirait chez le fournisseur.
        from backend.ral.cloud_par_agent import SUFFIXE_SESSION

        client.lecture_operateur = cle.startswith("conversation:") and SUFFIXE_SESSION not in cle
        client.chat = cle.startswith("conversation:")
        session = await client.ouvrir(
            workspace, reprendre=self._identifiants.get(cle, ""))
        if self._condamnee(cle):
            await client.fermer()
            raise RuntimeError(f"session {cle} : travail annulé pendant l'ouverture")
        identifiant = getattr(session, "session_id", "") if session else ""
        if identifiant:
            session.cle = cle
            self._identifiants[cle] = identifiant
        reprise = bool(getattr(session, "reprise", False))
        logger.info("session %s %s sur %s", cle,
                    "reprise" if reprise else "ouverte", workspace)
        entree = _Entree(client=client, workspace=workspace, neuve=not reprise,
                         derniere_activite=self._horloge())
        self._entrees[cle] = entree
        return entree

    # -- usage --------------------------------------------------------

    async def preparer(self, cle: str, workspace: str) -> str:
        """Ouvre d'avance la session d'une conversation affichée (`conversation/preparation.py`).

        Une seule session préparée sans avoir servi : parcourir dix conversations n'ouvre pas dix agents. Et jamais au
        prix d'une session qui travaille : au plafond, on renonce."""
        async with self._verrou:
            await self._purger()
            if cle in self._entrees:
                return "deja"
            for autre in [c for c, e in self._entrees.items()
                          if c.startswith("conversation:") and e.tours == 0 and e.en_tour == 0]:
                await self._fermer_sans_verrou(autre)
            if len(self._entrees) >= self._plafond:
                return "plafond"
            await self._ouvrir(cle, workspace)
            return "ouverte"

    async def disponible_pour(self, cle: str) -> tuple[bool, str]:
        """Peut-on servir cette mission par le harnais, et sinon pourquoi.

        Rendu comme un couple pour que l'appelant **dise** pourquoi il
        retombe sur le mode jetable. Un repli silencieux est ce qui a
        permis, des mois durant, à des missions de contourner l'agent sans
        que rien ne l'indique.
        """
        if not cle:
            return False, "aucun identifiant de mission : rien à faire durer"
        async with self._verrou:
            await self._purger()
            if cle in self._entrees:
                return True, ""
            # Une conversation inactive cède sa place à quiconque, mission
            # comprise : c'est pour les missions que l'éviction existe.
            if len(self._entrees) >= self._plafond and not self._evincable():
                return False, (f"{len(self._entrees)} sessions déjà ouvertes "
                               f"(plafond {self._plafond})")
        ok, raison = self._fabrique().disponible()
        return ok, raison

    async def tour(self, cle: str, workspace: str, texte: str, *,
                   amorce: str = "", modele: str = "",
                   delai: float = DELAI_TOUR_S,
                   au_fil_de_l_eau: Any = None,
                   reglage: Optional[dict] = None,
                   exiger_modele: bool = False) -> Tour:
        """Un tour dans la session de cette mission, ouverte au besoin.

        `amorce` n'est envoyée qu'au **premier** tour : c'est le contexte de
        mission, que l'agent conserve ensuite lui-même.

        `au_fil_de_l_eau(genre, fragment, outils)` reçoit chaque morceau au
        moment où il arrive. Une tâche de mission n'en a pas besoin ; une
        conversation si, où une minute d'attente muette ne se distingue pas
        d'une panne.

        `modele` est appliqué à la session quand il change. Sans cela, le
        routeur de Hermes OS choisirait un modèle par tâche que personne
        n'écouterait — et une session ouverte au premier modèle servirait
        toute la mission. Le contexte survit à la bascule : côté agent,
        `set_session_model` reconstruit l'agent sans toucher à l'historique.

        Le bail porté (missions) est posé sur le relais d'inférence le temps
        du tour : les requêtes de l'agent en relèvent. Le chat pose le sien,
        avec son réglage de raisonnement, avant d'appeler (`harnais.repondre`).
        """
        from backend.runtime import relais_agent
        from backend.runtime.execution_lease import bail_courant

        bail = bail_courant()
        async with self._verrou:
            await self._purger()
            entree = self._entrees.get(cle)
            if entree is not None and cle in self._a_recharger and not entree.en_tour:
                # Fermée sans oublier l'identifiant : `_ouvrir` reprend la
                # session dans un processus qui relit ses clés.
                logger.info("session %s relancée : clés d'API changées", cle)
                await self._fermer_sans_verrou(cle)
                entree = None
            if entree is None:
                # Une session encore en tour garde la demande pour le suivant.
                self._a_recharger.discard(cle)
            bascule_terminal = getattr(entree.client, "terminal_a_change", None) if entree else None
            if bascule_terminal is not None and not entree.en_tour and bascule_terminal() is True:
                # Sans quoi l'interrupteur du chat affirmerait un terminal que
                # la session ouverte n'a pas. L'identifiant reste : l'agent garde
                # son historique et reçoit de nouveau l'amorce, qui dit le vrai.
                logger.info("session %s relancée : terminal du projet changé", cle)
                await self._fermer_sans_verrou(cle)
                entree = None
            if entree is not None and entree.workspace != workspace:
                # Un workspace qui change en cours de mission n'est pas une
                # continuité : la session porterait des chemins qui ne
                # veulent plus rien dire.
                logger.info("session %s rouverte : le workspace a changé", cle)
                await self._fermer_sans_verrou(cle)
                entree = None
            if entree is None:
                if len(self._entrees) >= self._plafond:
                    evincee = self._evincable()
                    if evincee:
                        logger.info("session %s fermée pour faire place à %s "
                                    "(reprise possible)", evincee, cle)
                        await self._fermer_sans_verrou(evincee)
                if len(self._entrees) >= self._plafond:
                    raise RuntimeError(
                        f"plafond de {self._plafond} sessions atteint")
                entree = await self._ouvrir(cle, workspace)
            entree.en_tour += 1

        try:
            if modele:
                # Hors du verrou du registre : la bascule est un aller-retour
                # avec l'agent, et tenir le verrou pendant ce temps bloquerait
                # toutes les autres missions.
                bascule = await entree.client.choisir_modele(modele)
                if exiger_modele and bascule is False:
                    # §9.4 : un modèle cloud refusé par l'agent (clé
                    # invalide, modèle inconnu du fournisseur) ne dégrade
                    # pas en silence — la session servirait le tour sur son
                    # modèle d'ouverture, local, sous l'étiquette du cloud.
                    raise RuntimeError(f"l'agent a refusé le modèle {modele!r}")

            premier = entree.tours == 0
            if not premier and entree.compression_inefficace and self._au_dessus_du_seuil(cle, modele):
                # La compression précédente n'a pas fait redescendre la
                # pression : recompresser rejouerait le même échec. On repart
                # d'une session neuve, qui recevra de nouveau l'amorce de
                # mission ; la continuité vient alors du contexte préparé et
                # de l'état persisté, pas de l'historique (2026-10-16).
                logger.warning("session %s : compression inefficace — session neuve", cle)
                async with self._verrou:
                    entree.en_tour = max(0, entree.en_tour - 1)
                    await self._fermer_sans_verrou(cle)
                    entree = await self._ouvrir(cle, workspace)
                    entree.en_tour += 1
                _publier("agent.contexte.session_repartie", {
                    "session": cle, "modele": modele,
                    "raison": "compression précédente sans effet mesuré"})
                premier = True
            if not premier:
                await self._compresser_si_besoin(entree, cle, modele, bail, reglage)
            message = f"{amorce}\n\n{texte}" if (premier and amorce) else texte
            activite = (lambda: relais_agent.derniere_activite(cle))
            if au_fil_de_l_eau is None:
                au_fil_de_l_eau = _Progression()
            # G-32. Une etiquette par tour, quand un Run est lie ; `""` sinon, et
            # la requete part alors exactement comme avant — le chat et les taches
            # hors mission ne sont pas correles, et ne doivent pas l'etre par
            # defaut. Frappee UNE fois : la reprise ci-dessous rejoue le meme tour
            # logique, et lui donner une seconde etiquette ferait croire a deux.
            from backend.runs.correlation import etiquette_du_tour

            etiquette = etiquette_du_tour()
            try:
                with relais_agent.pendant_le_tour(cle, bail, reglage):
                    resultat = await entree.client.tour(
                        message, delai=delai, au_fil_de_l_eau=au_fil_de_l_eau,
                        turn_id=etiquette, activite=activite)
            except Exception as erreur:  # noqa: BLE001 - une seule reprise
                # Un processus d'agent mort en plein tour ne doit pas emporter la
                # campagne. L'agent persiste ses sessions : on rouvre, on reprend
                # l'identifiant, et on rejoue **le tour, une fois**.
                #
                # Une seule fois, et c'est delibere : reessayer en boucle sur une
                # panne persistante transformerait un echec lisible en attente
                # muette, ce qui a deja coute une seance entiere a ce projet.
                logger.warning("session %s perdue en plein tour (%s) — reprise",
                               cle, erreur)
                async with self._verrou:
                    await self._fermer_sans_verrou(cle)
                    entree = await self._ouvrir(cle, workspace)
                    entree.en_tour += 1
                with relais_agent.pendant_le_tour(cle, bail, reglage):
                    resultat = await entree.client.tour(
                        message, delai=delai, au_fil_de_l_eau=au_fil_de_l_eau,
                        turn_id=etiquette, activite=activite)
            if (getattr(resultat, "stop", "") == "refusal" and not (getattr(resultat, "texte", "") or "").strip()
                    and not getattr(resultat, "jetons_entree", 0)):
                # L'agent ne connaît plus cette session (son serveur ACP le dit ainsi, sans rien lancer) : une neuve, et le tour une seule fois.
                logger.warning("session %s inconnue de l'agent — session neuve", cle)
                async with self._verrou:
                    entree.en_tour = max(0, entree.en_tour - 1)
                    self._identifiants.pop(cle, None)
                    await self._fermer_sans_verrou(cle)
                    entree = await self._ouvrir(cle, workspace)
                    entree.en_tour += 1
                if modele:
                    await entree.client.choisir_modele(modele)
                with relais_agent.pendant_le_tour(cle, bail, reglage):
                    resultat = await entree.client.tour(
                        f"{amorce}\n\n{texte}" if amorce else texte, delai=delai,
                        au_fil_de_l_eau=au_fil_de_l_eau, turn_id=etiquette, activite=activite)
            entree.tours += 1
            entree.derniere_activite = self._horloge()
            if entree.compression_avant:
                self._mesurer_compression(entree, cle, modele)
            return resultat
        finally:
            entree.en_tour = max(0, entree.en_tour - 1)


    async def _compresser_si_besoin(self, entree: "_Entree", cle: str,
                                    modele: str, bail: Any,
                                    reglage: Optional[dict] = None) -> None:
        """Compression **native** de l'agent (`/compress`) avant la tâche,
        si l'historique ne tient pas confortablement dans la fenêtre du
        modèle qui va la servir.

        C'est l'agent qui résume, avec le modèle de la session — pas
        Hermes OS, et pas le petit modèle de `resume_fond`, mesuré à 24 %
        de rétention (`experiments/compression-session/`). Hermes OS ne
        fait que choisir le moment. Un échec ne bloque pas la tâche : elle
        part comme avant ; mais l'effet est **mesuré** au tour suivant, et
        une compression sans effet fait repartir la session à neuf au
        prochain dépassement (2026-10-16).
        """
        from backend.conversation.harnais import fenetre_de
        from backend.runtime import relais_agent

        pression = relais_agent.pression_estimee(cle)
        fenetre = fenetre_de(modele) if modele else 0
        if not pression or not fenetre or pression < SEUIL_COMPRESSION * fenetre:
            return
        logger.info("session %s : ~%d jetons pour une fenêtre de %d — compression "
                    "avant la tâche", cle, pression, fenetre)
        # Le début se publie AVANT l'appel : `/compress` dure jusqu'à
        # DELAI_COMPRESSION_S (600 s), et l'opérateur du Cockpit ne peut jouer
        # la compaction que pendant qu'elle a lieu. Publié seulement à
        # l'arrivée de la réponse, il ne pouvait plus la montrer qu'une fois
        # finie.
        _publier("agent.contexte.compression_demarree", {
            "session": cle, "modele": modele, "fenetre": fenetre,
            "pression_estimee": pression,
        })
        try:
            # Le réglage de la tâche, budget de réflexion compris : sans lui,
            # run 8 du 2026-10-07, le 27B a réfléchi plus de 7 000 jetons
            # pour résumer 12 700 caractères.
            with relais_agent.pendant_le_tour(cle, bail, reglage):
                tour = await entree.client.tour("/compress", delai=DELAI_COMPRESSION_S)
        except Exception as erreur:  # noqa: BLE001 - la tâche part quand même
            logger.warning("compression de %s impossible : %s", cle, erreur)
            tour = None
        texte = (getattr(tour, "texte", "") or getattr(tour, "erreur", "") or "").strip()
        annonce = bool(tour is not None and getattr(tour, "abouti", False)
                       and "compressed" in texte.lower())
        # L'annonce de l'agent n'est pas une preuve : l'effet se constate sur
        # la requête du tour suivant (`_mesurer_compression`). Sans annonce,
        # la compression est tenue pour inefficace d'emblée.
        entree.compression_avant = pression
        entree.compression_inefficace = not annonce
        _publier("agent.contexte.compresse", {
            "session": cle, "modele": modele, "fenetre": fenetre,
            "pression_estimee": pression, "resultat": texte[:500],
            "abouti": annonce, "verifie": False,
        })

    def _au_dessus_du_seuil(self, cle: str, modele: str) -> bool:
        from backend.conversation.harnais import fenetre_de
        from backend.runtime import relais_agent

        fenetre = fenetre_de(modele) if modele else 0
        pression = relais_agent.pression_estimee(cle)
        return bool(fenetre and pression and pression >= SEUIL_COMPRESSION * fenetre)

    def _mesurer_compression(self, entree: "_Entree", cle: str, modele: str) -> None:
        """Confronter la pression du tour qui a suivi `/compress` à celle
        d'avant. Estimations (relais, 3 caractères/jeton) des deux côtés :
        c'est leur écart qui compte, pas leur valeur absolue."""
        from backend.conversation.harnais import fenetre_de
        from backend.runtime import relais_agent

        avant, entree.compression_avant = entree.compression_avant, 0
        apres = relais_agent.pression_estimee(cle)
        fenetre = fenetre_de(modele) if modele else 0
        efficace = bool(apres and apres < avant and (not fenetre or apres < SEUIL_COMPRESSION * fenetre))
        entree.compression_inefficace = not efficace
        _publier("agent.contexte.compression_mesuree", {
            "session": cle, "modele": modele, "fenetre": fenetre, "avant_estime": avant,
            "apres_estime": apres, "efficace": efficace, "estimation": True})


def _publier(sujet: str, charge: dict) -> None:
    try:
        from backend.core.event_hub import get_event_hub
        from backend.runs.correlation import run_courant

        get_event_hub().publish(sujet, {**charge, "run_id": run_courant()})
    except Exception:  # noqa: BLE001 - une observation ne casse pas un tour
        logger.debug("%s non publié", sujet, exc_info=True)


class _Progression:
    """Ce que le modèle est en train de faire, pendant une tâche de mission.

    Le flux ACP porte déjà, fragment par fragment, la réflexion
    (`agent_thought_chunk`) et la réponse (`agent_message_chunk`) ; pour une
    mission, personne ne les lisait avant la fin du tour — quinze minutes
    de génération du 27B passaient pour un silence. Une note au plus toutes
    les `PERIODE_PROGRESSION_S` secondes, avec le volume produit et la fin
    du dernier fragment : assez pour voir que le modèle avance, et sur quoi.
    """

    def __init__(self) -> None:
        self.cumul = {"pensee": 0, "reponse": 0}
        self.queue = {"pensee": "", "reponse": ""}
        self.derniere = time.monotonic()

    def __call__(self, genre: str, fragment: str, outils: Any = None) -> None:
        if genre not in self.cumul or not fragment:
            return
        self.cumul[genre] += len(fragment)
        self.queue[genre] = (self.queue[genre] + fragment)[-240:]
        maintenant = time.monotonic()
        if maintenant - self.derniere < PERIODE_PROGRESSION_S:
            return
        self.derniere = maintenant
        _publier("agent.progression", {
            "genre": genre, "pensee_car": self.cumul["pensee"],
            "reponse_car": self.cumul["reponse"],
            "extrait": " ".join(self.queue[genre].split())[-200:],
        })


#: Un registre pour le processus. Les sessions sont des processus vivants :
#: en avoir deux jeux qui s'ignorent doublerait la consommation sans que
#: personne le voie.
_registre: Optional[SessionsDeMission] = None


async def balayer_les_sessions() -> int:
    """Le ménage périodique (`runtime/menage_memoire.py`) : sans registre, rien à fermer."""
    return await _registre.balayer() if _registre is not None else 0


def registre() -> SessionsDeMission:
    global _registre
    if _registre is None:
        _registre = SessionsDeMission()
    return _registre
