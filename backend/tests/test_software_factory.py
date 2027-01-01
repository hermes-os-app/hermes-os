"""Software Factory : machine à états, persistance, rôles, revues, contexte,
Quality Gate et orchestrateur — sans modèle.

Chaque test nomme le défaut qu'il empêche. L'orchestrateur tourne ici avec
un **faux exécuteur** : ces tests prouvent la logique de pilotage, pas
qu'un modèle sait tenir un rôle (ça, c'est la qualification, et une
démonstration réelle).
"""
from __future__ import annotations

import asyncio
import textwrap
from pathlib import Path

import pytest

from backend.factory import consignes, contexte, porte_qualite, revues
from backend.factory.etats import TERMINAUX, Etat, TransitionInterdite, verifier
from backend.factory.orchestrateur import DemandeRole, Orchestrateur, ResultatRole
from backend.factory.roles import RegistreInvalide, charger, registre
from backend.factory.store import ConflitDeVersion, StoreFactory
from backend.memory.db import init_db, make_engine, make_session_factory

# ── outils ───────────────────────────────────────────────────────────


@pytest.fixture
def store(tmp_path):
    moteur = make_engine(str(tmp_path / "factory.db"))
    init_db(moteur)
    return StoreFactory(make_session_factory(moteur))


def _travail(store, workspace, **kw):
    return store.creer(titre=kw.get("titre", "Ajouter une fonction"), demande=kw.get("demande", "Ajoute add(a, b)"),
                       projet_id="p1", workspace=str(workspace), criteres=kw.get("criteres", []),
                       contraintes=[], max_reprises=kw.get("max_reprises", 2), proprietaire="moi")


SPEC = textwrap.dedent("""\
    # Fonction add
    ## Contexte
    src/calc.py
    ## Exigences
    1. add(a, b) rend a + b
    ## Critères d'acceptation
    - add(2, 3) == 5 — vérifié par : pytest
    ## Tests attendus
    tests/test_calc.py
    ## Hors périmètre
    ## Hypothèses
    ## Décisions à prendre
    Aucune.
    """)
# Trois critères : au-delà du seuil du parcours court, la spécification passe
# par la planification et la conception des tests — le parcours complet.
SPEC_COMPLETE = SPEC.replace(
    "- add(2, 3) == 5 — vérifié par : pytest\n",
    "- add(2, 3) == 5 — vérifié par : pytest\n- add(-1, 1) == 0 — vérifié par : pytest\n"
    "- add(0.1, 0.2) ≈ 0.3 — vérifié par : pytest\n")
PLAN = '```json\n{"taches": [{"id": "t1", "titre": "Écrire add", "objectif": "add", "depend_de": [], "livrables": ["src/calc.py"], "validation": "pytest"}]}\n```'
PASS = "VERDICT: PASS\n## Findings\nAucun.\n## Notes\nRAS"
CHANGES = "VERDICT: CHANGES\n## Findings\n1. src/calc.py:3 — add ne gère pas les flottants\n## Notes\n"
VERIF_OK = {"verified": True, "measured": True, "created": ["src/calc.py"], "modified": [], "deleted": [],
            "tests": {"ran": True, "passed": True}}


class FauxExecuteur:
    """Répond par rôle ; `scenario[role]` est une liste consommée dans l'ordre
    (le dernier élément se répète)."""

    def __init__(self, scenario=None):
        self.scenario = {"SPEC_WRITER": [SPEC_COMPLETE], "MISSION_PLANNING": [PLAN],
                         "FACTORY_BUILDER": ["STATUS: READY\n## Résumé\nfait"],
                         "TARGETED_REPAIR": ["STATUS: READY\n## Findings traités\n1 — ok"],
                         "FAILURE_DIAGNOSIS": ["## Cause\nflottants\n## Preuves\n## Correction proposée\nx"],
                         "EVIDENCE_AUDIT": [PASS]}
        self.scenario.update(scenario or {})
        self.verification = VERIF_OK
        self.appels: list[DemandeRole] = []
        self.annulees: list[str] = []

    async def executer(self, d: DemandeRole) -> ResultatRole:
        self.appels.append(d)
        reponses = self.scenario.get(d.role.id, [PASS])
        r = reponses.pop(0) if len(reponses) > 1 else reponses[0]
        if isinstance(r, ResultatRole):
            return r
        verif = self.verification if d.role.ecrit else None
        return ResultatRole(statut="termine", sortie=r, mission_id=f"m{len(self.appels)}",
                            modele="faux", verification=verif)

    async def annuler(self, mission_id):
        self.annulees.append(mission_id)

    def roles(self):
        return [d.role.id for d in self.appels]


def _orch(store, ex, **kw):
    return Orchestrateur(store, ex, checkpoint=kw.pop("checkpoint", lambda w, t: "cp1"), **kw)


# ── machine à états ──────────────────────────────────────────────────


def test_un_saut_d_etat_est_refuse_par_le_serveur():
    with pytest.raises(TransitionInterdite):
        verifier(Etat.RECEIVED, Etat.COMPLETED)
    with pytest.raises(TransitionInterdite):
        verifier(Etat.COMPLETED, Etat.BUILDING)  # un terminal ne se rouvre pas
    assert verifier(Etat.REVIEWING, Etat.NEEDS_REPAIR)[1] is Etat.NEEDS_REPAIR
    assert verifier(Etat.BUILDING, Etat.BLOCKED)[1] is Etat.BLOCKED


# ── persistance ──────────────────────────────────────────────────────


def test_un_evenement_duplique_ne_rejoue_pas_la_transition(store, tmp_path):
    t = _travail(store, tmp_path)
    _, a = store.transitionner(t["id"], Etat.TRIAGED, cle="k1")
    t2, b = store.transitionner(t["id"], Etat.TRIAGED, cle="k1")
    assert (a, b) == (True, False)
    assert [x["vers"] for x in store.transitions(t["id"])] == ["RECEIVED", "TRIAGED"]
    assert t2["statut"] == "TRIAGED"


def test_un_travail_clos_est_immuable(store, tmp_path):
    t = _travail(store, tmp_path)
    store.transitionner(t["id"], Etat.CANCELLED)
    with pytest.raises(ConflitDeVersion):
        store.mettre_a_jour(t["id"], specification="réécrite après coup")
    with pytest.raises(ValueError):
        store.mettre_a_jour(t["id"], statut="COMPLETED")


def test_un_verdict_rendu_ne_se_reecrit_pas(store, tmp_path):
    t = _travail(store, tmp_path)
    e = store.ouvrir_execution(t["id"], cycle=1, role="CODE_REVIEW")
    store.fermer_execution(e["id"], statut="termine", verdict="CHANGES")
    e2 = store.fermer_execution(e["id"], statut="termine", verdict="PASS")
    assert e2["verdict"] == "CHANGES"


