"""Qualification des modèles (benchmarks publics, rôles, attribution).

Aucun GPU, aucun téléchargement, aucun sous-processus de benchmark : les
exécuteurs sont des faux, la base est en mémoire, la configuration locale
sous tmp_path. Chaque test nomme l'incident qu'il empêche.
"""
from __future__ import annotations

import asyncio
import json
import time
from pathlib import Path
from typing import Any

import pytest
import yaml
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.benchmark_suite.qualif import attribution as attr
from backend.benchmark_suite.qualif import disponibilite as dispo
from backend.benchmark_suite.qualif import local
from backend.benchmark_suite.qualif.adaptateurs import ADAPTATEURS
from backend.benchmark_suite.qualif.adaptateurs.base import (
    ContexteExecution, Item, agregat_standard, resultat_genere,
)
from backend.benchmark_suite.qualif.adaptateurs.classification import (
    metriques_classification, selection_stratifiee,
)
from backend.benchmark_suite.qualif.adaptateurs.ruler import (
    contexte_effectif, generer_tache, longueurs, string_match_all,
)
from backend.benchmark_suite.qualif.campagne import MoteurQualification
from backend.benchmark_suite.qualif.definitions import (
    FICHIER_BENCHMARKS, FICHIER_ROLES, CatalogueInvalide, charger,
)
from backend.benchmark_suite.qualif.executeurs import ExecuteurIndisponible, Reponse
from backend.benchmark_suite.qualif.modele import (
    EtatRole, IssueItem, ModeExecution, ModeleCible, Niveau, StatutExecution, TypeModele,
)
from backend.benchmark_suite.qualif.plan import (
    PLAFOND_BUDGET_EXECUTION_S, budget_total_pour, planifier,
)
from backend.benchmark_suite.qualif.store import HistoriqueImmuable, StoreQualification

ROLES_HISTORIQUES = {"micro", "turbo", "standard", "orchestrator", "code", "reasoning", "vision"}
ROLES_USINE = {"mission_planning", "spec_writer", "factory_builder", "test_designer", "code_review",
               "security_review", "ui_review", "ux_review", "failure_diagnosis", "targeted_repair",
               "evidence_audit", "architecture_integration_review", "resource_performance_review"}
ROLES_CLASSIFICATION = {"factory_triage_v1", "failure_classification_v1", "knowledge_document_v1"}

TEXTE = ModeleCible("m-texte", TypeModele.GENERATIF)
VISION = ModeleCible("m-vision", TypeModele.GENERATIF_VISION)
CLASSIF = ModeleCible("gliner:faux", TypeModele.CLASSIFIEUR)
TAGS = {"m-texte", "m-vision"}


@pytest.fixture(autouse=True)
def _local_isole(tmp_path, monkeypatch):
    """Les licences acceptées et seuils posés sur la machine ne doivent pas
    changer le verdict attendu par un test."""
    monkeypatch.setattr(local, "_fichier", lambda: tmp_path / "qualif_local.json")
    monkeypatch.setattr(local, "racine_qualif", lambda: tmp_path / "qualif")


@pytest.fixture
def store():
    from backend.memory.db import init_db

    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    init_db(eng)
    return StoreQualification(sessionmaker(bind=eng))


@pytest.fixture
def cat():
    return charger()


def _catalogue_reduit(tmp_path: Path, ids: list[str], roles: list[dict]) -> Any:
    brut = yaml.safe_load(FICHIER_BENCHMARKS.read_text(encoding="utf-8"))
    brut["benchmarks"] = [b for b in brut["benchmarks"] if b["id"] in ids]
    fb, fr = tmp_path / "b.yaml", tmp_path / "r.yaml"
    fb.write_text(yaml.safe_dump(brut, allow_unicode=True), encoding="utf-8")
    fr.write_text(yaml.safe_dump({"version": 1, "provisoire": True, "roles": roles,
                                  "fiabilite_defaut": {"max_taux_erreur_execution": 0.1,
                                                       "max_taux_timeout": 0.1,
                                                       "max_taux_tronque": 0.15}},
                                 allow_unicode=True), encoding="utf-8")
    return charger(fb, fr)


_ROLE_EXTRACTION = {"id": "extracteur", "nom": "Extracteur", "famille": "generaliste",
                    "types_modele": ["generatif"], "quick": ["hos_extraction"],
                    "exigences": [{"preuve": "hos_extraction", "mode": "direct_llama_cpp",
                                   "metrique": "taux_reussite", "min": 0.8, "min_items": 8,
                                   "justification": "test"}]}


def _corpus_extraction() -> dict:
    return json.loads((FICHIER_BENCHMARKS.parent / "donnees" / "hos_extraction.json").read_text())


class _FauxDirect:
    """Rend la réponse exacte de chaque cas — ou une variante dégradée."""

    def __init__(self, *, modele: str = "m-texte", servi: str | None = None,
                 finish: str = "stop", faux: bool = False, lenteur: float = 0.0) -> None:
        self.modele, self.servi, self.finish, self.faux, self.lenteur = modele, servi, finish, faux, lenteur
        self.runtime = {"moteur": "faux"}
        self.fermes = 0

    async def preparer(self):
        return self.runtime

    async def completer(self, messages, max_tokens=None, tools=None, think=None,
                        reasoning_budget_tokens=None):
        if self.lenteur:
            await asyncio.sleep(self.lenteur)
        texte = "{}"
        if not self.faux:
            for c in _corpus_extraction()["cas"]:
                if c["texte"] in messages[-1]["content"]:
                    texte = json.dumps({k: (v["un_de"][0] if isinstance(v, dict) else v)
                                        for k, v in c["attendu"].items()}, ensure_ascii=False)
        return Reponse(texte=texte, finish_reason=self.finish,
                       modele_execute=self.servi if self.servi is not None else self.modele)

    def modele_servi(self):
        return self.modele

    async def fermer(self):
        self.fermes += 1


