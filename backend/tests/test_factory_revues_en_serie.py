"""Les revues ne se disputent pas la carte, et un modèle imposé ne se change pas en coulisse.

Travail fact_725123fcb182, 2026-10-22 : quatre revues lancées ensemble, trois
modèles, une seule place GPU. La revue de code, réservée à gpt-oss-20b, a été
reprise sur qwen3.8-27b-iq3s (`local_fallback_for` cherche « un vrai autre
modèle » à chaque reprise) et a tenu la carte 20 min ; les trois autres ont
expiré (« n'a pas obtenu de place en 1200 s ») et le travail s'est bloqué sur
`verdict_invalide`.
"""
from __future__ import annotations

import asyncio
from types import SimpleNamespace

from backend.factory.orchestrateur import ResultatRole
from backend.tests.test_software_factory import (  # noqa: F401  (fixture)
    FauxExecuteur, PASS, _orch, _travail, store,
)


class _Mesureur(FauxExecuteur):
    def __init__(self):
        super().__init__()
        self.en_vol = 0
        self.pic = 0

    async def executer(self, d):
        if not d.role.revue:
            return await super().executer(d)
        self.appels.append(d)
        self.en_vol += 1
        self.pic = max(self.pic, self.en_vol)
        await asyncio.sleep(0.01)  # laisse les autres revues démarrer, si elles le peuvent
        self.en_vol -= 1
        return ResultatRole(statut="termine", sortie=PASS, mission_id="m", modele="faux")


def test_les_revues_d_un_cycle_s_executent_une_a_la_fois(store, tmp_path):
    ex = _Mesureur()
    t = _travail(store, tmp_path)
    fin = asyncio.run(_orch(store, ex).derouler(t["id"]))
    revues = [d.role.id for d in ex.appels if d.role.revue]
    assert len(revues) >= 2, f"il faut plusieurs revues pour que le test prouve quelque chose : {fin['statut']} {ex.roles()}"
    assert ex.pic == 1


def test_une_reprise_ne_change_pas_le_modele_impose_a_un_role_factory(monkeypatch):
    from backend.core.bootstrap import service_registry
    from backend.mission import routes

    mission = SimpleNamespace(metadata={"factory_role": "CODE_REVIEW", "routage": {"modele": "gpt-oss-20b-128k"}})
    monkeypatch.setattr(routes, "get_mission_by_id", lambda mid: mission)

    class _Conteneur:
        def get(self, cle):
            return SimpleNamespace(scoped=lambda _s: None) if cle == "event_dispatcher" else None

    executeur = service_registry._make_task_executor(_Conteneur())
    reprise = SimpleNamespace(task_id="t", mission_id="m", title="[CODE_REVIEW] x", task_type="code_analysis", retries=1)
    assert executeur._model_for(reprise) == "gpt-oss-20b-128k"
    assert executeur._local_fallback_for(reprise) is None
    assert executeur._runtime_for(reprise) == "hermes-agent"


def test_un_specifieur_qui_pose_une_question_a_une_seconde_chance(store, tmp_path):
    """Rejeu fact_899221a86c3d, 2026-10-22 : gpt-oss-20b a répondu « Quelle est la cible principale
    de votre site ? » (224 caractères, aucun critère) et le travail s'est bloqué net. Une question
    ne reçoit jamais de réponse : on rejoue une fois, et on s'arrête si la deuxième l'est aussi."""
    from backend.tests.test_software_factory import SPEC_COMPLETE

    question = "Quelle est la cible principale de votre site vitrine ?"
    ex = FauxExecuteur({"SPEC_WRITER": [question, SPEC_COMPLETE]})
    t = _travail(store, tmp_path)
    fin = asyncio.run(_orch(store, ex).derouler(t["id"]))
    assert ex.roles().count("SPEC_WRITER") == 2
    assert fin["statut"] == "COMPLETED", fin

    ex2 = FauxExecuteur({"SPEC_WRITER": [question, question]})
    t2 = _travail(store, tmp_path)
    fin2 = asyncio.run(_orch(store, ex2).derouler(t2["id"]))
    assert ex2.roles().count("SPEC_WRITER") == 2
    assert fin2["statut"] == "BLOCKED"


