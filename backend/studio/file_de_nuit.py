"""Enchaîner des plans pendant la nuit, et rendre un compte au matin (HOS-191).

## Pourquoi une file, et pas un simple appel

Vingt minutes pour quatre secondes en 704 × 1280 — mesuré le 2026-08-27.
Un short de trente secondes dans ce format demande sept à huit plans, soit
près de trois heures. La production est donc un **atelier de nuit**, pas un
outil de tâtonnement, et ce qui la gouverne n'est pas une requête mais une
file.

Ce raisonnement tenait ici sous la forme « cinq minutes par seconde de
vidéo », qui ne vaut que pour ce format vertical : le temps suit la surface
autant que la durée, et la même règle surestime de 144 % en 768 × 432 (voir
`duree_calcul_s` dans `gabarits.py`, HOS-199). La conclusion, elle, ne
change pas — c'est le format le plus lourd qui dicte l'organisation en
file, et c'est bien celui-là qu'on rend la nuit.

Le modèle existe déjà dans ce dépôt : `scripts/derouler_cahier.py` déroule
un cahier des charges section par section, reprend là où il s'était arrêté,
et rend un verdict par section plutôt qu'un succès global. Les mêmes règles
valent ici, pour les mêmes raisons.

## Les trois choses qu'elle refuse de faire

**Elle ne compte pas un plan comme réussi parce qu'il s'est terminé.**
ComfyUI rend un MP4 valide même quand le contenu n'a rien à voir avec la
consigne. Chaque plan passe par le relecteur, et un plan non relu est
`indetermine` — jamais `reussi`.

**Elle ne lance rien sans la carte.** Un rendu démarré pendant qu'une
mission tient les 16 Gio ne produit pas une erreur : il produit dix-sept
fois le temps, en mémoire système, sans que rien ne le dise. La file passe
par `arbitrage.carte_reservee`.

**Elle ne perd pas la nuit sur un défaut répété.** Trois échecs consécutifs
arrêtent la file : au-delà, ce n'est plus un aléa, et continuer coûterait
huit heures pour confirmer ce que le troisième échec disait déjà.

## L'enchaînement, et pourquoi il ne pouvait pas exister avant (HOS-211)

Jusqu'ici la file recevait des graphes **déjà composés**. Un plan dont
l'image de départ est la dernière image du plan précédent était donc
inexprimable : ce fichier n'existe pas au moment où on décrit la nuit.
Toute continuité visuelle — même décor, même lumière, même personnage
d'un plan au suivant — était hors de portée d'une nuit.

Un plan peut désormais être décrit par `gabarit` + `parametres`, composé
**au moment de son rendu**, et déclarer `depend_de` : l'identifiant du
plan dont il reprend l'image. La file résout alors le départ juste avant
de composer.

Le point délicat n'est pas la résolution, c'est l'échec. Un plan dont le
prédécesseur n'a rien produit **ne doit pas être rendu** : il partirait du
bruit, produirait un MP4 parfaitement valide, et la rupture de continuité
ne se verrait qu'au montage — après la nuit. Il est donc `abandonne`, en
nommant le plan manquant.
"""

from __future__ import annotations

import json
import logging
import os
import threading
import time
from contextlib import nullcontext
from dataclasses import asdict, dataclass, field
from enum import Enum
from typing import Any, Callable, Optional

from backend.studio.arbitrage import BESOIN_RENDU_OCTETS

logger = logging.getLogger("hermes_os.studio.file")

#: Au-delà, ce n'est plus un aléa. Trois et non un : un échec isolé arrive
#: (un binaire absent, une seconde de contention), trois de suite décrivent
#: un défaut qui ne se réparera pas tout seul pendant la nuit.
ECHECS_AVANT_ARRET = 3



#: Posé par `POST /studio/night/stop`. Avant le 2026-11-18, rien n'arrêtait une file lancée : il fallait redémarrer
#: le backend, ce qui la tuait sans rapport final.
ARRET = threading.Event()

class Etat(str, Enum):
    EN_ATTENTE = "en_attente"
    #: Le plan qui tient la carte : jusqu'au 2026-12-11 il restait `en_attente`, et l'écran ne disait pas lequel tournait.
    EN_COURS = "en_cours"
    RENDU = "rendu"
    #: Rendu **et** relu conforme. Le seul état qui vaut une réussite.
    RETENU = "retenu"
    #: Rendu, relu, et le relecteur a dit non.
    REJETE = "rejete"
    #: Rendu, mais pas relu — Ollama absent, fenêtre fermée, ffmpeg manquant.
    #: Distinct de `retenu` **et** de `rejete` : on ne sait pas.
    INDETERMINE = "indetermine"
    ECHOUE = "echoue"
    ABANDONNE = "abandonne"


