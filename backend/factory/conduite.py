"""La conduite d'un rôle : ce que la Factory règle d'après ce que le rôle produit et le modèle qui le sert.

Jusqu'au 2026-11-11, un seul plafond valait pour tous les rôles et tous les modèles : 6 000 jetons de réflexion par appel,
22 000 de sortie. Mesuré sur le banc du 2026-11-07 (`experiments/banc-factory`, sessions lues dans `~/.hermes/state.db`) :

- SPEC_WRITER, m9 : 575 s dont 60 d'écriture. Deux réflexions arrêtées à 6 000 jetons (180 s chacune) : le modèle y rédigeait
  la spécification entière, critères compris, puis la recommençait dans sa réponse.
- SECURITY_REVIEW, m9 : 841 s pour un verdict de 2 007 caractères ; quatre appels sur six entre 4 000 et 6 000 jetons de
  réflexion.
- La construction ne pesait que 20 à 35 % de la durée d'un travail.

Un rôle qui rend une page (spécification, plan, verdict) n'a pas besoin de la réflexion d'un rôle qui écrit un site d'un seul
`write_file` : la conduite se choisit par **classe de rôle**, et se corrige par **modèle** (`config/factory_conduite.yaml`),
parce qu'un modèle qui brouillonne dans sa réflexion et un modèle laconique ne se bornent pas au même endroit.

Les délais suivent le **débit mesuré** du modèle (le relais le lit dans les `timings` de llama-server) : le même plafond de
40 min coupait une revue saine servie à 9,5 tok/s (m5 du 2026-11-07) et laissait tourner 40 min une revue perdue servie à 45.

Ce module ne choisit ni les outils ni les actions de l'agent : il borne des budgets, comme le faisait la constante.
"""
from __future__ import annotations

import logging
import statistics
import threading
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

import yaml

logger = logging.getLogger("hermes_os.factory.conduite")

FICHIER = Path(__file__).resolve().parents[2] / "config" / "factory_conduite.yaml"

CADRAGE, TESTS, CONSTRUCTION, JUGEMENT = "cadrage", "tests", "construction", "jugement"
CLASSES = (CADRAGE, TESTS, CONSTRUCTION, JUGEMENT)

_CLASSE_DU_ROLE = {
    "SPEC_WRITER": CADRAGE, "MISSION_PLANNING": CADRAGE,
    "TEST_DESIGNER": TESTS,
    "FACTORY_BUILDER": CONSTRUCTION, "TARGETED_REPAIR": CONSTRUCTION,
}

#: Le plafond d'avant, gardé pour ce qu'on ne sait pas classer : jamais plus large qu'hier.
RAISONNEMENT_MAX = 6_000
SORTIE_MAX = 16_000
#: Sous ce plancher, la réflexion ne tient plus un plan d'action : le modèle agit sans avoir lu sa consigne jusqu'au bout.
RAISONNEMENT_MIN = 400

#: Sans mesure ni valeur déclarée. Le plus lent des modèles servis à la Factory décode autour de 20 tok/s.
DEBIT_PAR_DEFAUT = 20.0
#: Un débit se lit sur des appels qui ont vraiment décodé : un appel de 40 jetons mesure le démarrage, pas le modèle.
JETONS_MIN_POUR_MESURER = 200
ECHANTILLONS = 40
ECHANTILLONS_MIN = 5


@dataclass(frozen=True)
class Conduite:
    classe: str
    #: Jetons de réflexion par appel de modèle.
    raisonnement: int
    #: Jetons de réponse par appel, réflexion non comprise.
    sortie: int
    #: Jetons qu'une intervention entière peut raisonnablement générer : sert au délai, pas à couper un appel.
    jetons_intervention: int

    @property
    def sortie_totale(self) -> int:
        return self.raisonnement + self.sortie

    def en_dict(self) -> dict[str, Any]:
        return {"classe": self.classe, "raisonnement": self.raisonnement, "sortie": self.sortie,
                "jetons_intervention": self.jetons_intervention}