def test_une_revue_sans_verdict_lisible_est_rejouee_une_fois(store, tmp_path, monkeypatch):
    """Rejeu fact_5fc1b42e3c38 (2026-10-22) : CODE_REVIEW (gpt-oss-20b) a rendu « custom didn't answer after 3 attempts »
    — une panne du fournisseur, pas un verdict. Une seconde chance, jamais une troisième."""
    # Ce test mesure ce blocage-là, pas H2 : les deux stratégies d'avant BLOCKED sont coupées ici
    # (test_les_reprises_sont_bornees_a_deux et test_factory_h2_strategies couvrent H2).
    monkeypatch.setattr("backend.factory.strategies.ESSAIS_MAX", 0)
    # Ni l'autre relecteur (test_factory_blocages_2026_12_26) : ici, le catalogue n'a pas de repli.
    monkeypatch.setattr("backend.factory.modeles.repli_ressource", lambda tag, essayes=(): None)
    panne = "custom didn't answer after 3 attempts — it looks temporarily unavailable."
    ex = FauxExecuteur({"CODE_REVIEW": [panne, PASS]})
    t = _travail(store, tmp_path)
    fin = asyncio.run(_orch(store, ex).derouler(t["id"]))
    assert ex.roles().count("CODE_REVIEW") == 2
    assert fin["statut"] == "COMPLETED", fin

    ex2 = FauxExecuteur({"CODE_REVIEW": [panne, panne]})
    t2 = _travail(store, tmp_path)
    fin2 = asyncio.run(_orch(store, ex2).derouler(t2["id"]))
    assert ex2.roles().count("CODE_REVIEW") == 2
    assert fin2["statut"] == "BLOCKED"


def test_debloquer_apres_verdict_invalide_ne_rejoue_pas_les_verdicts_acquis(store, tmp_path, monkeypatch):
    """Rejeu fact_5fc1b42e3c38 (2026-10-22) : trois revues sans verdict, deux PASS. Débloquer relançait les
    cinq ; seules celles qui n'ont pas rendu d'avis doivent repartir — le workspace n'a pas bougé."""
    # Ce test mesure ce blocage-là, pas H2 : les deux stratégies d'avant BLOCKED sont coupées ici
    # (test_les_reprises_sont_bornees_a_deux et test_factory_h2_strategies couvrent H2).
    monkeypatch.setattr("backend.factory.strategies.ESSAIS_MAX", 0)
    # Ni l'autre relecteur (test_factory_blocages_2026_12_26) : ici, le catalogue n'a pas de repli.
    monkeypatch.setattr("backend.factory.modeles.repli_ressource", lambda tag, essayes=(): None)
    panne = "custom didn't answer after 3 attempts — it looks temporarily unavailable."
    ex = FauxExecuteur({"CODE_REVIEW": [panne, panne, PASS]})
    orch = _orch(store, ex)
    t = _travail(store, tmp_path)
    bloque = asyncio.run(orch.derouler(t["id"]))
    assert bloque["statut"] == "BLOCKED", bloque
    avant = [r for r in ex.roles() if r.endswith("_REVIEW")]
    autres = [r for r in avant if r != "CODE_REVIEW"]
    assert autres, "il faut au moins une autre revue pour que le test prouve quelque chose"

    orch.debloquer(t["id"])
    fin = asyncio.run(orch.derouler(t["id"]))
    apres = [r for r in ex.roles() if r.endswith("_REVIEW")][len(avant):]
    assert apres == ["CODE_REVIEW"], apres
    assert fin["statut"] == "COMPLETED", fin


def test_le_budget_du_prompt_suit_la_fenetre_chargee_et_le_socle():
    """Rejeu fact_5fc1b42e3c38 : le prompt était borné à 40 % d'un plafond de profil de 65 536, sans rien savoir de
    ce que l'agent ajoute (31 825 caractères d'instructions, 41 957 de schémas). Le budget se calcule contre la
    fenêtre réellement chargée, socle retiré, sans jamais passer sous l'ancienne fraction ni au-delà du plafond."""
    from backend.factory.contexte import PROMPT_MAX_JETONS, budget_du_prompt

    assert budget_du_prompt(65536, None, 0) == 26214, "sans mesure : le budget historique"
    assert budget_du_prompt(65536, 131072, 17400) == min(int(131072 * 0.6) - 17400, PROMPT_MAX_JETONS)
    assert budget_du_prompt(65536, 65536, 17400) == 26214, "une fenêtre de 64k ne dépasse jamais le budget historique"
    assert budget_du_prompt(65536, 1_000_000, 100) == PROMPT_MAX_JETONS