@dataclass
class Plan:
    """Un plan à rendre, et ce qu'il est devenu.

    Deux façons de décrire ce qu'il faut rendre, et une seule est
    obligatoire :

    - `graphe` : composé d'avance. C'est la voie de Hermes Agent, intacte.
    - `gabarit` + `parametres` : composé **au moment du rendu**. C'est ce
      qui permet à un plan de dépendre du précédent, puisque son image de
      départ n'existe pas encore quand la nuit est décrite.

    `depend_de` nomme le plan dont celui-ci reprend l'image. La file en
    tire l'image de départ et l'injecte dans `parametres`.
    """

    identifiant: str
    consigne: str
    graphe: dict[str, Any] | None = None
    gabarit: str = ""
    parametres: dict[str, Any] = field(default_factory=dict)
    #: L'identifiant d'un plan **précédent** dans la même file.
    depend_de: str = ""
    etat: Etat = Etat.EN_ATTENTE
    fichiers: list[str] = field(default_factory=list)
    duree_s: float = 0.0
    pic_vram_octets: int = 0
    confiance: int = 0
    defauts: list[str] = field(default_factory=list)
    raison: str = ""
    #: La limite de ce plan, en minutes ; 0 : celle de la file. Une image clé n'a pas à réserver les 90 min d'un brouillon
    #: avant l'heure du briefing.
    minutes: float = 0.0
    #: Le jeton des latents gardés par le rendu en étapes : pour les retrouver sur le disque.
    jeton: str = ""
    debut: float = 0.0
    fin: float = 0.0
    #: Le rendu part chez l'opérateur sur Telegram dès qu'il est fini (2026-12-11).
    envoyer: bool = False
    #: La durée attendue (médiane des derniers rendus) ; `minutes` est le temps maximal avant abandon (2026-12-12).
    minutes_prevues: float = 0.0


class FileVivante:
    """Les plans d'une file qui tourne, auxquels l'écran peut en ajouter (2026-12-11).

    Avant, une file lancée refusait tout nouveau plan jusqu'à sa fin : préparer un plan pendant qu'un autre rend
    obligeait à revenir plus tard. Le verrou couvre le seul instant délicat, celui où la file n'a plus rien à rendre
    et s'arrête : un plan ajouté est soit pris, soit refusé, jamais perdu.
    """

    def __init__(self, plans: list[Plan]) -> None:
        self.plans = plans
        self._verrou = threading.Lock()
        self._fermee = False

    def ajouter(self, plans: list[Plan]) -> bool:
        with self._verrou:
            if self._fermee:
                return False
            self.plans.extend(plans)
            return True

    def retirer(self, identifiant: str) -> bool:
        """Retirer un plan qui n'a pas commencé."""
        with self._verrou:
            for p in self.plans:
                if p.identifiant == identifiant and p.etat is Etat.EN_ATTENTE:
                    p.etat = Etat.ABANDONNE
                    p.raison = "retiré par l'opérateur"
                    return True
            return False

    def suivant(self, rang: int) -> Optional[Plan]:
        with self._verrou:
            if rang < len(self.plans):
                return self.plans[rang]
            self._fermee = True
            return None

    def commencer(self, plan: Plan) -> bool:
        """Faux si l'opérateur vient de retirer le plan."""
        with self._verrou:
            if plan.etat is not Etat.EN_ATTENTE:
                return False
            plan.etat = Etat.EN_COURS
            plan.debut = time.time()
            return True


@dataclass
class Rapport:
    """Ce qu'on lit au matin."""

    debut: float
    fin: float = 0.0
    plans: list[Plan] = field(default_factory=list)
    arret_anticipe: str = ""

    @property
    def duree_s(self) -> float:
        return round((self.fin or time.time()) - self.debut, 1)

    def compte(self) -> dict[str, int]:
        c: dict[str, int] = {}
        for p in self.plans:
            c[p.etat.value] = c.get(p.etat.value, 0) + 1
        return c

    def resume(self) -> str:
        c = self.compte()
        retenus = c.get(Etat.RETENU.value, 0)
        return (f"{retenus}/{len(self.plans)} plan(s) retenu(s) en "
                f"{self.duree_s / 60:.0f} min — " + json.dumps(c))


