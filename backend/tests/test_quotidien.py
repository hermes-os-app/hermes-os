"""L'espace Quotidien (audit E2) : ce qui se dit à Jarvis et ce qui s'écrit à l'écran sont la même semaine."""
from __future__ import annotations

import json
import time
from datetime import date, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.jarvis import carnet as C
from backend.quotidien import courses, demandes, menus, prix, repas, routes, semaine as S, tickets
from backend.quotidien.rayons import RAYONS, rayon_de

#: Une semaine à venir pour toujours : un repas passé ne va pas aux courses.
SEMAINE, LUNDI = "2098-W10", date.fromisocalendar(2098, 10, 1)
J = [(LUNDI + timedelta(days=i)).isoformat() for i in range(7)]


@pytest.fixture
def client(tmp_path, monkeypatch):
    from backend.core import etat

    monkeypatch.setattr(etat, "chemin", lambda *p: tmp_path / "-".join(p))
    C.remplacer(C.Carnet())
    monkeypatch.setattr(prix, "_etat", None)
    monkeypatch.setattr(prix, "rafraichir", lambda *a: False)  # aucun réseau
    monkeypatch.setattr(menus, "_travail", {"etat": "repos"})
    app = FastAPI()
    app.include_router(routes.router)
    yield TestClient(app)
    C.remplacer(None)
    prix._etat = None


@pytest.mark.parametrize("article, rayon", [
    ("carottes", "Fruits et légumes"), ("500 g de bœuf haché", "Boucherie et poisson"), ("crème glacée", "Surgelés"),
    ("jus de pomme", "Boissons"), ("pommes de terre", "Fruits et légumes"), ("Œufs", "Frais"), ("piles AA", "Maison et hygiène"),
    ("cadeau de Mamie", "Divers"), ("poivrons", "Fruits et légumes"), ("pâtes", "Épicerie"), ("coquillettes", "Épicerie"), ("thym", "Fruits et légumes"),
])
def test_un_article_va_dans_son_rayon(article, rayon):
    assert rayon_de(article) == rayon and rayon in RAYONS


def test_un_article_dit_a_jarvis_apparait_range_a_l_ecran(client):
    courses.ajouter(["tomates"])
    [r] = client.get("/quotidien").json()["courses"]["rayons"]
    assert r["nom"] == "Fruits et légumes" and r["articles"][0]["texte"] == "Tomates"


def test_un_article_coche_n_est_plus_lu_par_jarvis_puis_revient_s_il_manque(client):
    ident = client.post("/quotidien/articles", json={"textes": ["lait"]}).json()["ajoutes"][0]["id"]
    client.put(f"/quotidien/articles/{ident}", json={"fait": True})
    assert C.carnet().a_acheter() == []
    courses.ajouter(["Lait"])
    assert [a["texte"] for a in C.carnet().a_acheter()] == ["lait"]
    assert len(C.carnet().articles()) == 1


def test_l_agenda_et_les_anniversaires_tombent_le_bon_jour(client):
    client.post("/quotidien/evenements", json={"titre": "Dentiste", "debut": f"{J[2]}T17:30"})
    C.carnet().ajouter_anniversaire("Mamie", (LUNDI + timedelta(days=3)).day, (LUNDI + timedelta(days=3)).month)
    jours = client.get(f"/quotidien?semaine={SEMAINE}").json()["jours"]
    assert [e["titre"] for e in jours[2]["evenements"]] == ["Dentiste"]
    assert jours[3]["anniversaires"] == ["Mamie"]
    assert sum(len(j["evenements"]) for j in jours) == 1


@pytest.mark.parametrize("url, corps", [
    ("/quotidien/evenements", {"titre": "", "debut": "2026-12-30T17:30"}),
    ("/quotidien/evenements", {"titre": "x", "debut": "demain"}),
    ("/quotidien/articles", {"textes": ["  "]}),
    ("/quotidien/restes", {"restes": ""}),
    ("/quotidien/menu", {"cases": ["jamais:diner"]}),
    ("/quotidien/repas", {"jour": "jeudi", "plat": "x", "moment": "minuit"}),
    ("/quotidien/articles/retirer", {"articles": ["licorne"]}),
    ("/quotidien/minuteur", {"minutes": 0}),
    ("/quotidien/tickets/retenir", {"enseigne": "", "lignes": []}),
])
def test_une_saisie_impossible_se_dit(client, url, corps):
    r = client.post(url, json=corps)
    assert r.status_code == 422 and r.json()["detail"]