def test_le_redemarrage_ne_bloque_que_les_travaux_au_proprietaire_prouve_mort(store, tmp_path):
    mort, vivant, inconnu = (_travail(store, tmp_path) for _ in range(3))
    proprio = {mort["id"]: False, vivant["id"]: True, inconnu["id"]: None}
    for t in (mort, vivant, inconnu):
        store.reprendre_propriete(t["id"], t["id"])
    bloques = store.reconcilier(vivant=lambda p: proprio[p])
    assert bloques == [mort["id"]]
    assert store.lire(mort["id"])["raison_blocage"] == "interrompu"
    assert store.lire(inconnu["id"])["statut"] == "RECEIVED"  # indécidable : on ne touche à rien


# ── registre des rôles ───────────────────────────────────────────────


def test_les_dix_roles_ont_un_contrat_et_un_mapping_valides():
    reg = registre()
    # B1 du 2026-11-14 : 13 → 10. UX dans UI_REVIEW, architecture dans CODE_REVIEW, ressources retirée.
    assert len([r for r in reg.roles.values() if r.declenchement != "jarvis"]) == 10
    assert {r.id for r in reg.revues()} == {"CODE_REVIEW", "SECURITY_REVIEW", "UI_REVIEW"}
    for r in reg.roles.values():
        # La consigne d'un rôle de Jarvis vient de sa recette (`config/jarvis.yaml`).
        assert r.id in consignes.CONSIGNES or r.declenchement == "jarvis", r.id
        assert r.segments_obligatoires, r.id


def test_un_mapping_de_role_invalide_est_refuse_au_chargement(tmp_path):
    import yaml

    from backend.factory.roles import FICHIER

    brut = yaml.safe_load(FICHIER.read_text(encoding="utf-8"))
    brut["roles"][0]["type_tache"] = "type_qui_n_existe_pas"
    f = tmp_path / "roles.yaml"
    f.write_text(yaml.safe_dump(brut, allow_unicode=True), encoding="utf-8")
    with pytest.raises(RegistreInvalide, match="type_qui_n_existe_pas"):
        charger(f)


def test_un_role_operationnel_inconnu_ne_retombe_plus_sur_interactive():
    from backend.runtime.context_policy import RoleOperationnelInconnu, profile_for_operational_role

    assert profile_for_operational_role("FACTORY_BUILDER").name
    with pytest.raises(RoleOperationnelInconnu):
        profile_for_operational_role("ROLE_FANTOME")


# ── revues ───────────────────────────────────────────────────────────


def test_une_revue_non_applicable_porte_sa_raison():
    app = {a.role: a for a in revues.applicabilite(["backend/calc.py"],
                                                    [r.id for r in registre().revues()])}
    assert app["CODE_REVIEW"].requis and app["SECURITY_REVIEW"].requis
    assert not app["UI_REVIEW"].requis and app["UI_REVIEW"].raison
    assert app["UI_REVIEW"].requis is False
    ui = {a.role: a for a in revues.applicabilite(["frontend/src/components/x.tsx"], ["UI_REVIEW"])}
    assert ui["UI_REVIEW"].requis


@pytest.mark.parametrize("sortie,attendu", [
    (PASS, "PASS"),
    (CHANGES, "CHANGES"),
    ("Le code me semble bon.\nVERDICT: PASS\n## Notes\nRAS", "INVALIDE"),     # verdict à moitié structuré
    ("VERDICT: CHANGES\n## Findings\nAucun.", "INVALIDE"),     # CHANGES sans finding
    ("VERDICT: APPROVE", "INVALIDE"),
    ("", "INVALIDE"),
])
def test_un_verdict_illisible_n_est_jamais_un_pass_par_defaut(sortie, attendu):
    assert revues.lire_verdict(sortie).verdict == attendu


# ── lecture des sorties ──────────────────────────────────────────────


def test_l_extraction_json_n_est_pas_gloutonne():
    texte = 'Avant {"autre": 1} puis {"taches": [{"id": "a", "titre": "x"}]} et {"fin": 2}'
    assert consignes.extraire_json(texte, "taches")[0]["id"] == "a"


def test_un_plan_avec_cycle_ou_dependance_inconnue_est_illisible():
    cycle = '{"taches": [{"id": "a", "titre": "x", "depend_de": ["b"]}, {"id": "b", "titre": "y", "depend_de": ["a"]}]}'
    with pytest.raises(consignes.SortieIllisible, match="cycle"):
        consignes.lire_plan(cycle)
    with pytest.raises(consignes.SortieIllisible, match="inconnues"):
        consignes.lire_plan('{"taches": [{"id": "a", "titre": "x", "depend_de": ["z"]}]}')


def test_une_specification_sans_critere_est_refusee():
    with pytest.raises(consignes.SortieIllisible):
        consignes.lire_specification("# Titre\n## Exigences\n1. faire")
    _, criteres = consignes.lire_specification(SPEC)
    assert criteres == ["add(2, 3) == 5 — vérifié par : pytest"]


# ── contexte ─────────────────────────────────────────────────────────


def test_un_segment_obligatoire_absent_bloque_au_lieu_d_etre_ignore():
    role = registre().role("FACTORY_BUILDER")
    with pytest.raises(contexte.ContexteObligatoireManquant) as exc:
        contexte.preparer(role, {"objectif": "x"}, consigne="c")
    assert exc.value.manquants


def test_un_segment_facultatif_omis_est_trace_jamais_coupe():
    role = registre().role("FACTORY_BUILDER")
    donnees = {s: f"contenu {s}" for s in role.segments_obligatoires}
    donnees["conventions_projet"] = "x" * 50_000
    if "conventions_projet" not in role.segments_facultatifs:
        pytest.skip("conventions_projet n'est pas facultatif pour ce rôle")
    prep = contexte.preparer(role, donnees, consigne="consigne", plafond=8000)
    assert "conventions_projet" in prep.omis
    assert "x" * 100 not in prep.texte
    assert prep.en_dict()["estimation"] is True


def test_un_obligatoire_trop_grand_leve_au_lieu_d_etre_tronque():
    role = registre().role("FACTORY_BUILDER")
    donnees = {s: "y" * 50_000 for s in role.segments_obligatoires}
    with pytest.raises(contexte.ContextBudgetError):
        contexte.preparer(role, donnees, consigne="c", plafond=4000)


# ── Quality Gate ─────────────────────────────────────────────────────


def _decider(**kw):
    base = dict(verification=VERIF_OK, revues_requises=["CODE_REVIEW", "SECURITY_REVIEW"],
                verdicts={"CODE_REVIEW": "PASS", "SECURITY_REVIEW": "PASS"}, findings_ouverts=[],
                audit="PASS", checkpoint="cp1", specification=SPEC)
    base.update(kw)
    return porte_qualite.decider(**base)


def test_le_quality_gate_complete_quand_tout_est_prouve():
    d = _decider()
    assert d.issue == "COMPLETED" and all(c.ok for c in d.conditions)
    assert d.origine == "controles_deterministes"


def test_un_succes_sans_changement_sur_disque_n_est_pas_complete():
    assert _decider(verification={**VERIF_OK, "created": []}).issue == "NEEDS_REPAIR"
    assert _decider(verification={**VERIF_OK, "tests": {"ran": True, "passed": False}}).issue == "NEEDS_REPAIR"