def derouler(
    plans: list[Plan],
    *,
    soumettre: Callable[[dict], str],
    attendre: Callable[[str], Any],
    relire: Optional[Callable[[str, str], Any]] = None,
    reserver: Optional[Callable[[int], Any]] = None,
    besoin_octets: int = BESOIN_RENDU_OCTETS,
    journal: Optional[str] = None,
    composer: Optional[Callable[..., dict]] = None,
    preparer_depart: Optional[Callable[[str, str], str]] = None,
    echeance: "float | Callable[[], Optional[float]] | None" = None,
    duree_plan_s: float = 45 * 60.0,
    horloge: Callable[[], float] = time.time,
    file: Optional[FileVivante] = None,
    memoriser: Optional[Callable[[Plan], None]] = None,
    apres_plantage: Optional[Callable[[], None]] = None,
    signaler: Optional[Callable[[Plan, int], None]] = None,
) -> Rapport:
    """Rendre chaque plan, le relire, et consigner.

    `echeance` (horodatage, ou fonction qui le rend, relue à chaque plan :
    une file à laquelle on ajoute des plans peut vivre plusieurs jours) :
    aucun plan ne démarre s'il risque de finir après. C'est l'heure où la carte doit être libre pour le briefing ; un
    rendu commencé à 4 h tiendrait encore la carte quand le briefing
    charge son modèle, et l'un des deux échouerait sans le dire.

    Toutes les dépendances sont injectées : la file doit être éprouvable
    sans GPU, sans ComfyUI et sans Ollama, sinon elle ne serait testée que
    par des nuits entières — et c'est précisément le genre de code qu'on
    ne teste alors jamais.

    `reserver` rend un **gestionnaire de contexte** — la signature de
    `arbitrage.carte_reservee`, à laquelle il se branche directement. La
    réservation couvre le rendu et s'arrête là : la relecture charge un
    modèle de 2,5 Gio à côté des 7,6 que ComfyUI garde résidents, ce qui
    tient dans la carte, et la tenir plus longtemps empêcherait une
    mission de reprendre la main entre deux plans.

    `journal` écrit le rapport après **chaque** plan, pas à la fin : une
    nuit interrompue à la sixième heure doit laisser une trace des cinq
    premières.

    `composer` et `preparer_depart` ne servent qu'aux plans décrits par
    gabarit : le premier rend le graphe, le second l'image dont le plan
    repart. Injectés comme le reste, pour que l'enchaînement soit
    éprouvable sans ffmpeg ni ComfyUI.

    `file` est la même liste de plans, vue par l'écran qui en ajoute ou en retire pendant que la file tourne.
    `memoriser` reçoit chaque plan terminé : c'est ce qui permet de reprendre plus tard les réglages d'un rendu.
    `signaler` reçoit chaque plan sorti de la file, échecs compris, et le nombre de plans qui attendent encore.
    """
    file = file or FileVivante(list(plans))
    rapport = Rapport(debut=time.time())
    rapport.plans = file.plans
    echecs = 0
    rang = -1

    while True:
        if signaler is not None and rang >= 0:
            # Ici plutôt qu'à chaque sortie : un échec a six façons de quitter la boucle, une seule oubliée se tairait.
            signaler(file.plans[rang], sum(p.etat is Etat.EN_ATTENTE for p in file.plans))
        rang += 1
        plan = file.suivant(rang)
        if plan is None:
            break
        if plan.etat is not Etat.EN_ATTENTE:
            _consigner(journal, rapport)
            continue
        if ARRET.is_set():
            plan.etat = Etat.ABANDONNE
            plan.raison = "file arrêtée par l'opérateur"
            rapport.arret_anticipe = rapport.arret_anticipe or plan.raison
            _consigner(journal, rapport)
            continue
        if echecs >= ECHECS_AVANT_ARRET:
            plan.etat = Etat.ABANDONNE
            plan.raison = f"{echecs} échecs consécutifs avant ce plan"
            continue
        limite_file = echeance() if callable(echeance) else echeance
        # 2026-12-12 : la durée attendue, pas le temps maximal (6 fois l'habituelle) : un correcteur de visages de
        # 17 min était refusé à 03:34 parce que ses 102 min de délai dépassaient 04:30.
        attendue = plan.minutes_prevues * 60 or plan.minutes * 60 or duree_plan_s
        if limite_file is not None and horloge() + attendue > limite_file:
            plan.etat = Etat.ABANDONNE
            plan.raison = ("pas commencé : il finirait après "
                           f"{time.strftime('%H:%M', time.localtime(limite_file))}, "
                           "quand la carte doit être libre pour le briefing")
            rapport.arret_anticipe = rapport.arret_anticipe or plan.raison
            _consigner(journal, rapport)
            continue

        if not file.commencer(plan):
            _consigner(journal, rapport)
            continue
        _consigner(journal, rapport)

        try:
            _preparer_le_plan(plan, rapport.plans, composer, preparer_depart)
        except _DependanceRompue as e:
            # Pas un échec de rendu : rien n'a été tenté. Ne pas incrémenter
            # `echecs` — trois plans qui dépendent d'un même prédécesseur
            # manquant arrêteraient la file entière alors qu'un seul défaut
            # est en cause, et les plans indépendants qui suivent seraient
            # perdus pour rien.
            plan.etat = Etat.ABANDONNE
            plan.raison = str(e)
            _consigner(journal, rapport)
            continue
        except Exception as e:
            plan.etat = Etat.ECHOUE
            plan.raison = f"composition : {type(e).__name__}: {str(e)[:160]}"
            echecs += 1
            _consigner(journal, rapport)
            continue

        if plan.depend_de and plan.gabarit == "h3_visages":
            # La vidéo n'existait pas à la soumission : c'est ici qu'on sait s'il y a un visage à corriger. La vidéo
            # d'origine passe au plan suivant (l'agrandissement), au lieu de 11 min de carte pour la même image.
            from backend.studio.visages import rien_a_corriger
            rien = rien_a_corriger(plan.parametres)
            if rien:
                plan.etat = Etat.INDETERMINE
                plan.raison = f"pas rendu, vidéo d'origine gardée : {rien}"
                plan.fichiers = [next(p for p in rapport.plans if p.identifiant == plan.depend_de).fichiers[-1]]
                plan.fin = time.time()
                _consigner(journal, rapport)
                continue

        garde = reserver(besoin_octets) if reserver is not None else nullcontext(None)
        try:
            with garde as occupation:
                if not _carte_utilisable(plan, occupation):
                    if ARRET.is_set():  # « Tout arrêter » pendant l'attente de la carte : un arrêt, pas un échec
                        _arreter_le_plan(plan)
                    else:
                        echecs += 1
                    _consigner(journal, rapport)
                    continue

                debut_rendu = time.monotonic()
                limite = (plan.minutes,) if plan.minutes else ()
                # 2026-12-12 : un plantage du GPU (« GPU coredump », ComfyUI abandonne) a fait échouer la 2e
                # continuation de la Furie, et la même relance à la main est passée. Un plantage de ComfyUI pendant
                # le rendu est relancé une fois, sous la même réservation ; le second fait échouer le plan.
                # « Tout arrêter » redémarre aussi ComfyUI : pris pour un plantage, il relançait le rendu (2026-12-16).
                relance = ""
                for essai in (1, 2):
                    try:
                        identifiant = soumettre(plan.graphe, *limite)
                        rendu = attendre(identifiant, *limite)
                    except Exception as e:  # noqa: BLE001 — trié juste en dessous
                        if essai == 1 and not ARRET.is_set() and plantage_comfy(str(e)):
                            relance = f"ComfyUI a planté ({str(e)[:80]}), relancé une fois"
                            plan.raison = relance
                            if apres_plantage is not None:
                                apres_plantage()
                            continue
                        raise
                    if (essai == 1 and not ARRET.is_set() and not getattr(rendu, "acheve", False)
                            and plantage_comfy(str(getattr(rendu, "erreur", "")))):
                        relance = f"ComfyUI a planté ({getattr(rendu, 'erreur', '')[:80]}), relancé une fois"
                        plan.raison = relance
                        if apres_plantage is not None:
                            apres_plantage()
                        continue
                    break

                # Rendu en étapes : `soumettre` bloque pendant l'encodage et l'échantillonnage, et `rendu` ne
                # mesure que le décodage (80 s d'un plan qui en a pris 217, le 2026-11-18).
                plan.duree_s = max(float(getattr(rendu, "duree_s", 0.0)), time.monotonic() - debut_rendu)
                plan.pic_vram_octets = int(getattr(rendu, "pic_vram_octets", 0))
                plan.fichiers = list(getattr(rendu, "fichiers", []) or [])
                from backend.studio.etapes import jeton_de
                plan.jeton = jeton_de(identifiant)

                if ARRET.is_set() and not plan.fichiers:
                    _arreter_le_plan(plan)
                    _consigner(journal, rapport)
                    continue
                if not getattr(rendu, "acheve", False) or not plan.fichiers:
                    plan.etat = Etat.ECHOUE
                    plan.raison = (getattr(rendu, "erreur", "")
                                   or "aucun fichier produit")
                    echecs += 1
                    _consigner(journal, rapport)
                    continue

                plan.etat = Etat.RENDU
                echecs = 0

        except Exception as e:
            if ARRET.is_set():
                _arreter_le_plan(plan)
                _consigner(journal, rapport)
                continue
            from backend.studio.visages import sans_visage
            if sans_visage(plan, str(e)):
                # Rien à corriger dans cette plage : la Furie (images 383 à 430) a fait échouer le dernier morceau, et
                # le recollage ne se faisait jamais. La plage garde ses images d'origine.
                plan.etat = Etat.INDETERMINE
                plan.raison = "aucun visage dans cette plage : images d'origine gardées"
                plan.fin = time.time()
                if memoriser is not None:
                    memoriser(plan)
                _consigner(journal, rapport)
                continue
            plan.etat = Etat.ECHOUE
            plan.raison = f"{type(e).__name__}: {str(e)[:160]}"
            echecs += 1
            _consigner(journal, rapport)
            continue

        _relire_le_plan(plan, relire)
        if relance and relance not in plan.raison:
            plan.raison = f"{relance} · {plan.raison}" if plan.raison else relance
        plan.fin = time.time()
        if memoriser is not None:
            memoriser(plan)
        _consigner(journal, rapport)

    rapport.fin = time.time()
    if echecs >= ECHECS_AVANT_ARRET and not rapport.arret_anticipe:
        rapport.arret_anticipe = (
            f"{echecs} échecs consécutifs — la file s'est arrêtée plutôt que "
            "de passer la nuit à confirmer le même défaut")
    _consigner(journal, rapport)
    return rapport