def _moteur(store, cat, executeur, *, bail=None, publies=None, cible=TEXTE):
    async def bail_ok(*a):
        return None
    return MoteurQualification(
        store, catalogue=cat, executeur=lambda *a: executeur, bail=bail or bail_ok,
        liberer=lambda b: None, publier=(lambda t, c: publies.append((t, c))) if publies is not None
        else (lambda t, c: None), resoudre_cible=lambda t: cible if t == cible.tag else None,
        contexte=lambda t: 32768, legacy_actif=lambda: False, tags_llamacpp=lambda: TAGS)


def _attendre(m: MoteurQualification, delai: float = 30) -> None:
    fin = time.time() + delai
    while m.active() is not None and time.time() < fin:
        time.sleep(0.05)
    assert m.active() is None, "campagne toujours active"


# ── catalogue ────────────────────────────────────────────────────────

def test_les_23_roles_du_cahier_existent_et_context_synthesis_n_est_pas_ajoute(cat):
    """Les 16 rôles usine/classification n'existaient nulle part avant ce
    chantier ; CONTEXT_SYNTHESIS n'a pas de point de décision propre."""
    assert set(cat.roles) == ROLES_HISTORIQUES | ROLES_USINE | ROLES_CLASSIFICATION
    assert len(cat.roles) == 23
    assert "context_synthesis" not in cat.roles


def test_chaque_benchmark_declare_licence_code_et_donnees_separement(cat):
    for b in cat.benchmarks.values():
        assert b.licence.get("code") and b.licence.get("donnees") and b.licence.get("statut")


def test_aucun_benchmark_ambigu_n_est_presente_comme_approuve(cat):
    """Le cahier : rien d'ambigu dans le catalogue approuvé."""
    for bid in ("livebench", "livecodebench", "swebench_verified", "reviewbench", "uxbench"):
        assert cat.benchmark(bid).statut_licence == "ambigue"


def test_tout_adaptateur_declare_existe(cat):
    for b in cat.benchmarks.values():
        assert b.adaptateur == "indisponible" or b.adaptateur in ADAPTATEURS


def test_un_catalogue_qui_nomme_une_metrique_inexistante_est_refuse(tmp_path):
    role = dict(_ROLE_EXTRACTION, exigences=[dict(_ROLE_EXTRACTION["exigences"][0], metrique="inventee")])
    with pytest.raises(CatalogueInvalide, match="inventee"):
        _catalogue_reduit(tmp_path, ["hos_extraction"], [role])


def test_un_role_sans_exigence_obligatoire_est_refuse(tmp_path):
    role = dict(_ROLE_EXTRACTION, exigences=[dict(_ROLE_EXTRACTION["exigences"][0], optionnelle=True)])
    with pytest.raises(CatalogueInvalide, match="obligatoire"):
        _catalogue_reduit(tmp_path, ["hos_extraction"], [role])


def test_ifbench_se_regle_sur_la_metrique_discriminante(cat):
    """2026-10-14 : « {} » satisfait 96/299 prompts IFBench. Un seuil sur le
    prompt_strict brut serait franchi par une réponse vide de sens."""
    for role in cat.roles.values():
        for e in role.exigences:
            if e.preuve == "ifbench":
                assert e.metrique == "prompt_strict_discriminant", role.id


# ── disponibilité ────────────────────────────────────────────────────

def test_une_epreuve_visuelle_ne_s_applique_pas_a_un_modele_texte(cat):
    d = dispo.evaluer(cat.benchmark("mmmu_pro"), ModeExecution.DIRECT_LLAMA_CPP, TEXTE,
                      tags_llamacpp=TAGS)
    assert d.statut == dispo.NON_APPLICABLE


def test_un_generatif_n_a_pas_de_mode_classifieur_natif(cat):
    d = dispo.evaluer(cat.benchmark("classification_fr"), ModeExecution.CLASSIFIEUR_NATIF, TEXTE,
                      tags_llamacpp=TAGS)
    assert d.statut == dispo.NON_APPLICABLE


def test_licence_ambigue_bloquee_jusqu_a_acceptation_motivee(cat):
    b = cat.benchmark("livebench")
    d = dispo.evaluer(b, ModeExecution.DIRECT_LLAMA_CPP, TEXTE, tags_llamacpp=TAGS)
    assert d.statut == dispo.BLOQUE and any("licence ambiguë" in r for r in d.raisons)
    with pytest.raises(ValueError):
        local.accepter_licence("livebench", "   ")
    local.accepter_licence("livebench", "usage personnel évalué")
    d2 = dispo.evaluer(b, ModeExecution.DIRECT_LLAMA_CPP, TEXTE, tags_llamacpp=TAGS)
    assert not any("licence ambiguë (" in r for r in d2.raisons)
    assert any("acceptée" in a for a in d2.avertissements)


def test_un_modele_hors_catalogue_llamacpp_n_est_jamais_mesure_ailleurs(cat):
    """Le runner historique retombait en silence sur Ollama."""
    d = dispo.evaluer(cat.benchmark("hos_extraction"), ModeExecution.DIRECT_LLAMA_CPP,
                      ModeleCible("ollama-seulement", TypeModele.GENERATIF), tags_llamacpp=TAGS)
    assert d.statut == dispo.BLOQUE and "catalogue llama.cpp" in d.raisons[0]


def test_reviewbench_et_uxbench_sont_indisponibles(cat):
    for bid in ("reviewbench", "uxbench"):
        assert dispo.evaluer(cat.benchmark(bid), ModeExecution.DIRECT_LLAMA_CPP, TEXTE,
                             tags_llamacpp=TAGS).statut == dispo.INDISPONIBLE


# ── plan ─────────────────────────────────────────────────────────────