def test_un_changement_sensible_escalade_vers_aegis():
    d = _decider(verification={**VERIF_OK, "created": ["backend/security/auth.py"]})
    assert d.issue == "WAITING_APPROVAL" and any(e.startswith("acces_identite") for e in d.escalade)
    assert _decider(verification={**VERIF_OK, "modified": ["package.json"]}).issue == "WAITING_APPROVAL"


def test_une_decision_produit_ouverte_est_notee_et_n_attend_pas_l_operateur_sur_un_travail_audite():
    """Décision Q20 (2026-11-12) : seules accès et sécurité attendent l'opérateur. m11 du 2026-11-14 attendait un
    accord sur « monopage ou pages séparées » après 16/16 au juge caché, revues et audit PASS."""
    spec = SPEC.replace("Aucune.", "- Faut-il arrondir au centime ?")
    d = _decider(specification=spec)
    assert d.issue == "COMPLETED" and any("decision_produit" in e for e in d.escalade)


def test_une_decision_produit_sans_preuve_ni_audit_attend_toujours():
    spec = SPEC.replace("Aucune.", "- Faut-il arrondir au centime ?")
    d = _decider(specification=spec, audit="INVALIDE")
    assert d.issue != "COMPLETED"


def test_sans_point_de_restauration_l_integration_demande_un_humain():
    assert _decider(checkpoint="").issue == "WAITING_APPROVAL"


def test_un_audit_illisible_bloque_au_lieu_d_approuver():
    assert _decider(audit="INVALIDE").issue == "BLOCKED"


# ── orchestrateur ────────────────────────────────────────────────────


def test_parcours_nominal_jusqu_a_completed(store, tmp_path):
    t = _travail(store, tmp_path)
    ex = FauxExecuteur()
    fin = asyncio.run(_orch(store, ex).derouler(t["id"]))
    assert fin["statut"] == "COMPLETED", fin
    assert ex.roles()[:3] == ["SPEC_WRITER", "MISSION_PLANNING", "FACTORY_BUILDER"]
    assert set(ex.roles()[3:5]) == {"CODE_REVIEW", "SECURITY_REVIEW"}
    assert ex.roles()[-1] == "EVIDENCE_AUDIT"
    execs = {e["role"]: e for e in store.executions(t["id"])}
    assert execs["TEST_DESIGNER"]["statut"] == "non_applicable" and execs["TEST_DESIGNER"]["raison"]
    assert execs["UI_REVIEW"]["statut"] == "non_applicable"
    assert fin["decision"]["issue"] == "COMPLETED" and fin["checkpoint"] == "cp1"
    # Chaque intervention garde son contexte préparé (traçabilité).
    assert execs["FACTORY_BUILDER"]["contexte"]["inclus"]


def test_les_relecteurs_ont_chacun_leur_session_et_la_reparation_celle_du_builder(store, tmp_path):
    t = _travail(store, tmp_path)
    ex = FauxExecuteur({"CODE_REVIEW": [CHANGES, PASS]})
    asyncio.run(_orch(store, ex).derouler(t["id"]))
    portees = {d.role.id: d.portee_session for d in ex.appels}
    assert portees["CODE_REVIEW"] != portees["SECURITY_REVIEW"]
    assert portees["TARGETED_REPAIR"] == portees["FACTORY_BUILDER"]


def test_un_changes_declenche_diagnostic_puis_reparation_ciblee(store, tmp_path):
    t = _travail(store, tmp_path)
    ex = FauxExecuteur({"CODE_REVIEW": [CHANGES, PASS]})
    fin = asyncio.run(_orch(store, ex).derouler(t["id"]))
    assert fin["statut"] == "COMPLETED" and fin["reprises"] == 1 and fin["cycle"] == 2
    reparation = next(d for d in ex.appels if d.role.id == "TARGETED_REPAIR")
    assert "add ne gère pas les flottants" in reparation.prompt  # le finding est transmis
    assert "FAILURE_DIAGNOSIS" in ex.roles()


def test_les_reprises_sont_bornees_a_deux(store, tmp_path):
    t = _travail(store, tmp_path)
    ex = FauxExecuteur({"CODE_REVIEW": [CHANGES]})
    fin = asyncio.run(_orch(store, ex).derouler(t["id"]))
    assert fin["statut"] == "BLOCKED" and fin["raison_blocage"] == "reprises_epuisees"
    # H2 (2026-11-14) : 2 réparations, puis deux autres stratégies de 2 réparations chacune, tracées, puis le blocage.
    strategies = [x["detail"].split(" ", 1)[0] for x in store.transitions(t["id"]) if x["raison"] == "strategie_h2"]
    assert len(strategies) == 2 and strategies[0] == "session_neuve"  # « autre modèle » dépend du catalogue installé
    assert ex.roles().count("TARGETED_REPAIR") == 2 * 3


def test_un_verdict_invalide_bloque_le_travail(store, tmp_path):
    t = _travail(store, tmp_path)
    ex = FauxExecuteur({"SECURITY_REVIEW": ["Tout va bien."]})
    fin = asyncio.run(_orch(store, ex).derouler(t["id"]))
    assert fin["statut"] == "BLOCKED" and fin["raison_blocage"] == "verdict_invalide"


def test_une_construction_sans_changement_part_en_reparation_pas_en_revue(store, tmp_path):
    t = _travail(store, tmp_path)
    ex = FauxExecuteur()
    ex.verification = {**VERIF_OK, "created": []}
    fin = asyncio.run(_orch(store, ex).derouler(t["id"]))
    assert "CODE_REVIEW" not in ex.roles()
    assert fin["raison_blocage"] == "reprises_epuisees"


def test_une_attente_de_ressource_n_est_pas_un_echec_du_modele(store, tmp_path):
    t = _travail(store, tmp_path)
    ex = FauxExecuteur({"SPEC_WRITER": [ResultatRole(statut="bloque", raison_blocage="ressource",
                                                     erreur="not executed: VRAM")]})
    fin = asyncio.run(_orch(store, ex).derouler(t["id"]))
    assert fin["statut"] == "BLOCKED" and fin["raison_blocage"] == "ressource"
    assert fin["statut"] != "FAILED"


def test_un_workspace_absent_bloque_au_triage_sans_appeler_d_agent(store, tmp_path):
    t = _travail(store, tmp_path / "absent")
    ex = FauxExecuteur()
    fin = asyncio.run(_orch(store, ex).derouler(t["id"]))
    assert fin["raison_blocage"] == "information" and ex.appels == []


def test_l_escalade_attend_aegis_puis_reprend_sur_sa_decision(store, tmp_path):
    t = _travail(store, tmp_path)
    ex = FauxExecuteur()
    ex.verification = {**VERIF_OK, "created": ["backend/security/auth.py"]}
    decision = {"statut": "en_attente"}

    async def demander(travail, dec):
        return "en_attente", "appr-1"

    orch = _orch(store, ex, demander_accord=demander, statut_accord=lambda aid: decision["statut"])
    fin = asyncio.run(orch.derouler(t["id"]))
    assert fin["statut"] == "WAITING_APPROVAL" and fin["approbation_id"] == "appr-1"
    # Une sortie de modèle ne vaut pas approbation : rien ne bouge sans Aegis.
    assert asyncio.run(orch.apres_approbation(t["id"]))["statut"] == "WAITING_APPROVAL"
    decision["statut"] = "approuvee"
    assert asyncio.run(orch.apres_approbation(t["id"]))["statut"] == "COMPLETED"