def _arreter_le_plan(plan: Plan) -> None:
    """Un rendu coupé à la demande n'est pas un échec : il ne compte pas, et l'écran ne le montre pas en rouge."""
    plan.etat = Etat.ABANDONNE
    plan.raison = "rendu arrêté par l'opérateur"
    plan.fin = time.time()


def _taille_visee(parametres: dict[str, Any]) -> dict[str, int]:
    """Ce que le plan va rendre, pour que son image de départ y corresponde.

    Rendu vide plutôt que devinant quand le format est inconnu : recadrer
    au mauvais rapport serait pire que ne pas recadrer du tout.
    """
    try:
        from backend.studio.gabarits import FORMATS

        l, h = parametres.get("largeur"), parametres.get("hauteur")
        if l and h:
            return {"largeur": int(l), "hauteur": int(h)}
        f = parametres.get("format_")
        if f in FORMATS:
            l, h = FORMATS[f]
            return {"largeur": l, "hauteur": h}
    except Exception:
        logger.debug("taille visée illisible", exc_info=True)
    return {}


def deposer(source: str, gabarit: str = "") -> str:
    """Copier un rendu dans l'entrée de ComfyUI, sous un nom qui dit d'où il vient. Rend ce nom."""
    import hashlib
    import shutil

    from backend.studio import emplacements

    entree = emplacements.entree_comfy()
    if not entree:
        raise ValueError("dossier d'entrée de ComfyUI inconnu")
    base, ext = os.path.splitext(os.path.basename(source))
    marque = hashlib.sha1(f"{source}:{os.path.getmtime(source)}".encode()).hexdigest()[:8]
    nom = f"studio_{base[:60]}_{marque}{ext.lower()}"
    cible = os.path.join(entree, nom)
    if not os.path.isfile(cible):
        os.makedirs(entree, exist_ok=True)
        shutil.copyfile(source, cible + ".part")
        os.replace(cible + ".part", cible)
    return nom


