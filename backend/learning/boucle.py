"""Diagnostic → plan → banc → approbation → application (§9.3 Lot D, item 21).

Le moteur d'évolution de HOS-058 (`backend/evolution/`) a la même forme et
aucun applicateur : ses propositions restent `APPROVED` sans rien changer,
et c'est voulu depuis qu'on l'a vu afficher « +20 % appliqué » pour des
changements qui n'avaient pas eu lieu. Cette boucle-ci est plus petite et
va jusqu'au bout, sur trois cibles qu'elle sait mesurer, appliquer et
rétablir :

- **`laya.seuil_oui`, `laya.seuil_exigeant`.** Diagnostic : les
  probabilités *mesurées* de Laya sur les jeux de réglage
  (`backend/learning/jeux.py`), et le seuil qui y décide le mieux sans une
  seule erreur. Banc : la décision rejouée par le code de production
  (`resolve_task_type` + `client.decider`) sur les jeux de **contrôle**,
  avant et après — le contrôle ne doit reculer sur rien.
- **`routage.<type de tâche>`.** Diagnostic : les avis de l'opérateur
  (item 20) — un premier rôle dont le modèle cumule assez de pouces bas.
  Plan : le candidat suivant de la même liste, d'un autre modèle, passe
  devant. Banc : le Benchmark Suite (`compare_candidate`) sur preuves
  mesurées ; sans preuve du candidat, la proposition reste « à mesurer »
  et dit quoi lancer.

Rien n'est appliqué sans l'accord d'Aegis (`reglage_appris`, validation
humaine obligatoire : l'agent détient le jeton d'API). Après application,
le réglage est relu par le **chemin réel** — Laya reclasse par
`client.seuils()`, le routeur redécide — et l'écart à la prédiction est
consigné. Rétablir retire la clé de la surcouche : on revient au catalogue
livré, sans approbation.

Ni modèle juge ni enseignant : le diagnostic est un calcul sur des mesures.
Hermes OS ne règle ici que ses propres réglages, jamais le raisonnement de
l'agent.
"""
from __future__ import annotations

import json
import logging
import secrets
import threading
import time
from pathlib import Path
from typing import Any, Callable, Optional

from backend.learning import jeux, reglages

logger = logging.getLogger("hermes_os.learning.boucle")

ACTION_AEGIS = "reglage_appris"

#: Grille des seuils essayés. Au centième : Laya ne rend pas mieux.
GRILLE = [round(0.50 + 0.01 * i, 2) for i in range(50)]

#: Un changement de seuil plus petit n'est pas une proposition : à cette
#: taille de jeu, il ne déplace aucune décision.
ECART_MIN = 0.01

#: Assez d'avis pour qu'un taux veuille dire quelque chose, et un taux de
#: pouces bas qui ne se lit pas comme du bruit. Volontairement prudents :
#: une proposition de trop coûte une approbation ; un routage changé sur
#: trois avis coûterait la confiance dans la boucle.
AVIS_MIN = 8
TAUX_NEGATIF_MIN = 0.4

#: Tolérance de non-régression sur les axes du Benchmark Suite, en points.
TOLERANCE_POINTS = 2.0

#: Type de tâche → rôle du Benchmark Suite qui le mesure. Une hypothèse
#: écrite plutôt que supposée : les batteries `code`, `reasoning`,
#: `orchestrator`, `vision` et `turbo` (tâches courtes) existent ; le reste
#: se mesure sur `standard`.
ROLE_DE_BANC = {
    "code_analysis": "code", "code_generation": "code", "code_refactor": "code",
    "reasoning": "reasoning", "verification": "reasoning",
    "planning": "orchestrator", "vision": "vision",
    "classification": "turbo", "extraction": "turbo", "rephrase": "turbo",
    "summary_short": "turbo",
}

_ETIQUETTE = {"summary": "summary_short"}

PROPOSEE, REFUSEE, A_MESURER = "proposee", "refusee_par_le_banc", "a_mesurer"
APPROBATION_REQUISE, APPLIQUEE, RETABLIE, REMPLACEE = (
    "approbation_requise", "appliquee", "retablie", "remplacee")


class PropositionRefusee(ValueError):
    pass