def test_un_prompt_qui_ne_tient_pas_passe_sur_la_variante_a_fenetre_double(store, tmp_path, monkeypatch):
    """Le constructeur sur un 64k dont socle + prompt dépassent 60 % de la fenêtre est servi par la variante 128k du
    même modèle, et la bascule est publiée — jamais un échange silencieux."""
    from backend.factory import modeles, orchestrateur, socle

    # 2026-11-27 : les deux 27B qui formaient la seule paire réelle sont retirés du disque, et la table est vide ; le
    # mécanisme reste, éprouvé ici sur une paire posée par le test.
    monkeypatch.setattr(modeles, "VARIANTE_LONGUE", {"modele-64k": "modele-128k"})
    monkeypatch.setattr(modeles, "modele_du_role", lambda role: "modele-64k")
    monkeypatch.setattr(modeles, "fenetre_du_modele", lambda tag: {"modele-64k": 65536, "modele-128k": 131072}.get(tag))
    monkeypatch.setattr(socle, "socle_du_role", lambda toolsets: {"jetons": 40_000, "mesure": True})
    vus = []
    monkeypatch.setattr(orchestrateur, "publier", lambda kind, data: vus.append((kind, data)))
    ex = FauxExecuteur()
    t = _travail(store, tmp_path)
    asyncio.run(_orch(store, ex).derouler(t["id"]))
    builder = [d for d in ex.appels if d.role.id == "FACTORY_BUILDER"]
    assert builder and builder[0].modele == "modele-128k"
    assert any(k == "bascule_fenetre" and d["role"] == "FACTORY_BUILDER" for k, d in vus)


def test_une_panne_d_inference_est_typee_et_non_prise_pour_un_avis():
    """Rejeu fact_5fc1b42e3c38 : trois revues « INVALIDE » qui se lisaient pareil — un fournisseur muet, deux fenêtres
    débordées habillées en « compression paused »."""
    from backend.factory import revues

    assert revues.classer_panne("custom didn't answer after 3 attempts — Provider said: ...")[0] == "panne_fournisseur"
    assert revues.classer_panne("Context compression is temporarily paused after a recent failed attempt.")[0] == "fenetre_depassee"
    assert revues.classer_panne("request (68013 tokens) exceeds the available context size (65536 tokens)")[0] == "fenetre_depassee"
    assert revues.classer_panne("VERDICT: PASS")[0] == ""
    v = revues.lire_verdict("Context compression is temporarily paused after a recent failed attempt.")
    assert v.verdict == "INVALIDE" and v.raison.startswith("fenetre_depassee")


def test_apres_un_depassement_de_fenetre_la_revue_repart_allegee(store, tmp_path):
    """Le second essai d'une revue dont la fenêtre a débordé ne reçoit plus le facultatif lourd (diff, images, rendu)."""
    depasse = "request (68013 tokens) exceeds the available context size (65536 tokens)"
    ex = FauxExecuteur({"CODE_REVIEW": [depasse, PASS]})
    t = _travail(store, tmp_path)
    fin = asyncio.run(_orch(store, ex).derouler(t["id"]))
    essais = [d for d in ex.appels if d.role.id == "CODE_REVIEW"]
    assert len(essais) == 2 and fin["statut"] == "COMPLETED", fin
    assert "## Diff" in essais[0].prompt and "## Diff" not in essais[1].prompt


def test_les_fichiers_semes_par_l_agent_ne_comptent_pas_comme_des_changements():
    from backend.factory.porte_qualite import chemins_modifies

    v = {"created": ["index.html", ".hermes/rendu/a.png", "__pycache__/x.pyc", "hermes-verify-1.py", "src/components/Nav.tsx"]}
    assert chemins_modifies(v) == ["index.html", "src/components/Nav.tsx"]


