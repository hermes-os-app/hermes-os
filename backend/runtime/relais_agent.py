"""Le relais d'inférence de Hermes Agent : toute requête que l'agent adresse
à llama-server passe par Hermes OS.

Avant lui (mesuré le 2026-10-01), l'agent appelait llama-server en direct,
à l'adresse que lui donnait `CUSTOM_BASE_URL`. Deux conséquences :

- **Les réglages de raisonnement de l'opérateur ne l'atteignaient pas.**
  L'agent n'en connaît qu'un, par modèle, lu dans sa propre configuration
  à la construction de la session (`agent.reasoning_overrides`) ; ACP n'a
  aucune commande pour le changer par tour, et `session/set_config_option`
  range la valeur sans jamais la relire. Le Model Picker affichait donc des
  réglages que rien n'appliquait par Hermes Agent — le défaut du chat.
- **Ses requêtes hors tour échappaient aux baux.** Après chaque tour,
  l'agent génère un titre de session (jusqu'à trois appels par session) et
  lance une revue de mémoire/Skills (jusqu'à seize). Sur la journée du
  2026-10-01 : 38 générations de titre, dont 11 échouées sur « Loading
  model » — le serveur basculait sous elles —, et chacune pouvait aussi
  s'intercaler dans le tour d'un autre. §9.1 : aucune inférence sans bail.

Le relais ne raisonne pas à la place de l'agent : il ne touche ni aux
messages, ni aux outils, ni au modèle demandé. Il remplace les seuls champs
de raisonnement par ceux que le routeur de Hermes OS a décidés pour ce tour
— exactement ceux du chemin direct (`champs_de_raisonnement`) — et prend un
bail pour ce qui arrive hors de tout tour. Sans réglage posé (les
missions), la requête passe telle quelle.

**Pourquoi un jeton par session dans l'URL** : l'agent ne doit pas recevoir
le jeton d'API de Hermes OS, qui ouvre toute l'API — il lit son
environnement et peut le recracher (HOS-218). Le chemin du relais est donc
exempté de `GardeJeton` et se garde lui-même : jeton aléatoire propre à la
session, comparé en temps constant, et client sur la boucle locale
seulement. Ce jeton n'ouvre que llama-server, que l'agent atteignait déjà.
"""
from __future__ import annotations

import asyncio
import hmac
import json
import logging
import re
import secrets
import threading
import time
from pathlib import Path
from collections import Counter, deque
from contextlib import asynccontextmanager, contextmanager
from dataclasses import dataclass
from typing import Any, AsyncIterator, Iterator, Optional

logger = logging.getLogger(__name__)

#: Le préfixe que `GardeJeton` laisse passer — et rien d'autre.
PREFIXE = "/api/v1/relais-agent/"

#: Combien une requête hors tour attend que llama-server se libère. Elle
#: est d'arrière-plan (titre, revue) : la refuser après cette attente vaut
#: mieux que basculer le serveur sous la mission ou le tour d'un autre — ce
#: que faisaient les 11 échecs « Loading model » mesurés, côté victime.
ATTENTE_HORS_TOUR_S = 30.0

#: Les champs par lesquels l'agent exprime son propre réglage de
#: raisonnement. Retirés quand Hermes OS en pose un, pour qu'il n'en reste
#: qu'un seul dans la requête.
#: Par appel de modèle d'un rôle de la Factory. m3 du 2026-11-06 : le raisonnement de TEST_DESIGNER a bouclé sur lui-même, 23 min
#: avant que l'agent ne coupe le flux, et le travail est parti sans tests d'acceptation. Un appel sain génère moins de 4 500 jetons.
#: 6 000 depuis le 2026-11-07 : m9 passait 26 min dans TEST_DESIGNER pour 48 s de rédaction, et 6 min dans la construction.
RAISONNEMENT_MAX_FACTORY = 6_000
#: Le raisonnement borné, la réponse ne l'était pas : Tiel a généré 44 786 jetons d'un seul appel le 2026-11-07 (m3, 39 min sans une
#: écriture). 8 000 ne couvraient pas un site écrit d'un seul `write_file` (m5 du 2026-11-07 : coupé à 14 000 après 15 min, rien
#: d'écrit, puis 20 min sans écriture et le travail bloqué). 16 000 tiennent HTML, CSS et JS d'un site vitrine, et bornent encore
#: l'emballement de m3 à la moitié.
SORTIE_MAX_FACTORY = RAISONNEMENT_MAX_FACTORY + 16_000

#: Un appel de la Factory plus long que ceci garde la fin de son flux sur le disque. m3, m5 et m8 du 2026-11-07 : Tiel a généré
#: 12 000 à 44 000 jetons d'un seul appel, à 17 tok/s au lieu de 45, et le texte, coupé avant la fin du tour, n'était nulle part.
APPEL_LONG_S = 300.0
DOSSIER_APPELS_LONGS = Path.home() / ".local/share/hermes-os/relais/appels-longs"


def _plafonds_factory(cle: str, modele: str) -> Optional[tuple[int, int]]:
    """`(réflexion, sortie totale)` d'un appel de la Factory, `None` hors Factory.

    Depuis le 2026-11-11 ils dépendent du rôle qui parle et du modèle qui le sert (`backend/factory/conduite.py`) : le
    plafond unique laissait le spécifieur rédiger deux fois sa spécification dans 6 000 jetons de réflexion (m9, 575 s
    pour 60 s d'écriture). Les deux constantes restent le plafond quand la conduite ne se lit pas."""
    if not cle.startswith("travail:fact_"):
        return None
    try:
        from backend.factory import conduite

        c = conduite.pour_session(cle, modele)
        if c is not None:
            return c.raisonnement, c.sortie_totale
    except Exception:  # noqa: BLE001 — jamais un appel refusé pour un réglage illisible
        logger.warning("conduite de %s non lue : plafonds d'origine", cle, exc_info=True)
    return RAISONNEMENT_MAX_FACTORY, SORTIE_MAX_FACTORY


