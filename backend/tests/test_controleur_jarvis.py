"""Le Contrôleur Jarvis : dispatch, parallélisme par étages, reprise, annulation, vérificateur sans conclusions."""
from __future__ import annotations

import asyncio

import pytest

from backend.factory.orchestrateur import ResultatRole
from backend.jarvis.controleur import Controleur, ErreurTache


@pytest.fixture(autouse=True)
def _etat_isole(tmp_path, monkeypatch):
    monkeypatch.setenv("HERMES_OS_STATE_DIR", str(tmp_path))
    from backend.core import etat

    monkeypatch.setattr(etat, "racine", lambda: tmp_path)

    async def rien(*_a, **_k):
        return None

    monkeypatch.setattr("backend.factory.service.fermer_sessions", rien)


class Executeur:
    def __init__(self, reponse=None):
        self.demandes: list = []
        self.actifs = 0
        self.pic = 0
        self.reponse = reponse or (lambda d: ResultatRole(statut="termine", sortie=_constat(d.travail_id)))
        self.annulees: list = []

    async def executer(self, d):
        self.demandes.append(d)
        self.actifs += 1
        self.pic = max(self.pic, self.actifs)
        await asyncio.sleep(0)
        self.actifs -= 1
        r = self.reponse(d)
        r.mission_id = "m" + str(len(self.demandes))
        return r

    async def annuler(self, mission_id):
        self.annulees.append(mission_id)


def _constat(cle: str) -> str:
    return f"Lu.\n\n## Constats\n- fait {cle} | a.py:1\n"


def _derouler(c: Controleur, t) -> None:
    async def scenario():
        c.lancer(t)
        await c._tache_async

    asyncio.run(scenario())


def test_une_analyse_passe_par_trois_etages_en_parallele_puis_en_serie():
    ex = Executeur()
    c = Controleur(ex)
    t = c.creer("analyse_projet", "o", workspace="/w", projet_id="p")

    _derouler(c, t)

    assert t.statut == "terminee", [e.erreur for e in t.etapes]
    assert ex.pic == 3
    assert [d.role.id for d in ex.demandes][-2:] == ["JARVIS_VERIFICATEUR", "JARVIS_SYNTHETISEUR"]
    assert all(d.modele == "lfm3-1.7b-agents" and d.delai_s == 900 for d in ex.demandes)


def test_le_verificateur_recoit_les_affirmations_pas_les_conclusions():
    """D11 : sans cela il valide ce qu'on lui montre."""
    ex = Executeur()
    c = Controleur(ex)
    _derouler(c, c.creer("analyse_projet", "o", workspace="/w", projet_id="p"))
    prompt = next(d.prompt for d in ex.demandes if d.role.id == "JARVIS_VERIFICATEUR")
    assert "Affirmations à vérifier" in prompt and "a.py:1" in prompt
    assert "Constats\n" not in prompt.split("# Ta tâche")[1].split("## Affirmations")[0]


def test_la_synthese_ne_lit_que_les_verdicts_quand_il_y_en_a():
    """2026-11-06 : `LLAMA_HIP=1`, jugé faux, restait à côté de sa correction et finissait dans la recommandation."""
    def reponse(d):
        if d.role.id == "JARVIS_VERIFICATEUR":
            return ResultatRole(statut="termine", sortie="## Constats\n- FAUX : c'est GGML_HIP | https://exemple.org\n")
        if d.role.id == "JARVIS_SYNTHETISEUR":
            return ResultatRole(statut="termine", sortie="Résultat.")
        return ResultatRole(statut="termine", sortie="## Constats\n- compile avec LLAMA_HIP=1 | https://exemple.org\n")

    ex = Executeur(reponse)
    c = Controleur(ex)
    _derouler(c, c.creer("analyse_projet", "o", workspace="/w", projet_id="p"))
    prompt = next(d.prompt for d in ex.demandes if d.role.id == "JARVIS_SYNTHETISEUR")
    assert "FAUX : c'est GGML_HIP" in prompt and "LLAMA_HIP" not in prompt


def test_un_verdict_qui_redit_une_affirmation_n_est_pas_pris_pour_un_doublon():
    """Le premier énoncé l'emportait : l'affirmation brute chassait son propre verdict de la synthèse."""
    def reponse(d):
        if d.role.id == "JARVIS_VERIFICATEUR":
            return ResultatRole(statut="termine", sortie="## Constats\n- VRAI : le pilote ROCm v7 est requis sur Linux | u\n")
        if d.role.id == "JARVIS_SYNTHETISEUR":
            return ResultatRole(statut="termine", sortie="Résultat.")
        return ResultatRole(statut="termine", sortie="## Constats\n- le pilote ROCm v7 est requis sur Linux | u\n")

    ex = Executeur(reponse)
    c = Controleur(ex)
    _derouler(c, c.creer("analyse_projet", "o", workspace="/w", projet_id="p"))
    assert "- VRAI : le pilote" in next(d.prompt for d in ex.demandes if d.role.id == "JARVIS_SYNTHETISEUR")