_DEFAUTS: dict[str, dict[str, int]] = {
    CADRAGE: {"raisonnement": 1_500, "sortie": 6_000, "jetons_intervention": 9_000},
    TESTS: {"raisonnement": 4_500, "sortie": 16_000, "jetons_intervention": 24_000},
    CONSTRUCTION: {"raisonnement": RAISONNEMENT_MAX, "sortie": SORTIE_MAX, "jetons_intervention": 60_000},
    # 2 000 coupait plus de la moitié des relectures justes d'Inkling (médiane 2 749 jetons, banc par niveaux du 2026-12) :
    # un juge interrompu rend un avis à moitié pensé. Toujours sous celui qui écrit les tests (m9), et une revue perdue
    # n'attend pas plus de 15 min sur un modèle rapide (m5).
    JUGEMENT: {"raisonnement": 4_000, "sortie": 4_000, "jetons_intervention": 16_000},
}

_verrou = threading.RLock()
_config: tuple[float, dict[str, Any]] | None = None
_roles_en_cours: dict[str, str] = {}
_debits: dict[str, deque[float]] = {}


def classe_du_role(role_id: str) -> str:
    """Tout rôle de revue, d'audit ou de diagnostic juge : il lit et rend un verdict."""
    return _CLASSE_DU_ROLE.get((role_id or "").upper(), JUGEMENT)


def _surcouche() -> Optional[Path]:
    """Les réglages que l'opérateur a acceptés de l'auto-réglage (`autoreglage.py`), hors du fichier versionné."""
    try:
        from backend.factory import autoreglage

        return autoreglage.fichier_applique()
    except Exception:  # noqa: BLE001
        return None


def _fusion(base: dict[str, Any], dessus: dict[str, Any]) -> dict[str, Any]:
    fusion = dict(base)
    for cle, valeur in dessus.items():
        fusion[cle] = _fusion(fusion[cle], valeur) if isinstance(valeur, dict) and isinstance(fusion.get(cle), dict) else valeur
    return fusion


def _charger() -> dict[str, Any]:
    global _config
    surcouche = _surcouche()
    try:
        mtime = FICHIER.stat().st_mtime
    except OSError:
        mtime = None
    try:
        mtime_s = surcouche.stat().st_mtime if surcouche is not None else None
    except OSError:
        mtime_s = None
    if mtime is None and mtime_s is None:
        return {}
    with _verrou:
        if _config is not None and _config[0] == (mtime, mtime_s):
            return _config[1]
    donnees: dict[str, Any] = {}
    for f, m in ((FICHIER, mtime), (surcouche, mtime_s)):
        if m is None:
            continue
        try:
            lu = yaml.safe_load(f.read_text(encoding="utf-8")) or {}
            if not isinstance(lu, dict):
                raise ValueError("la racine doit être une table")
            donnees = _fusion(donnees, lu)
        except Exception:  # noqa: BLE001 — un fichier de réglage illisible ne bloque jamais un travail
            logger.warning("%s illisible : ignoré", f, exc_info=True)
    with _verrou:
        _config = ((mtime, mtime_s), donnees)
    return donnees


def _entier(valeur: Any, defaut: int, plancher: int, plafond: int) -> int:
    try:
        v = int(valeur)
    except (TypeError, ValueError):
        return defaut
    return max(plancher, min(plafond, v))


def pour(role_id: str, modele: str = "") -> Conduite:
    """La conduite du rôle servi par `modele` : défaut de sa classe, puis le fichier, puis la correction du modèle."""
    classe = classe_du_role(role_id)
    config = _charger()
    valeurs = dict(_DEFAUTS[classe])
    for source in ((config.get("classes") or {}).get(classe),
                   (((config.get("modeles") or {}).get(modele) or {}).get(classe) if modele else None)):
        if isinstance(source, dict):
            valeurs.update({k: v for k, v in source.items() if k in valeurs})
    return Conduite(
        classe=classe,
        raisonnement=_entier(valeurs["raisonnement"], _DEFAUTS[classe]["raisonnement"], RAISONNEMENT_MIN, RAISONNEMENT_MAX),
        sortie=_entier(valeurs["sortie"], _DEFAUTS[classe]["sortie"], 1_000, SORTIE_MAX),
        jetons_intervention=_entier(valeurs["jetons_intervention"], _DEFAUTS[classe]["jetons_intervention"], 2_000, 400_000))


