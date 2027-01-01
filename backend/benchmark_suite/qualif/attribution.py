"""De la preuve au rôle : des portes explicites, jamais un score universel.

Pour un modèle et un rôle, chaque exigence de `roles.yaml` est confrontée
à **la** preuve qui fait foi : l'exécution close la plus récente du bon
benchmark, dans un mode admis, à un niveau suffisant, de la version
courante du benchmark, et assez fraîche. Une campagne Quick ne qualifie
jamais (elle trie) ; une campagne Quick postérieure ne masque pas une
qualification Deep — elle n'est simplement pas éligible.

Une exigence a un statut parmi : satisfaite, échouée, non mesurée,
insuffisante (trop peu d'items notés), non fiable (taux d'erreur, de
timeouts, de troncatures ou substitution de modèle au-delà du tolérable),
périmée, bloquée, non applicable. Seule « échouée » dit quelque chose
contre le modèle ; toutes les autres disent que la preuve manque.

L'état du rôle en découle, sans pondération :
- une exigence obligatoire échouée → disqualifié ;
- toutes les obligatoires satisfaites → qualifié (les optionnelles ne
  font qu'avertir) ;
- sinon : bloqué, en erreur, incomplet, mesuré (preuves partielles) ou
  jamais évalué — chacun avec ses raisons.

Les seuils sont ceux du catalogue, surchargés localement avec une raison
écrite (`local.poser_seuil`). Le verdict dit lequel s'appliquait.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

from backend.benchmark_suite.qualif import disponibilite as dispo
from backend.benchmark_suite.qualif import local
from backend.benchmark_suite.qualif.definitions import Catalogue, Exigence, RoleQualif
from backend.benchmark_suite.qualif.modele import (
    EtatRole, ModeExecution, ModeleCible, Niveau, StatutExecution,
)

SATISFAITE = "satisfaite"
ECHOUEE = "echouee"
NON_MESUREE = "non_mesuree"
INSUFFISANTE = "insuffisante"
NON_FIABLE = "non_fiable"
PERIMEE = "perimee"
BLOQUEE = "bloquee"
NON_APPLICABLE = "non_applicable"
EN_ERREUR = "en_erreur"

#: Ce qu'un niveau d'exécution peut prouver.
_RANG = {Niveau.QUICK.value: 0, Niveau.ROLE_QUALIFICATION.value: 1, Niveau.DEEP_AUDIT.value: 2}
_ELIGIBLES = {StatutExecution.TERMINEE.value, StatutExecution.INCOMPLETE.value}


@dataclass
class VerdictExigence:
    cle: str
    preuve: str
    metrique: str
    mode: Optional[str]
    seuil: dict[str, Any]
    optionnelle: bool
    statut: str
    valeur: Optional[float] = None
    n_items: Optional[int] = None
    execution_id: Optional[str] = None
    campagne_id: Optional[str] = None
    mesure_le: Optional[float] = None
    niveau_preuve: Optional[str] = None
    mode_preuve: Optional[str] = None
    raisons: list[str] = field(default_factory=list)
    justification: str = ""
    #: Exécutions du benchmark écartées comme preuve (Quick, autre mode,
    #: périmée…). Elles existent : le rôle n'est pas « jamais évalué ».
    ecartees: int = 0

    def as_dict(self) -> dict[str, Any]:
        return dict(self.__dict__)


@dataclass
class VerdictRole:
    modele: str
    role: str
    etat: EtatRole
    exigences: list[VerdictExigence]
    raisons: list[str]
    avertissements: list[str]
    provisoire: bool

    def as_dict(self) -> dict[str, Any]:
        return {"modele": self.modele, "role": self.role, "etat": self.etat.value,
                "exigences": [e.as_dict() for e in self.exigences], "raisons": self.raisons,
                "avertissements": self.avertissements, "provisoire": self.provisoire}


def lire_metrique(agregat: dict[str, Any], e: Exigence) -> tuple[Optional[float], Optional[int]]:
    """(valeur, items notés) — sur le profil demandé quand l'exigence en nomme un."""
    if e.sous_ensemble:
        profil = (agregat.get("par_profil") or {}).get(e.sous_ensemble) or {}
        n = sum(int(c.get("support") or 0) for c in (profil.get("par_classe") or {}).values())
        v = profil.get(e.metrique)
        return (float(v) if isinstance(v, (int, float)) else None), (n or None)
    v = agregat.get(e.metrique)
    # Une métrique calculée sur une partie des items (IFBench discriminant)
    # déclare son propre effectif : le seuil min_items porte sur lui.
    n = (agregat.get("n_par_metrique") or {}).get(e.metrique, agregat.get("items_notes"))
    return (float(v) if isinstance(v, (int, float)) else None), n