def _noter_le_debit(cle: str, modele: str, appel: dict[str, Any]) -> None:
    """Le débit de décodage de cet appel, pour les délais de la Factory : mesuré par llama-server, pas estimé."""
    if not modele or not cle.startswith("travail:fact_") or appel.get("nature"):
        return
    try:
        from backend.factory import conduite

        conduite.noter_debit(modele, int(appel.get("sortie") or 0), float(appel.get("generation_tok_s") or 0.0))
    except Exception:  # noqa: BLE001
        logger.debug("débit non noté", exc_info=True)


def _garder_la_fin_d_un_appel_long(cle: str, queue: bytes, duree: float) -> None:
    try:
        DOSSIER_APPELS_LONGS.mkdir(parents=True, exist_ok=True)
        nom = f"{time.strftime('%Y%m%d-%H%M%S')}-{cle.replace(':', '_')[:80]}-{int(duree)}s.sse"
        (DOSSIER_APPELS_LONGS / nom).write_bytes(queue)
    except OSError:
        logger.debug("fin d'appel long non gardée", exc_info=True)


CHAMPS_DE_L_AGENT = ("reasoning_effort", "reasoning", "reasoning_budget_tokens",
                     "reasoning_budget_message", "thinking")
CLES_DE_GABARIT = ("enable_thinking", "reasoning_effort", "thinking")


@dataclass
class _Session:
    cle: str
    jeton: str
    bail: Any = None
    reglage: Optional[dict] = None


_verrou = threading.Lock()
_par_cle: dict[str, _Session] = {}
_par_jeton: dict[str, _Session] = {}
_compteurs: Counter = Counter()
_recents: deque = deque(maxlen=50)
#: Dernier octet reçu de llama-server, par clé de session (horloge
#: monotone). C'est le seul témoin de vie d'une génération longue : un
#: appel d'outil dont l'agent rédige les arguments (un fichier entier) ne
#: produit aucune notification ACP avant d'être complet.
_activite: dict[str, float] = {}
#: Estimation, en jetons, de la dernière requête d'inférence de chaque
#: session : messages et schémas d'outils, c'est-à-dire tout ce que la
#: fenêtre du modèle doit porter au prochain appel. Une estimation (pas de
#: tokenizer ici), volontairement pessimiste : elle sert à décider s'il
#: faut compresser avant une tâche, et compresser un peu tôt coûte moins
#: que déborder (`sessions_de_mission`).
_pression: dict[str, int] = {}
CARACTERES_PAR_JETON = 3.0
#: Jetons **comptés par llama-server** (`usage` de chaque réponse), cumulés
#: par session : `[entrée, sortie, appels]`. La seule mesure réelle de ce
#: qu'un tour d'agent a consommé — le rapport de mission n'avait qu'une
#: estimation, 3 691 jetons d'entrée pour une tâche dont le contexte avait
#: atteint 50 000 (run 8 du 2026-10-07).
_consommation: dict[str, list[int]] = {}
#: Octets d'appel d'outil reçus sur la réponse en cours. Un fichier écrit par
#: l'agent ne produit ni texte ni pensée tant que l'appel n'est pas complet :
#: dix et quinze minutes d'écran figé le 1er novembre, deux arrêts manuels.
_ecriture_outil: dict[str, int] = {}
#: (lus, total) du prompt en cours de lecture : le silence de 10 min du 1er novembre, 604 s avant
#: le premier jeton pour relire ~65 000 jetons à ~108 tok/s, sans aucun signe à l'écran.
_relecture: dict[str, tuple[int, int]] = {}
#: L'entrée du **dernier** appel de chaque session, comptée par
#: llama-server : ce que la fenêtre du modèle portait vraiment à cet
#: instant. Le chat n'avait qu'une estimation à 4 caractères par jeton sur
#: son propre historique — qui ignore tout du contexte de la session
#: d'agent (prompt système, schémas d'outils, résultats d'outils).
_derniere_entree: dict[str, int] = {}
#: Chaque appel de modèle, tel que llama-server l'a compté : entrée,
#: sortie et, quand le serveur les joint, ses `timings` (durée de
#: génération pure). Les cumuls ci-dessus ne disent ni l'occupation de la
#: fenêtre appel par appel, ni le pic, ni un débit hors outils : un tour
#: d'agent de 911 s pour 202 jetons s'affichait « 0,2 tok/s » alors que le
#: modèle générait à sa vitesse normale entre deux outils (2026-10-14).
_appels: dict[str, deque] = {}
#: La taille du prompt que le modèle est en train de servir, annoncée par le serveur dès le début de la relecture. Un
#: appel n'est compté qu'à sa fin : sans elle, la jauge du chat n'avait rien à montrer pendant tout le premier (2026-12-26).
_prompt_en_cours: dict[str, int] = {}
#: La compaction de l'agent en cours, par session : début (`monotonic`).
#: L'ACP ne dit rien pendant que l'agent résume son historique — 4 min 36
#: le 2026-10-08, que le chat affichait comme une génération ordinaire.
#: Mais l'appel de résumé passe par ce relais (client auxiliaire de
#: l'agent) : c'est ici qu'il se voit.
_compactions: dict[str, float] = {}
#: Le préambule du résumeur de Hermes Agent
#: (`agent/compaction/summary.py` depuis la 1.1.2). Une marque
#: de l'agent, pas de Hermes OS : si elle change, la compaction redevient
#: invisible mais rien ne casse — `test_relais_agent` la vérifie contre
#: le code installé.
MARQUE_COMPACTION = "You are a summarization agent creating a context checkpoint"


def point_d_acces(cle: str) -> str:
    """L'URL `/v1` à donner à la session d'agent `cle` (`CUSTOM_BASE_URL`).

    Le jeton est stable pour une clé tant que le backend vit : une session
    rouverte après un plantage retrouve le même relais."""
    from backend.core.config import get_settings

    with _verrou:
        session = _par_cle.get(cle)
        if session is None:
            session = _Session(cle=cle, jeton=secrets.token_urlsafe(24))
            _par_cle[cle] = session
            _par_jeton[session.jeton] = session
    return f"http://127.0.0.1:{get_settings().backend_port}{PREFIXE}{session.jeton}/v1"