def test_le_budget_reste_coherent(client):
    assert client.put("/quotidien/reglages", json={"budget_min": 200}).status_code == 422
    assert client.put("/quotidien/reglages", json={"gouts": "italien"}).json()["gouts"] == "italien"


def _reponse(*plats):
    """Les numéros sont ceux des cases demandées, comme dans la consigne."""
    return "Voici :\n```json\n" + json.dumps({"repas": list(plats)}, ensure_ascii=False) + "\n```"


CURRY = {"case": 1, "plat": "Curry de poulet", "minutes": 40, "conseil": "Garde une part.",
         "ingredients": [{"nom": "poulet", "quantite": "600 g", "rayon": "Boucherie et poisson", "prix": 6},
                         {"nom": "carottes", "quantite": "500 g", "rayon": "Légumes", "prix": 1.2}]}
SOUPE = {"case": 2, "plat": "Soupe de carottes", "minutes": 30, "ingredients": [{"nom": "Carottes", "quantite": "1 kg", "rayon": "Fruits et légumes", "prix": 2.4}]}


def _liste(client):
    return {a["texte"]: a for r in client.get("/quotidien").json()["courses"]["rayons"] for a in r["articles"]}


def _attendre():
    for _ in range(200):
        if menus.etat()["etat"] != "en_cours":
            return menus.etat()
        time.sleep(0.01)
    raise AssertionError("le travail ne finit pas")


def test_une_case_illisible_reste_vide_elle_n_est_pas_inventee(client):
    lus = menus.lire_menu(_reponse(CURRY, {"case": 2, "plat": ""}, {"case": 99, "plat": "Hors semaine"}), [(J[0], "diner"), (J[1], "midi")])
    assert {k: v["plat"] for k, v in lus.items()} == {(J[0], "diner"): "Curry de poulet"}


def test_le_menu_remplit_les_cases_vides_et_les_courses_suivent(client):
    repas.poser(J[0], "Raclette", "matin")
    for i, j in enumerate(J):
        for m in repas.MOMENTS:
            if (i, m) not in ((0, "matin"), (0, "diner"), (1, "diner")):
                repas.poser(j, "dehors", m)
    menus.remplir(SEMAINE, demander=lambda *a: _reponse(CURRY, SOUPE))
    e = _attendre()
    assert e["etat"] == "pret" and e["poses"] == [f"{J[0]}:diner", f"{J[1]}:diner"]
    jours = client.get(f"/quotidien?semaine={SEMAINE}").json()["jours"]
    assert jours[0]["moments"]["matin"]["plat"] == "Raclette" and jours[0]["repas"]["plat"] == "Curry de poulet"
    c = _liste(client)["Carottes"]
    assert c["quantite"] == "1,5 kg" and [p["plat"] for p in c["pour"]] == ["Curry de poulet", "Soupe de carottes"]
    repas.poser(J[0], "")
    assert _liste(client)["Carottes"]["quantite"] == "1 kg" and "Poulet" not in _liste(client)


def test_une_case_verrouillee_ou_remplie_entre_temps_garde_ce_qu_elle_a(client):
    repas.poser(J[0], "Pizza")
    repas.changer(J[0], "diner", {"verrou": True})
    assert client.post("/quotidien/menu", json={"cases": [f"{J[0]}:diner"]}).status_code == 422
    assert client.put(f"/quotidien/repas/{J[0]}", json={"plat": "Soupe"}).status_code == 422

    def pendant(*a):
        repas.poser(J[1], "Omelette")
        return _reponse({**CURRY, "case": 1})
    menus.remplir(SEMAINE, cases=[(J[1], "diner")], demander=pendant)
    assert _attendre()["poses"] == [] and repas.trouver(C.carnet(), J[1], "diner")["plat"] == "Omelette"


def test_ce_que_le_placard_a_deja_ne_s_achete_pas(client):
    client.post("/quotidien/placard", json={"texte": "carottes 1 kg"})
    r = repas.poser(J[0], "Curry", ingredients=[{"nom": "Carottes", "quantite": "500 g"}, {"nom": "Riz", "quantite": "200 g"}])
    assert r["au_placard"] == ["Carottes"] and list(_liste(client)) == ["Riz"]
    ident = _liste(client)["Riz"]["id"]
    client.post(f"/quotidien/articles/{ident}/placard")
    assert _liste(client) == {} and len(client.get("/quotidien").json()["placard"]) == 2