def test_quick_ne_planifie_que_les_benchmarks_de_tri(cat):
    p = planifier(cat, TEXTE, Niveau.QUICK, roles=["micro"], tags_llamacpp=TAGS)
    assert {e.benchmark for e in p.executions} <= set(cat.role("micro").quick)


def test_deep_audit_n_entre_jamais_dans_une_qualification_de_role(cat):
    p = planifier(cat, TEXTE, Niveau.ROLE_QUALIFICATION, roles=["factory_builder"], tags_llamacpp=TAGS)
    assert "swebench_verified" not in {e.benchmark for e in p.executions}
    p2 = planifier(cat, TEXTE, Niveau.DEEP_AUDIT, roles=["factory_builder"], tags_llamacpp=TAGS)
    assert "swebench_verified" in {e.benchmark for e in p2.executions}


def test_le_budget_total_suit_le_nombre_d_items_joues(cat):
    """2026-10-17 : le total_s du catalogue vaut pour le plus petit
    sous-ensemble (ifbench : 20 × 180 s). La qualification des rôles en joue
    100 ; à budget fixe, 60 items restaient « non joués » et l'exécution
    `incomplete`, sans que le modèle y soit pour rien."""
    b = cat.benchmark("ifbench")
    quick = b.sous_ensembles[Niveau.QUICK].items
    rq = b.sous_ensembles[Niveau.ROLE_QUALIFICATION].items
    assert rq > quick
    assert budget_total_pour(b, Niveau.QUICK) == b.budget_total_s
    assert budget_total_pour(b, Niveau.ROLE_QUALIFICATION) == pytest.approx(
        b.budget_total_s * rq / quick)
    # Le budget d'un item entier doit tenir : rq items au délai maximal par item.
    assert budget_total_pour(b, Niveau.ROLE_QUALIFICATION) >= rq * b.budget_item_s * 0.99


def test_le_budget_mis_a_l_echelle_est_plafonne(cat):
    """agentdojo à 40 items × 600 s retiendrait la carte vingt heures sur un
    modèle qui cale : le budget mis à l'échelle ne dépasse pas le plafond,
    et un budget catalogue déjà plus grand (swebench) reste intact."""
    ag = cat.benchmark("agentdojo")
    assert budget_total_pour(ag, Niveau.ROLE_QUALIFICATION) == PLAFOND_BUDGET_EXECUTION_S
    sw = cat.benchmark("swebench_verified")
    assert budget_total_pour(sw, Niveau.DEEP_AUDIT) == sw.budget_total_s


def test_le_plan_applique_le_budget_mis_a_l_echelle_sauf_surcharge_locale(cat):
    p = planifier(cat, TEXTE, Niveau.ROLE_QUALIFICATION, roles=["micro"], tags_llamacpp=TAGS)
    jouables = [e for e in p.executions if e.benchmark == "ifbench"]
    assert jouables
    assert jouables[0].budget_s == budget_total_pour(cat.benchmark("ifbench"), Niveau.ROLE_QUALIFICATION)


def test_un_role_vision_est_non_applicable_a_un_modele_texte_avec_raison(cat):
    p = planifier(cat, TEXTE, Niveau.QUICK, roles=["vision"], tags_llamacpp=TAGS)
    assert p.roles_non_applicables and p.roles_non_applicables[0]["role"] == "vision"
    assert not p.executions


def test_un_mode_non_demande_est_exclu_et_explique(cat):
    p = planifier(cat, TEXTE, Niveau.ROLE_QUALIFICATION, roles=["targeted_repair"],
                  modes=[ModeExecution.DIRECT_LLAMA_CPP], tags_llamacpp=TAGS)
    assert any(x["statut"] == "mode_non_demande" for x in p.exclusions)


def test_aucune_duree_n_est_inventee_sans_execution_comparable(cat, store):
    p = planifier(cat, TEXTE, Niveau.QUICK, roles=["micro"], store=store, tags_llamacpp=TAGS)
    assert all(e.duree_estimee_s is None for e in p.executions)
    assert p.as_dict()["duree_estimee_s"] is None


# ── campagne de bout en bout (exécuteur factice) ─────────────────────

def test_campagne_qualifie_sur_preuve_et_conserve_les_reponses_brutes(tmp_path, store):
    cat = _catalogue_reduit(tmp_path, ["hos_extraction"], [_ROLE_EXTRACTION])
    publies: list = []
    m = _moteur(store, cat, _FauxDirect(), publies=publies)
    cid = m.demarrer("m-texte", Niveau.ROLE_QUALIFICATION, roles=["extracteur"])
    _attendre(m)
    c = store.campagne(cid)
    assert c["statut"] == "terminee"
    ex = c["executions"][0]
    assert ex["statut"] == "terminee" and ex["agregat"]["taux_reussite"] == 1.0
    items = store.items(ex["id"])
    assert len(items) == 10 and all(i["sortie"].startswith("{") for i in items)
    v = attr.Attribution(store, cat, resoudre_cible=lambda t: TEXTE).roles_du_modele("m-texte")[0]
    assert v.etat == EtatRole.QUALIFIE
    assert {t for t, _ in publies} >= {"qualification.campagne.started",
                                       "qualification.execution.completed",
                                       "qualification.campagne.completed"}


def test_une_reponse_d_un_autre_modele_n_est_jamais_notee_au_nom_du_candidat(tmp_path, store):
    cat = _catalogue_reduit(tmp_path, ["hos_extraction"], [_ROLE_EXTRACTION])
    m = _moteur(store, cat, _FauxDirect(servi="autre-modele"))
    m.demarrer("m-texte", Niveau.ROLE_QUALIFICATION, roles=["extracteur"])
    _attendre(m)
    ex = store.executions(modele="m-texte")[0]
    assert ex["agregat"]["par_issue"] == {"modele_substitue": 10}
    assert ex["agregat"]["items_notes"] == 0
    v = attr.Attribution(store, cat, resoudre_cible=lambda t: TEXTE).roles_du_modele("m-texte")[0]
    assert v.etat != EtatRole.DISQUALIFIE