def _seuil(role: RoleQualif, e: Exigence) -> tuple[Optional[float], Optional[float], str]:
    surcharge = (local.seuils_surcharges().get(role.id) or {}).get(e.cle)
    if surcharge is None:
        return e.min, e.max, "catalogue"
    return (float(surcharge), None, "surcharge locale") if e.min is not None else (
        None, float(surcharge), "surcharge locale")


def _fiabilite(role: RoleQualif, agregat: dict[str, Any]) -> list[str]:
    raisons = []
    for cle, max_ in role.fiabilite.items():
        nom = cle.removeprefix("max_")
        v = agregat.get(nom)
        if isinstance(v, (int, float)) and v > max_:
            raisons.append(f"{nom} = {v:.0%} > {max_:.0%} toléré")
    par_issue = agregat.get("par_issue") or {}
    for issue in ("modele_substitue", "modele_non_verifie"):
        if par_issue.get(issue):
            raisons.append(f"{par_issue[issue]} item(s) {issue.replace('_', ' ')}")
    return raisons


def _eligible(ex: dict[str, Any], e: Exigence, cat: Catalogue, maintenant: float,
              fraicheur_j: int) -> Optional[str]:
    """None si l'exécution peut servir de preuve, sinon pourquoi."""
    if ex["statut"] not in _ELIGIBLES:
        return f"exécution {ex['statut']}"
    if e.mode is not None and ex["mode"] != e.mode.value:
        return f"mode {ex['mode']} ≠ {e.mode.value} exigé"
    rang_min = max(_RANG[e.niveau.value], _RANG[Niveau.ROLE_QUALIFICATION.value])
    if _RANG.get(ex["niveau"], 0) < rang_min:
        return f"niveau {ex['niveau']} : trie, ne qualifie pas"
    if ex["benchmark_version"] != cat.benchmark(e.preuve).version:
        return f"version {ex['benchmark_version']} ≠ {cat.benchmark(e.preuve).version} courante"
    if ex.get("fin") and maintenant - ex["fin"] > fraicheur_j * 86400:
        return f"plus vieille que {fraicheur_j} jours"
    return None