class _DependanceRompue(RuntimeError):
    """Le plan dont celui-ci repart n'a rien laissé d'exploitable."""


def _preparer_le_plan(
    plan: Plan,
    tous: list[Plan],
    composer: Optional[Callable[..., dict]],
    preparer_depart: Optional[Callable[[str, str], str]],
) -> None:
    """Résoudre la dépendance et composer le graphe, dans cet ordre.

    Rien n'est fait pour un plan qui porte déjà son graphe : la voie de
    Hermes Agent reste exactement ce qu'elle était.

    L'ordre compte. Composer d'abord puis injecter l'image obligerait à
    connaître la forme du graphe ici, alors que `gabarits` est le seul
    endroit qui doive la connaître.
    """
    if plan.graphe:
        return
    if not plan.gabarit:
        raise ValueError("ni graphe ni gabarit")
    if composer is None:
        raise ValueError("plan décrit par gabarit mais aucun compositeur")

    parametres = dict(plan.parametres)

    if plan.depend_de:
        source = next((p for p in tous if p.identifiant == plan.depend_de), None)
        if source is None:
            raise _DependanceRompue(
                f"dépend de « {plan.depend_de} », qui n'est pas dans cette file")
        # `is` sur la liste : un plan ne peut dépendre que de ce qui est
        # déjà rendu, donc d'un plan placé avant lui. Une dépendance vers
        # l'aval attendrait un fichier qui n'existera jamais.
        if tous.index(source) >= tous.index(plan):
            raise _DependanceRompue(
                f"dépend de « {plan.depend_de} », qui vient après lui")
        # Un plan rejeté par le relecteur a bien rendu son fichier, et la continuité prime : le 2026-11-18, le
        # relecteur a rejeté six plans conformes sur six, et chaque plan enchaîné derrière eux aurait été abandonné.
        if source.etat not in (Etat.RENDU, Etat.RETENU, Etat.INDETERMINE, Etat.REJETE):
            raise _DependanceRompue(
                f"« {plan.depend_de} » n'a pas abouti ({source.etat.value}) — "
                "ce plan repartirait du bruit, et la rupture de continuité "
                "ne se verrait qu'au montage")
        if not source.fichiers:
            raise _DependanceRompue(
                f"« {plan.depend_de} » n'a produit aucun fichier")
        from backend.studio import workflows
        lien = workflows.enchainement(plan.gabarit)
        if lien and lien[1] == "video":
            parametres[lien[0]] = deposer(source.fichiers[-1], plan.gabarit)
        elif preparer_depart is None:
            raise ValueError("plan enchaîné mais aucun préparateur de départ")
        elif lien or plan.gabarit in workflows.lister():
            if not lien:
                raise ValueError(f"le workflow {plan.gabarit} ne repart pas d'une image : "
                                 "il ne peut pas être enchaîné")
            # Sans recadrage : H3 ramène lui-même l'image à la taille du plan, et une image clé de 4 Mpx réduite ici
            # à 544×960 ne serait plus une bonne <Picture 1>.
            parametres[lien[0]] = preparer_depart(source.fichiers[-1], f"depart_{plan.identifiant}")
        else:
            # Les dimensions visées voyagent avec la demande : sans elles, une
            # image de rapport différent — une référence SDXL, typiquement —
            # serait **étirée** par `LTXVImgToVideo`, qui redimensionne sans
            # recadrer. Rien ne le dirait, et ça se verrait sur un visage.
            parametres["image_depart"] = preparer_depart(
                source.fichiers[-1], f"depart_{plan.identifiant}", **_taille_visee(parametres))

    plan.parametres = parametres
    plan.graphe = composer(plan.gabarit, plan.consigne, **parametres)