class LayaIndisponible(RuntimeError):
    pass


# ---------------------------------------------------------------------------
# Banc de routage : la décision de production, rejouée
# ---------------------------------------------------------------------------

def _messages() -> list[str]:
    vus: dict[str, None] = {}
    for jeu in (jeux.ROUTAGE_REGLAGE, jeux.ROUTAGE_CONTROLE,
                jeux.EXIGEANT_REGLAGE, jeux.EXIGEANT_CONTROLE):
        for message, _ in jeu:
            vus.setdefault(message, None)
    return list(vus)


def probabilites_mesurees(lire: Optional[Callable[[str], Optional[dict]]] = None) -> dict[str, dict]:
    """Les probabilités de Laya pour chaque message des jeux, lues au
    service. Une seule absence suffit à refuser : un banc sur la moitié
    des messages ne se compare pas à un banc entier."""
    from backend.integrations.laya import client

    lire = lire or client.probabilites
    sortie: dict[str, dict] = {}
    for message in _messages():
        probas = lire(message)
        if probas is None:
            raise LayaIndisponible("Laya ne répond pas : aucun banc possible sans ses probabilités")
        sortie[message] = probas
    return sortie


def mesurer(probas: dict[str, dict], seuil_oui: float, seuil_exigeant: float) -> dict:
    """Le banc : `resolve_task_type` de production, Laya remplacée par sa
    décision (`client.decider`) sur les probabilités mesurées.

    Sur les jeux de routage, `conversation_exigeante` compte pour
    `conversation` : l'exigence se juge sur ses jeux à elle, étiquetés pour
    ça — les jeux de routage ne l'ont pas été."""
    from backend.core.task_type_resolver import resolve_task_type
    from backend.integrations.laya.client import TACHE_EXIGEANTE, decider

    def laya(message: str):
        return decider(probas[message], seuil_oui, seuil_exigeant)

    def routage(jeu) -> dict:
        justes = erreurs_laya = par_laya = 0
        for message, etiquette in jeu:
            r = resolve_task_type(message, laya=laya)
            obtenu = "conversation" if r.task_type == TACHE_EXIGEANTE else r.task_type
            bon = obtenu == _ETIQUETTE.get(etiquette, etiquette)
            justes += bon
            if r.source == "laya":
                par_laya += 1
                erreurs_laya += not bon
        return {"justes": justes, "total": len(jeu), "par_laya": par_laya,
                "erreurs_laya": erreurs_laya}

    def exigence(jeu) -> dict:
        vp = fp = 0
        for message, etiquette in jeu:
            exigeante = resolve_task_type(message, laya=laya).task_type == TACHE_EXIGEANTE
            vp += exigeante and etiquette == 1
            fp += exigeante and etiquette == 0
        return {"vrais_positifs": vp, "faux_positifs": fp,
                "positifs": sum(e == 1 for _, e in jeu), "negatifs": sum(e == 0 for _, e in jeu)}

    return {"routage_reglage": routage(jeux.ROUTAGE_REGLAGE),
            "routage_controle": routage(jeux.ROUTAGE_CONTROLE),
            "exigeant_reglage": exigence(jeux.EXIGEANT_REGLAGE),
            "exigeant_controle": exigence(jeux.EXIGEANT_CONTROLE)}


def _score(cle: str, mesure: dict) -> tuple:
    """Ce que le seuil `cle` cherche à maximiser sur le **réglage**."""
    if cle.endswith(".seuil_oui"):
        return (mesure["routage_reglage"]["justes"],)
    return (mesure["exigeant_reglage"]["vrais_positifs"], mesure["routage_reglage"]["justes"])


def _erreurs(mesure: dict, jeux_: tuple[str, ...] = ("routage_reglage", "exigeant_reglage")) -> tuple:
    return tuple(mesure[j]["erreurs_laya"] if j.startswith("routage") else mesure[j]["faux_positifs"]
                 for j in jeux_)