def verdict_exigence(role: RoleQualif, e: Exigence, executions: list[dict[str, Any]],
                     cat: Catalogue, cible: Optional[ModeleCible], maintenant: float) -> VerdictExigence:
    mn, mx, source = _seuil(role, e)
    v = VerdictExigence(cle=e.cle, preuve=e.preuve, metrique=e.metrique,
                        mode=e.mode.value if e.mode else None,
                        seuil={"min": mn, "max": mx, "source": source},
                        optionnelle=e.optionnelle, statut=NON_MESUREE,
                        justification=e.justification)
    bench = cat.benchmark(e.preuve)
    candidates = [x for x in executions if x["benchmark"] == e.preuve]
    retenue, refus = None, []
    for x in candidates:  # du plus récent au plus ancien
        pourquoi = _eligible(x, e, cat, maintenant, role.fraicheur_jours)
        if pourquoi is None:
            retenue = x
            break
        refus.append((x, pourquoi))
    if retenue is None:
        if cible is not None:
            modes = [e.mode] if e.mode else bench.modes_supportes()
            dispos = [dispo.evaluer(bench, m, cible, e.niveau) for m in modes] if modes else []
            if dispos and all(d.statut == dispo.NON_APPLICABLE for d in dispos):
                v.statut = NON_APPLICABLE
                v.raisons = dispos[0].raisons
                return v
            if dispos and all(d.statut in (dispo.BLOQUE, dispo.INDISPONIBLE, dispo.NON_APPLICABLE)
                              for d in dispos):
                v.statut = BLOQUEE
                v.raisons = sorted({r for d in dispos for r in d.raisons})
                return v
        v.ecartees = len(refus)
        if refus:
            x, pourquoi = refus[0]
            v.statut = PERIMEE if ("jours" in pourquoi or "version" in pourquoi) else NON_MESUREE
            if x["statut"] in (StatutExecution.ERREUR_RUNNER.value,):
                v.statut = EN_ERREUR
            v.raisons = [f"dernière exécution {x['id']} écartée : {pourquoi}"]
        else:
            v.raisons = ["aucune exécution de ce benchmark pour ce modèle"]
        return v
    ag = retenue.get("agregat") or {}
    valeur, n = lire_metrique(ag, e)
    v.valeur, v.n_items = valeur, n
    v.execution_id, v.campagne_id = retenue["id"], retenue["campagne_id"]
    v.mesure_le, v.niveau_preuve, v.mode_preuve = retenue.get("fin"), retenue["niveau"], retenue["mode"]
    if retenue["statut"] == StatutExecution.INCOMPLETE.value:
        v.raisons.append("exécution incomplète : seuls les items joués comptent")
    fiab = _fiabilite(role, ag)
    if fiab:
        v.statut = NON_FIABLE
        v.raisons += fiab
        return v
    if valeur is None:
        v.statut = NON_MESUREE
        v.raisons.append(f"métrique {e.metrique} absente de l'agrégat")
        return v
    if (n or 0) < e.min_items:
        v.statut = INSUFFISANTE
        v.raisons.append(f"{n or 0} item(s) noté(s) < {e.min_items} exigés")
        return v
    ok = (mn is None or valeur >= mn) and (mx is None or valeur <= mx)
    v.statut = SATISFAITE if ok else ECHOUEE
    borne = f"≥ {mn}" if mn is not None else f"≤ {mx}"
    v.raisons.append(f"{e.metrique} = {valeur:.4g} (exigé {borne}, seuil {source}) sur {n} items")
    return v


def verdict_role(modele: str, role: RoleQualif, executions: list[dict[str, Any]], cat: Catalogue,
                 cible: Optional[ModeleCible], maintenant: Optional[float] = None) -> VerdictRole:
    maintenant = maintenant or time.time()
    if cible is not None and cible.type not in role.types_modele:
        return VerdictRole(modele, role.id, EtatRole.NON_APPLICABLE, [], [
            f"rôle réservé aux modèles {', '.join(t.value for t in role.types_modele)}"], [],
            cat.provisoire)
    vs = [verdict_exigence(role, e, executions, cat, cible, maintenant) for e in role.exigences]
    oblig = [v for v in vs if not v.optionnelle]
    raisons: list[str] = []
    avert = [f"{v.cle} : {v.statut}" for v in vs if v.optionnelle and v.statut != SATISFAITE]
    if any(v.statut == ECHOUEE for v in oblig):
        etat = EtatRole.DISQUALIFIE
        raisons = [f"{v.cle} échouée — {v.raisons[-1]}" for v in oblig if v.statut == ECHOUEE]
    elif all(v.statut == SATISFAITE for v in oblig):
        etat = EtatRole.QUALIFIE
        raisons = [f"{v.cle} satisfaite" for v in oblig]
    else:
        manquantes = [v for v in oblig if v.statut != SATISFAITE]
        raisons = [f"{v.cle} : {v.statut} — {'; '.join(v.raisons) or '—'}" for v in manquantes]
        statuts = {v.statut for v in manquantes}
        # 2026-10-14 : un Quick réel rendait « jamais évalué » — ses
        # exécutions, écartées comme preuve, ne comptaient pas comme mesure.
        mesurees = [v for v in vs if v.execution_id or v.ecartees]
        if statuts <= {NON_APPLICABLE}:
            etat = EtatRole.NON_APPLICABLE
        elif statuts & {BLOQUEE} and not mesurees:
            etat = EtatRole.BLOQUE
        elif statuts & {EN_ERREUR} and not mesurees:
            etat = EtatRole.ERREUR
        elif not mesurees:
            etat = EtatRole.JAMAIS_EVALUE
        elif statuts & {INSUFFISANTE, NON_FIABLE} or any(
                "incomplète" in r for v in mesurees for r in v.raisons):
            etat = EtatRole.INCOMPLET
        else:
            etat = EtatRole.MESURE
    if cat.provisoire:
        avert.append("seuils provisoires : catalogue non encore étalonné sur des campagnes réelles")
    return VerdictRole(modele, role.id, etat, vs, raisons, avert, cat.provisoire)


