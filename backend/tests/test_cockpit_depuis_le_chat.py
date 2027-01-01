"""Le chat agit dans la Factory, l'Arsenal, les automatismes et le Studio (2026-12-24).

Ce que ces tests empêchent : une action du catalogue dont la route n'existe plus (elle répondrait 404 au milieu d'une
conversation), un identifiant qui sort de sa route, une suppression faite sans l'accord de l'opérateur, et un travail de 148 000
caractères versé dans la fenêtre du modèle.
"""
from __future__ import annotations

import json
import re

import pytest

from backend.mcp_server import cockpit


@pytest.fixture(scope="module")
def routes() -> set[tuple[str, str]]:
    from backend.amelioration.routes import router as amelioration
    from backend.api.routes.bridge import router as pont
    from backend.api.routes.security import router as securite
    from backend.applications.routes import router as applications
    from backend.automatismes.routes import router as automatismes
    from backend.benchmark_suite.echelle.routes import router as banc
    from backend.benchmark_suite.qualif.routes import router as qualif
    from backend.conversation.routes_travaux import router as a_cote
    from backend.factory.routes import router as factory
    from backend.installation.routes import router as installation
    from backend.progres.routes import router as progres
    from backend.model_intelligence.routes import router as modeles
    from backend.quotidien.routes import router as quotidien
    from backend.studio.routes import router as studio
    from backend.studio.routes_assistant import router as assistant

    trouvees = set()
    for r in (amelioration, pont, securite, applications, automatismes, banc, qualif, factory, modeles, studio, assistant, a_cote, installation, quotidien, progres):
        for route in r.routes:
            for m in getattr(route, "methods", None) or ():
                trouvees.add((m, re.sub(r"\{[^}]*\}", "{}", route.path)))
    return trouvees


def test_chaque_action_du_catalogue_a_une_vraie_route(routes):
    chemins = {(m, c) for m, c in routes}
    for a in cockpit.CATALOGUE:
        if a.chemin == "/stockage":
            continue  # montée par son propre module, vérifiée par test_stockage
        voulu = re.sub(r"\{[^}]*\}", "{}", a.chemin)
        # Un geste fixe (« /lancer ») passe par la route paramétrée des routines.
        variantes = {voulu, re.sub(r"/(lancer|suspendre|reprendre|approuver)$", "/{}", voulu)}
        assert any((a.methode, c) in chemins or any(m == a.methode and x.endswith(c) for m, x in chemins)
                   for c in variantes), f"{a.nom} → {a.methode} {a.chemin}"


def test_ce_qui_detruit_ou_publie_demande_toujours_un_accord():
    sensibles = {"factory.valider_plan", "factory.reprendre", "factory.programmer", "amelioration.installer", "amelioration.annuler", "factory.annuler", "factory.fusionner", "automatismes.supprimer", "routines.approuver",
                 "fichiers.lire", "fichiers.ecrire", "chat.repeter", "chat.retenir", "agenda.annuler", "mails.nettoyer", "mails.regler", "mails.desabonner"}
    assert {a.nom for a in cockpit.CATALOGUE if a.risque == cockpit.ACCORD} == sensibles
    for a in cockpit.CATALOGUE:
        assert a.methode != "GET" or a.risque == cockpit.LECTURE
        assert a.methode == "GET" or a.risque != cockpit.LECTURE or a.nom in ("arsenal.conseiller", "automatismes.essayer", "mails.demander", "mails.rendez_vous", "applications.regarder")


@pytest.mark.parametrize("params", [{"travail": "../roles"}, {"travail": ".."}, {"travail": "a/b"}])
def test_un_identifiant_ne_sort_pas_de_sa_route(params):
    with pytest.raises(cockpit.ActionRefusee):
        cockpit._preparer("factory.voir", params)


def test_ce_qui_manque_se_dit_avec_ce_qui_existe():
    with pytest.raises(cockpit.ActionRefusee, match="factory.creer"):
        cockpit._preparer("factory.inventee", {})
    with pytest.raises(cockpit.ActionRefusee, match="il manque travail"):
        cockpit._preparer("factory.pause", {})
    with pytest.raises(cockpit.ActionRefusee, match="paramètre inconnu"):
        cockpit._preparer("factory.pause", {"travail": "fact_1", "force": True})
    # Un petit modèle écrit volontiers l'objet en texte.
    assert cockpit._preparer("factory.pause", '{"travail": "fact_1"}')[1] == "/factory/travaux/fact_1/pause"