def test_une_quantite_fixee_a_la_main_ne_bouge_plus_avec_les_repas(client):
    repas.poser(J[0], "Purée", ingredients=[{"nom": "Pommes de terre", "quantite": "1 kg"}])
    ident = _liste(client)["Pommes de terre"]["id"]
    assert client.put(f"/quotidien/articles/{ident}", json={"quantite": "3 kg"}).json()["quantite"] == "3 kg"
    repas.poser(J[1], "Gratin", ingredients=[{"nom": "pommes de terre", "quantite": "1 kg"}])
    assert _liste(client)["Pommes de terre"]["quantite"] == "3 kg"


def test_plus_de_monde_a_table_plus_de_courses(client):
    client.put("/quotidien/reglages", json={"personnes": 2})
    repas.poser(J[0], "Riz au lait", ingredients=[{"nom": "Riz", "quantite": "200 g"}])
    client.put(f"/quotidien/repas/{J[0]}/diner", json={"personnes": 4})
    assert _liste(client)["Riz"]["quantite"] == "400 g"


def test_un_plat_garde_revient_avec_ses_ingredients(client):
    repas.poser(J[0], "Dhal", ingredients=[{"nom": "Lentilles corail", "quantite": "300 g"}])
    client.put(f"/quotidien/repas/{J[0]}/diner", json={"favori": True})
    repas.poser(J[0], "")
    assert _liste(client) == {}
    repas.poser(J[3], "dhal", "midi")
    assert list(_liste(client)) == ["Lentilles corail"]


def test_un_repas_enleve_par_l_historique_du_carnet_enleve_ses_courses(client):
    r = repas.poser(J[0], "Dhal", ingredients=[{"nom": "Lentilles corail", "quantite": "300 g"}])
    assert client.delete(f"/quotidien/entrees/{r['id']}").status_code == 200
    assert _liste(client) == {}


def test_les_diners_d_avant_les_quatre_repas_sont_repris(tmp_path, monkeypatch):
    C.remplacer(None)
    from backend.core import etat

    monkeypatch.setattr(etat, "chemin", lambda *p: tmp_path / "-".join(p))
    ancien = C.Carnet()
    ancien.d.pop("repas", None)
    ancien.d["menus"] = {J[0]: {"plat": "Lasagnes", "ingredients": []}}
    ancien._ecrire()
    C.remplacer(None)
    try:
        assert S.lire(SEMAINE)["jours"][0]["repas"]["plat"] == "Lasagnes"
    finally:
        C.remplacer(None)


@pytest.mark.parametrize("phrase, attendu", [
    ("ajoute du beurre et 2 citrons", [("ajouter", "article"), ("ajouter", "article")]),
    ("Retire les oignons", [("retirer", "article")]),
    ("jeudi soir on mange dehors", [("ajouter", "repas")]),
    ("il me reste du riz", [("ajouter", "placard")]),
    ("remplace le lait par du lait d'avoine", [("modifier", "article")]),
    ("mets des lasagnes samedi midi", [("ajouter", "repas")]),
    ("on n'a plus de café", [("ajouter", "article")]),
    ("qu'est-ce que tu penses de mon menu", []),
])
def test_la_barre_lit_les_tournures_nettes_et_laisse_le_reste_au_modele(phrase, attendu):
    assert [(d["operation"], d["genre"]) for d in demandes.lire(phrase)] == attendu


def test_un_ticket_rendu_en_tableau_se_lit():
    """Le vrai lecteur d'images rend le ticket en tableau HTML, une cellule par ligne : aucun prix n'était vu (essai du 2026-12-30)."""
    lu = tickets.comprendre("CARREFOUR MARKET\n12/12/2026  18:42\n\n<table>\n  <tr>\n    <td>LAIT DEMI ECR 1L</td>\n    <td>1,15</td>\n  </tr>\n"
                            "  <tr>\n    <td>PAIN &amp; CIE</td>\n    <td>0,99</td>\n  </tr>\n  <tr>\n    <td>TOTAL</td>\n    <td>2,14</td>\n  </tr>\n</table>\nMerci")
    assert (lu["enseigne"], [(x["libelle"], x["prix"]) for x in lu["lignes"]]) == ("Carrefour", [("LAIT DEMI ECR 1L", 1.15), ("PAIN & CIE", 0.99)])