def _carte_utilisable(plan: Plan, occupation: Any) -> bool:
    """La carte est-elle réellement disponible pour ce plan ?

    Renvoie faux **et** renseigne le plan, pour que l'appelant n'ait pas à
    dupliquer le motif. Refuser un rendu vaut mieux que le lancer en
    débordement : il aboutirait, dix-sept fois plus lentement, et la nuit
    y passerait pour trois plans au lieu de dix.
    """
    if occupation is None:
        return True
    if not getattr(occupation, "obtenu", True):
        plan.etat = Etat.ECHOUE
        plan.raison = getattr(occupation, "detail", "") or "la carte est déjà réservée"
        return False
    if getattr(occupation, "liberation_douteuse", False):
        plan.etat = Etat.ECHOUE
        plan.raison = getattr(occupation, "detail", "") or "VRAM insuffisante"
        return False
    return True


def _relire_le_plan(plan: Plan, relire: Optional[Callable[[str, str], Any]]) -> None:
    """Confronter le fichier rendu à sa consigne.

    Un plan non relu reste `indetermine`. Le compter comme réussi serait
    exactement le `success: True` au-dessus d'un workspace vide que ce
    dépôt a déjà payé cinq fois.
    """
    if relire is None:
        plan.etat = Etat.INDETERMINE
        plan.raison = "aucun relecteur fourni"
        return

    if not plan.consigne.strip():
        # Sans consigne il n'y a rien à quoi comparer. Interroger quand
        # même reviendrait à demander au modèle de juger une image contre
        # une invite vide : il répondrait, et sa réponse ne voudrait rien
        # dire — le pire des deux cas, puisqu'elle porterait une
        # confiance.
        plan.etat = Etat.INDETERMINE
        plan.raison = "aucune consigne : rien à quoi comparer le plan"
        return

    try:
        v = relire(plan.fichiers[0], plan.consigne)
    except Exception as e:
        plan.etat = Etat.INDETERMINE
        plan.raison = f"relecture impossible — {type(e).__name__}"
        return

    plan.confiance = int(getattr(v, "confiance", 0))
    plan.defauts = list(getattr(v, "defauts", []) or [])
    correspond = getattr(v, "correspond", None)

    if correspond is True:
        plan.etat = Etat.RETENU
    elif correspond is False:
        plan.etat = Etat.REJETE
        plan.raison = getattr(v, "raison", "") or "ne correspond pas à la consigne"
    else:
        # Ni retenu ni rejeté : le relecteur n'a pas pu conclure, et le
        # dire vaut mieux que de trancher à sa place.
        plan.etat = Etat.INDETERMINE
        plan.raison = getattr(v, "raison", "") or "relecture non concluante"