def chercher(cle: str, probas: dict[str, dict], actuels: dict[str, float]) -> Optional[float]:
    """Le seuil de la grille qui décide strictement mieux que l'actuel sur
    le réglage, sans une erreur de plus, l'autre seuil fixé ; None si aucun.

    « Pas plus d'erreurs que l'actuel », pas « zéro » : mesuré au premier
    passage (2026-10-01), « Write a short blog post about Linux » échappe
    aux règles et part en `conversation_exigeante` par la question
    « exigeant » — une erreur que `seuil_oui` ne peut pas corriger, et qui
    le rendait irréglable. À égalité de score, le plus haut : un oubli rend
    le comportement d'avant, une fausse alarme coûte un rechargement."""
    oui, exigeant = _cles()
    base = mesurer(probas, actuels[oui], actuels[exigeant])
    meilleur, choisi = _score(cle, base), None
    for valeur in GRILLE:
        seuils = {**actuels, cle: valeur}
        m = mesurer(probas, seuils[oui], seuils[exigeant])
        if any(a > b for a, b in zip(_erreurs(m), _erreurs(base))):
            continue
        score = _score(cle, m)
        if score > meilleur or (choisi is not None and score == meilleur):
            meilleur, choisi = score, valeur
    return choisi


def porte_seuil(probas: dict[str, dict], actuels: dict[str, float], cle: str,
                valeur: float) -> dict:
    """La porte de non-régression : avant et après sur les quatre jeux.
    Aucun ne recule — ni décision juste perdue, ni erreur ajoutée — et le
    réglage progresse. Le contrôle n'a servi à rien choisir."""
    oui, exigeant = _cles()
    avant = mesurer(probas, actuels[oui], actuels[exigeant])
    apres_seuils = {**actuels, cle: valeur}
    apres = mesurer(probas, apres_seuils[oui], apres_seuils[exigeant])
    reculs = []
    for jeu in ("routage_reglage", "routage_controle"):
        if apres[jeu]["justes"] < avant[jeu]["justes"]:
            reculs.append(f"{jeu} : {avant[jeu]['justes']} → {apres[jeu]['justes']} justes")
        if apres[jeu]["erreurs_laya"] > avant[jeu]["erreurs_laya"]:
            reculs.append(f"{jeu} : {apres[jeu]['erreurs_laya']} erreur(s) de Laya")
    for jeu in ("exigeant_reglage", "exigeant_controle"):
        if apres[jeu]["vrais_positifs"] < avant[jeu]["vrais_positifs"]:
            reculs.append(f"{jeu} : {avant[jeu]['vrais_positifs']} → "
                          f"{apres[jeu]['vrais_positifs']} exigeantes reconnues")
        if apres[jeu]["faux_positifs"] > avant[jeu]["faux_positifs"]:
            reculs.append(f"{jeu} : {apres[jeu]['faux_positifs']} fausse(s) alarme(s)")
    progres = _score(cle, apres) > _score(cle, avant)
    if reculs:
        raison = "recul : " + " ; ".join(reculs)
    elif not progres:
        raison = "aucun progrès sur le réglage"
    else:
        raison = "le contrôle ne recule sur rien, le réglage progresse"
    return {"acceptee": not reculs and progres, "raison": raison, "avant": avant, "apres": apres}


# ---------------------------------------------------------------------------
# Banc de routage par rôles : les preuves du Benchmark Suite
# ---------------------------------------------------------------------------

def porte_routage(tache: str, candidat: str, titulaire: str,
                  comparer: Optional[Callable[..., dict]] = None) -> dict:
    """Le candidat qualifié, comparable, et pas en recul de plus de
    `TOLERANCE_POINTS` sur la qualité ni la fiabilité mesurées."""
    if comparer is None:
        from backend.benchmark_suite.routes import handle_get_compare_candidate as comparer
    role = ROLE_DE_BANC.get(tache, "standard")
    c = comparer(candidat, titulaire, role)
    statut_candidat = (c.get("candidate") or {}).get("status")
    base = {"role_de_banc": role, "comparaison": {k: c.get(k) for k in (
        "comparable", "comparability_reason", "deltas", "recommended")},
        "statut_candidat": statut_candidat,
        "statut_titulaire": (c.get("incumbent") or {}).get("status")}
    if statut_candidat in (None, "not_measured", "unknown"):
        return base | {"acceptee": False, "a_mesurer": True,
                       "raison": f"aucune preuve de {candidat} sur le rôle « {role} » : "
                                 f"lancer le Benchmark Suite pour ce modèle et ce rôle"}
    if statut_candidat != "qualified":
        return base | {"acceptee": False, "raison": f"{candidat} n'est pas qualifié ({statut_candidat})"}
    if not c.get("comparable"):
        return base | {"acceptee": False,
                       "raison": f"preuves non comparables : {c.get('comparability_reason')}"}
    deltas = c.get("deltas") or {}
    reculs = [f"{axe} {deltas[axe]:+.1f}" for axe in ("quality_pct", "reliability_pct")
              if deltas.get(axe, 0.0) < -TOLERANCE_POINTS]
    if reculs:
        return base | {"acceptee": False, "raison": "recul mesuré : " + ", ".join(reculs)}
    return base | {"acceptee": True, "raison": "qualifié, sans recul mesuré au-delà de la tolérance"}