@contextmanager
def pendant_le_tour(cle: str, bail: Any, reglage: Optional[dict] = None) -> Iterator[None]:
    """Le tour de `cle` est en cours sous `bail` : ses requêtes en relèvent,
    et `reglage` (think / reasoning_effort / reasoning_budget_tokens, ceux de
    la décision de routage) s'applique à chacune.

    Sans bail ni réglage, ne pose rien : le registre de sessions l'appelle
    avec le bail porté des missions, et le chat a déjà posé le sien plus
    haut — il ne faut pas l'effacer. La session de relais est créée au
    besoin : au premier tour, l'agent n'est pas encore lancé."""
    if bail is None and not reglage:
        yield
        return
    point_d_acces(cle)
    session = _par_cle[cle]
    avant = (session.bail, session.reglage)
    session.bail, session.reglage = bail, (dict(reglage) if reglage else None)
    try:
        yield
    finally:
        session.bail, session.reglage = avant


def reglage_de(decision: Any) -> Optional[dict]:
    """Le réglage de raisonnement d'une `RoutingDecision`, tel que le chemin
    direct l'envoie (`BaseAgent.respond_events`)."""
    if decision is None:
        return None
    return {"think": getattr(decision, "thinking", None),
            "reasoning_effort": getattr(decision, "reasoning_effort", None),
            "reasoning_budget_tokens": getattr(decision, "reasoning_budget_tokens", None)}


def appliquer_reglage(corps: dict, reglage: Optional[dict]) -> dict:
    """Remplace le réglage de raisonnement de l'agent par celui de Hermes OS.

    Le reste de la requête — messages, outils, modèle, échantillonnage —
    n'est pas touché : c'est la requête de l'agent."""
    if not reglage:
        return corps
    from backend.connectors.llamacpp_client import champs_de_raisonnement
    from backend.runtime.reglages_modele import sans_reflexion

    nouveau = {k: v for k, v in corps.items() if k not in CHAMPS_DE_L_AGENT}
    gabarit = {k: v for k, v in (corps.get("chat_template_kwargs") or {}).items()
               if k not in CLES_DE_GABARIT}
    nouveau.pop("chat_template_kwargs", None)
    champs = champs_de_raisonnement(**reglage)
    gabarit.update(champs.pop("chat_template_kwargs", {}))
    if gabarit:
        nouveau["chat_template_kwargs"] = gabarit
    nouveau.update(champs)
    if reglage.get("think") is False:
        # La fiche donne un autre échantillonnage réflexion coupée ; ce que l'agent a demandé lui-même l'emporte.
        nouveau = {**sans_reflexion(str(corps.get("model") or "")), **nouveau}
    return nouveau


def _session_du_jeton(jeton: str) -> Optional[_Session]:
    with _verrou:
        sessions = list(_par_jeton.values())
    trouvee = None
    for session in sessions:
        if hmac.compare_digest(session.jeton.encode(), jeton.encode()):
            trouvee = session
    return trouvee


def _contexte_hors_tour(modele: str) -> Optional[int]:
    """La fenêtre du profil à tenir : celle qui est servie si c'est ce
    modèle — basculer pour une requête d'arrière-plan serait absurde —,
    sinon celle du catalogue."""
    from backend.conversation.harnais import fenetre_de
    from backend.runtime.execution_lease import _profil_resident

    try:
        resident = _profil_resident()
    except Exception:  # noqa: BLE001 - illisible : le catalogue décide
        resident = None
    if resident and resident[0] == modele:
        return resident[1]
    return fenetre_de(modele) or None


def etat() -> dict[str, Any]:
    """Ce que le relais a vu : requêtes dans un tour, hors tour, refusées."""
    with _verrou:
        return {"sessions": len(_par_cle), "compteurs": dict(_compteurs),
                "recents": list(_recents)}


def pression_estimee(cle: str) -> int:
    """Jetons estimés de la dernière requête de cette session, 0 si aucune."""
    with _verrou:
        return _pression.get(cle, 0)


def _estimer(corps: dict) -> int:
    porte = {k: corps.get(k) for k in ("messages", "tools") if corps.get(k)}
    return int(len(json.dumps(porte, ensure_ascii=False)) / CARACTERES_PAR_JETON)


def consommation(cle: str) -> tuple[int, int, int]:
    """`(entrée, sortie, appels)` mesurés pour cette session depuis le
    démarrage du backend. Un tour lit la différence avant/après."""
    with _verrou:
        e, s, n = _consommation.get(cle, (0, 0, 0))
        return e, s, n


def _usage(queue: bytes) -> Optional[dict]:
    """Le dernier objet `usage` d'une réponse (flux SSE ou JSON), s'il y en a."""
    texte = queue.decode("utf-8", "replace")
    pos = texte.rfind('"usage"')
    if pos < 0:
        return None
    debut = texte.find("{", pos)
    if debut < 0:
        return None
    try:
        objet, _ = json.JSONDecoder().raw_decode(texte[debut:])
    except ValueError:
        return None
    return objet if isinstance(objet, dict) else None


def _objet_apres(texte: str, cle: str) -> Optional[dict]:
    pos = texte.rfind(f'"{cle}"')
    if pos < 0:
        return None
    debut = texte.find("{", pos)
    if debut < 0:
        return None
    try:
        objet, _ = json.JSONDecoder().raw_decode(texte[debut:])
    except ValueError:
        return None
    return objet if isinstance(objet, dict) else None


def est_compaction(corps: dict) -> bool:
    """La requête est-elle le résumé de compaction de l'agent ?"""
    for m in corps.get("messages") or []:
        contenu = m.get("content") if isinstance(m, dict) else None
        if isinstance(contenu, list):
            contenu = " ".join(str(p.get("text") or "") for p in contenu if isinstance(p, dict))
        if isinstance(contenu, str) and MARQUE_COMPACTION in contenu:
            return True
    return False


def compaction_en_cours(cle: str) -> Optional[float]:
    """Début (`monotonic`) de la compaction en cours de cette session."""
    with _verrou:
        return _compactions.get(cle)


def compaction_sous(prefixe: str) -> Optional[str]:
    """La clé d'une session dont la clé commence par `prefixe` et qui compacte en ce moment, sinon `None`.
    Une session par tâche (`travail:<portée>:<tâche>`) : l'appelant connaît la portée, pas la tâche."""
    with _verrou:
        return next((c for c in _compactions if c.startswith(prefixe)), None)