def test_un_role_qui_echoue_deux_fois_rend_la_tache_partielle_jamais_reussie():
    """D12 : une reprise, puis la synthèse dit ce qui manque."""
    def reponse(d):
        if "dependances" in d.travail_id:
            return ResultatRole(statut="erreur", erreur="échec simulé")
        return ResultatRole(statut="termine", sortie=_constat(d.travail_id))

    ex = Executeur(reponse)
    c = Controleur(ex)
    t = c.creer("analyse_projet", "o", workspace="/w", projet_id="p")
    _derouler(c, t)

    assert t.statut == "partielle"
    assert sum("dependances" in d.travail_id for d in ex.demandes) == 2
    assert "dépendances" in t.synthese


def test_une_reponse_sans_constat_n_est_pas_une_etape_faite():
    """« Ne jamais croire un succès sur parole » : `termine` sans matière reste un échec."""
    ex = Executeur(lambda d: ResultatRole(statut="termine", sortie="Tout va bien."))
    c = Controleur(ex)
    t = c.creer("analyse_projet", "o", workspace="/w", projet_id="p")
    _derouler(c, t)
    assert all(e.statut == "echouee" for e in t.etapes if e.role != "JARVIS_SYNTHETISEUR")
    assert t.statut in ("partielle", "echouee")


def test_une_seconde_tache_attend_son_tour():
    ex = Executeur()
    c = Controleur(ex)
    t1 = c.creer("recherche", "a")
    t2 = c.creer("recherche", "b")

    async def scenario():
        c.lancer(t1)
        c.lancer(t2)
        assert t2.statut == "attente" and c.en_vie() is t1
        await c._tache_async
        await c._tache_async

    asyncio.run(scenario())
    assert t1.statut == t2.statut == "terminee"


def test_annuler_arrete_les_runs_et_ne_laisse_rien_en_cours():
    class Lent(Executeur):
        async def executer(self, d):
            self.demandes.append(d)
            await asyncio.sleep(60)

    ex = Lent()
    c = Controleur(ex)
    t = c.creer("recherche", "a")

    async def scenario():
        c.lancer(t)
        await asyncio.sleep(0.01)
        assert await c.annuler(t.id)
        await asyncio.gather(c._tache_async, return_exceptions=True)

    asyncio.run(scenario())
    assert t.statut == "annulee" and c.en_vie() is None
    assert all(e.statut == "annulee" for e in t.etapes)


def test_une_consigne_vaut_pour_les_etapes_suivantes():
    ex = Executeur()
    c = Controleur(ex)
    t = c.creer("recherche", "a")
    t.consignes.append("Regarde aussi les prix.")
    _derouler(c, t)
    assert "Regarde aussi les prix." in ex.demandes[-1].prompt


def test_une_analyse_sans_projet_est_refusee():
    with pytest.raises(ErreurTache):
        Controleur(Executeur()).creer("analyse_projet", "o")


def test_une_recette_inconnue_est_refusee():
    with pytest.raises(ErreurTache):
        Controleur(Executeur()).creer("effacer_tout", "o")


def test_une_fin_ne_s_annonce_qu_une_fois():
    """D17 : le point à la réouverture, pas à chaque ouverture."""
    c = Controleur(Executeur())
    t = c.creer("recherche", "a")
    _derouler(c, t)
    assert "terminée" in c.a_annoncer()
    assert c.a_annoncer() == ""


def test_ce_qui_tournait_avant_un_redemarrage_n_est_pas_dit_en_cours():
    c = Controleur(Executeur())
    t = c.creer("recherche", "a")
    t.statut = "en_cours"
    c._ecrire(t)

    relu = Controleur(Executeur()).tache(t.id)
    assert relu.statut == "echouee"


def test_tous_les_roles_des_recettes_sont_en_lecture_seule_et_sans_terminal():
    """D9 : un outil absent de la requête ne dépend d'aucun crochet, `politique_du_role` étant fail-open."""
    from backend.factory.roles import registre
    from backend.jarvis.reglages import recettes

    for recette in recettes().values():
        for etage in recette["etages"]:
            for etape in etage:
                role = registre().role(etape["role"])
                assert not role.ecrit
                assert "write_file" in role.outils_refuses
                assert {"terminal", "code_execution"} <= set(role.toolsets_desactives)


def test_la_portee_de_session_declenche_la_politique_du_role():
    """Sans le préfixe attendu, `_outils_refuses` ne rend rien : le rôle écrirait."""
    from backend.ral.adapters.sessions_de_mission import _outils_refuses

    assert "write_file" in _outils_refuses("travail:jrv_1-structure-0:JARVIS_ANALYSTE")