#: La carte doit être libre avant le briefing, pas à l'heure pile : son
#: modèle se charge avant que l'agent ne rédige (« GPU libre avant 4 h 30 »
#: pour le briefing de 5 h, 2026-10-22).
MARGE_BRIEFING_S = 30 * 60.0


def echeance_du_briefing(maintenant: Optional[float] = None,
                         routines: Optional[dict[str, dict]] = None) -> Optional[float]:
    """L'heure où la carte doit être libre, lue dans la routine du briefing.

    Lue et non recopiée : l'opérateur change l'heure du briefing depuis le
    cockpit (`briefing.creer`), et une file réglée sur l'ancienne heure
    tiendrait la carte pendant le nouveau. `None` sans briefing actif ou
    lisible : la file ne s'invente pas d'échéance.
    """
    import datetime

    try:
        if routines is None:
            from backend.services import routines_agent
            routines = routines_agent.routines_du_disque()
        from backend.services import briefing, routines_agent as ra
        expr = next(
            (str((j.get("schedule") or {}).get("expr") or "")
             for jid, j in routines.items()
             if ra.genre_de(str(jid)) == briefing.GENRE and j.get("enabled", True)),
            "")
        minute, heure, *reste = expr.split()
        if reste != ["*", "*", "*"]:
            return None
        mm, hh = int(minute), int(heure)
    except Exception:
        return None
    maintenant = time.time() if maintenant is None else maintenant
    jour = datetime.datetime.fromtimestamp(maintenant)
    cible = jour.replace(hour=hh, minute=mm, second=0, microsecond=0)
    if cible.timestamp() - MARGE_BRIEFING_S <= maintenant:
        cible += datetime.timedelta(days=1)
    return cible.timestamp() - MARGE_BRIEFING_S


def relecture_active() -> bool:
    """La relecture automatique des rendus, coupée par défaut depuis le 2026-12-06 (`HERMES_STUDIO_RELECTURE=1` la rétablit)."""
    return os.environ.get("HERMES_STUDIO_RELECTURE", "0") == "1"


def atelier(
    plans: list[Plan],
    *,
    base_comfy: str = "http://127.0.0.1:8188",
    minutes_par_plan: float = 45.0,
    besoin_octets: int = BESOIN_RENDU_OCTETS,
    attente_carte_s: float = 900.0,
    journal: Optional[str] = None,
    echeance: Optional[float] = None,
    file: Optional[FileVivante] = None,
) -> Rapport:
    """La file de nuit branchée sur la vraie machine.

    Sans `echeance`, c'est la carte libre avant le prochain briefing
    (`echeance_du_briefing`).

    C'est le seul endroit qui connaisse ComfyUI, l'arbitrage et le
    relecteur à la fois ; `derouler` n'en sait rien et reste éprouvable
    sans eux.

    `attente_carte_s` vaut quinze minutes et non zéro : un travail de nuit
    peut patienter derrière une mission, là où une requête d'interface
    doit renoncer tout de suite.
    """
    from backend.studio.arbitrage import carte_reservee, pic_gpu_du_processus
    from backend.studio.comfyui import ComfyUI, pid_du_serveur
    from backend.studio.enchainement import preparer_depart
    from backend.studio.gabarits import composer
    from backend.studio.relecteur import relire
    from backend.studio.continuation import recoller_si_continuation
    from backend.studio.defauts import apres_rendu
    from backend.studio.visages import recoller_si_morceaux
    from backend.studio.rendus import envoyer_si_demande, memoriser, prevenir

    comfy = ComfyUI(base_comfy)
    if pid_du_serveur() is None:
        logger.warning(
            "processus ComfyUI introuvable : les pics de VRAM ne seront pas "
            "mesurés. Un rendu qui déborde passera alors pour un rendu lent.")

    def sonde() -> Optional[int]:
        # Le processus est relu à chaque mesure : ComfyUI est relancé entre deux étapes, et le pic restait vide
        # parce qu'on interrogeait celui du début.
        pid = pid_du_serveur()
        return pic_gpu_du_processus(pid) if pid else None

    return derouler(
        plans,
        soumettre=lambda graphe, minutes=minutes_par_plan: _soumettre_si_complet(comfy, graphe, minutes),
        attendre=lambda i, minutes=minutes_par_plan: comfy.attendre(
            i, minutes=minutes, sonde_vram=sonde),
        # 2026-12-06 (décision de l'opérateur) : c'est lui qui valide images et vidéos. Le relecteur chargeait le rôle
        # vision (Bonsai 27B, ~13 Gio) après chaque rendu, se trompait souvent, et prenait la carte à la passe suivante
        # lancée hors file. Sans relecteur, un plan rendu reste `indetermine` : rien n'est compté réussi à sa place.
        relire=(lambda fichier, consigne: relire(fichier, consigne)) if relecture_active() else None,
        reserver=lambda besoin: (_attendre_comfy(comfy, attente_carte_s),
                                 carte_reservee(besoin, attente_max_s=attente_carte_s, rendre=comfy.liberer,
                                                abandonner=ARRET.is_set))[1],
        besoin_octets=besoin_octets,
        journal=journal,
        composer=composer,
        preparer_depart=preparer_depart,
        echeance=echeance if echeance is not None else echeance_du_briefing,
        duree_plan_s=minutes_par_plan * 60.0,
        file=file,
        # `apres_rendu` : la vignette et le contrôle automatique se préparent dans un fil à part, sur le processeur.
        memoriser=lambda plan: (recoller_si_continuation(plan), recoller_si_morceaux(plan), memoriser(plan),
                                envoyer_si_demande(plan), apres_rendu(plan)),
        apres_plantage=lambda: _attendre_relance_comfy(comfy),
        signaler=prevenir,
    )