def test_un_refus_aegis_bloque_le_travail(store, tmp_path):
    t = _travail(store, tmp_path)
    ex = FauxExecuteur()
    ex.verification = {**VERIF_OK, "modified": ["requirements.txt"]}

    async def demander(travail, dec):
        return "en_attente", "appr-2"

    orch = _orch(store, ex, demander_accord=demander, statut_accord=lambda aid: "refusee")
    asyncio.run(orch.derouler(t["id"]))
    fin = asyncio.run(orch.apres_approbation(t["id"]))
    assert fin["statut"] == "BLOCKED" and fin["raison_blocage"] == "approbation"


def test_sans_canal_d_approbation_une_escalade_bloque(store, tmp_path):
    t = _travail(store, tmp_path)
    ex = FauxExecuteur()
    ex.verification = {**VERIF_OK, "created": [".github/workflows/ci.yml"]}
    fin = asyncio.run(_orch(store, ex).derouler(t["id"]))
    assert fin["statut"] == "BLOCKED" and fin["raison_blocage"] == "approbation"


def test_l_annulation_arrete_les_missions_et_fige_le_travail(store, tmp_path):
    t = _travail(store, tmp_path)
    porte = asyncio.Event()

    class Lent(FauxExecuteur):
        async def executer(self, d):
            if d.role.id == "MISSION_PLANNING":
                self.appels.append(d)
                await porte.wait()
                return ResultatRole(statut="erreur", mission_id="m-lente", erreur="interrompue")
            return await super().executer(d)

    ex = Lent()
    orch = _orch(store, ex)

    async def scenario():
        tache = asyncio.create_task(orch.derouler(t["id"]))
        while "MISSION_PLANNING" not in ex.roles():
            await asyncio.sleep(0.01)
        orch._missions.setdefault(t["id"], set()).add("m-lente")
        annule = await orch.annuler(t["id"])
        porte.set()
        return annule, await tache

    annule, fin = asyncio.run(scenario())
    assert annule["statut"] == "CANCELLED" and fin["statut"] == "CANCELLED"
    assert "m-lente" in ex.annulees
    assert Etat(store.lire(t["id"])["statut"]) in TERMINAUX


def test_deux_deroulements_concurrents_n_executent_pas_deux_fois(store, tmp_path):
    t = _travail(store, tmp_path)
    ex = FauxExecuteur()
    orch = _orch(store, ex)

    async def scenario():
        return await asyncio.gather(orch.derouler(t["id"]), orch.derouler(t["id"]))

    asyncio.run(scenario())
    assert ex.roles().count("SPEC_WRITER") == 1


def test_debloquer_apres_reprises_epuisees_relance_un_cycle_frais(store, tmp_path):
    t = _travail(store, tmp_path)
    ex = FauxExecuteur({"CODE_REVIEW": [CHANGES]})
    orch = _orch(store, ex)
    asyncio.run(orch.derouler(t["id"]))
    rel = orch.debloquer(t["id"], "garder les entiers seulement")
    assert rel["statut"] == "NEEDS_REPAIR" and rel["reprises"] == 0
    assert any("garder les entiers" in c for c in rel["contraintes"])


def test_une_exception_interne_bloque_au_lieu_de_reussir(store, tmp_path):
    t = _travail(store, tmp_path)

    class Casse(FauxExecuteur):
        async def executer(self, d):
            raise RuntimeError("panne")

    fin = asyncio.run(_orch(store, Casse()).derouler(t["id"]))
    assert fin["statut"] == "BLOCKED" and fin["raison_blocage"] == "service_indisponible"


# ── améliorations du parcours (2026-10-16) ───────────────────────────


class ExecuteurParRole(FauxExecuteur):
    """Comme FauxExecuteur, mais la vérification dépend du rôle qui écrit :
    la construction et la réparation ne touchent pas les mêmes fichiers."""

    def __init__(self, scenario=None, verifications=None):
        super().__init__(scenario)
        self.verifications = verifications or {}

    async def executer(self, d):
        self.verification = self.verifications.get(d.role.id, VERIF_OK)
        return await super().executer(d)


VERIF_REPARATION = {**VERIF_OK, "created": [], "modified": ["src/calc.py"]}


def test_une_reparation_ne_fait_pas_oublier_les_fichiers_du_premier_cycle(store, tmp_path):
    # Défaut : `changements` était écrasé par la vérification de la seule
    # réparation — le fichier d'authentification du cycle 1 sortait de
    # l'escalade, et le travail se complétait sans accord humain.
    t = _travail(store, tmp_path)
    ex = ExecuteurParRole({"CODE_REVIEW": [CHANGES, PASS]}, {
        "FACTORY_BUILDER": {**VERIF_OK, "created": ["src/calc.py", "backend/security/auth.py"]},
        "TARGETED_REPAIR": VERIF_REPARATION})
    fin = asyncio.run(_orch(store, ex, mesurer_cumul=lambda cp: None).derouler(t["id"]))
    assert fin["cycle"] == 2
    ch = fin["changements"]
    assert "backend/security/auth.py" in ch["verification"]["created"]
    assert ch["verification_cycle"]["modified"] == ["src/calc.py"]
    assert ch["cumul_source"] == "fusion_des_verifications"
    assert fin["statut"] == "BLOCKED" and fin["raison_blocage"] == "approbation"


def test_le_cumul_mesure_au_point_de_restauration_l_emporte_sur_la_fusion(store, tmp_path):
    t = _travail(store, tmp_path)
    mesure = {"created": ["src/calc.py", "src/vrai.py"], "modified": [], "deleted": []}
    fin = asyncio.run(_orch(store, FauxExecuteur(), mesurer_cumul=lambda cp: mesure).derouler(t["id"]))
    assert fin["changements"]["verification"]["created"] == ["src/calc.py", "src/vrai.py"]
    assert fin["changements"]["cumul_source"] == "point_de_restauration"


def test_la_fusion_suit_un_fichier_cree_puis_supprime():
    from backend.factory.changements import fusionner

    a = {"created": ["x.py", "y.py"], "modified": ["z.py"], "deleted": ["old.py"]}
    b = {"created": ["old.py"], "modified": ["z.py", "y.py"], "deleted": ["x.py"]}
    assert fusionner(a, b) == {"created": ["old.py", "y.py"], "modified": ["z.py"], "deleted": []}