def test_une_reponse_tronquee_n_est_pas_un_echec(tmp_path, store):
    cat = _catalogue_reduit(tmp_path, ["hos_extraction"], [_ROLE_EXTRACTION])
    m = _moteur(store, cat, _FauxDirect(finish="length"))
    m.demarrer("m-texte", Niveau.ROLE_QUALIFICATION, roles=["extracteur"])
    _attendre(m)
    ex = store.executions(modele="m-texte")[0]
    assert ex["agregat"]["par_issue"] == {"tronque": 10}
    v = attr.Attribution(store, cat, resoudre_cible=lambda t: TEXTE).roles_du_modele("m-texte")[0]
    assert v.etat == EtatRole.INCOMPLET
    assert v.exigences[0].statut == attr.NON_FIABLE


def test_un_quick_posterieur_ne_masque_pas_une_qualification(tmp_path, store):
    cat = _catalogue_reduit(tmp_path, ["hos_extraction"], [_ROLE_EXTRACTION])
    m = _moteur(store, cat, _FauxDirect())
    m.demarrer("m-texte", Niveau.ROLE_QUALIFICATION, roles=["extracteur"])
    _attendre(m)
    m2 = _moteur(store, cat, _FauxDirect(faux=True))
    m2.demarrer("m-texte", Niveau.QUICK, roles=["extracteur"])
    _attendre(m2)
    execs = store.executions(modele="m-texte")
    assert [e["niveau"] for e in execs] == ["quick", "role_qualification"]
    v = attr.Attribution(store, cat, resoudre_cible=lambda t: TEXTE).roles_du_modele("m-texte")[0]
    assert v.etat == EtatRole.QUALIFIE and v.exigences[0].niveau_preuve == "role_qualification"


def test_un_quick_seul_trie_mais_ne_qualifie_pas(tmp_path, store, monkeypatch):
    # min_items ramené à la taille du Quick : seule la règle de niveau tranche,
    # pas l'insuffisance d'échantillon.
    role = dict(_ROLE_EXTRACTION, exigences=[dict(_ROLE_EXTRACTION["exigences"][0], min_items=3)])
    cat = _catalogue_reduit(tmp_path, ["hos_extraction"], [role])
    m = _moteur(store, cat, _FauxDirect())
    m.demarrer("m-texte", Niveau.QUICK, roles=["extracteur"])
    _attendre(m)
    monkeypatch.setattr(dispo, "evaluer", lambda *a, **k: dispo.Disponibilite("disponible"))
    v = attr.Attribution(store, cat, resoudre_cible=lambda t: TEXTE).roles_du_modele("m-texte")[0]
    assert v.etat == EtatRole.MESURE  # pas « jamais évalué » : le tri a eu lieu
    assert v.exigences[0].statut == attr.NON_MESUREE
    assert "ne qualifie pas" in v.exigences[0].raisons[0]


def test_annulation_propre_marque_les_items_et_rend_le_bail(tmp_path, store):
    cat = _catalogue_reduit(tmp_path, ["hos_extraction"], [_ROLE_EXTRACTION])
    rendus: list = []

    async def bail(*a):
        return "bail-1"
    exe = _FauxDirect(lenteur=0.5)
    m = MoteurQualification(store, catalogue=cat, executeur=lambda *a: exe, bail=bail,
                            liberer=rendus.append, publier=lambda t, c: None,
                            resoudre_cible=lambda t: TEXTE, contexte=lambda t: 32768,
                            legacy_actif=lambda: False, tags_llamacpp=lambda: TAGS)
    cid = m.demarrer("m-texte", Niveau.ROLE_QUALIFICATION, roles=["extracteur"])
    time.sleep(0.8)
    assert m.annuler(cid)
    _attendre(m)
    c = store.campagne(cid)
    assert c["statut"] == "annulee" and c["executions"][0]["statut"] == "annulee"
    assert rendus == ["bail-1"] and exe.fermes == 1
    assert any(i["issue"] == "annule" for i in store.items(c["executions"][0]["id"]))


def test_budget_epuise_rend_une_execution_incomplete_jamais_un_echec(tmp_path, store):
    cat = _catalogue_reduit(tmp_path, ["hos_extraction"], [_ROLE_EXTRACTION])
    m = _moteur(store, cat, _FauxDirect(lenteur=0.3))
    m.demarrer("m-texte", Niveau.ROLE_QUALIFICATION, roles=["extracteur"],
               options={"budget_campagne_s": 1.0})
    _attendre(m)
    ex = store.executions(modele="m-texte")[0]
    assert ex["statut"] == "incomplete"
    assert ex["agregat"]["par_issue"].get("budget_epuise", 0) > 0


def test_un_bail_refuse_bloque_l_execution_sans_toucher_le_serveur(tmp_path, store):
    """§9.1 : une campagne ne coupe jamais le modèle d'une mission."""
    cat = _catalogue_reduit(tmp_path, ["hos_extraction"], [_ROLE_EXTRACTION])
    exe = _FauxDirect()

    async def refus(*a):
        raise RuntimeError("llama-server tenu par mission:42")
    m = _moteur(store, cat, exe, bail=refus)
    m.demarrer("m-texte", Niveau.ROLE_QUALIFICATION, roles=["extracteur"])
    _attendre(m)
    ex = store.executions(modele="m-texte")[0]
    assert ex["statut"] == "bloquee" and "mission:42" in ex["erreur"]
    assert exe.fermes == 0  # jamais préparé : le serveur n'a pas été touché