def compaction_de_la_portee(portee: str) -> Optional[str]:
    """La session d'une portée Factory qui compacte en ce moment : la clé exacte `travail:<portée>` (un rôle sans tâche), ou
    une clé qui la prolonge après `:` (une tâche, une session neuve). Jamais un autre rôle dont le nom commence pareil."""
    base = f"travail:{portee}"
    with _verrou:
        return next((c for c in _compactions if c == base or c.startswith(base + ":")), None)


def _compter(cle: str, queue: bytes, nature: str = "", duree_s: float = 0.0, modele: str = "",
             relances: int = 0, annexe: bool = False) -> None:
    usage = _usage(queue)
    if not usage:
        return
    try:
        entree = int(usage.get("prompt_tokens") or 0)
        sortie = int(usage.get("completion_tokens") or 0)
    except (TypeError, ValueError):
        return
    texte = queue.decode("utf-8", "replace")
    timings = _objet_apres(texte, "timings") or {}
    appel: dict[str, Any] = {"t": time.monotonic(), "entree": entree, "sortie": sortie}
    if annexe:
        appel["annexe"] = True
    if nature:
        appel["nature"] = nature
        appel["duree_s"] = round(duree_s, 2)
    for source, nom in (("predicted_ms", "generation_ms"), ("prompt_ms", "prefill_ms"),
                        ("predicted_per_second", "generation_tok_s")):
        v = timings.get(source)
        if isinstance(v, (int, float)) and v > 0:
            appel[nom] = float(v)
    with _verrou:
        compte = _consommation.setdefault(cle, [0, 0, 0])
        compte[0] += entree
        compte[1] += sortie
        compte[2] += 1
        if entree:
            _derniere_entree[cle] = entree
        _appels.setdefault(cle, deque(maxlen=256)).append(appel)
    _noter_le_debit(cle, modele, appel)
    if cle.startswith("travail:fact_"):
        # Sur le disque : la mémoire ci-dessus se perd au redémarrage (`backend/factory/telemetrie.py`).
        try:
            from backend.factory import telemetrie

            details = usage.get("prompt_tokens_details") or {}
            telemetrie.noter(cle, modele, appel, queue=texte, plafonds=_plafonds_factory(cle, modele),
                             timings=timings, cache=int(details.get("cached_tokens") or 0) if isinstance(details, dict) else 0,
                             relances=relances)
        except Exception:  # noqa: BLE001
            logger.debug("télémétrie non écrite", exc_info=True)


def appels_depuis(cle: str, depuis: float) -> list[dict[str, Any]]:
    """Les appels de modèle de cette session terminés après `depuis`
    (`time.monotonic()`), dans l'ordre — un tour lit les siens."""
    with _verrou:
        return [dict(a) for a in _appels.get(cle, ()) if a["t"] >= depuis]


def generation_sous(portee: str, depuis: float) -> Optional[float]:
    """Secondes de génération mesurées par le serveur pour la session `travail:<portee>` (et ses sessions par tâche),
    appels terminés après `depuis` (`time.monotonic()`). `None` tant qu'aucun appel ne porte de mesure : l'appelant
    garde alors l'horloge murale, il ne suppose rien."""
    cle = f"travail:{portee}"
    total, mesure = 0.0, False
    with _verrou:
        for c, appels in _appels.items():
            if c != cle and not c.startswith(cle + ":"):
                continue
            for a in appels:
                if a["t"] >= depuis and isinstance(a.get("generation_ms"), float):
                    total += a["generation_ms"] / 1000.0
                    mesure = True
    return total if mesure else None


def derniere_entree(cle: str) -> int:
    """Jetons d'entrée du dernier appel de cette session, mesurés par
    llama-server ; 0 si aucun n'a été vu."""
    with _verrou:
        return _derniere_entree.get(cle, 0)


def relecture_en_cours(cle: str) -> tuple[int, int] | None:
    """(jetons lus, total) tant que le modèle relit son prompt, sinon `None`."""
    with _verrou:
        return _relecture.get(cle)


#: Ce qu'il faut de texte identique à lui-même, décalé d'au plus `PERIODE_MAX` caractères, pour parler de boucle. m4 du 2026-11-07 :
#: Tiel a écrit 22 000 jetons de « ////// » dans son raisonnement (MTP accepté à 4,5 %, 12,7 tok/s, 29 min), sans rien de légitime
#: qui se répète ainsi sur 1 200 caractères. Un jeton y fait souvent un caractère : la boucle est coupée en 2 min, pas en 29.
FENETRE_BOUCLE = 1200
PERIODE_MAX = 40
#: Combien de fois un appel en boucle est relancé avant de rendre la main à l'agent.
RELANCES_APRES_BOUCLE = 2


class DetecteurDeBoucle:
    """Lit les fragments SSE d'un appel et dit quand la génération tourne en rond."""

    def __init__(self) -> None:
        self._ligne = b""
        self._texte = ""
        self._depuis_controle = 0
        self.motif = ""

    def lire(self, morceau: bytes) -> bool:
        lignes = (self._ligne + morceau).split(b"\n")
        self._ligne = lignes.pop()
        for ligne in lignes:
            if not ligne.startswith(b"data: ") or ligne.startswith(b"data: [DONE]"):
                continue
            try:
                fragment = json.loads(ligne[6:])
            except ValueError:
                continue
            for choix in fragment.get("choices") or []:
                delta = choix.get("delta") or {}
                ajout = (delta.get("content") or "") + (delta.get("reasoning_content") or "") + "".join(
                    (t.get("function") or {}).get("arguments") or "" for t in delta.get("tool_calls") or [])
                self._texte = (self._texte + ajout)[-(FENETRE_BOUCLE + PERIODE_MAX):]
                self._depuis_controle += len(ajout)
        if self._depuis_controle < 256 or len(self._texte) < FENETRE_BOUCLE + PERIODE_MAX:
            return False
        self._depuis_controle = 0
        fin = self._texte[-FENETRE_BOUCLE:]
        for periode in range(1, PERIODE_MAX + 1):
            if fin == self._texte[-FENETRE_BOUCLE - periode:-periode]:
                self.motif = fin[-periode:]
                return True
        return False