def plantage_comfy(texte: str) -> bool:
    """Le serveur a disparu pendant le rendu (plantage du GPU, processus tué), pas un graphe refusé ni un rendu trop long."""
    return "ne connaît plus ce rendu" in texte or "ComfyUI ne répond plus" in texte


def _attendre_relance_comfy(comfy: Any, attente_max_s: float = 180.0, pause_s: float = 3.0) -> None:
    """Après un plantage, systemd relance ComfyUI : attendre qu'il réponde avant de resoumettre."""
    if os.name == "nt":  # sous Windows, personne ne le relance : le plan attendait trois minutes puis échouait (2026-12-28)
        comfy.relancer()
    fin = time.monotonic() + attente_max_s
    while time.monotonic() < fin:
        try:
            comfy._lire("/queue", delai=5)
            return
        except Exception:  # noqa: BLE001 — il redémarre
            time.sleep(pause_s)


def _attendre_comfy(comfy: Any, attente_max_s: float, pause_s: float = 10.0) -> None:
    """Laisser finir un rendu soumis à ComfyUI en dehors de cette file (script, éditeur de graphes).

    Le bail de l'ordonnanceur ne le connaît pas : le plan partait aussitôt, trouvait la carte pleine et échouait.
    """
    from backend.studio.comfyui import en_demarrage

    fin = time.monotonic() + attente_max_s
    while time.monotonic() < fin and not ARRET.is_set():
        f = comfy.file()
        if not (f.get("en_cours") or f.get("en_attente") or en_demarrage()):  # relancé après chaque rendu, il met vingt secondes à revenir
            return
        time.sleep(pause_s)


def _soumettre_si_complet(comfy: Any, graphe: dict, minutes: float = 45.0) -> str:
    """Un modèle absent ne se découvre sinon qu'à l'exécution, plan après plan.

    `minutes` borne chaque étape : sans lui, elles gardaient 45 min quel que soit `minutes_par_plan`, et un
    échantillonnage de 45 min 05 a été coupé alors que la file en accordait 90 (2026-12-05).
    """
    from backend.studio.workflows import manquants

    absents = manquants(graphe)
    if absents:
        raise ValueError("modèles absents de ComfyUI : " + ", ".join(absents))
    from backend.studio.etapes import soumettre_en_etapes
    return soumettre_en_etapes(comfy, graphe, minutes_rendu=minutes)


def _consigner(chemin: Optional[str], rapport: Rapport) -> None:
    """Écrire le rapport, sans jamais faire échouer la file pour autant."""
    if not chemin:
        return
    try:
        os.makedirs(os.path.dirname(chemin) or ".", exist_ok=True)
        # Remplacé d'un coup : l'écran relit ce fichier toutes les quelques secondes pendant qu'il s'écrit.
        with open(chemin + ".part", "w", encoding="utf-8") as f:
            json.dump(
                {"debut": rapport.debut, "fin": rapport.fin,
                 "duree_s": rapport.duree_s,
                 "arret_anticipe": rapport.arret_anticipe,
                 "compte": rapport.compte(),
                 "plans": [{**asdict(p), "etat": p.etat.value}
                           for p in rapport.plans]},
                f, ensure_ascii=False, indent=2)
        os.replace(chemin + ".part", chemin)
    except OSError:
        logger.debug("journal de nuit non écrit", exc_info=True)