def test_une_campagne_refuse_de_demarrer_pendant_un_run_historique(tmp_path, store):
    from backend.benchmark_suite.qualif.campagne import CampagneDejaEnCours

    cat = _catalogue_reduit(tmp_path, ["hos_extraction"], [_ROLE_EXTRACTION])
    m = _moteur(store, cat, _FauxDirect())
    m._legacy_actif = lambda: True
    with pytest.raises(CampagneDejaEnCours):
        m.demarrer("m-texte", Niveau.QUICK, roles=["extracteur"])


def test_le_moteur_historique_refuse_pendant_une_campagne(monkeypatch):
    from backend.benchmark_suite import engine as legacy

    monkeypatch.setattr("backend.benchmark_suite.qualif.campagne.campagne_active", lambda: True)
    assert legacy._qualification_en_cours() is True


# ── historique immuable ──────────────────────────────────────────────

def test_une_execution_close_refuse_toute_ecriture(store):
    cid = store.creer_campagne(modele="m", niveau="quick", roles=[], modes=[], plan={}, options={},
                               protocole="p", catalogue_empreinte="e", origine="t")
    eid = store.creer_execution(campagne_id=cid, modele="m", benchmark="b", benchmark_version="1",
                                mode="direct_llama_cpp", niveau="quick", officiel=False,
                                licence={}, raison="")
    store.clore_execution(eid, StatutExecution.TERMINEE, agregat={"score": 1})
    with pytest.raises(HistoriqueImmuable):
        store.ecrire_items(eid, [])
    with pytest.raises(HistoriqueImmuable):
        store.clore_execution(eid, StatutExecution.ANNULEE)


def test_un_redemarrage_marque_interrompu_ce_qui_tournait(store):
    cid = store.creer_campagne(modele="m", niveau="quick", roles=[], modes=[], plan={}, options={},
                               protocole="p", catalogue_empreinte="e", origine="t")
    store.creer_execution(campagne_id=cid, modele="m", benchmark="b", benchmark_version="1",
                          mode="direct_llama_cpp", niveau="quick", officiel=False, licence={}, raison="")
    assert store.marquer_interrompues() == 2
    assert store.campagne(cid)["statut"] == "interrompue"
    assert store.campagne(cid)["executions"][0]["statut"] == "interrompue"


# ── attribution ──────────────────────────────────────────────────────

def test_non_applicable_n_est_jamais_un_zero(cat, store):
    v = attr.verdict_role("m-texte", cat.role("vision"), [], cat, TEXTE)
    assert v.etat == EtatRole.NON_APPLICABLE


def test_jamais_evalue_quand_aucune_preuve(cat, store, monkeypatch):
    monkeypatch.setattr(dispo, "evaluer", lambda *a, **k: dispo.Disponibilite("disponible"))
    v = attr.verdict_role("m-texte", cat.role("micro"), [], cat, TEXTE)
    assert v.etat == EtatRole.JAMAIS_EVALUE


def _exec(bench, agregat, *, niveau="role_qualification", mode="direct_llama_cpp",
          statut="terminee", version="1.0", age_j=0):
    return {"id": f"e-{bench}", "campagne_id": "c", "benchmark": bench, "benchmark_version": version,
            "mode": mode, "niveau": niveau, "statut": statut, "agregat": agregat,
            "fin": time.time() - age_j * 86400}


def test_une_preuve_perimee_ne_qualifie_pas(tmp_path):
    cat = _catalogue_reduit(tmp_path, ["hos_extraction"], [dict(_ROLE_EXTRACTION, fraicheur_jours=30)])
    ag = {"taux_reussite": 1.0, "items_notes": 10}
    v = attr.verdict_role("m", cat.role("extracteur"), [_exec("hos_extraction", ag, age_j=40)], cat, None)
    assert v.exigences[0].statut == attr.PERIMEE and v.etat != EtatRole.QUALIFIE


def test_une_version_de_benchmark_differente_n_est_pas_comparee(tmp_path):
    cat = _catalogue_reduit(tmp_path, ["hos_extraction"], [_ROLE_EXTRACTION])
    ag = {"taux_reussite": 1.0, "items_notes": 10}
    v = attr.verdict_role("m", cat.role("extracteur"), [_exec("hos_extraction", ag, version="0.9")],
                          cat, None)
    assert v.exigences[0].statut == attr.PERIMEE


def test_trop_peu_d_items_ne_tranche_pas(tmp_path):
    cat = _catalogue_reduit(tmp_path, ["hos_extraction"], [_ROLE_EXTRACTION])
    v = attr.verdict_role("m", cat.role("extracteur"),
                          [_exec("hos_extraction", {"taux_reussite": 0.0, "items_notes": 3})], cat, None)
    assert v.exigences[0].statut == attr.INSUFFISANTE and v.etat != EtatRole.DISQUALIFIE


def test_un_echec_obligatoire_disqualifie_avec_sa_raison(tmp_path):
    cat = _catalogue_reduit(tmp_path, ["hos_extraction"], [_ROLE_EXTRACTION])
    v = attr.verdict_role("m", cat.role("extracteur"),
                          [_exec("hos_extraction", {"taux_reussite": 0.5, "items_notes": 10})], cat, None)
    assert v.etat == EtatRole.DISQUALIFIE and "0.5" in v.raisons[0]


def test_un_seuil_surcharge_localement_est_dit(tmp_path):
    cat = _catalogue_reduit(tmp_path, ["hos_extraction"], [_ROLE_EXTRACTION])
    cle = cat.role("extracteur").exigences[0].cle
    local.poser_seuil("extracteur", cle, 0.4, "essai opérateur")
    v = attr.verdict_role("m", cat.role("extracteur"),
                          [_exec("hos_extraction", {"taux_reussite": 0.5, "items_notes": 10})], cat, None)
    assert v.etat == EtatRole.QUALIFIE and v.exigences[0].seuil["source"] == "surcharge locale"