def test_une_reparation_qui_ne_change_rien_ne_repart_pas_en_revue(store, tmp_path, monkeypatch):
    # Ce test mesure ce blocage-là, pas H2 : les deux stratégies d'avant BLOCKED sont coupées ici
    # (test_les_reprises_sont_bornees_a_deux et test_factory_h2_strategies couvrent H2).
    monkeypatch.setattr("backend.factory.strategies.ESSAIS_MAX", 0)
    # Sans ce contrôle, le cumul du cycle 1 suffisait à « prouver » une
    # réparation vide et les relecteurs relisaient le même code.
    t = _travail(store, tmp_path)
    ex = ExecuteurParRole({"CODE_REVIEW": [CHANGES, PASS]}, {
        "TARGETED_REPAIR": {**VERIF_OK, "created": [], "modified": [], "deleted": []}})
    fin = asyncio.run(_orch(store, ex, mesurer_cumul=lambda cp: None).derouler(t["id"]))
    assert ex.roles().count("CODE_REVIEW") == 1
    assert fin["statut"] == "BLOCKED" and fin["raison_blocage"] == "reprises_epuisees"
    assert "n'a modifié aucun fichier" in fin["changements"]["echec"]


def test_des_tests_rouges_donnent_leur_sortie_au_diagnostic(store, tmp_path):
    t = _travail(store, tmp_path, max_reprises=1)
    ex = FauxExecuteur()
    ex.verification = {**VERIF_OK, "tests": {"ran": True, "passed": False, "runner": "pytest",
                                             "exit_code": 1, "output": "E   assert add(2, 3) == 6"}}
    asyncio.run(_orch(store, ex).derouler(t["id"]))
    diagnostic = next(d for d in ex.appels if d.role.id == "FAILURE_DIAGNOSIS")
    assert "assert add(2, 3) == 6" in diagnostic.prompt


def test_une_specification_courte_prend_le_parcours_court_et_le_trace(store, tmp_path):
    t = _travail(store, tmp_path)
    ex = FauxExecuteur({"SPEC_WRITER": [SPEC]})  # un seul critère
    fin = asyncio.run(_orch(store, ex).derouler(t["id"]))
    assert fin["statut"] == "COMPLETED", fin
    assert "MISSION_PLANNING" not in ex.roles() and len(fin["plan"]) == 1
    execs = {e["role"]: e for e in store.executions(t["id"])}
    for rid in ("MISSION_PLANNING", "TEST_DESIGNER"):
        assert execs[rid]["statut"] == "non_applicable" and "parcours court" in execs[rid]["raison"]


def test_un_seuil_de_parcours_court_invalide_est_refuse(tmp_path):
    import yaml

    from backend.factory.roles import FICHIER

    brut = yaml.safe_load(FICHIER.read_text(encoding="utf-8"))
    brut["parcours_court_max_criteres"] = 50
    f = tmp_path / "roles.yaml"
    f.write_text(yaml.safe_dump(brut, allow_unicode=True), encoding="utf-8")
    with pytest.raises(RegistreInvalide, match="parcours_court_max_criteres"):
        charger(f)


def test_les_relecteurs_recoivent_le_diff_des_changements(store, tmp_path):
    t = _travail(store, tmp_path)
    ex = FauxExecuteur()
    fin = asyncio.run(_orch(store, ex, diff=lambda cp, ws, ch: "+def add(a, b): return a + b").derouler(t["id"]))
    assert fin["statut"] == "COMPLETED"
    for rid in ("CODE_REVIEW", "SECURITY_REVIEW", "EVIDENCE_AUDIT"):
        demande = next(d for d in ex.appels if d.role.id == rid)
        assert "+def add(a, b): return a + b" in demande.prompt, rid


def test_un_verdict_pass_hors_du_perimetre_de_la_reparation_est_repris(store, tmp_path):
    # Après une réparation de src/calc.py, relancer la revue UI sur un
    # composant que personne n'a touché coûte une mission pour rien.
    # Factory v2 : la recette borne les revues ; une application web garde la revue d'interface dans sa grille.
    t = _travail(store, tmp_path, titre="Application web", demande="Ajoute add(a, b) à l'API et un bouton à l'interface")
    ex = ExecuteurParRole({"CODE_REVIEW": [CHANGES, PASS]}, {
        "FACTORY_BUILDER": {**VERIF_OK, "created": ["src/calc.py", "web/components/bouton.tsx"]},
        "TARGETED_REPAIR": VERIF_REPARATION})
    fin = asyncio.run(_orch(store, ex, mesurer_cumul=lambda cp: None).derouler(t["id"]))
    assert fin["statut"] == "COMPLETED", fin
    assert ex.roles().count("UI_REVIEW") == 1
    # Code et sécurité sont toujours relancés.
    assert ex.roles().count("CODE_REVIEW") == 2 and ex.roles().count("SECURITY_REVIEW") == 2
    repris = store.derniere(t["id"], "UI_REVIEW", 2)
    assert repris["statut"] == "reporte" and repris["verdict"] == "PASS"
    assert "repris" in repris["raison"]


def test_une_reparation_dans_le_perimetre_relance_la_revue(store, tmp_path):
    # Factory v2 : la recette borne les revues ; une application web garde la revue d'interface dans sa grille.
    t = _travail(store, tmp_path, titre="Application web", demande="Ajoute add(a, b) à l'API et un bouton à l'interface")
    ex = ExecuteurParRole({"CODE_REVIEW": [CHANGES, PASS]}, {
        "FACTORY_BUILDER": {**VERIF_OK, "created": ["web/components/bouton.tsx"]},
        "TARGETED_REPAIR": {**VERIF_OK, "created": [], "modified": ["web/components/bouton.tsx"]}})
    asyncio.run(_orch(store, ex, mesurer_cumul=lambda cp: None).derouler(t["id"]))
    assert ex.roles().count("UI_REVIEW") == 2


def test_un_travail_clos_ferme_ses_sessions(store, tmp_path):
    # Sans fermeture, les sessions ACP de treize rôles attendaient la purge
    # d'inactivité, processus d'agent compris.
    t = _travail(store, tmp_path)
    fermees: list[tuple[str, list[str]]] = []

    async def fermer(tid, portees):
        fermees.append((tid, portees))

    async def deroule():
        fin = await _orch(store, FauxExecuteur(), fermer_sessions=fermer).derouler(t["id"])
        await asyncio.sleep(0)
        return fin

    fin = asyncio.run(deroule())
    assert fin["statut"] == "COMPLETED"
    assert all(tid == t["id"] for tid, _ in fermees)
    # La fermeture de clôture reste la dernière et couvre tous les rôles, dont
    # le constructeur, seul à garder sa session jusque-là ; les fermetures par
    # rôle (une session par rôle en lecture) la précèdent.
    tid, portees = fermees[-1]
    assert f"{t['id']}:FACTORY_BUILDER" in portees and f"{t['id']}:CODE_REVIEW" in portees
    assert sum(1 for _, ps in fermees if f"{t['id']}:FACTORY_BUILDER" in ps) == 1