def test_une_revue_d_interface_se_declenche_sur_un_dossier_components_a_la_racine():
    from backend.factory import revues

    # B1 du 2026-11-14 : UX_REVIEW est fondue dans UI_REVIEW, qui porte aussi les motifs de parcours.
    app = {a.role: a.requis for a in revues.applicabilite(["components/Nav.tsx", "src/routes/notes.ts"], ["UI_REVIEW"])}
    assert app == {"UI_REVIEW": True}


def test_un_travail_interrompu_par_un_redemarrage_est_repris_seul_deux_fois_au_plus(store, tmp_path, monkeypatch):
    """Rejeu fact_5fc1b42e3c38 (2026-10-22) : un redéploiement du backend laissait le travail bloqué `interrompu` jusqu'au
    retour de l'opérateur. Repris seul quand le propriétaire est prouvé mort, jamais en boucle, jamais s'il est vieux."""
    import time

    from backend.factory import service
    from backend.factory.etats import Etat

    orch = _orch(store, FauxExecuteur())
    monkeypatch.setattr(service, "orchestrateur", lambda: orch)
    lances = []
    monkeypatch.setattr(service, "lancer", lambda tid: lances.append(tid) or True)

    def interrompre(tid):
        t = store.lire(tid)
        store.transitionner(tid, Etat.BLOCKED, raison="interrompu", detail="arrêt", cle=f"i:{time.time()}:{t['version']}")

    t = _travail(store, tmp_path)
    interrompre(t["id"])
    assert service.reprendre_apres_redemarrage([t["id"]]) == [t["id"]] and lances == [t["id"]]
    assert store.lire(t["id"])["statut"] != "BLOCKED"

    interrompre(t["id"])  # deuxième interruption : encore reprise
    assert service.reprendre_apres_redemarrage([t["id"]]) == [t["id"]]
    interrompre(t["id"])  # troisième : boucle de plantages, l'opérateur tranche
    assert service.reprendre_apres_redemarrage([t["id"]]) == [] and store.lire(t["id"])["statut"] == "BLOCKED"

    vieux = _travail(store, tmp_path)
    interrompre(vieux["id"])
    assert service.reprendre_apres_redemarrage([vieux["id"]], maintenant=time.time() + 13 * 3600) == []


def test_le_diff_de_suivi_ne_porte_que_la_reparation_et_les_petits_fichiers_d_abord(tmp_path, monkeypatch):
    """Rejeu fact_5fc1b42e3c38 : 39 708 caractères relus à chaque cycle par un relecteur qui avait déjà jugé le reste."""
    from backend.checkpoints import checkpoint as cp
    from backend.factory import changements

    monkeypatch.setattr(cp, "contenu_avant", lambda point, chemin: "")
    (tmp_path / "gros.css").write_text("a{}\n" * 5000)
    (tmp_path / "petit.js").write_text("let x = 1\n")
    (tmp_path / "autre.html").write_text("<p>x</p>\n")
    ch = {"created": ["gros.css", "petit.js", "autre.html"], "modified": [], "deleted": []}
    complet = changements.diff_unifie("cp1", str(tmp_path), ch)
    assert complet.index("petit.js") < complet.index("gros.css")
    suivi = changements.diff_unifie("cp1", str(tmp_path), ch, seulement={"petit.js"})
    assert "petit.js" in suivi and "gros.css" not in suivi and "autre.html" not in suivi


def test_un_pass_sans_diff_ni_lecture_est_rejoue_une_fois(store, tmp_path, monkeypatch):
    """Rejeu fact_5fc1b42e3c38 : une revue d'interface avait rendu son verdict sans ouvrir la page (0 appel). Un PASS dont
    le prompt ne portait pas le diff et qui n'a rien lu ne repose sur rien."""
    from backend.factory import activite, orchestrateur

    monkeypatch.setattr(activite, "de_la_mission", lambda mid: {"appels": 0, "echecs": 0, "lectures": 0, "outils": {}})
    ex = FauxExecuteur()
    t = _travail(store, tmp_path)
    orch = _orch(store, ex, diff=lambda *a: "")  # aucun diff dans le prompt des revues
    asyncio.run(orch.derouler(t["id"]))
    revues = [d.role.id for d in ex.appels if d.role.revue]
    assert any(revues.count(r) == 2 for r in set(revues)), revues
    assert orchestrateur.Orchestrateur._pass_sans_preuve({"contexte": {"activite": {"lectures": 0}, "inclus": ["diff"]}}) is False
    assert orchestrateur.Orchestrateur._pass_sans_preuve({"contexte": {"activite": {"lectures": 0}, "inclus": []}}) is True
    assert orchestrateur.Orchestrateur._pass_sans_preuve({"contexte": {"activite": {}, "inclus": []}}) is False