def test_la_metrique_d_un_profil_de_classification_est_lue_sur_ce_profil(cat):
    e = next(e for e in cat.role("factory_triage_v1").exigences if e.metrique == "macro_f1")
    ag = {"macro_f1": 0.1, "par_profil": {"factory_triage_v1": {
        "macro_f1": 0.9, "par_classe": {"a": {"support": 12}, "b": {"support": 12}}}}}
    assert attr.lire_metrique(ag, e) == (0.9, 24)


def test_le_routeur_garde_le_verdict_historique_etiquete_sans_preuve_nouvelle(monkeypatch):
    from backend.benchmark_suite.evidence import QualificationStatus
    from backend.benchmark_suite.qualification import QualificationVerdict

    class M:
        catalogue = charger()
        store = None
    monkeypatch.setattr("backend.benchmark_suite.qualif.campagne.get_moteur", lambda: M)
    monkeypatch.setattr(attr.Attribution, "roles_du_modele", lambda self, m, r=None: [])
    v = attr.verdict_routeur("code", "x", lambda: QualificationVerdict(
        model="x", role="code", status=QualificationStatus.DISQUALIFIED))
    assert v.status == QualificationStatus.DISQUALIFIED
    assert any(g.name == "source" and "S1-S8" in g.detail for g in v.gates)


# ── adaptateurs : métriques et instruments ───────────────────────────

def test_ruler_longueurs_ancrees_aux_extremes_et_dans_la_fenetre():
    """La plus longue est la question posée : la fenêtre utilisable, jamais
    au-delà (une requête refusée ressemblerait à un échec du modèle)."""
    assert longueurs(130000, Niveau.QUICK) == [4096, 16384, 129024]
    ls = longueurs(65536 - 4096 - 256, Niveau.ROLE_QUALIFICATION)
    assert ls[0] == 4096 and ls[-1] == 60416 and len(ls) == 4
    assert longueurs(2000, Niveau.DEEP_AUDIT) == []


def test_ruler_contexte_effectif_s_arrete_a_la_premiere_longueur_non_mesuree():
    """Une longueur tronquée ne réussit pas par omission."""
    assert contexte_effectif({4096: 0.95, 8192: 0.9, 16384: None, 32768: 0.99}, 0.856) == 8192
    assert contexte_effectif({4096: 0.5, 8192: 0.99}, 0.856) == 0


def test_ruler_generation_deterministe_et_reponses_presentes():
    for t in ("niah_single", "niah_multikey", "niah_multivalue", "niah_multiquery", "vt", "cwe", "fwe"):
        a, ra = generer_tache(t, 50, 7)
        b, rb = generer_tache(t, 50, 7)
        assert a == b and ra == rb and ra
        if t.startswith("niah") or t == "vt":
            assert all(r in a for r in ra)
    assert string_match_all("les nombres 123 et 456", ["123", "456"]) == 1.0
    assert string_match_all("123 seulement", ["123", "456"]) == 0.5


def test_ruler_se_joue_raisonnement_coupe_dans_les_deux_modes(tmp_path):
    """Incident 2026-10-14 : sur lfm2.5-2.6b, cwe@4096 dépensait les 16 384
    jetons de sortie en raisonnement, contenu vide — 150-285 s tronqués en
    direct, 600 s de délai dépassé par l'agent. RULER notait la fenêtre de
    sortie. Les deux champs sont exigés : le gabarit LFM2.5 ignore
    `enable_thinking`, seul `reasoning_budget_tokens: 0` le coupe."""
    from types import SimpleNamespace

    from backend.benchmark_suite.qualif.adaptateurs.ruler import AdaptateurRuler

    vus: dict[str, Any] = {}

    class Direct:
        runtime = {"contexte_servi": 32768}

        async def compter_jetons(self, texte):
            return len(texte) // 4

        async def completer(self, messages, **kw):
            vus["direct"] = kw
            return Reponse(texte="", finish_reason="stop", modele_execute="m")

    class Agent(Direct):
        async def tour(self, texte, workspace, *, delai, **kw):
            vus["agent"] = kw
            return SimpleNamespace(texte="", abouti=True, stop="end_turn", erreur="", outils=[],
                                   modeles_vus=["m"], jetons_entree=0, jetons_sortie=0, duree_s=0.1,
                                   chemin="acp")

    bench = charger(FICHIER_BENCHMARKS, FICHIER_ROLES).benchmark("ruler")
    item = Item("niah_single@4096#0", "niah_single",
                {"tache": "niah_single", "longueur": 4096, "graine": 1})
    cible = ModeleCible("m", TypeModele.GENERATIF)

    def ctx(mode, ex, options=None):
        return ContexteExecution(bench, Niveau.QUICK, mode, cible, ex, tmp_path, options=options or {})

    a = AdaptateurRuler()
    asyncio.run(a.generer(item, ctx(ModeExecution.DIRECT_LLAMA_CPP, Direct())))
    asyncio.run(a.generer(item, ctx(ModeExecution.HERMES_AGENT, Agent())))
    assert vus["direct"]["think"] is False and vus["direct"]["reasoning_budget_tokens"] == 0
    assert vus["agent"]["reglage"] == {"think": False, "reasoning_budget_tokens": 0}
    assert bench.version == "1.1" and "raisonnement" in bench.comparabilite

    # L'ancien protocole reste jouable, explicitement — et se dit autre.
    vus.clear()
    c = ctx(ModeExecution.DIRECT_LLAMA_CPP, Direct(), {"raisonnement": True})
    asyncio.run(a.generer(item, c))
    assert "think" not in vus["direct"] and "reasoning_budget_tokens" not in vus["direct"]
    assert asyncio.run(a.preparer(c))["raisonnement"] == "reglage_du_modele"


def test_classification_selection_stratifiee_couvre_chaque_classe():
    items = [Item(f"{g}-{l}-{i}", g, {"groupe": g, "label": l}) for g in ("p1", "p2")
             for l in ("a", "b", "c") for i in range(4)]
    choisis = selection_stratifiee(items, 6)
    assert {(i.donnees["groupe"], i.donnees["label"]) for i in choisis} == {
        (g, l) for g in ("p1", "p2") for l in ("a", "b", "c")}