def _garder_la_requete_en_boucle(cle: str, corps: Any) -> None:
    """La requête exacte qui a bouclé, pour la rejouer hors de la Factory : un rejeu sans le prompt système ni les outils
    de l'agent n'a jamais bouclé (6 essais), le constructeur de m4 bouclait dès le premier jeton d'une session neuve."""
    try:
        DOSSIER_APPELS_LONGS.mkdir(parents=True, exist_ok=True)
        nom = f"{time.strftime('%Y%m%d-%H%M%S')}-{cle.replace(':', '_')[:80]}-boucle.json"
        (DOSSIER_APPELS_LONGS / nom).write_text(json.dumps(corps, ensure_ascii=False), encoding="utf-8")
    except (OSError, TypeError, ValueError):
        logger.debug("requête en boucle non gardée", exc_info=True)


def _fin_de_boucle(motif: str) -> bytes:
    note = (f"\n[Hermes OS : génération coupée, le modèle répétait « {motif[:20]} » en boucle. "
            "Reprends sans répéter, et rends ta réponse.]")
    fragment = {"choices": [{"index": 0, "delta": {"content": note}, "finish_reason": "stop"}]}
    return b"data: " + json.dumps(fragment, ensure_ascii=False).encode() + b"\n\ndata: [DONE]\n\n"


def _garder_la_progression(cle: str, morceau: bytes, principal: bool = True) -> bytes:
    """Relève `prompt_progress` (`return_progress`) et le retire du flux : c'est une mesure
    pour Hermes OS, pas une réponse du modèle. Un événement coupé en deux passe tel quel.
    `principal` : l'appel porte la conversation, et non un titre, une image ou un résumé."""
    if b'"prompt_progress"' not in morceau:
        if _relecture and cle in _relecture:
            with _verrou:
                _relecture.pop(cle, None)
        return morceau
    gardes: list[bytes] = []
    for evenement in morceau.split(b"\n\n"):
        if b'"prompt_progress"' not in evenement:
            gardes.append(evenement)
            continue
        try:
            fragment = json.loads(evenement.removeprefix(b"data: "))
            progression = fragment.pop("prompt_progress")
        except (ValueError, KeyError):
            gardes.append(evenement)
            continue
        with _verrou:
            _relecture[cle] = (int(progression.get("processed") or 0), int(progression.get("total") or 0))
            if principal and _relecture[cle][1]:
                _prompt_en_cours[cle] = _relecture[cle][1]
        if any((c.get("delta") or {}).get(k) for c in fragment.get("choices") or []
               for k in ("content", "reasoning_content", "tool_calls")):
            gardes.append(b"data: " + json.dumps(fragment, ensure_ascii=False).encode())
    return b"\n\n".join(gardes)


def prompt_en_cours(cle: str) -> int:
    """Jetons du prompt de l'appel en cours, comptés par le serveur ; 0 si aucun appel ne l'a annoncé."""
    with _verrou:
        return _prompt_en_cours.get(cle, 0)


def ecriture_outil_en_cours(cle: str) -> int:
    """Octets d'appel d'outil que le modèle a produits sur sa réponse en cours."""
    with _verrou:
        return _ecriture_outil.get(cle, 0)


def activite_sous(portee: str) -> Optional[float]:
    """Le dernier octet envoyé par le moteur à une session `travail:{portee}…` (`time.monotonic()`), quel que soit le
    moteur. Strata (Gyro) ne dit pas à `/slots` combien de jetons il a décodés : la sonde de `vivacite` n'y voyait jamais
    de progrès, et un constructeur qui générait longtemps était coupé « sans progression »."""
    if not portee:
        return None
    prefixe = f"travail:{portee}"
    with _verrou:
        vus = [t for cle, t in _activite.items() if cle.startswith(prefixe)]
    return max(vus, default=None)


def derniere_activite(cle: str) -> Optional[float]:
    """Quand llama-server a envoyé un octet pour cette session, pour la
    dernière fois (`time.monotonic()`), ou `None` s'il n'a rien envoyé."""
    with _verrou:
        return _activite.get(cle)


def _noter(**entree: Any) -> None:
    with _verrou:
        _recents.appendleft(entree)


# ── Image pendant un tour ────────────────────────────────────────────────
#
# `vision_analyze` de l'agent part ici, vers le modèle du tour, qui n'a pas de
# projecteur : « image input is not supported » (conversation du 1er novembre).
# Les outils MCP, eux, se heurtaient au bail du tour. Pendant un outil, le tour ne
# génère rien : il prête llama-server, le modèle d'image passe sous son propre bail,
# et le modèle du tour revient. Le prix : deux bascules, et le cache de prompt perdu.

_verrou_cession = asyncio.Lock()
_en_vol: dict[str, int] = {}
_verrou_pret = asyncio.Lock()
#: Les prêts de la carte à la voix : `(clé de session, début, fin)` en temps monotone.
_prets: list[tuple[str, float, float]] = []


def bail_de_la_factory() -> Any:
    """Le bail qu'une session de la Factory tient pendant son tour, s'il y en a un : la voix peut le faire céder."""
    with _verrou:
        sessions = list(_par_cle.values())
    return next((s.bail for s in sessions if s.cle.startswith("travail:fact_") and s.bail is not None), None)


def temps_prete_sous(portee: str, depuis: float) -> float:
    """Secondes de carte prêtée à la voix par les sessions `travail:{portee}…` depuis `depuis` (temps monotone)."""
    prefixe = f"travail:{portee}"
    with _verrou:
        return sum(fin - max(debut, depuis) for cle, debut, fin in _prets
                   if cle.startswith(prefixe) and fin > depuis)