# ── Quel rôle parle dans cette session ───────────────────────────────────────────────────────────────────────────────


def annoncer(portee: str, role_id: str) -> None:
    """L'orchestrateur dit quel rôle va parler dans la session `portee` : le cadrage en fait passer trois par la même."""
    with _verrou:
        _roles_en_cours[portee] = role_id
        if len(_roles_en_cours) > 512:  # un backend qui vit des semaines
            for cle in list(_roles_en_cours)[:256]:
                del _roles_en_cours[cle]


def role_de_la_session(cle: str) -> str:
    """Le rôle qui parle dans la session de relais `cle` (`travail:<portee>[:<tâche>]`). Vide si ce n'est pas la Factory."""
    if not cle.startswith("travail:"):
        return ""
    reste = cle[len("travail:"):]
    with _verrou:
        connues = sorted((p for p in _roles_en_cours if reste == p or reste.startswith(p + ":")), key=len, reverse=True)
        if connues:
            return _roles_en_cours[connues[0]]
    # Backend redémarré au milieu d'un travail : la portée nomme encore le rôle, sauf pour le cadrage.
    segments = reste.split(":")
    nom = segments[1] if len(segments) > 1 else ""
    return "SPEC_WRITER" if nom == "CADRAGE" else nom


def pour_session(cle: str, modele: str = "") -> Optional[Conduite]:
    role = role_de_la_session(cle)
    return pour(role, modele) if role else None


# ── Débit mesuré ─────────────────────────────────────────────────────────────────────────────────────────────────────


#: Un appel décodé sous cette part du débit sain de son modèle signale une machine affamée, pas un modèle lent.
PART_DEBIT_EFFONDRE = 0.5
#: Une alerte par modèle au plus dans cet intervalle : un travail affamé en produirait une par appel.
ALERTE_DEBIT_INTERVALLE_S = 600.0
_alertes_debit: deque[dict[str, Any]] = deque(maxlen=50)
_derniere_alerte: dict[str, float] = {}


def _debit_sain(modele: str, mesures: list[float]) -> float | None:
    """Le débit déclaré ; sinon le 9e décile des mesures (une médiane suivrait la machine affamée vers le bas)."""
    declare = ((_charger().get("modeles") or {}).get(modele) or {}).get("debit_tok_s")
    try:
        if declare and float(declare) > 0:
            return float(declare)
    except (TypeError, ValueError):
        pass
    if len(mesures) >= ECHANTILLONS_MIN:
        return sorted(mesures)[int(0.9 * (len(mesures) - 1))]
    return None


def _machine() -> dict[str, float]:
    res: dict[str, float] = {}
    try:
        for ligne in Path("/proc/meminfo").read_text(encoding="utf-8").splitlines():
            if ligne.startswith("MemAvailable:"):
                res["ram_dispo_gio"] = round(int(ligne.split()[1]) / 1024 ** 2, 2)
        res["zram_gio"] = round(int(Path("/sys/block/zram0/mm_stat").read_text(encoding="utf-8").split()[2]) / 1024 ** 3, 2)
    except (OSError, IndexError, ValueError):
        pass
    return res


def alertes_debit() -> list[dict[str, Any]]:
    """Les effondrements de débit relevés depuis le démarrage, du plus récent au plus ancien."""
    with _verrou:
        return list(reversed(_alertes_debit))