def test_classification_macro_f1_et_pire_classe():
    m = metriques_classification([("a", "a"), ("a", "a"), ("b", "a"), ("b", None)], ["a", "b"])
    assert m["exactitude"] == 0.5 and m["rappel_min_classe"] == 0.0
    assert m["confusions"] == {"b→a": 1, "b→sans_label": 1}


def test_agregat_ne_compte_que_les_items_notes():
    from backend.benchmark_suite.qualif.modele import ResultatItem

    rs = [ResultatItem("1", "c", IssueItem.PASS, score=1.0), ResultatItem("2", "c", IssueItem.TIMEOUT),
          ResultatItem("3", "c", IssueItem.ECHEC, score=0.0)]
    ag = agregat_standard(rs)
    assert ag["score"] == 0.5 and ag["items_notes"] == 2 and ag["taux_timeout"] == round(1 / 3, 4)


def test_resultat_genere_tranche_substitution_avant_troncature():
    it = Item("x", "c")
    r = resultat_genere(it, sortie="", modele_execute="autre", cible=TEXTE, finish_reason="length")
    assert r.issue == IssueItem.MODELE_SUBSTITUE
    r2 = resultat_genere(it, sortie="", modele_execute=None, cible=TEXTE)
    assert r2.issue == IssueItem.MODELE_NON_VERIFIE


def test_une_panne_du_scorer_officiel_est_une_erreur_d_evaluation(cat, monkeypatch, tmp_path):
    """Un scorer qui tombe n'accuse pas le modèle."""
    from backend.benchmark_suite.qualif.adaptateurs import ifbench as mod
    from backend.benchmark_suite.qualif.modele import ResultatItem

    async def panne(*a, **k):
        raise RuntimeError("pilote mort")
    monkeypatch.setattr(mod, "executer_pilote", panne)
    a = mod.AdaptateurIfbench()
    ctx = ContexteExecution(benchmark=cat.benchmark("ifbench"), niveau=Niveau.QUICK,
                            mode=ModeExecution.DIRECT_LLAMA_CPP, cible=TEXTE, executeur=None,
                            dossier=tmp_path)
    rs = [ResultatItem("1", "c", IssueItem.A_NOTER, sortie_brute="ok")]
    out = asyncio.run(a.evaluer([Item("1", "c")], rs, ctx))
    assert out[0].issue == IssueItem.ERREUR_EVALUATION and out[0].score is None


def test_l_executeur_direct_refuse_un_tag_hors_catalogue(monkeypatch):
    from backend.benchmark_suite.qualif.executeurs import ExecuteurDirect, Reglage

    monkeypatch.setattr("backend.runtime.llamacpp_catalog.list_catalog_tags", lambda: ["autre"])
    with pytest.raises(ExecuteurIndisponible, match="catalogue llama.cpp"):
        asyncio.run(ExecuteurDirect(TEXTE, 4096, Reglage()).preparer())


def test_le_mode_agent_ne_retombe_jamais_en_silence_sur_le_cli():
    from backend.benchmark_suite.qualif.executeurs import ExecuteurAgent

    class PasPret:
        pret = False

        def explication(self):
            return "backend injoignable"
    ex = ExecuteurAgent(TEXTE, 65536, chemin="acp", prerequis=lambda: PasPret())
    with pytest.raises(ExecuteurIndisponible, match="aucun repli silencieux"):
        asyncio.run(ex.preparer())


def test_la_preparation_ne_transmet_aucun_secret(monkeypatch):
    from backend.benchmark_suite.qualif.preparation import _env_sans_secrets

    monkeypatch.setenv("HF_TOKEN", "hf_secret")
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-secret")
    env = _env_sans_secrets()
    assert "HF_TOKEN" not in env and "OPENROUTER_API_KEY" not in env and "PATH" in env


def test_les_evenements_de_qualification_passent_la_liste_blanche():
    from backend.core.bootstrap.event_wiring import collect_known_topics
    from backend.benchmark_suite.qualif.campagne import QUALIFICATION_EVENTS

    assert set(QUALIFICATION_EVENTS.values()) <= collect_known_topics()


# ── routes ───────────────────────────────────────────────────────────

def test_deep_audit_n_est_jamais_implicite():
    from fastapi import HTTPException

    from backend.benchmark_suite.qualif import routes

    with pytest.raises(HTTPException) as e:
        asyncio.run(routes.handle_demarrer({"modele": "x", "niveau": "deep_audit", "modes": ["direct_llama_cpp"]}))
    assert e.value.status_code == 422


def test_l_ancien_banc_ne_conseille_ni_n_affecte_plus_rien():
    """2026-12-28 : deux bancs conseillaient deux modèles différents pour le même rôle. Le banc par niveaux est le seul juge
    (`echelle/conseil.py`) ; celui-ci se consulte, sans route qui propose ou qui affecte."""
    from backend.benchmark_suite.qualif import routes

    assert not [r.path for r in routes.router.routes if "propositions" in r.path or "appliquer" in r.path]


def test_le_plafond_de_generation_suit_la_fenetre_servie():
    """2026-10-14 : un plafond fixe de 4096 a tronqué 7/20 items IFBench de
    lfm2.5-2.6b en plein raisonnement — la constante mesurait le réglage."""
    from backend.benchmark_suite.qualif.campagne import fabriquer_executeur, plafond_generation

    assert plafond_generation(128000) == 16384
    assert plafond_generation(32768) == 8192
    assert plafond_generation(2048) == 1024
    ex = fabriquer_executeur(ModeExecution.DIRECT_LLAMA_CPP, TEXTE, 65536, {})
    assert ex.reglage.max_tokens == 16384
    assert fabriquer_executeur(ModeExecution.DIRECT_LLAMA_CPP, TEXTE, 65536,
                               {"max_tokens": 2048}).reglage.max_tokens == 2048