async def _ceder_la_carte_si_la_voix_attend(session: Any, modele: str) -> None:
    """Jarvis attend la carte : cet appel attend la fin de la session vocale, puis reprend son modèle (décision Q13 du
    2026-11-12 : la Factory finit l'appel en cours, libère la carte, reprend après). Aucun appel n'est coupé."""
    from backend.runtime.execution_lease import BailRefuse, get_execution_scheduler

    ordo = get_execution_scheduler()
    if not ordo.voix_demandee() or session.bail is None:
        return
    async with _verrou_pret:
        if not ordo.voix_demandee():
            return
        while any(_en_vol.values()):  # l'appel en cours d'une autre session finit d'abord
            await asyncio.sleep(0.5)
        bail, debut = session.bail, time.monotonic()
        await asyncio.to_thread(ordo.preter_a_la_voix, bail)
        try:
            nouveau = None
            while True:
                while ordo.voix_demandee():
                    await asyncio.sleep(2.0)
                try:
                    nouveau = await asyncio.to_thread(ordo.reprendre_apres_la_voix, bail, 30.0)
                    break
                except BailRefuse as exc:
                    logger.info("la Factory attend encore la carte après la voix : %s", exc)
                    await asyncio.sleep(5.0)
        finally:
            with _verrou:
                _prets.append((session.cle, debut, time.monotonic()))
                del _prets[:-200]
        logger.info("session %s : carte reprise après %.0f s prêtée à la voix", session.cle, time.monotonic() - debut)
        if nouveau is not None:
            session.bail = nouveau
            await servir_sous_bail(nouveau, modele)
SOURCE_DU_CHAT = "assistant:harnais"
_OCR = re.compile(r"\b(ocr|transcri|extrai[st]|recopie|verbatim|extract (the )?text|read (the )?text)", re.I)


@asynccontextmanager
async def cession_du_tour(bail: Any) -> AsyncIterator[None]:
    """llama-server prêté par `bail`, repris et rechargé à la sortie, quoi qu'il arrive."""
    from backend.runtime.execution_lease import get_execution_scheduler

    ordo = get_execution_scheduler()
    async with _verrou_cession:
        ordo.ceder(bail)
        try:
            yield
        finally:
            if await asyncio.to_thread(ordo.reprendre, bail):
                await servir_sous_bail(bail, bail.model)


def tour_en_attente_d_outil() -> Any:
    """Le bail d'un tour de chat dont aucune requête de modèle n'est en cours : ce
    tour attend un outil, donc celui qui nous appelle. Rien pour une mission."""
    from backend.runtime.execution_lease import get_execution_scheduler

    bail = get_execution_scheduler().llama_server_tenu()
    if bail is None or bail.source != SOURCE_DU_CHAT:
        return None
    with _verrou:
        return None if any(_en_vol.values()) else bail


def _sait_voir(modele: str) -> bool:
    from backend.runtime.llamacpp_catalog import _catalog

    return bool((_catalog().get(modele) or {}).get("mmproj"))


def _image_demandee(corps: dict) -> tuple[list[str], str]:
    """(images base64, consigne) du dernier message. Les URL distantes ne sont pas prises."""
    messages = corps.get("messages") or []
    contenu = (messages[-1] or {}).get("content") if messages else None
    if not isinstance(contenu, list):
        return [], ""
    images, textes = [], []
    for bloc in contenu:
        if not isinstance(bloc, dict):
            continue
        if bloc.get("type") == "text":
            textes.append(str(bloc.get("text") or ""))
        url = str((bloc.get("image_url") or {}).get("url") or "") if bloc.get("type") == "image_url" else ""
        if url.startswith("data:") and "," in url:
            images.append(url.split(",", 1)[1])
    return images, "\n".join(textes).strip()


async def lire_image(images: list[str], consigne: str) -> str:
    from backend.core.agent_registry import get_agent_registry

    registre = get_agent_registry()
    if _OCR.search(consigne):
        _, flux = await registre.get("hermes_ocr").extract(images, prompt=consigne)
    else:
        _, flux = await registre.get("hermes_eyes").analyze(images, prompt=consigne or "Describe this image.")
    return "".join([morceau async for morceau in flux])


def _reponse_openai(modele: str, texte: str, flux: bool) -> Any:
    from fastapi.responses import JSONResponse, Response

    identifiant = f"chatcmpl-image-{int(time.time())}"
    if flux:
        fragment = {"id": identifiant, "object": "chat.completion.chunk", "model": modele, "choices": [
            {"index": 0, "delta": {"role": "assistant", "content": texte}, "finish_reason": "stop"}]}
        return Response(f"data: {json.dumps(fragment)}\n\ndata: [DONE]\n\n", media_type="text/event-stream")
    return JSONResponse({"id": identifiant, "object": "chat.completion", "model": modele, "choices": [
        {"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": texte}}]})