def test_deux_cycles_aux_memes_findings_arretent_le_travail_sur_stagnation(store, tmp_path, monkeypatch):
    """Une réparation qui ne traite pas les findings, rejouée jusqu'à épuisement des reprises, brûle une nuit de GPU pour
    la même erreur. Deux findings identiques ou plus, les trois quarts du cycle : l'opérateur tranche."""
    # Ce test mesure ce blocage-là, pas H2 : les deux stratégies d'avant BLOCKED sont coupées ici
    # (test_les_reprises_sont_bornees_a_deux et test_factory_h2_strategies couvrent H2).
    monkeypatch.setattr("backend.factory.strategies.ESSAIS_MAX", 0)
    deux = ("VERDICT: CHANGES\n## Findings\n1. src/calc.py:3 — add ne gère pas les flottants\n"
            "2. src/calc.py:9 — division par zéro non gérée\n## Notes\n")
    ex = FauxExecuteur({"CODE_REVIEW": [deux]})
    t = _travail(store, tmp_path, max_reprises=5)
    fin = asyncio.run(_orch(store, ex).derouler(t["id"]))
    assert fin["statut"] == "BLOCKED" and fin["raison_blocage"] == "stagnation", fin
    assert ex.roles().count("FACTORY_BUILDER") + ex.roles().count("TARGETED_REPAIR") == 2, ex.roles()


def test_le_rapport_garde_les_remarques_non_bloquantes_et_le_cout_mesure(store, tmp_path):
    """Les « ## Notes » des revues étaient perdues à la clôture ; le rapport les conserve (suggestions) et chiffre ce que
    chaque rôle a coûté — appels, échecs, part de fenêtre — d'après le journal, jamais d'après le modèle."""
    from backend.factory import rapport

    notes = "VERDICT: PASS\n## Findings\nAucun.\n## Notes\n- le contraste du pied de page est limite\n- RAS\n- Aucune\n"
    ex = FauxExecuteur({"CODE_REVIEW": [notes]})
    t = _travail(store, tmp_path)
    asyncio.run(_orch(store, ex).derouler(t["id"]))
    r = rapport.construire(store, t["id"])
    assert r["suggestions"] == ["CODE_REVIEW : le contraste du pied de page est limite"]
    assert "CODE_REVIEW" in r["cout"]["par_role"] and r["cout"]["par_role"]["CODE_REVIEW"]["interventions"] == 1


def test_les_reproches_des_revues_passees_reviennent_au_constructeur_suivant(store, tmp_path):
    """Les fautes que les revues ont déjà relevées sur un projet étaient redécouvertes en revue, un cycle de GPU plus
    tard. Lues dans les interventions persistées (jamais résumées), répétées d'abord, du même projet seulement."""
    from backend.factory import memoire

    changes = ("VERDICT: CHANGES\n## Findings\n1. index.html:12 — images sans attribut alt\n"
               "2. styles.css:40 — contraste insuffisant du pied de page\n## Notes\n")
    for _ in range(2):
        ex = FauxExecuteur({"CODE_REVIEW": [changes, PASS]})
        asyncio.run(_orch(store, ex).derouler(_travail(store, tmp_path)["id"]))
    nouveau = _travail(store, tmp_path)
    reproches = memoire.reproches_recurrents(store, nouveau)
    assert any("images sans attribut alt" in r and "×2" in r for r in reproches), reproches
    autre = store.creer(titre="x", demande="y", projet_id="autre", workspace=str(tmp_path), criteres=[],
                        contraintes=[], max_reprises=1, proprietaire="moi")
    assert memoire.reproches_recurrents(store, autre) == []