def test_une_duree_mesuree_sur_un_autre_modele_n_estime_rien(tmp_path, store):
    """2026-10-14 : le plan de gpt-oss-20b reprenait la durée IFBench de
    lfm2.5-2.6b (117 tok/s) — une promesse que rien ne fondait."""
    cat = _catalogue_reduit(tmp_path, ["hos_extraction"], [_ROLE_EXTRACTION])
    m = _moteur(store, cat, _FauxDirect())
    m.demarrer("m-texte", Niveau.QUICK, roles=["extracteur"])
    _attendre(m)
    autre = ModeleCible("m-autre", TypeModele.GENERATIF)
    p = planifier(cat, autre, Niveau.QUICK, roles=["extracteur"], store=store, tags_llamacpp={"m-autre"})
    assert p.executions and all(e.duree_estimee_s is None for e in p.executions)
    p2 = planifier(cat, TEXTE, Niveau.QUICK, roles=["extracteur"], store=store, tags_llamacpp=TAGS)
    assert p2.executions[0].duree_estimee_s is not None


def test_une_tete_oui_non_recoit_sa_question(monkeypatch):
    """2026-10-14 : les têtes binaires de Fast Decisions arrivaient au
    modèle comme « yes »/« no » sous une tâche « t » — sans dire quoi.
    GLiNER y tombait au hasard (9-11/20), y compris sous le hasard pour
    `is_phishing` (0,3) ; avec la question, 11-15/20."""
    from backend.benchmark_suite.qualif.adaptateurs.classification import (
        AdaptateurFastDecisions, consigne_generative)

    a = AdaptateurFastDecisions()
    monkeypatch.setattr(a, "_lignes", lambda: [{"domaine": "email_triage", "n": 0, "input": "x", "output": {
        "classifications": [{"task": "is_phishing", "true_label": ["no"], "labels": ["yes", "no"],
                             "multi_label": False}]}}])
    profil = a._profils(None)["email_triage:is_phishing"]
    assert profil["tache"] == "is phishing"
    assert "Question : is phishing" in consigne_generative("x", profil["labels"], profil["tache"])[1]["content"]
    assert "Question" not in consigne_generative("x", profil["labels"])[1]["content"]


# ── synthèse des onglets Catalogue / Classement / Recommander ────────

def test_la_synthese_ne_note_jamais_un_role_non_mesure_a_zero(tmp_path, store):
    """Un modèle jamais évalué n'a pas 0 : `score` vaut None, et il ne passe
    jamais devant un modèle mesuré dans le classement."""
    cat = _catalogue_reduit(tmp_path, ["hos_extraction"], [_ROLE_EXTRACTION])
    m = _moteur(store, cat, _FauxDirect())
    m.demarrer("m-texte", Niveau.ROLE_QUALIFICATION, roles=["extracteur"])
    _attendre(m)
    s = attr.Attribution(store, cat, resoudre_cible=lambda t: TEXTE).synthese(["m-jamais", "m-texte"])
    mesure = s["modeles"]["m-texte"]["extracteur"]
    vierge = s["modeles"]["m-jamais"]["extracteur"]
    assert mesure["etat"] == "qualifie" and mesure["score"] == 100
    assert mesure["satisfaites"] == mesure["mesurees"] == 1
    assert mesure["marge"] is not None and mesure["marge"] > 0   # 1.0 − seuil 0.8
    assert vierge["score"] is None and vierge["mesurees"] == 0
    assert [c["modele"] for c in s["classement"]] == ["m-texte", "m-jamais"]
    assert s["classement"][1]["score_moyen"] is None


def test_la_synthese_porte_la_table_tache_vers_role_du_serveur(tmp_path, store):
    cat = _catalogue_reduit(tmp_path, ["hos_extraction"], [_ROLE_EXTRACTION])
    s = attr.Attribution(store, cat, resoudre_cible=lambda t: TEXTE).synthese(["m-texte"])
    assert s["taches"]["code_generation"] == "code" and s["taches"]["chat"] == "standard"


def test_chaque_tache_pointe_un_role_qui_existe(cat):
    """Une table tâche→rôle qui nommerait un rôle absent de roles.yaml ferait
    recommander « personne » sans erreur."""
    assert set(attr.TACHE_VERS_ROLE.values()) <= set(cat.roles)


# ── benchmark lancé seul (demande du 2026-10-28) ─────────────────────

def test_un_benchmark_se_planifie_seul_sans_role(cat):
    """Besoin du 2026-10-28 : lancer n'importe quel benchmark individuellement, pas forcément par rôle,
    fonction ou campagne. Le plan ne contient que ce benchmark, aucun rôle."""
    plan = planifier(cat, TEXTE, Niveau.QUICK, benchmarks=["hos_extraction"], tags_llamacpp=TAGS)
    assert {p.benchmark for p in plan.executions} == {"hos_extraction"}
    assert plan.roles == [] and plan.roles_non_applicables == []
    assert all(x["role"] == "individuel" for p in plan.executions for x in p.exigences)


def test_un_benchmark_seul_garde_sa_disponibilite(cat):
    """Seul, un benchmark indisponible reste exclu avec sa raison : lancer à la main ne contourne rien."""
    plan = planifier(cat, TEXTE, Niveau.QUICK, benchmarks=["reviewbench"], tags_llamacpp=TAGS)
    assert not any(p.jouable for p in plan.executions)
    assert any(x["benchmark"] == "reviewbench" for x in plan.exclusions)


def test_un_benchmark_inconnu_est_refuse(cat):
    with pytest.raises(KeyError):
        planifier(cat, TEXTE, Niveau.QUICK, benchmarks=["n_existe_pas"], tags_llamacpp=TAGS)