class Attribution:
    """Lecture seule : rien ici n'écrit une affectation. Appliquer une
    proposition est un geste explicite de l'opérateur (`appliquer`)."""

    def __init__(self, store: Any, cat: Catalogue,
                 resoudre_cible: Optional[Callable[[str], Optional[ModeleCible]]] = None) -> None:
        self._store = store
        self._cat = cat
        if resoudre_cible is None:
            from backend.benchmark_suite.qualif.cibles import cible as resoudre_cible
        self._resoudre = resoudre_cible

    def roles_du_modele(self, modele: str, roles: Optional[list[str]] = None) -> list[VerdictRole]:
        execs = self._store.executions(modele=modele)
        cible = self._resoudre(modele)
        return [verdict_role(modele, self._cat.role(r), execs, self._cat, cible)
                for r in (roles or list(self._cat.roles))]

    def matrice(self, modeles: list[str]) -> dict[str, Any]:
        lignes = {}
        for m in modeles:
            lignes[m] = {v.role: {"etat": v.etat.value, "raisons": v.raisons[:3],
                                  "avertissements": v.avertissements[:3]}
                         for v in self.roles_du_modele(m)}
        return {"roles": list(self._cat.roles), "modeles": lignes,
                "provisoire": self._cat.provisoire}

    def synthese(self, modeles: list[str]) -> dict[str, Any]:
        """Tout ce que les onglets Catalogue, Classement et Recommander
        affichent, en un appel : par modèle et par rôle, le résumé (`resume_role`),
        puis un classement. Le classement ordonne par rôles **qualifiés** d'abord,
        puis par score moyen des rôles mesurés — il ne place jamais un modèle
        jamais évalué au-dessus d'un modèle mesuré."""
        lignes: dict[str, dict[str, Any]] = {}
        classement = []
        for m in modeles:
            vs = self.roles_du_modele(m)
            roles = {v.role: resume_role(v) for v in vs}
            lignes[m] = roles
            applicables = [r for r in roles.values() if r["etat"] != EtatRole.NON_APPLICABLE.value]
            scores = [r["score"] for r in applicables if r["score"] is not None]
            classement.append({
                "modele": m,
                "qualifies": sum(1 for r in applicables if r["etat"] == EtatRole.QUALIFIE.value),
                "disqualifies": sum(1 for r in applicables if r["etat"] == EtatRole.DISQUALIFIE.value),
                "mesures": len(scores),
                "applicables": len(applicables),
                "score_moyen": round(sum(scores) / len(scores)) if scores else None,
            })
        classement.sort(key=lambda c: (-c["qualifies"], -(c["score_moyen"] if c["score_moyen"] is not None else -1),
                                       -c["mesures"], c["modele"]))
        return {"roles": list(self._cat.roles), "modeles": lignes, "classement": classement,
                "taches": TACHE_VERS_ROLE, "provisoire": self._cat.provisoire}


#: Quel rôle de qualification répond à quel type de tâche — la correspondance
#: que l'onglet Recommander applique. Elle est ici, côté serveur, pour que
#: l'écran n'ait pas sa propre table qui divergerait de `roles.yaml`.
TACHE_VERS_ROLE = {
    "code_generation": "code",
    "code_review": "code_review",
    "debug": "failure_diagnosis",
    "refactor": "targeted_repair",
    "analysis": "reasoning",
    "chat": "standard",
    "documentation": "standard",
    "optimization": "resource_performance_review",
    "reasoning": "reasoning",
    "general": "standard",
}