def diagnostiquer_routage(groupes: list[dict], config: dict) -> list[dict]:
    """Les types de tâche dont le premier rôle cumule assez de pouces bas,
    et le plan : le rôle suivant de la liste, d'un autre modèle, passe
    devant. Rien d'autre n'est envisagé — un rôle hors de la liste n'a
    jamais été jugé apte à ce type par personne."""
    roles, routing = config.get("roles") or {}, config.get("routing") or {}
    plans = []
    for tache, defaut in routing.items():
        actuel = reglages.routage(tache, list(defaut), set(roles), routing)
        premier = actuel[0]
        modele = (roles.get(premier) or {}).get("model")
        lignes = [g for g in groupes if g.get("type_tache") == tache and g.get("modele") == modele]
        n = sum(g["avis"] for g in lignes)
        negatifs = n - sum(g["utiles"] for g in lignes)
        if n < AVIS_MIN or negatifs / n < TAUX_NEGATIF_MIN:
            continue
        suivant = next((r for r in actuel[1:] if (roles.get(r) or {}).get("model") != modele), None)
        if suivant is None:
            continue
        plans.append({
            "cible": reglages.PREFIXE_ROUTAGE + tache, "actuelle": actuel,
            "proposee": [suivant] + [r for r in actuel if r != suivant],
            "diagnostic": (f"{negatifs} avis négatifs sur {n} pour {modele} ({premier}) "
                           f"en « {tache} »"),
            "mesures": {"avis": n, "negatifs": negatifs},
            "_candidat": (roles.get(suivant) or {}).get("model"), "_titulaire": modele,
        })
    return plans


# ---------------------------------------------------------------------------
# Propositions
# ---------------------------------------------------------------------------

_verrou = threading.Lock()


def _fichier() -> Path:
    from backend.core import etat

    return etat.chemin("learning", "propositions.json")


def _lire() -> dict[str, dict]:
    f = _fichier()
    if not f.is_file():
        return {}
    try:
        return json.loads(f.read_text(encoding="utf-8")) or {}
    except (OSError, ValueError):
        logger.warning("propositions illisibles à %s", f)
        return {}