def test_le_diff_et_le_cumul_se_mesurent_contre_un_vrai_point_de_restauration(monkeypatch, tmp_path):
    from backend.checkpoints import checkpoint as cp
    from backend.core import etat
    from backend.factory import changements as ch

    monkeypatch.setenv("HERMES_DATA_DIR", str(tmp_path / "etat"))
    etat.racine.cache_clear()
    try:
        ws = tmp_path / "ws"
        (ws / "src").mkdir(parents=True)
        (ws / "src" / "calc.py").write_text("def add(a, b):\n    return a - b\n")
        (ws / "vieux.py").write_text("x = 1\n")
        point = cp.prendre(str(ws), avec_etat=False)
        (ws / "src" / "calc.py").write_text("def add(a, b):\n    return a + b\n")
        (ws / "src" / "neuf.py").write_text("y = 2\n")
        (ws / "vieux.py").unlink()
        (ws / "gros.txt").write_text("z" * (ch.MAX_FICHIER + 1))

        cumule = ch.cumul(point.identifiant)
        assert cumule == {"created": ["gros.txt", "src/neuf.py"], "modified": ["src/calc.py"],
                          "deleted": ["vieux.py"]}
        diff = ch.diff_unifie(point.identifiant, str(ws), cumule)
        assert "-    return a - b" in diff and "+    return a + b" in diff
        assert "+y = 2" in diff and "-x = 1" in diff
        # Un fichier trop gros n'est jamais coupé en silence : il est nommé.
        assert "gros.txt" in diff and "z" * 100 not in diff
    finally:
        etat.racine.cache_clear()


# ── exécution par missions ───────────────────────────────────────────


def test_le_plan_devient_des_noeuds_a_cles_et_dependances():
    from backend.factory.execution import noeuds_pour

    role = registre().role("FACTORY_BUILDER")
    d = DemandeRole(travail_id="f1", cycle=1, role=role, prompt="CONTEXTE", workspace="/w", projet_id="p",
                    titre="T", portee_session="f1:FACTORY_BUILDER",
                    taches=[{"id": "t1", "titre": "a", "objectif": "oa", "depend_de": [], "livrables": ["x.py"], "validation": ""},
                            {"id": "t2", "titre": "b", "objectif": "ob", "depend_de": ["t1"], "livrables": [], "validation": "pytest"}])
    n = noeuds_pour(d)
    assert [x["cle"] for x in n] == ["t1", "t2"] and n[1]["depends_on"] == ["t1"]
    assert all(x["description"].startswith("CONTEXTE") for x in n)
    assert n[0]["expected_outputs"] == ["x.py"] and n[0]["type"] == role.type_tache


def test_une_mission_non_executee_est_une_attente_de_ressource():
    from types import SimpleNamespace

    from backend.factory.execution import lire_mission

    n = SimpleNamespace(result_summary="not executed: capacité", status="pending", title="n",
                        resultat="", model_used="")
    r = lire_mission(SimpleNamespace(mission_id="m", nodes=[n], metadata={}))
    assert r.statut == "bloque" and r.raison_blocage == "ressource"


def test_la_sortie_d_un_role_est_la_reponse_complete_du_noeud():
    from types import SimpleNamespace

    from backend.factory.execution import lire_mission

    long = "VERDICT: PASS\n" + "z" * 5000
    n = SimpleNamespace(result_summary="résumé court", status="completed", title="n", resultat=long,
                        model_used="qwen")
    r = lire_mission(SimpleNamespace(mission_id="m", nodes=[n], metadata={"verification": VERIF_OK}))
    assert r.sortie == long and r.verification == VERIF_OK and r.modele == "qwen"


def test_create_mission_relie_les_noeuds_par_cle_et_garde_la_portee(monkeypatch):
    from types import SimpleNamespace

    import backend.mission.routes as routes
    from backend.mission.mission_graph import MissionGraph

    graphe = MissionGraph()
    monkeypatch.setattr(routes, "_executor",
                        SimpleNamespace(build_graph=lambda m, n, e: graphe.build_graph(m, n, e) or []))
    monkeypatch.setattr(routes, "_missions", {})
    cree = asyncio.run(routes.create_mission({
        "title": "t", "metadata": {"portee_session": "f1:CODE_REVIEW", "inconnue": "x"},
        "nodes": [{"cle": "a", "title": "A"}, {"cle": "b", "title": "B", "depends_on": ["a"]}]}))
    m = routes.get_mission_by_id(cree["mission_id"])
    assert m.metadata["portee_session"] == "f1:CODE_REVIEW" and "inconnue" not in m.metadata
    a, b = m.nodes
    assert a.node_id in b.depends_on


# ── sessions et accords ──────────────────────────────────────────────


def test_une_portee_de_travail_l_emporte_sur_la_session_de_projet():
    from backend.ral.adapters.sessions_de_mission import cle_de_session, porte_sur_une_mission_seule

    assert cle_de_session({"portee_session": "f1:CODE_REVIEW", "project_id": "p"}) == "travail:f1:CODE_REVIEW"
    assert cle_de_session({"project_id": "p", "mission_id": "m"}) == "projet:p"
    assert not porte_sur_une_mission_seule("travail:f1:CODE_REVIEW")


def test_une_decision_aegis_factory_est_rendue_au_travail(monkeypatch):
    from backend.factory import service
    from backend.runs import suite_des_accords

    vus = []
    monkeypatch.setattr(service, "apres_decision", lambda tid: vus.append(tid) or {"suite": "relecture"})
    r = suite_des_accords.apres_decision({"id": "a1", "status": "approved",
                                          "requesting_agent": "factory:fact_1", "task_id": "fact_1"})
    assert r == {"suite": "relecture"} and vus == ["fact_1"]


# ── compression mesurée ──────────────────────────────────────────────


class _EntreeCompression:
    compression_avant = 0
    compression_inefficace = False


@pytest.mark.parametrize("apres,efficace", [(12_000, True), (48_000, False), (0, False)])
def test_une_compression_annoncee_est_jugee_sur_la_pression_du_tour_suivant(monkeypatch, apres, efficace):
    from backend.conversation import harnais
    from backend.ral.adapters import sessions_de_mission as sdm
    from backend.runtime import relais_agent

    publies = []
    monkeypatch.setattr(relais_agent, "pression_estimee", lambda cle: apres)
    monkeypatch.setattr(harnais, "fenetre_de", lambda modele: 65_536)
    monkeypatch.setattr(sdm, "_publier", lambda sujet, charge: publies.append((sujet, charge)))
    entree = _EntreeCompression()
    entree.compression_avant = 49_789
    sdm.SessionsDeMission._mesurer_compression(None, entree, "travail:f1:X", "27b")  # type: ignore[arg-type]
    sujet, charge = publies[0]
    assert sujet == "agent.contexte.compression_mesuree" and charge["efficace"] is efficace
    assert charge["estimation"] is True and entree.compression_inefficace is (not efficace)
    assert entree.compression_avant == 0


# ── relais obligatoire ───────────────────────────────────────────────


def test_un_relais_obligatoire_absent_fait_echouer_au_lieu_de_partir_sans_contrat(monkeypatch):
    from types import SimpleNamespace

    import backend.mission.routes as routes
    from backend.execution import resultat_de_tache, task_executor as te

    tache = SimpleNamespace(task_id="t1", title="x", mission_id="m-relais", assigned_agent="",
                            assigned_runtime="", assigned_skills=[], assigned_tools=[], retries=0,
                            description="", metadata={}, input_data={}, context={}, type="task")
    monkeypatch.setattr(routes, "_missions", {"m-relais": SimpleNamespace(metadata={"relais_obligatoire": True})})
    with pytest.raises(resultat_de_tache.RelaisObligatoireManquant):
        te.RealTaskExecutor()._build_messages(tache, None)  # noqa: SLF001
    # Facultatif (le cas courant) : comportement d'avant, aucune erreur.
    monkeypatch.setattr(routes, "_missions", {"m-relais": SimpleNamespace(metadata={})})
    assert te.RealTaskExecutor()._build_messages(tache, None)  # noqa: SLF001