def test_une_sorte_garde_le_nom_de_l_article(client):
    """« Le lait plutôt demi-écrémé » remplaçait « Lait » par « Demi-écrémé »."""
    client.post("/quotidien/articles", json={"textes": ["lait"]})
    demandes.dire("remplace le lait par demi-écrémé")
    assert [n.lower() for n in _liste(client)] == ["lait demi-écrémé"]


def test_la_politesse_ne_va_pas_sur_la_liste():
    """« Un pot de curcuma s'il te plaît » s'écrivait en entier sur la liste (essai du 2026-12-30)."""
    assert [d["objet"] for d in demandes.lire("rajoute trois mangues et un pot de curcuma s'il te plaît")] == ["trois mangues", "un pot de curcuma"]


def test_la_forme_attendue_est_ecrite_dans_la_consigne(client, monkeypatch):
    """Strata n'a pas de grammaire : sans la forme écrite, le modèle répondait juste en tableau, et la phrase était refusée (2026-12-30)."""
    from backend.runtime import question_locale

    client.post("/quotidien/articles", json={"textes": ["mangues"]})
    vus = []
    monkeypatch.setattr(question_locale, "modele_disponible", lambda: ("m", 32768))
    monkeypatch.setattr(question_locale, "demander", lambda m, n, messages, *_: vus.append(messages) or
                        'Voici : {"demandes": [{"operation": "modifier", "genre": "article", "objet": "mangues", "quand": "4"}]}')
    demandes.dire("finalement prends-en quatre")
    assert '{"demandes": [{' in vus[0][0]["content"] and "mangues" in vus[0][1]["content"].lower()
    assert [a["quantite"] for a in _liste(client).values()] == ["4"]


def test_une_phrase_change_la_semaine_et_les_courses(client):
    r = client.post("/quotidien/dire", json={"phrase": "ajoute du beurre et 2 citrons"}).json()
    assert r["genres"] == ["article"] and set(_liste(client)) == {"Beurre", "Citrons"} and _liste(client)["Citrons"]["quantite"] == "2"
    client.post("/quotidien/dire", json={"phrase": "retire les citrons"})
    assert set(_liste(client)) == {"Beurre"}
    client.post("/quotidien/dire", json={"phrase": "demain soir on mange dehors"})
    assert repas.trouver(C.carnet(), (date.today() + timedelta(days=1)).isoformat(), "diner")["dehors"]
    assert "n'est pas dans la liste" in client.post("/quotidien/dire", json={"phrase": "retire la licorne"}).json()["dit"]


def test_un_ticket_relu_donne_des_prix_et_coche_les_courses(client):
    courses.ajouter(["beurre", "lait"])
    lu = tickets.comprendre("E.LECLERC\n30/12/2026\nBEURRE DOUX 250G   2,49 A\nLAIT DEMI ECREME 1L 1,05\nTOTAL 3,54\nCB 3,54")
    assert "Leclerc" in lu["enseigne"] and [x["prix"] for x in lu["lignes"]] == [2.49, 1.05]
    lignes = [{**x, "article": tickets._article_de(x["nom"], C.carnet().articles())} for x in lu["lignes"]]
    assert client.post("/quotidien/tickets/retenir", json={"enseigne": lu["enseigne"], "le": lu["date"] if "date" in lu else "", "lignes": lignes}).json() == {"prix": 2, "coches": 2}
    b = _liste(client)["Beurre"]
    assert b["fait"] and any(p and p["source"] == "ticket" for p in b["prix"].values())


def test_un_prix_corrige_passe_devant_les_autres(client):
    client.put("/quotidien/reglages", json={"magasin": "Carrefour"})
    ident = client.post("/quotidien/articles", json={"textes": ["beurre"]}).json()["ajoutes"][0]["id"]
    client.put(f"/quotidien/articles/{ident}", json={"prix": "2,80 €", "enseigne": "Carrefour"})
    p = _liste(client)["Beurre"]["prix"]["Carrefour"]
    assert p["prix"] == 2.8 and p["source"] == "corrigé"


def test_trop_de_demandes_arrete_le_releve_sans_rien_noter(client, monkeypatch):
    import httpx

    monkeypatch.setattr(prix, "_reprise", 0.0)
    monkeypatch.setattr(httpx.Client, "get", lambda self, url, **k: httpx.Response(429, request=httpx.Request("GET", url)))
    prix._travailler(prix._a_relever([{"id": "1", "texte": "Beurre"}], ["Carrefour"]), ["Carrefour"])
    assert prix._reprise > time.time() and prix._d()["releves"] == {}