def _ecrire(props: dict[str, dict]) -> None:
    f = _fichier()
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(props, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(f)


def lister() -> list[dict]:
    return sorted(_lire().values(), key=lambda p: p["cree_le"], reverse=True)


def _cles() -> tuple[str, str]:
    """Les clés de seuil **du moteur en service** : un banc mesuré sur les
    probabilités de GLiNER ne règle jamais un seuil de Laya (2026-10-02)."""
    from backend.integrations.laya import client

    return client.cles()


def _actuels() -> dict[str, float]:
    from backend.integrations.laya import client

    oui, exigeant = client.seuils()
    cle_oui, cle_exigeant = client.cles()
    return {cle_oui: oui, cle_exigeant: exigeant}


def diagnostiquer(*, probas: Optional[dict[str, dict]] = None,
                  groupes: Optional[list[dict]] = None,
                  config: Optional[dict] = None,
                  comparer: Optional[Callable[..., dict]] = None) -> dict:
    """Une passe complète : chaque cible diagnostiquée, chaque plan passé au
    banc. Rend aussi ce qui n'a rien donné — « rien à changer » sur un banc
    mesuré n'est pas « rien n'a été regardé »."""
    from backend.core.config import load_models_config

    nouvelles: list[dict] = []
    examen: dict[str, str] = {}

    # Laya
    try:
        probas = probas if probas is not None else probabilites_mesurees()
    except LayaIndisponible as exc:
        probas = None
        examen["laya"] = str(exc)
    if probas is not None:
        actuels = _actuels()
        for cle in _cles():
            meilleur = chercher(cle, probas, actuels)
            if meilleur is None or abs(meilleur - actuels[cle]) < ECART_MIN:
                examen[cle] = (f"rien à changer : aucun seuil de la grille ne décide mieux "
                               f"que {actuels[cle]} sur le réglage sans erreur de plus")
                continue
            porte = porte_seuil(probas, actuels, cle, meilleur)
            nouvelles.append({
                "cible": cle, "actuelle": actuels[cle], "proposee": meilleur,
                "diagnostic": f"sur le jeu de réglage, {meilleur} décide mieux que {actuels[cle]}",
                "mesures": {"probabilites": probas}, "porte": porte,
                "statut": PROPOSEE if porte["acceptee"] else REFUSEE})
            examen[cle] = porte["raison"]

    # Routage, par les avis
    if groupes is None:
        from backend.conversation import avis

        with avis.ouvrir() as s:
            groupes = avis.agreger(s)
    config = config or load_models_config()
    plans = diagnostiquer_routage(groupes, config)
    examen["routage"] = (f"{len(plans)} type(s) de tâche à revoir"
                         if plans else f"aucun type de tâche n'a {AVIS_MIN} avis "
                                       f"dont {TAUX_NEGATIF_MIN:.0%} négatifs "
                                       f"({sum(g['avis'] for g in groupes)} avis en tout)")
    for plan in plans:
        porte = porte_routage(plan["cible"][len(reglages.PREFIXE_ROUTAGE):],
                              plan.pop("_candidat"), plan.pop("_titulaire"), comparer)
        statut = PROPOSEE if porte["acceptee"] else (A_MESURER if porte.get("a_mesurer") else REFUSEE)
        nouvelles.append(plan | {"porte": porte, "statut": statut})

    with _verrou:
        props = _lire()
        cibles = {p["cible"] for p in nouvelles}
        for p in props.values():
            if p["cible"] in cibles and p["statut"] in (PROPOSEE, A_MESURER, REFUSEE, APPROBATION_REQUISE):
                p["statut"] = REMPLACEE
        for p in nouvelles:
            pid = f"{time.strftime('%Y%m%d-%H%M%S')}-{secrets.token_hex(3)}"
            props[pid] = {"id": pid, "cree_le": time.time(), **p}
        _ecrire(props)
    return {"examen": examen,
            "propositions": [_sans_probas(p) for p in lister() if p["statut"] != REMPLACEE][:20]}


def _aegis():
    from backend.core.agent_registry import get_agent_registry

    return get_agent_registry().get("aegis")


def appliquer(pid: str, *, accord_permanent: bool = False) -> dict:
    """Applique une proposition qui a passé le banc, après l'accord d'Aegis.

    Même contrat que `/skills/installer` : le premier appel dépose la
    demande et ne change rien ; l'accord humain autorise la tentative
    identique suivante, une fois. Puis le réglage est relu par le chemin
    réel, et l'écart à la prédiction du banc est consigné.

    `accord_permanent` : le domaine « modèles » de l'amélioration de nuit est ouvert, donc l'opérateur a déjà accordé ce genre de réglage
    (`progres.cycle`, le 2026-12-30). Seul le cycle le passe ; aucune route ne l'expose, et un refus d'Aegis reste un refus."""
    from backend.security.aegis_engine import ActionRequest, Verdict

    with _verrou:
        props = _lire()
        p = props.get(pid)
    if p is None:
        raise PropositionRefusee(f"aucune proposition {pid}")
    if p["statut"] not in (PROPOSEE, APPROBATION_REQUISE):
        raise PropositionRefusee(f"proposition {p['statut']} : seule une proposition qui a passé "
                                 "le banc s'applique")
    valeur = reglages.valider(p["cible"], p["proposee"])
    action = ActionRequest(
        action_type=ACTION_AEGIS,
        description=(f"Apply learned setting {p['cible']}: {p['actuelle']} -> {valeur} "
                     f"({p['diagnostic']}; bench: {p['porte']['raison']})"),
        requesting_agent="hermes-os.cockpit",
        # La valeur et la cible : un accord sur 0,62 ne couvre pas 0,55.
        discriminants=(("cible", p["cible"]), ("valeur", json.dumps(valeur)), ("proposition", pid)),
    )
    decision = _aegis().evaluate(action)
    if decision.verdict is Verdict.REQUIRE_HUMAN_VALIDATION and not accord_permanent:
        _maj(pid, statut=APPROBATION_REQUISE)
        return {"statut": APPROBATION_REQUISE, "raison": decision.reason, "action_type": ACTION_AEGIS}
    if decision.verdict is Verdict.DENY:
        return {"statut": "refusee", "raison": decision.reason}

    reglages.get_reglages().poser(p["cible"], valeur, proposition=pid)
    verification = verifier(p)
    _maj(pid, statut=APPLIQUEE, applique_le=time.time(), verification=verification)
    return {"statut": APPLIQUEE, "verification": verification}


def verifier(p: dict, probas: Optional[dict[str, dict]] = None) -> dict:
    """Le réglage relu par le chemin réel, pas par la surcouche : Laya
    reclasse avec `client.seuils()`, le routeur redécide."""
    cible = p["cible"]
    if cible in reglages.SEUILS:
        from backend.integrations.laya import client

        oui, exigeant = client.seuils()
        en_vigueur = oui if cible.endswith(".seuil_oui") else exigeant
        try:
            mesure = mesurer(probas or probabilites_mesurees(), oui, exigeant)
        except LayaIndisponible as exc:
            return {"conforme": en_vigueur == p["proposee"], "en_vigueur": en_vigueur,
                    "remesure": None, "raison": str(exc)}
        prevue = (p.get("porte") or {}).get("apres")
        return {"conforme": en_vigueur == p["proposee"] and (prevue is None or mesure == prevue),
                "en_vigueur": en_vigueur, "remesure": mesure,
                "raison": "seuil lu par le client, banc rejoué à l'identique" if mesure == prevue
                          else "le banc rejoué diffère de la prédiction : Laya a changé ?"}
    from backend.core.router import ModelRouter

    tache = cible[len(reglages.PREFIXE_ROUTAGE):]
    decision = ModelRouter().select_model(tache)
    return {"conforme": decision.role == p["proposee"][0], "en_vigueur": decision.role,
            "raison": f"le routeur choisit {decision.role} ({decision.model}) pour « {tache} »"}


def retablir(pid: str) -> dict:
    """Retire le réglage : le catalogue livré reprend la main. Sans
    approbation — on revient à ce qui a été relu et commité."""
    with _verrou:
        p = _lire().get(pid)
    if p is None:
        raise PropositionRefusee(f"aucune proposition {pid}")
    if p["statut"] != APPLIQUEE:
        raise PropositionRefusee(f"proposition {p['statut']} : rien à rétablir")
    magasin = reglages.get_reglages()
    entree = magasin.tous().get(p["cible"]) or {}
    if entree.get("proposition") == pid:
        magasin.retirer(p["cible"])
    _maj(pid, statut=RETABLIE, retabli_le=time.time())
    return {"statut": RETABLIE}


def _maj(pid: str, **champs: Any) -> None:
    with _verrou:
        props = _lire()
        if pid in props:
            props[pid].update(champs)
            _ecrire(props)


def etat() -> dict:
    """Ce qui est en vigueur, et d'où ça vient."""
    from backend.integrations.laya import client

    return {"reglages": reglages.get_reglages().tous(),
            "moteur": client.moteur(),
            "livres": dict(zip(client.cles(), client.seuils_livres())),
            "propositions": [_sans_probas(p) for p in lister() if p["statut"] != REMPLACEE][:30]}


def _sans_probas(p: dict) -> dict:
    """Les probabilités brutes restent sur le disque (pour rejouer), pas
    dans la vue : 120 messages × 5 questions n'aident personne à décider."""
    mesures = {k: v for k, v in (p.get("mesures") or {}).items() if k != "probabilites"}
    return {**p, "mesures": mesures}