def noter_debit(modele: str, jetons: int, tok_s: float) -> None:
    """Un appel de la Factory vient de finir : `tok_s` est le débit de décodage que llama-server a mesuré.

    Sous la moitié du débit sain, une alerte, avec la RAM et le zram du moment. Le 2026-11-12, Gyro est tombé de 33 à
    7 tok/s sans une erreur : le zram avait pris la RAM de son cache d'experts. Un rôle lent accusait alors le modèle."""
    if not modele or jetons < JETONS_MIN_POUR_MESURER or not tok_s or tok_s <= 0:
        return
    with _verrou:
        mesures = list(_debits.get(modele) or ())
        _debits.setdefault(modele, deque(maxlen=ECHANTILLONS)).append(float(tok_s))
    sain = _debit_sain(modele, mesures)
    if not sain or tok_s >= PART_DEBIT_EFFONDRE * sain:
        return
    import time

    maintenant = time.time()
    with _verrou:
        if maintenant - _derniere_alerte.get(modele, 0.0) < ALERTE_DEBIT_INTERVALLE_S:
            return
        _derniere_alerte[modele] = maintenant
    alerte = {"t": maintenant, "modele": modele, "tok_s": round(float(tok_s), 1), "sain_tok_s": round(sain, 1),
              **_machine()}
    with _verrou:
        _alertes_debit.append(alerte)
    logger.warning("débit effondré : %s à %.1f tok/s pour %.1f sain (RAM dispo %s Gio, zram %s Gio)", modele, tok_s,
                   sain, alerte.get("ram_dispo_gio", "?"), alerte.get("zram_gio", "?"))
    try:
        from backend.factory.evenements import publier

        publier("debit_effondre", alerte)
    except Exception:  # l'alerte est déjà gardée et journalisée
        logger.debug("alerte de débit non publiée", exc_info=True)


def debit(modele: str) -> tuple[float, str]:
    """`(tok/s, source)` : la médiane des appels récents, sinon la valeur déclarée, sinon le défaut prudent."""
    with _verrou:
        mesures = list(_debits.get(modele) or ())
    if len(mesures) >= ECHANTILLONS_MIN:
        return statistics.median(mesures), "mesure"
    # Juste après un redémarrage : les appels consignés sur le disque, avant toute valeur déclarée.
    try:
        from backend.factory import telemetrie

        consigne = telemetrie.debit_median(modele, minimum=ECHANTILLONS_MIN, jetons_min=JETONS_MIN_POUR_MESURER,
                                           derniers=ECHANTILLONS) if modele else None
    except Exception:  # noqa: BLE001
        consigne = None
    if consigne:
        return consigne, "consigne"
    declare =((_charger().get("modeles") or {}).get(modele) or {}).get("debit_tok_s")
    try:
        if declare and float(declare) > 0:
            return float(declare), "declare"
    except (TypeError, ValueError):
        pass
    return DEBIT_PAR_DEFAUT, "defaut"


def delai(role_id: str, modele: str, plafond_s: float, plancher_s: float = 300.0) -> float:
    """Le temps qu'une intervention saine de ce rôle peut prendre sur ce modèle, jamais au-delà de `plafond_s`.

    Deux fois les jetons attendus, au débit du modèle : la marge couvre le préremplissage, les outils et un débit qui
    baisse quand la fenêtre se remplit (Tiel : 45 tok/s à vide, 20 à 259k)."""
    c = pour(role_id, modele)
    tok_s, _ = debit(modele)
    return min(plafond_s, max(plancher_s, 2.0 * c.jetons_intervention / max(1.0, tok_s)))


def vue() -> dict[str, Any]:
    """Ce que l'écran et le rapport montrent : les classes, les corrections par modèle, les débits connus."""
    config = _charger()
    with _verrou:
        modeles = sorted({*(config.get("modeles") or {}), *_debits})
    return {"classes": {c: pour({CADRAGE: "SPEC_WRITER", TESTS: "TEST_DESIGNER", CONSTRUCTION: "FACTORY_BUILDER",
                                 JUGEMENT: "CODE_REVIEW"}[c]).en_dict() for c in CLASSES},
            "modeles": {m: {"debit_tok_s": round(debit(m)[0], 1), "source": debit(m)[1],
                            "corrections": {k: v for k, v in ((config.get("modeles") or {}).get(m) or {}).items()
                                            if k in CLASSES}} for m in modeles}}


def _reinitialiser_pour_tests() -> None:
    global _config
    with _verrou:
        _config = None
        _roles_en_cours.clear()
        _debits.clear()


__all__ = ["Conduite", "annoncer", "classe_du_role", "debit", "delai", "noter_debit", "pour", "pour_session",
           "role_de_la_session", "vue", "CLASSES", "FICHIER"]