def resume_role(v: VerdictRole) -> dict[str, Any]:
    """Un verdict de rôle ramené à ce qu'un écran peut afficher d'un coup d'œil.

    `score` n'est **pas** une note inventée : c'est la part des exigences
    obligatoires **mesurées** qui sont satisfaites, sur 100 — `None` si aucune
    n'est mesurée (un rôle jamais évalué n'a pas 0). `marge` est l'écart moyen,
    en points de la métrique, au-dessus du seuil minimal des exigences
    satisfaites : c'est ce qui départage deux modèles qualifiés avant la VRAM.
    """
    oblig = [e for e in v.exigences if not e.optionnelle]
    mesurees = [e for e in oblig if e.statut in (SATISFAITE, ECHOUEE)]
    satisfaites = [e for e in mesurees if e.statut == SATISFAITE]
    marges = [e.valeur - e.seuil["min"] for e in satisfaites
              if e.valeur is not None and (e.seuil or {}).get("min") is not None]
    return {
        "etat": v.etat.value,
        "score": round(100 * len(satisfaites) / len(mesurees)) if mesurees else None,
        "satisfaites": len(satisfaites),
        "mesurees": len(mesurees),
        "exigences": len(oblig),
        "marge": round(sum(marges) / len(marges), 4) if marges else None,
        "raisons": v.raisons[:3],
        "avertissements": v.avertissements[:3],
        "exigences_detail": [
            {"cle": e.cle, "statut": e.statut, "valeur": e.valeur,
             "seuil_min": (e.seuil or {}).get("min"), "seuil_max": (e.seuil or {}).get("max"),
             "optionnelle": e.optionnelle, "niveau_preuve": e.niveau_preuve}
            for e in v.exigences],
    }


def appliquer(role_config: str, modele: str) -> str:
    """Geste explicite de l'opérateur : le même chemin d'écriture que
    l'onglet Personnalisation (`role_overrides.assigner`), donc les mêmes
    refus de compatibilité."""
    from backend.runtime.role_overrides import assigner

    return assigner(role_config, modele)


def verdict_routeur(role_config: str, modele: str, legacy: Callable[[], Any]) -> Any:
    """Le verdict que consomment `RuntimeRecommender` et la porte de
    l'`AdaptiveRouter`, au format historique (`QualificationVerdict`).

    La qualification fait foi quand elle a tranché (qualifié ou
    disqualifié) pour un rôle de config relié à ses rôles. Sinon, le
    verdict historique S1-S8 est rendu tel quel, **étiqueté** comme tel :
    il n'est ni réinterprété ni promu."""
    from backend.benchmark_suite.evidence import QualificationStatus
    from backend.benchmark_suite.qualification import GateResult, QualificationVerdict

    try:
        from backend.benchmark_suite.qualif.campagne import get_moteur

        m = get_moteur()
        qroles = m.catalogue.affectation_config.get(role_config)
        if qroles:
            vs = Attribution(m.store, m.catalogue).roles_du_modele(modele, list(qroles))
            etats = {v.etat for v in vs}
            portes = tuple(GateResult(name=f"qualification:{v.role}",
                                      passed=v.etat == EtatRole.QUALIFIE,
                                      detail="; ".join(v.raisons[:2]) or v.etat.value) for v in vs)
            if EtatRole.DISQUALIFIE in etats:
                return QualificationVerdict(model=modele, role=role_config,
                                            status=QualificationStatus.DISQUALIFIED, gates=portes)
            if etats == {EtatRole.QUALIFIE}:
                return QualificationVerdict(model=modele, role=role_config,
                                            status=QualificationStatus.QUALIFIED, gates=portes)
    except Exception:  # noqa: BLE001 - la qualification ne casse jamais le routage
        pass
    v = legacy()
    try:
        return QualificationVerdict(model=v.model, role=v.role, status=v.status,
                                    gates=tuple(v.gates) + (GateResult(
                                        name="source", passed=True,
                                        detail="preuve historique S1-S8 (batterie maison)"),),
                                    evidence=v.evidence)
    except Exception:  # noqa: BLE001
        return v