async def relayer(jeton: str, chemin: str, methode: str, entetes: dict[str, str],
                  corps_brut: bytes, client_hote: str):
    """Relaie une requête de l'agent. Rend une réponse Starlette."""
    from starlette.responses import JSONResponse, Response, StreamingResponse

    if client_hote not in ("127.0.0.1", "::1", "localhost"):
        return JSONResponse({"error": "relais réservé à la boucle locale"}, status_code=403)
    session = _session_du_jeton(jeton)
    if session is None:
        return JSONResponse({"error": "session de relais inconnue"}, status_code=404)

    import httpx

    from backend.core.config import get_settings

    s = get_settings()
    url = f"http://{s.llamacpp_host}:{s.llamacpp_port}/{chemin.lstrip('/')}"
    a_transmettre = {k: v for k, v in entetes.items()
                     if k.lower() in ("content-type", "accept", "authorization")}

    inference = methode == "POST" and chemin.rstrip("/").endswith("completions")
    corps = None
    if inference:
        try:
            corps = json.loads(corps_brut or b"{}")
        except ValueError:
            corps = None
    if not inference or not isinstance(corps, dict):
        try:
            async with httpx.AsyncClient(timeout=60.0) as client:
                amont = await client.request(methode, url, content=corps_brut,
                                             headers=a_transmettre)
        except httpx.ConnectError:
            # L'agent sonde le serveur (`/v1/models`, `/props`) dès l'ouverture d'une session, donc avant tout chargement :
            # douze traces d'erreur par ouverture du chat, relevées le 2026-12-23, pour un modèle simplement éteint.
            return JSONResponse({"error": "aucun modèle chargé"}, status_code=503)
        return Response(amont.content, status_code=amont.status_code,
                        media_type=amont.headers.get("content-type"))

    modele = str(corps.get("model") or "")
    with _verrou:
        _pression[session.cle] = _estimer(corps)
    dans_le_tour = session.bail is not None
    bail_pris = None
    # Sans réglage de tour (missions, requêtes hors tour), le réglage durable
    # du modèle s'il y en a un (`reflexion_par_modele`) : la même réflexion
    # que le chat pour ce modèle, au lieu de celle de la config de l'agent.
    reglage = session.reglage if dans_le_tour else None
    if not reglage:
        from backend.runtime.reflexion_par_modele import reflexion_de

        choix = reflexion_de(modele)
        reglage = {"think": choix} if choix is not None else None
    plafonds = _plafonds_factory(session.cle, modele)
    if plafonds:
        reglage = {**(reglage or {}), "reasoning_budget_tokens": plafonds[0]}
    corps = appliquer_reglage(corps, reglage)
    if plafonds:
        corps = {**corps, "max_tokens": min(int(corps.get("max_tokens") or plafonds[1]), plafonds[1])}
    images, consigne = _image_demandee(corps)
    if images and dans_le_tour and not _sait_voir(modele):
        _compteurs["images_servies"] += 1
        try:
            async with cession_du_tour(session.bail):
                texte = await lire_image(images, consigne)
        except Exception as exc:  # noqa: BLE001 - l'outil de l'agent dit l'échec, le tour continue
            logger.warning("image non lue pendant le tour", exc_info=True)
            return JSONResponse({"error": {"message": f"image non lue : {exc}", "type": "unavailable_error",
                                           "code": 503}}, status_code=503)
        return _reponse_openai(modele, texte, bool(corps.get("stream")))
    if dans_le_tour:
        _compteurs["dans_le_tour"] += 1
        if session.cle.startswith("travail:fact_"):
            await _ceder_la_carte_si_la_voix_attend(session, modele)
    else:
        from backend.runtime.execution_lease import BailRefuse, get_execution_scheduler

        ordo = get_execution_scheduler()
        contexte = _contexte_hors_tour(modele)
        try:
            bail_pris = await ordo.accorder_async(
                model=modele, num_ctx=contexte, source="relais_agent:hors_tour",
                runtime_id="llamacpp", implicite=True, si_refus="servir",
                raison=f"requête d'arrière-plan de la session {session.cle}",
                attente_s=ATTENTE_HORS_TOUR_S)
        except BailRefuse as exc:
            _compteurs["hors_tour_refusees"] += 1
            _noter(t=time.time(), cle=session.cle, modele=modele, hors_tour=True,
                   statut=503, erreur=str(exc))
            return JSONResponse({"error": {"message": f"Hermes OS : {exc}",
                                           "type": "unavailable_error", "code": 503}},
                                status_code=503)
        try:
            await servir_sous_bail(bail_pris, modele, contexte or 0)
        except Exception as exc:  # noqa: BLE001 - dit à l'agent, jamais avalé
            ordo.liberer(bail_pris)
            _compteurs["hors_tour_refusees"] += 1
            return JSONResponse({"error": {"message": f"Hermes OS : {exc}",
                                           "type": "unavailable_error", "code": 503}},
                                status_code=503)
        _compteurs["hors_tour"] += 1

    debut = time.monotonic()
    compaction = est_compaction(corps)
    if compaction:
        with _verrou:
            _compactions[session.cle] = debut
    # Les appels annexes de l'agent (titre, image) n'ont pas d'outils : leur petit prompt n'est pas la conversation.
    principal = not compaction and isinstance(corps, dict) and bool(corps.get("tools"))
    if isinstance(corps, dict) and corps.get("stream"):
        corps = {**corps, "return_progress": True}
    if not compaction:
        await _poser_le_contexte_de_base(corps, session.cle, modele)
    if principal and getattr(session.bail, "source", None) == SOURCE_DU_CHAT:
        from backend.runtime import poids_du_depart

        try:
            poids_du_depart.noter(corps, modele)
        except Exception:  # noqa: BLE001 - une mesure ne retarde ni n'empêche une réponse
            logger.debug("poids du départ non mesuré", exc_info=True)
    client = httpx.AsyncClient(timeout=httpx.Timeout(None, connect=10.0))
    try:
        amont = await client.send(
            client.build_request(methode, url, json=corps, headers=a_transmettre),
            stream=True)
    except Exception:  # noqa: BLE001 - un serveur tombé se relance, sinon l'agent réessaie
        amont = await _reprendre_apres_plantage(session, modele, client,
                                                client.build_request(methode, url, json=corps, headers=a_transmettre))
    if amont is None:
        await client.aclose()
        _liberer(bail_pris)
        if compaction:
            with _verrou:
                _compactions.pop(session.cle, None)
        return JSONResponse({"error": {"message": "llama-server injoignable",
                                       "type": "unavailable_error", "code": 503}},
                            status_code=503)

    async def _flux() -> AsyncIterator[bytes]:
        nonlocal amont
        queue = b""
        with _verrou:
            _en_vol[session.cle] = _en_vol.get(session.cle, 0) + 1
        boucle, relances = DetecteurDeBoucle(), 0
        try:
            while True:
                coupe = False
                async for morceau in amont.aiter_raw():
                    _activite[session.cle] = time.monotonic()
                    morceau = _garder_la_progression(session.cle, morceau, principal)
                    if not morceau.strip():
                        continue
                    if boucle.lire(morceau):
                        logger.warning("relais : génération en boucle sur %s (« %s »), appel coupé, relance %d",
                                       session.cle, boucle.motif[:20], relances)
                        _compteurs["boucles_coupees"] += 1
                        coupe = True
                        break
                    if b'"tool_calls"' in morceau:
                        with _verrou:
                            _ecriture_outil[session.cle] = _ecriture_outil.get(session.cle, 0) + len(morceau)
                    # La fin suffit : `usage` voyage dans le dernier fragment.
                    queue = (queue + morceau)[-32768:]
                    yield morceau
                if not coupe:
                    break
                if relances == 0:
                    _garder_la_requete_en_boucle(session.cle, corps)
                await amont.aclose()
                if relances >= RELANCES_APRES_BOUCLE or not isinstance(corps, dict):
                    yield _fin_de_boucle(boucle.motif)
                    break
                # Rendre la coupure comme une réponse finissait le tour : le constructeur de m4 « terminait » sans rien écrire.
                # La relance continue le même flux ; sans le cache de prompt, parce que les boucles observées partaient du
                # premier jeton d'une suite servie à 99 % par ce cache, et qu'une relecture à neuf ne les a jamais reproduites.
                if relances == 0:
                    await _remettre_le_serveur_a_neuf(session.bail or bail_pris, modele, session.cle)
                relances += 1
                _compteurs["boucles_relancees"] += 1
                boucle = DetecteurDeBoucle()
                amont = await client.send(client.build_request(
                    methode, url, json={**corps, "cache_prompt": False, "seed": secrets.randbelow(2**31)},
                    headers=a_transmettre), stream=True)
        finally:
            with _verrou:
                _ecriture_outil.pop(session.cle, None)
                _relecture.pop(session.cle, None)
                if principal:
                    _prompt_en_cours.pop(session.cle, None)
                _en_vol[session.cle] = max(0, _en_vol.get(session.cle, 1) - 1)
            if compaction:
                with _verrou:
                    _compactions.pop(session.cle, None)
            duree = time.monotonic() - debut
            _compter(session.cle, queue, "compaction" if compaction else "", duree, modele, relances, annexe=not principal)
            if duree >= APPEL_LONG_S and session.cle.startswith("travail:fact_"):
                _garder_la_fin_d_un_appel_long(session.cle, queue, duree)
            await amont.aclose()
            await client.aclose()
            _liberer(bail_pris)
            _noter(t=time.time(), cle=session.cle, modele=modele,
                   hors_tour=not dans_le_tour, statut=amont.status_code,
                   duree_s=round(time.monotonic() - debut, 2),
                   reglage=session.reglage if dans_le_tour else None)

    return StreamingResponse(_flux(), status_code=amont.status_code,
                             media_type=amont.headers.get("content-type"))