async def test_une_action_simple_part_et_rend_une_carte(monkeypatch):
    vus = []

    async def appeler(a, chemin, reste):
        vus.append((a.methode, chemin, reste))
        return 200, {"id": "fact_1", "titre": "Trier", "statut": "RECEIVED", "secret": "x" * 90_000}

    monkeypatch.setattr(cockpit, "_appeler", appeler)
    r = await cockpit.cockpit_do("factory.depuis_phrase", {"phrase": "Trier la liste"})
    assert vus == [("POST", "/factory/travaux/depuis-phrase", {"phrase": "Trier la liste"})]
    assert r["fait"] and r["carte"] == {"genre": "travail", "id": "fact_1", "titre": "Trier", "page": "factory"}
    assert len(json.dumps(r, ensure_ascii=False)) < cockpit.REPONSE_MAX + 1500


async def test_une_longue_liste_est_reduite_a_l_utile(monkeypatch):
    async def appeler(*_):
        return 200, [{"id": f"fact_{i}", "titre": "t", "statut": "COMPLETED", "specification": "x" * 5000} for i in range(80)]

    monkeypatch.setattr(cockpit, "_appeler", appeler)
    r = (await cockpit.cockpit_do("factory.travaux"))["resultat"]
    assert r["total"] == 80 and len(r["elements"]) == 20 and "specification" not in r["elements"][0]


async def test_un_refus_de_la_route_n_est_jamais_dit_fait(monkeypatch):
    async def appeler(*_):
        return 409, {"detail": "déjà terminé"}

    monkeypatch.setattr(cockpit, "_appeler", appeler)
    assert await cockpit.cockpit_do("factory.pause", {"travail": "fact_1"}) == {
        "action": "factory.pause", "fait": False, "raison": "déjà terminé"}


@pytest.mark.parametrize("statut, fait", [("approved", True), ("refused", False)])
async def test_une_annulation_attend_l_operateur(monkeypatch, statut, fait):
    from backend.security import porte_execution as porte

    appels, demandes = [], []

    async def appeler(a, chemin, reste):
        appels.append(chemin)
        return 200, {"id": "fact_1"}

    def accord(**k):
        demandes.append(k)
        if len(demandes) > 1:
            return porte.Porte(porte.AUTORISEE, "", "acc_1")
        return porte.Porte(porte.EN_ATTENTE, "à valider", "acc_1")

    monkeypatch.setattr(cockpit, "_appeler", appeler)
    monkeypatch.setattr(porte, "accord_ou_demande", accord)
    monkeypatch.setattr(porte, "statut_de", lambda _i: {"status": statut})
    r = await cockpit.cockpit_do("factory.annuler", {"travail": "fact_1"})
    assert r["fait"] is fait and bool(appels) is fait
    assert demandes[0]["cle"] == cockpit.cle_d_accord("factory.annuler", '{"travail": "fact_1"}')


def test_le_tour_retrouve_la_carte_de_la_demande():
    from backend.conversation import accords_omarchy

    nom = "mcp__hermes_ollama__cockpit_do"
    genre, cle = accords_omarchy.cible_attendue(nom, {"action": "factory.annuler", "params": {"travail": "fact_1"}})
    assert genre == "cockpit" and cle == cockpit.cle_d_accord("factory.annuler", {"travail": "fact_1"})
    # Une action libre ne pose aucune demande : rien à attendre.
    assert accords_omarchy.cible_attendue(nom, {"action": "factory.travaux"}) is None


def test_un_nom_d_action_incomplet_se_comprend_ou_rend_les_noms_entiers():
    """Premier essai réel, 2026-12-24 : « etat », puis « projets », sept appels perdus avant « factory.etat »."""
    assert cockpit._preparer("travaux", None)[0].nom == "factory.travaux"
    # Ce qui attend un accord garde son nom entier.
    with pytest.raises(cockpit.ActionRefusee, match="factory.fusionner"):
        cockpit._preparer("fusionner", {"travail": "x"})
    assert "factory.etat" in cockpit.cockpit_actions()["domaines"]["factory"]


def test_un_nom_d_action_presque_juste_se_devine_pour_une_lecture_seulement():
    assert cockpit._preparer("mail.lister", None)[0].nom == "mails.lister"
    assert cockpit._preparer("routine.lister", None)[0].nom == "routines.lister"
    # 2026-12-28 : le vrai modèle écrit aussi « mails.list », sorti de l’anglais.
    assert cockpit._preparer("mails.list", None)[0].nom == "mails.lister"
    for faux in ("factory.fusioner", "agenda.annulr", "mail.ranger", "nimporte.quoi"):
        with pytest.raises(cockpit.ActionRefusee, match="action inconnue"):
            cockpit._preparer(faux, {})