# ── routes ───────────────────────────────────────────────────────────


@pytest.fixture
def api(store, tmp_path, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from backend.factory import routes as froutes
    from backend.factory import service
    from backend.projects import store as pstore

    ws = tmp_path / "ws"
    ws.mkdir()
    ex = FauxExecuteur()
    monkeypatch.setattr(service, "_orchestrateur", _orch(store, ex))
    monkeypatch.setattr(pstore, "authorized_root", lambda pid: str(ws) if pid == "p1" else None)
    app = FastAPI()
    app.include_router(froutes.router, prefix="/api/v1")
    return TestClient(app), ex


def test_un_travail_exige_un_projet_autorise_et_un_seul_travail_ouvert_par_projet(api):
    client, _ = api
    corps = {"titre": "T", "demande": "D", "projet_id": "p1", "demarrer": False}
    assert client.post("/api/v1/factory/travaux", json={**corps, "projet_id": "pX"}).status_code == 400
    r = client.post("/api/v1/factory/travaux", json=corps)
    assert r.status_code == 200 and r.json()["statut"] == "RECEIVED"
    assert client.post("/api/v1/factory/travaux", json=corps).status_code == 409
    tid = r.json()["id"]
    d = client.get(f"/api/v1/factory/travaux/{tid}").json()
    assert d["historique"][0]["vers"] == "RECEIVED" and d["interventions"] == []
    assert client.get("/api/v1/factory/etat").json()["par_etat"]["RECEIVED"] == 1
    assert len(client.get("/api/v1/factory/roles").json()["roles"]) == 10
    assert client.post(f"/api/v1/factory/travaux/{tid}/annuler").json()["statut"] == "CANCELLED"
    assert client.post(f"/api/v1/factory/travaux/{tid}/demarrer").status_code == 409
    assert client.post(f"/api/v1/factory/travaux/{tid}/debloquer", json={}).status_code == 409
    assert client.get("/api/v1/factory/travaux/inconnu").status_code == 404


def test_les_evenements_factory_sont_des_topics_declares():
    # Défaut : publiés sans être déclarés, un avertissement par événement.
    from backend.core.event_topics import BASELINE_TOPICS
    from backend.factory.evenements import FACTORY_EVENTS

    assert set(FACTORY_EVENTS.values()) <= BASELINE_TOPICS


def test_un_role_en_lecture_qui_ecrit_dans_le_workspace_est_bloque(store, tmp_path):
    """Premier travail Factory réel (2026-10-21) : MISSION_PLANNING, « lecture »,
    a écrit `convertir.py` et ses tests ; le point de restauration pris après lui
    en a fait l'état de départ et le constructeur n'avait plus rien à faire. La
    permission n'était qu'une étiquette. Le faux exécuteur ne donnait jamais de
    mesure aux rôles en lecture : l'instrument cachait le défaut."""
    t = _travail(store, tmp_path)
    ecrit = {"created": ["convertir.py", "__pycache__/c.pyc", ".hermes/journal.md"],
             "modified": [], "deleted": []}
    ex = FauxExecuteur({"SPEC_WRITER": [ResultatRole(statut="termine", sortie=SPEC, mission_id="m1",
                                                     modele="faux", verification=ecrit)]})
    fin = asyncio.run(_orch(store, ex).derouler(t["id"]))
    assert fin["statut"] == "BLOCKED" and fin["raison_blocage"] == "ecriture_interdite"
    assert "convertir.py" in fin["detail_blocage"] and ".pyc" not in fin["detail_blocage"]


def test_le_bruit_de_l_agent_n_est_pas_une_ecriture_de_role(store, tmp_path):
    t = _travail(store, tmp_path)
    bruit = {"created": ["__pycache__/c.pyc", ".pytest_cache/x", ".hermes/agent.log"],
             "modified": [], "deleted": []}
    ex = FauxExecuteur({"SPEC_WRITER": [ResultatRole(statut="termine", sortie=SPEC, mission_id="m1",
                                                     modele="faux", verification=bruit)]})
    fin = asyncio.run(_orch(store, ex).derouler(t["id"]))
    assert fin["raison_blocage"] != "ecriture_interdite"


def test_les_roles_recoivent_le_chemin_que_leurs_outils_voient(store, tmp_path):
    """Travail réel du 2026-10-21 : le contexte donnait le chemin hôte, alors que
    les outils de l'agent ne voient que `/workspace`. SECURITY_REVIEW a rendu
    CHANGES — « unable to read /home/…/convertir.py » — sur le chemin, pas sur le
    code ; la réparation n'avait rien à réparer et le travail s'est bloqué."""
    t = _travail(store, tmp_path)
    o = _orch(store, FauxExecuteur(), chemin_vu_par_l_agent=lambda c: "/workspace")
    d = o._donnees(store.lire(t["id"]))  # noqa: SLF001
    assert d["workspace"]["chemin"] == "/workspace"
    assert str(tmp_path) not in d["workspace"]["chemin"]


def test_la_session_d_un_role_en_lecture_est_fermee_des_qu_il_a_fini(store, tmp_path):
    """Travail réel du 2026-10-21 : une session ACP par rôle, gardée jusqu'à la
    fin du travail, a atteint le plafond de 6 du harnais ; EVIDENCE_AUDIT est
    retombé sur le mode jetable (workspace non monté), a conclu à un workspace
    vide et rendu CHANGES. Le constructeur et la réparation gardent la leur."""
    fermees: list[tuple[str, list[str]]] = []

    async def fermer(tid, portees):
        fermees.append((tid, list(portees)))

    t = _travail(store, tmp_path)
    ex = FauxExecuteur()
    asyncio.run(_orch(store, ex, fermer_sessions=fermer).derouler(t["id"]))
    portees = {p for _, ps in fermees for p in ps}
    assert any(p.endswith(":CADRAGE") for p in portees)  # spécification, plan et tests partagent leur session (Factory v3)
    assert any(p.endswith(":CODE_REVIEW") for p in portees)
    # Le constructeur n'est fermé qu'avec la clôture, jamais après son intervention.
    seules = [ps for _, ps in fermees if len(ps) == 1]
    assert not any(ps[0].endswith(":FACTORY_BUILDER") for ps in seules)


def test_une_ecriture_de_test_designer_arrete_le_travail_meme_si_le_role_est_facultatif(store, tmp_path):
    """Huitième lancement réel (2026-10-21) : TEST_DESIGNER (« lecture ») a écrit
    `convertir.py` et ses tests. L'écriture était détectée et tracée `bloque`, mais
    l'étape tolère l'échec de ce rôle : le travail continuait et le constructeur
    partait d'un workspace déjà rempli."""
    t = _travail(store, tmp_path)
    ecrit = {"created": ["convertir.py"], "modified": [], "deleted": []}
    plan3 = '```json\n{"taches": [' + ", ".join(
        f'{{"id": "t{i}", "titre": "x", "objectif": "x", "depend_de": [], "livrables": ["f{i}.py"], "validation": "v"}}'
        for i in (1, 2, 3)) + ']}\n```'  # > 2 tâches : TEST_DESIGNER s'applique
    ex = FauxExecuteur({"MISSION_PLANNING": [plan3],
                        "TEST_DESIGNER": [ResultatRole(statut="termine", sortie='{"validations": []}',
                                                       mission_id="m3", modele="faux", verification=ecrit)]})
    fin = asyncio.run(_orch(store, ex, tester_acceptation=lambda *a: {"ran": False}).derouler(t["id"]))
    assert fin["statut"] == "BLOCKED" and fin["raison_blocage"] == "ecriture_interdite"
    assert "FACTORY_BUILDER" not in ex.roles()


def test_une_intervention_orpheline_est_close_a_la_reconciliation(store, tmp_path):
    """Relevé du 2026-11-12 : 14 interventions `en_cours` sans fin, la plus vieille de 157 h, sur des travaux annulés ou
    bloqués. Elles comptaient comme des rôles qui tournent dans chaque mesure par rôle et par modèle."""
    mort = _travail(store, tmp_path)
    vivant = _travail(store, tmp_path, titre="Encore actif")
    orpheline = store.ouvrir_execution(mort["id"], cycle=1, role="FACTORY_BUILDER")
    en_vie = store.ouvrir_execution(vivant["id"], cycle=1, role="FACTORY_BUILDER")
    store.transitionner(mort["id"], Etat.CANCELLED, raison="annule")

    store.reconcilier(vivant=lambda _p: True)  # aucun propriétaire prouvé mort : seuls les orphelins bougent

    (ferme,) = store.executions(mort["id"])
    assert ferme["id"] == orpheline["id"] and ferme["statut"] == "erreur" and ferme["fin"]
    assert "réconciliation" in ferme["erreur"]
    (intacte,) = store.executions(vivant["id"])
    assert intacte["id"] == en_vie["id"] and intacte["statut"] == "en_cours" and not intacte["fin"]


def test_le_modele_d_une_intervention_vient_du_relais_quand_la_mission_ne_le_dit_pas(monkeypatch):
    """Banc du 2026-11-06 au 07 : 11 interventions terminées sans modèle enregistré, impossibles à attribuer en
    comparant des modèles. Le relais sait qui a servi : on le lui demande, pour ce rôle seulement."""
    from backend.factory import orchestrateur, telemetrie

    vus = []

    def appels(*, depuis=0.0, travail="", limite=5000):
        vus.append((depuis, travail))
        return [{"role": "FACTORY_BUILDER", "modele": "tiel"}, {"role": "CODE_REVIEW", "modele": "saluki"},
                {"role": "FACTORY_BUILDER", "modele": "tiel"}, {"role": "FACTORY_BUILDER", "modele": "gyro"},
                {"role": "FACTORY_BUILDER", "modele": ""}]

    monkeypatch.setattr(telemetrie, "appels", appels)
    assert orchestrateur._modeles_vus_par_le_relais("t1", "FACTORY_BUILDER", 12.0) == "tiel, gyro"
    assert vus == [(12.0, "t1")]
    assert orchestrateur._modeles_vus_par_le_relais("t1", "SECURITY_REVIEW", 12.0) == ""

    def illisible(**_):
        raise RuntimeError("base verrouillée")

    monkeypatch.setattr(telemetrie, "appels", illisible)
    assert orchestrateur._modeles_vus_par_le_relais("t1", "FACTORY_BUILDER", 12.0) == ""


def test_une_revue_sans_ligne_verdict_est_relancee_pour_son_seul_verdict(store, tmp_path):
    """Banc du 2026-11-07 au 12 : deux revues de code passées en erreur pour une conclusion absente (« ## Analyse… »,
    « All 27 acceptance tests pass… »). La revue était faite : seule la ligne de verdict manquait."""
    t = _travail(store, tmp_path)
    revue = "## Analyse\n" + "Le code ajoute add(a, b), ses tests passent, les cas limites sont couverts. " * 8
    ex = FauxExecuteur({"CODE_REVIEW": [revue, PASS]})
    fin = asyncio.run(_orch(store, ex).derouler(t["id"]))
    revues_de_code = [d for d in ex.appels if d.role.id == "CODE_REVIEW"]
    assert revues_de_code[1].prompt == Orchestrateur.RELANCE_VERDICT
    assert revues_de_code[1].portee_session == revues_de_code[0].portee_session  # dans la session de la revue
    (cr,) = [e for e in store.executions(t["id"]) if e["role"] == "CODE_REVIEW"]
    assert cr["verdict"] == "PASS" and cr["statut"] == "termine"
    assert fin["statut"] != "BLOCKED"


def test_la_relance_du_verdict_parle_au_modele_qui_a_fait_la_revue(store, tmp_path):
    """2026-12-24 : Inkling refusé faute de place, Bonsai a fait la revue, puis « donne ton verdict » repartait vers
    Inkling. Refusée à son tour, la relance faisait jeter une revue complète et en recommencer une (12 min)."""
    revue = "Revue complète, rien à signaler.\n" * 40 + "\n## Findings\nAucun.\n\n## Notes\n- ok"
    ex = FauxExecuteur({"CODE_REVIEW": [
        ResultatRole(statut="termine", sortie=revue, mission_id="m-rev", modele="bonsai", modele_demande="bonsai"), PASS]})
    t = _travail(store, tmp_path)
    fin = asyncio.run(_orch(store, ex).derouler(t["id"]))
    assert fin["statut"] == "COMPLETED"
    premiere, relance = [d for d in ex.appels if d.role.id == "CODE_REVIEW"][:2]
    assert relance.prompt.startswith(Orchestrateur.RELANCE_VERDICT[:30])
    assert (premiere.modele, relance.modele) == ("", "bonsai")


def test_un_role_sans_place_d_execution_est_relance_une_fois(store, tmp_path):
    """Banc du 2026-11-07 : un rôle arrêté gardait la seule place d'exécution ; les deux rôles suivants attendaient 20 min
    chacun et échouaient avec une erreur vide (« [CODE_REVIEW] Site vitrine… : »)."""
    t = _travail(store, tmp_path)
    sans_place = ResultatRole(statut="erreur", mission_id="m0",
                              erreur="[CODE_REVIEW] x : pas obtenu de place en 1200 s (limite 1)")
    ex = FauxExecuteur({"CODE_REVIEW": [sans_place, PASS]})
    asyncio.run(_orch(store, ex).derouler(t["id"]))
    assert ex.roles().count("CODE_REVIEW") == 2
    (cr,) = [e for e in store.executions(t["id"]) if e["role"] == "CODE_REVIEW"]
    assert cr["statut"] == "termine" and cr["verdict"] == "PASS"