@pytest.mark.parametrize("dit, attendu", [("lait", ("lait", "")), ("la farine", ("farine", "")), ("500 g de farine", ("farine", "500 g")),
                                          ("de l'huile", ("huile", "")), ("desserts", ("desserts", "")), ("2 citrons", ("citrons", "2")), ("des légumes", ("légumes", ""))])
def test_un_article_garde_son_nom_entier(dit, attendu):
    assert courses.separer(dit) == attendu


def test_une_adresse_de_photo_ne_sort_jamais_du_service_attendu(client):
    prix._d()["produits"]["12345678"] = {"image": "https://ailleurs.example/x.jpg"}
    assert client.get("/quotidien/photos/12345678").status_code == 404
    assert client.get("/quotidien/photos/..%2Fx").status_code == 404


def test_le_chat_recoit_la_semaine_sans_les_photos(client):
    repas.poser(J[0], "Pizza")
    courses.ajouter(["2 L de lait"])
    r = client.get(f"/quotidien/resume?semaine={SEMAINE}").json()
    assert r["jours"][0]["repas"] == {"diner": "Pizza"} and r["courses"] == ["Lait 2 L"] and "photo" not in json.dumps(r)


def test_une_carte_occupee_se_dit_et_ne_bloque_pas_la_demande_suivante(client):
    def occupee(*a):
        raise RuntimeError("carte tenue par le Studio")
    menus.proposer_restes("du riz", demander=occupee)
    e = _attendre()
    assert e["etat"] == "echec" and "carte tenue par le Studio" in e["erreur"]
    menus.proposer_restes("du riz", demander=lambda *a: '{"recettes":[{"nom":"Riz sauté","minutes":15,"etapes":["Poêler."]}]}')
    assert _attendre()["recettes"][0]["nom"] == "Riz sauté"


def test_la_consigne_porte_l_agenda_du_soir_les_plats_deja_servis_et_le_placard(client):
    client.post("/quotidien/evenements", json={"titre": "Réunion d'école", "debut": f"{J[1]}T18:00"})
    repas.poser((LUNDI - timedelta(days=6)).isoformat(), "Gratin dauphinois")
    courses.au_placard("un demi-chou", reste=True)
    texte = menus.consigne_du_menu([(J[1], "diner")], "du chaud", "")
    assert "18:00 Réunion d'école" in texte and "Gratin dauphinois" in texte and "chou" in texte and "du chaud" in texte


def test_le_chat_pose_et_enleve_un_repas_comme_il_le_dit(client):
    """« mercredi midi » devenait ce soir, et le chat ne savait pas enlever un plat (essai du 2026-12-30)."""
    r = client.post("/quotidien/repas", json={"jour": "2098-03-05 midi", "plat": "lasagnes"}).json()
    assert (r["jour"], r["moment"], r["dit"]) == ("2098-03-05", "midi", "mercredi 5 mars midi")
    assert "lasagnes" in client.post("/quotidien/repas/retirer", json={"plat": "les lasagnes", "jour": "2098-03-05"}).json()["dit"].lower()
    assert C.carnet().d["repas"] == [] and client.post("/quotidien/repas/retirer", json={}).status_code == 422


def test_un_jour_deja_passe_est_celui_de_la_semaine_d_apres():
    from datetime import datetime

    from backend.jarvis import comprendre
    mercredi = datetime(2026, 12, 30, 17)
    assert comprendre.case_a_venir("mercredi midi", mercredi) == ("2027-01-06", "midi")
    assert comprendre.case_a_venir("mercredi soir", mercredi) == ("2026-12-30", "diner")
    assert comprendre.case_a_venir("ce midi", mercredi) == ("2026-12-30", "midi")


def test_le_chat_nomme_ses_articles_comme_il_veut(client):
    from backend.mcp_server import cockpit

    client.post("/quotidien/articles", json={"articles": [{"nom": "mangues", "quantite": "3"}, "pain"]})
    assert {n.lower(): a["quantite"] for n, a in _liste(client).items()} == {"mangues": "3", "pain": ""}
    assert cockpit._preparer("quotidien.courses_retirer", {"article": "pain"})[2] == {"articles": ["pain"]}
    assert cockpit._preparer("quotidien.courses_changer", {"articles": ["mangues"], "quantite": "5"})[2]["article"] == "mangues"