def test_un_jalon_recoit_la_liste_mesuree_des_fichiers_deja_livres(tmp_path):
    """Un jalon ne recevait que les titres des jalons livrés : il refaisait ce qui existait. Les fichiers présents sont
    mesurés sur le disque au lancement, sans les dossiers de travail."""
    from backend.factory.jalons import fichiers_presents

    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "a.py").write_text("x")
    (tmp_path / "index.html").write_text("x")
    (tmp_path / ".git").mkdir()
    (tmp_path / ".git" / "HEAD").write_text("x")
    (tmp_path / "node_modules").mkdir()
    (tmp_path / "node_modules" / "m.js").write_text("x")
    assert fichiers_presents(str(tmp_path)) == ["index.html", "src/a.py"]
    assert fichiers_presents("/introuvable") == [] and fichiers_presents("") == []


def test_l_estimation_est_la_mediane_de_travaux_termines_et_vide_sans_historique(store, tmp_path):
    from backend.factory import rapport

    assert rapport.estimation(store) == {"travaux": 0, "projet_id": "",
                                         "parcours": {"court": {"travaux": 0}, "complet": {"travaux": 0}}}
    asyncio.run(_orch(store, FauxExecuteur()).derouler(_travail(store, tmp_path)["id"]))
    e = rapport.estimation(store, "p1")
    assert e["travaux"] == 1 and e["taux_reussite"] == 1.0 and e["cycles_median"] >= 1
    autre = rapport.estimation(store, "autre")
    assert autre["travaux"] == 0 and "duree_mediane_s" not in autre


def test_deux_pannes_du_site_du_28_octobre_sont_typees_et_ne_se_confondent_plus():
    """CODE_REVIEW du site : ~32 min perdues deux fois, lues toutes deux « aucune ligne VERDICT ». Un tour qui
    s'arrête sur une annonce et une boucle de répétition coupée par l'agent ne demandent pas la même reprise."""
    from backend.factory import revues

    coupure = ("⚠️ **Response Stopped — Repetition Detected**\n\nThe model fell into a repetition loop while "
               "writing this response")
    assert revues.classer_panne(coupure)[0] == "boucle_repetition"
    assert revues.lire_verdict(coupure).raison.startswith("boucle_repetition")
    annonce = "All 12 required images are present. Running the acceptance checks now."
    assert revues.classer_panne(annonce)[0] == ""
    assert revues.est_une_annonce(annonce)
    assert not revues.est_une_annonce("VERDICT: PASS\n\n## Findings\n\n## Notes\n- ok")
    assert not revues.est_une_annonce("")


def test_les_roles_visuels_interdisent_les_chiffres_inventes():
    """Le site du 2026-10-28 annonçait « 11 agents » et « 12 modèles » : un site qui cite des nombres du projet les lit
    dans le workspace ou les omet, et la revue en fait un finding."""
    from backend.factory import consignes

    for role in ("SPEC_WRITER", "FACTORY_BUILDER", "UI_REVIEW"):
        assert "inventé" in consignes.consigne(role, visuel=True), role
    assert "inventé" not in consignes.consigne("FACTORY_BUILDER", visuel=False)


def test_un_role_qui_depasse_son_delai_est_arrete_et_type(monkeypatch):
    """UI_REVIEW du site : 85 min et toujours en cours, rien ne bornait le temps d'un rôle. Le dépassement arrête la
    mission (pas de calcul fantôme sur la carte) et se lit comme une panne typée, pas comme un avis."""
    from backend.factory import execution, revues
    from backend.mission import routes as mission_routes

    arretees = []

    async def create_mission(_):
        return {"mission_id": "m1"}

    async def start_mission(_mid, detache=False):
        await asyncio.sleep(30)

    async def pause_mission(mid):
        arretees.append(mid)

    monkeypatch.setattr(mission_routes, "create_mission", create_mission)
    monkeypatch.setattr(mission_routes, "start_mission", start_mission)
    monkeypatch.setattr(mission_routes, "pause_mission", pause_mission)
    monkeypatch.setattr(execution, "DELAI_REVUE_S", 0.05)
    role = SimpleNamespace(id="UI_REVIEW", revue=True, type_tache="review")
    d = SimpleNamespace(titre="t", prompt="p", workspace="/tmp", projet_id="", modele="", role=role,
                        taches=[], portee_session="s", travail_id="fact_x")
    monkeypatch.setattr("backend.factory.modeles.modele_impose", lambda _r: "", raising=False)
    monkeypatch.setattr("backend.factory.modeles.modele_par_defaut", lambda _r: "", raising=False)
    res = asyncio.run(execution.ExecuteurParMission().executer(d))
    assert res.statut == "erreur" and arretees == ["m1"]
    assert revues.classer_panne(res.erreur)[0] == "delai_depasse"