def test_annuler_un_role_arrete_sa_mission_et_sa_session(monkeypatch):
    """`asyncio.wait` n'annule pas ce qu'il attend : la mission survivait à l'annulation, slot occupé."""
    from types import SimpleNamespace

    from backend.factory import execution
    from backend.mission import routes as mission_routes

    pauses, interruptions, annulees = [], [], []

    async def start_mission(mid, detache=False):
        await asyncio.sleep(60)

    async def pause_mission(mid):
        pauses.append(mid)

    async def interrompre(travail_id):
        interruptions.append(travail_id)
        return 1

    async def cancel_mission(mid):
        annulees.append(mid)

    monkeypatch.setattr(mission_routes, "start_mission", start_mission)
    monkeypatch.setattr(mission_routes, "pause_mission", pause_mission)
    monkeypatch.setattr(mission_routes, "cancel_mission", cancel_mission)
    monkeypatch.setattr(execution, "_interrompre_les_sessions", interrompre)
    d = SimpleNamespace(role=SimpleNamespace(ecrit=False, id="JARVIS_ANALYSTE"), travail_id="jrv-code-0", workspace="/w",
                        taches=[], par_tache=False)

    async def scenario():
        t = asyncio.ensure_future(execution.ExecuteurParMission()._lancer_sous_surveillance(d, "m1", 900))
        await asyncio.sleep(0.01)
        t.cancel()
        await asyncio.gather(t, return_exceptions=True)

    asyncio.run(scenario())
    assert pauses == ["m1"] and interruptions == ["jrv-code-0"] and annulees == ["m1"]


def test_une_seconde_annulation_ne_laisse_pas_la_mission_vivante(monkeypatch):
    """2026-11-05 : `Controleur.annuler` annule l'étape puis la tâche. La seconde annulation tombait pendant l'arrêt, avant
    `cancel_mission` : tâche déclarée annulée, agents relancés, et l'oreille de Jarvis à 1,8 s au lieu de 0,4 s."""
    from types import SimpleNamespace

    from backend.factory import execution
    from backend.mission import routes as mission_routes

    annulees = []

    async def start_mission(mid, detache=False):
        await asyncio.sleep(60)

    async def pause_mission(mid):
        await asyncio.sleep(0.02)

    async def interrompre(travail_id):
        return 1

    async def cancel_mission(mid):
        annulees.append(mid)

    monkeypatch.setattr(mission_routes, "start_mission", start_mission)
    monkeypatch.setattr(mission_routes, "pause_mission", pause_mission)
    monkeypatch.setattr(mission_routes, "cancel_mission", cancel_mission)
    monkeypatch.setattr(execution, "_interrompre_les_sessions", interrompre)
    d = SimpleNamespace(role=SimpleNamespace(ecrit=False, id="JARVIS_ANALYSTE"), travail_id="jrv-code-0", workspace="/w",
                        taches=[], par_tache=False)

    async def scenario():
        t = asyncio.ensure_future(execution.ExecuteurParMission()._lancer_sous_surveillance(d, "m1", 900))
        await asyncio.sleep(0.01)
        t.cancel()
        await asyncio.sleep(0.005)
        t.cancel()
        await asyncio.gather(t, return_exceptions=True)
        await asyncio.sleep(0.05)

    asyncio.run(scenario())
    assert annulees == ["m1"]


def test_un_sous_agent_n_a_pas_de_repli_sans_sa_politique():
    """Le mode jetable ne porte ni crochet ni outils refusés : un rôle de lecture y écrirait."""
    from backend.execution.reglages_executeur import _harnais_obligatoire

    assert _harnais_obligatoire("jrv_1-code-0:JARVIS_ANALYSTE")
    assert not _harnais_obligatoire("t1:CODE_REVIEW") and not _harnais_obligatoire("")


def test_une_mission_sans_tache_vivante_ne_reste_pas_affichee_en_cours(monkeypatch):
    """Redémarrage ou refus d'Aegis : elle restait `running` ou `ready` sans personne pour la lire."""
    from types import SimpleNamespace

    from backend.mission import routes as mission_routes

    annulees = []

    async def cancel_mission(mid):
        annulees.append(mid)

    def mission(mid, role, statut):
        return SimpleNamespace(mission_id=mid, metadata={"factory_role": role}, status=statut)

    registre = {"a": mission("a", "JARVIS_ANALYSTE", "running"), "b": mission("b", "JARVIS_CHERCHEUR", "ready"),
                "c": mission("c", "JARVIS_ANALYSTE", "failed"), "d": mission("d", "FACTORY_BUILDER", "running")}
    monkeypatch.setattr(mission_routes, "_missions", registre)
    monkeypatch.setattr(mission_routes, "cancel_mission", cancel_mission)
    c = Controleur(Executeur())

    assert asyncio.run(c.balayer_orphelines()) == 2
    assert sorted(annulees) == ["a", "b"]

    annulees.clear()
    c._active = "jrv_1"
    assert asyncio.run(c.balayer_orphelines()) == 0 and not annulees


def test_la_reprise_dit_ce_qui_manquait():
    """Sans cela, une réponse sans section `## Constats` se rejoue à l'identique."""
    ex = Executeur(lambda d: ResultatRole(statut="termine", sortie="Bon travail, sans la section."))
    c = Controleur(ex)
    _derouler(c, c.creer("recherche", "o"))
    premier, second = [d.prompt for d in ex.demandes if d.travail_id.endswith("sources-0")], \
        [d.prompt for d in ex.demandes if d.travail_id.endswith("sources-1")]
    assert "précédente" not in premier[0] and "précédente" in second[0]