def test_les_consignes_commencent_par_ce_que_l_agent_peut_faire():
    """« Hors de mon périmètre », « je ne peux pas piloter Blender » : deux renoncements sans un essai (2026-12-24)."""
    from backend.conversation.contexte_du_tour import _amorce_du_chat

    for en_ligne in (False, True):
        texte = _amorce_du_chat("", en_ligne=en_ligne)
        assert texte.index("cockpit_do") < texte.index("Aegis refuse")
        assert ("fichiers.ecrire` {" in texte) is not en_ligne
    # Chaque action citée existe, et chaque exemple passe ses contrôles : un nom faux coûterait un appel à chaque conversation.
    cites = re.findall(r"`([a-z]+\.[a-z_]+)`(?: (\{[^}]*\}))?", cockpit.ce_que_tu_peux_faire())
    assert len(cites) > 12
    for nom, exemple in cites:
        a = cockpit._PAR_NOM[nom]
        donnes = set(re.findall(r'(?<!: )"([a-z_]+)"', exemple))
        assert not exemple or set(a.obligatoires) <= donnes and donnes <= a.connus, nom


def test_un_role_de_la_factory_ne_pilote_pas_l_atelier():
    from backend.factory import roles

    assert {"mcp__hermes_ollama__cockpit_do", "mcp__hermes_ollama__cockpit_actions"} <= set(roles.OUTILS_REFUSES_A_TOUS)


# ── Le Studio ────────────────────────────────────────────────────────────


@pytest.fixture
def studio(tmp_path, monkeypatch):
    from backend.studio import conversation, projets, tableau

    monkeypatch.setattr(projets, "lister", lambda: [{"nom": "Film"}, {"nom": "Film-Orphée"}])
    monkeypatch.setattr(tableau, "_dossier", lambda _p: str(tmp_path))
    messages: list[dict] = []
    monkeypatch.setattr(conversation, "_ajouter", lambda _p, m: messages.append(m) or m)
    t = tableau.vide() | {"plans": [{"id": "plan_1", "nom": "La mer"}], "blocs": [
        {"id": "bloc_1", "plan": "plan_1", "colonne": "image", "workflow": "h3_image_cle", "source": "", "rendus": [], "fichiers": [],
         "choisi": "", "fiche": {"nom": "", "consigne": "A calm sea.", "parametres": {}, "source": "", "minutes": ""}}]}
    assert tableau.ecrire("Film", t, 0)["success"]
    return tableau, messages


def test_le_studio_change_la_consigne_et_ne_lance_aucun_rendu(studio):
    from backend.studio import actions_du_chat

    tableau, messages = studio
    r = actions_du_chat.agir("Film", "rends la mer agitée", [
        {"type": "consigne", "bloc": "bloc_1", "consigne": "A rough sea.", "raison": "agitée"},
        {"type": "plan", "nom": "Le bateau", "texte": "", "apres": "plan_1", "consigne": "A boat."},
        {"type": "rendu", "bloc": "bloc_1"}, {"type": "rendu", "bloc": "bloc_1"}, {"type": "consigne", "bloc": "bloc_9", "consigne": "x"}])
    assert len(r["appliquees"]) == 2 and len(r["a_lancer_dans_le_studio"]) == 1 and len(r["refus"]) == 2
    t = tableau.lire("Film")
    assert t["blocs"][0]["fiche"]["consigne"] == "A rough sea."
    assert [p["nom"] for p in t["plans"]] == ["La mer", "Le bateau"] and t["blocs"][1]["plan"] == t["plans"][1]["id"]
    # L'ancienne consigne reste lisible dans l'historique du Studio.
    assert messages[-1]["actions"][0]["avant"] == "A calm sea."


def test_un_enregistrement_de_l_ecran_au_meme_instant_n_est_pas_ecrase(studio, monkeypatch):
    from backend.studio import actions_du_chat

    tableau, _ = studio
    vrai, passes = tableau.ecrire, []

    def ecrire(projet, valeur, revision):
        if not passes:
            passes.append(1)
            autre = tableau.lire(projet)
            autre["plans"][0]["nom"] = "La mer, renommée à l'écran"
            vrai(projet, autre, revision)
        return vrai(projet, valeur, revision)

    monkeypatch.setattr(tableau, "ecrire", ecrire)
    actions_du_chat.agir("Film", "", [{"type": "consigne", "bloc": "bloc_1", "consigne": "A rough sea."}])
    t = tableau.lire("Film")
    assert t["plans"][0]["nom"] == "La mer, renommée à l'écran" and t["blocs"][0]["fiche"]["consigne"] == "A rough sea."


def test_un_projet_mal_nomme_se_retrouve_ou_dit_ceux_qui_existent(studio):
    from backend.studio import actions_du_chat

    assert actions_du_chat._nom("orphee") == "Film-Orphée"
    with pytest.raises(ValueError, match="Existent : Film, Film-Orphée"):
        actions_du_chat._nom("Achille")