def test_la_revue_de_securite_saute_le_texte_inerte_mais_jamais_le_code():
    """Un travail d'un `essai-fumee.txt` payait trois revues, douze minutes. Le texte seul n'a rien d'exécutable ;
    dès qu'un fichier de code ou de configuration est touché, la revue de sécurité redevient requise."""
    from backend.factory import revues

    def requis(chemins):
        return {a.role: a.requis for a in revues.applicabilite(chemins, ["CODE_REVIEW", "SECURITY_REVIEW"])}

    assert requis(["essai-fumee.txt", "docs/guide.md"]) == {"CODE_REVIEW": True, "SECURITY_REVIEW": False}
    assert requis(["essai.txt", "run.sh"])["SECURITY_REVIEW"] is True
    assert requis(["site/index.html"])["SECURITY_REVIEW"] is True
    assert requis([]) == {"CODE_REVIEW": False, "SECURITY_REVIEW": False}


def test_les_suggestions_d_approbation_se_gardent_et_bornent_leur_fenetre(monkeypatch):
    """`hermes approvals suggest` coûtait 25 s de CPU (90 jours) : la route dépassait les 30 s de
    `test_no_route_returns_5xx` sous charge. Fenêtre de 7 jours (4 s), résultat gardé 10 min."""
    from backend.services import outils_agent

    appels = []
    monkeypatch.setattr(outils_agent, "lancer",
                        lambda *a, **k: appels.append(a) or {"ok": True, "sortie": "x"})
    monkeypatch.setattr(outils_agent, "_cache_suggestions", {"le": 0.0, "valeur": None})
    outils_agent.suggestions_approbations()
    outils_agent.suggestions_approbations()
    assert len(appels) == 1 and appels[0][-2:] == ("--days", "7")


def test_des_criteres_en_tableau_sont_lus_comme_des_criteres():
    """Carnet (2026-10-28) : une spécification complète, ses critères en tableau « Comportement observable | Vérifié par »,
    refusée deux fois (« aucun critère d'acceptation ») : le travail bloqué par l'instrument, pas par le modèle."""
    from backend.factory import consignes

    spec = ("# Carnet\n\n## Contexte\nx\n\n## Critères d’acceptation  \n\n"
            "| Comportement observable | Vérifié par |\n|---|---|\n"
            "| Sans jeton → 401 | `curl /notes` |\n| Deux utilisateurs isolés | GET /notes |\n\n## Tests attendus\n- a\n")
    _, criteres = consignes.lire_specification(spec)
    assert len(criteres) == 2 and criteres[0].startswith("Sans jeton → 401") and "curl /notes" in criteres[0]
    # Les puces gardent la priorité d'écriture habituelle.
    _, puces = consignes.lire_specification("# T\n\n## Critères d'acceptation\n- un\n- deux\n")
    assert puces == ["un", "deux"]


def test_un_projet_logiciel_avec_un_front_html_n_est_pas_une_page_unique():
    """Carnet (2026-10-28) : « API FastAPI, SQLite, CLI, pytest… front HTML/CSS » traité comme une page : MISSION_PLANNING
    et TEST_DESIGNER « non applicables », une seule tâche pour 25 fichiers. Le site du 2026-10-22, lui, reste d'un tenant."""
    from backend.factory import consignes

    assert consignes.est_page_unique("Site de présentation", "créer un site vitrine premium avec les images du workspace")
    assert not consignes.est_page_unique(
        "Carnet", "backend FastAPI + SQLite, une CLI, tests pytest, front statique HTML/CSS")
    assert not consignes.est_page_unique("API", "une API REST avec une page html d'accueil")