async def _poser_le_contexte_de_base(corps: dict, cle: str, modele: str) -> None:
    """Une conversation neuve repart des consignes déjà lues (`backend/runtime/contexte_de_base.py`)."""
    from backend.runtime.llamacpp_server import get_llamacpp_server_manager

    manager = get_llamacpp_server_manager()
    profil = getattr(manager, "current_profile", None)
    if profil is not None and profil.tag == modele:
        await manager.base.poser(corps, cle)


async def _remettre_le_serveur_a_neuf(bail: Any, modele: str, cle: str) -> None:
    """Redémarre llama-server sous `bail` avant de relancer un appel qui a bouclé.

    m11 du 2026-11-13 : une instance de Saluki, dégénérée dès son lancement, ne rendait plus que « //// », même à « Dis
    bonjour » ; la même requête sur une instance neuve rendait une revue en 78 s. Les deux relances repartaient sur le
    serveur cassé : 4 revues perdues, 12 descriptions d'images expirées, le travail bloqué en `verdict_invalide`. Un
    redémarrage coûte un chargement (~7 s). Sans bail, rien : seul son tenant arrête llama-server."""
    if bail is None:
        return
    from backend.runtime.llamacpp_server import get_llamacpp_server_manager

    try:
        # Sans son slot : le 2026-11-15, celui de Tiel, sauvé à l'arrêt puis restauré, ramenait la boucle à chaque relance.
        await get_llamacpp_server_manager().stop(oublier_le_slot=True)
        await servir_sous_bail(bail, modele, getattr(bail, "num_ctx", 0) or 0)
        _compteurs["serveur_remis_a_neuf"] += 1
        logger.warning("relais : llama-server redémarré après une boucle sur %s", cle)
    except Exception:  # la relance part quand même ; l'agent dira l'échec
        logger.warning("llama-server non redémarré après la boucle de %s", cle, exc_info=True)


async def _reprendre_apres_plantage(session: _Session, modele: str, client: httpx.AsyncClient,
                                    requete: httpx.Request) -> Optional[httpx.Response]:
    """Remet le serveur en service sous le bail du tour et rejoue la requête, `None` si c'est impossible.

    m4 du 2026-11-06 : un plantage GPU à 17:59 tuait llama-server pendant que le bail du tour le tenait. Personne ne le
    relançait : l'agent épuisait ses cinq cycles de reprise, 5 min 30 perdues à recevoir des 503, deux fois en deux heures.
    Hors tour il n'y a aucun bail à porter : l'erreur repart vers l'agent, qui reprendra un bail en réessayant."""
    if session.bail is None:
        return None
    try:
        await servir_sous_bail(session.bail, modele, getattr(session.bail, "num_ctx", 0) or 0)
        _compteurs["serveur_relance"] += 1
        return await client.send(requete, stream=True)
    except Exception:  # noqa: BLE001 - l'agent dira l'échec à son tour
        logger.warning("llama-server non remis en service pour %s", session.cle, exc_info=True)
        return None


async def servir_sous_bail(bail: Any, modele: str, fenetre: int = 0) -> None:
    """Met `modele` en service sur llama-server, sous `bail`.

    Même appel que les missions (`LlamaCppClient.servir`), pour qu'une seule
    règle décide du profil et de la bascule. Un tag servi hors llama.cpp n'a
    rien à démarrer ici. Partagé par le tour de chat et le relais.
    """
    from backend.connectors.inference_client import resolved_backend_for
    from backend.connectors.llamacpp_client import LlamaCppClient
    from backend.conversation.harnais import fenetre_de
    from backend.core.config import get_settings
    from backend.execution.task_executor import budget_du_tour
    from backend.runtime.execution_lease import porter

    if resolved_backend_for(get_settings(), modele) != "llamacpp":
        return
    client = LlamaCppClient(timeout=budget_du_tour())
    try:
        await porter(bail, client.servir(modele, fenetre or fenetre_de(modele) or None))
    finally:
        await client.aclose()


def _liberer(bail: Any) -> None:
    if bail is None:
        return
    from backend.runtime.execution_lease import get_execution_scheduler

    get_execution_scheduler().liberer(bail)


def reset_pour_tests() -> None:
    with _verrou:
        _par_cle.clear()
        _par_jeton.clear()
        _compteurs.clear()
        _ecriture_outil.clear()
        _relecture.clear()
        _prompt_en_cours.clear()
        _en_vol.clear()
        _recents.clear()
        _activite.clear()
        _pression.clear()
        _consommation.clear()
        _derniere_entree.clear()
        _appels.clear()
        _compactions.clear()
