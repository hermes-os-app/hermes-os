"""Le quotidien à la voix : des règles fixes, un carnet local, des cartes à catalogue fermé (`.scratch/jarvis-hud/spec.md`)."""
from __future__ import annotations

import asyncio
import ipaddress
import socket
from datetime import datetime

import pytest

from backend.quotidien import courses
from backend.jarvis import carnet as module_carnet
from backend.jarvis import cartes, dates, meteo, pages, pc
from backend.jarvis.carnet import Carnet, carnet
from backend.voice import jarvis_quotidien as q
from backend.voice.jarvis_quotidien import Contexte

MARDI = datetime(2026, 11, 3, 10, 0)


@pytest.fixture(autouse=True)
def carnet_vide(tmp_path, monkeypatch):
    monkeypatch.setenv("HERMES_DATA_DIR", str(tmp_path))
    from backend.core import etat

    if hasattr(etat.racine, "cache_clear"):
        etat.racine.cache_clear()
    module_carnet.remplacer(None)
    monkeypatch.setattr(etat, "chemin", lambda *p: _chemin(tmp_path, *p))
    yield
    module_carnet.remplacer(None)


def _chemin(racine, *parties):
    p = racine.joinpath(*parties)
    p.parent.mkdir(parents=True, exist_ok=True)
    return p


def dire(phrase: str, ctx: Contexte | None = None):
    return asyncio.run(q.traiter(phrase, ctx or Contexte()))


@pytest.mark.parametrize("phrase,attendu", [
    ("demain a 14h30", datetime(2026, 11, 4, 14, 30)),
    ("lundi a 8 heures", datetime(2026, 11, 9, 8, 0)),
    ("mardi a 9h", datetime(2026, 11, 10, 9, 0)),
    ("le 12 novembre a 9h", datetime(2026, 11, 12, 9, 0)),
    ("le 2 janvier", datetime(2027, 1, 2, 9, 0)),
    # Une heure passée, sans jour nommé, désigne demain.
    ("a 8h", datetime(2026, 11, 4, 8, 0)),
    ("ce soir", datetime(2026, 11, 3, 19, 0)),
    ("dans 5 minutes", datetime(2026, 11, 3, 10, 5)),
    ("dans une heure et demie", datetime(2026, 11, 3, 11, 30)),
    # 2026-11-04 : « huit heures » retombait sur 9 h, et le reste de la phrase gardait « a huit heures ».
    ("demain a huit heures", datetime(2026, 11, 4, 8, 0)),
    ("jeudi a dix sept heures", datetime(2026, 11, 5, 17, 0)),
])
def test_une_date_dite_se_calcule_sans_modele(phrase, attendu):
    assert dates.quand(phrase, MARDI)[0] == attendu


def test_une_date_impossible_n_est_pas_un_rappel():
    assert dates.quand("le 31 fevrier", MARDI) is None
    assert dates.quand("a 25h", MARDI) is None
    assert dates.quand("bonjour", MARDI) is None


def test_un_rappel_se_garde_sur_le_pc_et_s_annule_d_un_toucher():
    ctx = Contexte()
    s = dire("Rappelle-moi d'appeler le garage demain à 9 heures.", ctx)
    assert carnet().rappels()[0]["texte"] == "appeler le garage"
    assert s.carte["genre"] == "rappel" and s.carte["actions"][0]["genre"] == "annuler"
    assert carnet().retirer(s.carte["actions"][0]["id"]) and not carnet().rappels()


def test_le_r_perdu_a_la_transcription_ne_perd_pas_le_rappel():
    dire("Appelle-moi de sortir les poubelles demain à 8 heures.")
    assert carnet().rappels()[0]["texte"] == "sortir les poubelles"


def test_un_rappel_survit_a_un_redemarrage():
    dire("Rappelle-moi de sortir les poubelles ce soir")
    module_carnet.remplacer(None)
    assert carnet().rappels()[0]["texte"] == "sortir les poubelles"


def test_un_rappel_sans_date_demande_quand_au_lieu_d_en_inventer_une():
    assert "Pour quand" in dire("Rappelle-moi de sortir les poubelles").texte
    assert not carnet().rappels()


def test_un_minuteur_porte_sa_fin_pour_le_decompte_de_l_ecran():
    s = dire("Mets un minuteur de 10 minutes")
    assert s.carte["genre"] == "minuteur" and s.carte["fin_a"] > 0
    assert "10 minutes" in s.texte
    assert dire("Annule le minuteur").texte == "Minuteur annulé."


def test_l_echeance_ne_part_qu_une_fois():
    c = carnet()
    c.ajouter_rappel("x", 100.0)
    assert [r["texte"] for r in c.echus(101.0)] == ["x"]
    assert c.echus(102.0) == []


@pytest.mark.parametrize("phrase,article", [
    ("Il n'y a plus de lait.", "lait"), ("Ajoute des pâtes à la liste", "pâtes"),
    ("on n'a plus d'œufs", "œufs"),
])
def test_ce_qui_manque_va_sur_la_liste(phrase, article):
    s = dire(phrase)
    assert article in [a["texte"] for a in carnet().articles()]
    assert s.carte["genre"] == "liste"


def test_un_article_deja_sur_la_liste_n_est_pas_double():
    dire("Il n'y a plus de lait")
    dire("Il n'y a plus de lait")
    assert len(carnet().articles()) == 1


def test_une_note_et_un_souvenir_ne_vont_pas_au_meme_endroit():
    dire("Note que le code du portail change lundi")
    dire("Souviens-toi que je préfère le café sans sucre")
    assert carnet().d["notes"][0]["texte"] == "le code du portail change lundi"
    assert carnet().d["souvenirs"][0]["texte"] == "je préfère le café sans sucre"


def test_un_rendez_vous_entre_a_l_agenda_avec_son_lien_google():
    s = dire("J'ai rendez-vous chez le dentiste demain à 14 heures")
    assert s.carte["genre"] == "agenda"
    assert "dentiste" in carnet().d["agenda"][0]["titre"].lower()
    assert s.carte["actions"][0]["url"].startswith("https://calendar.google.com/")
    assert "dentiste" in dire("Qu'est-ce que j'ai demain ?").texte.lower()


def test_un_appel_sans_numero_ne_compose_rien():
    assert dire("Appelle Marie").carte["actions"] == []
    assert dire("Appelle le 02 43 00 00 00").carte["actions"][0]["url"] == "tel:0243000000"


def test_une_question_libre_n_est_pas_prise_pour_une_demande():
    for phrase in ("Quelle est la capitale du Canada ?", "Raconte-moi une blague", "Analyse mon projet GestStock"):
        assert dire(phrase) is None


def test_la_meteo_prend_la_ville_des_options_et_pas_celle_du_quebec(monkeypatch):
    vues = []

    async def previsions(ville):
        vues.append(ville)
        return meteo.Previsions(ville, 9, "couvert", 12, (meteo.Jour("couvert", 6, 11, 30),) * 3)

    monkeypatch.setattr(meteo, "previsions", previsions)
    assert "Je ne connais pas ta ville" in dire("Quelle est la météo ?").texte and vues == []
    carnet().regler({"ville_meteo": "Laval"})
    assert dire("Quelle est la météo ?").texte.startswith("À Laval, 9 degrés")
    dire("Quelle est la météo à Lyon demain ?")
    assert vues == ["Laval", "Lyon"]


def test_ouvrir_un_lien_sort_de_la_derniere_recherche_et_le_pc_ferme_la_sienne(monkeypatch):
    ctx = Contexte(liens=[{"url": "https://a.fr/x", "title": "A"}, {"url": "https://b.fr/y", "title": "B"}])
    assert dire("Ouvre le deuxième lien", ctx).ouvrir == "https://b.fr/y"
    gestes = []

    async def ouvrir_page(url):
        gestes.append(url)

    monkeypatch.setattr(pc, "ouvrir_page", ouvrir_page)
    s = dire("Ouvre le lien sur mon PC", ctx)
    assert gestes == ["https://a.fr/x"] and s.carte["actions"][0]["genre"] == "fermer_pc"
    assert dire("Ferme la page", ctx).ouvrir == "fermer"


def test_les_liens_ne_sont_jamais_dans_la_phrase_lue():
    ctx = Contexte(liens=[{"url": "https://a.fr/x", "title": "A"}])
    s = dire("Donne-moi le lien", ctx)
    assert "http" not in s.texte and s.carte["actions"][0]["url"] == "https://a.fr/x"


@pytest.mark.parametrize("url", ["javascript:alert(1)", "file:///etc/passwd", "intent://x#Intent;end", "ftp://a.fr/x"])
def test_une_carte_refuse_une_adresse_hors_catalogue(url):
    with pytest.raises(cartes.CarteInvalide):
        cartes.action("x", "ouvrir", url=url)


def test_une_carte_hors_catalogue_n_existe_pas():
    with pytest.raises(cartes.CarteInvalide):
        cartes.carte("html", "x")


def test_une_page_ne_garde_que_son_texte():
    titre, p = pages.extraire(
        "<title>Essai</title><nav><p>Menu de navigation du site entier</p></nav><script>alert(1)</script>"
        "<p>Un vrai paragraphe assez long pour rester.</p><p>court</p>")
    assert titre == "Essai" and p == ("Un vrai paragraphe assez long pour rester.",)


@pytest.mark.parametrize("ip", ["127.0.0.1", "192.168.1.10", "10.0.0.2", "169.254.169.254", "100.64.0.1"])
def test_une_page_ne_peut_pas_viser_le_reseau_du_pc(ip, monkeypatch):
    """Tailscale compris (100.64/10) : le PC ne doit pas se lire lui-même sur la demande d'un lien."""
    assert not ipaddress.ip_address(ip).is_global
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: [(0, 0, 0, "", (ip, 443))])
    with pytest.raises(pages.PageRefusee):
        asyncio.run(pages.lire("https://exemple.fr/"))


def test_une_commande_de_l_ecran_passe_a_la_voix():
    from backend.voice import jarvis_direct

    assert jarvis_direct._commande_pilote("Mets la mission en pause").commande == "mission.pause"
    assert jarvis_direct._commande_pilote("Quel modèle est chargé ?").commande == "runtime.models"
    assert jarvis_direct._commande_pilote("Raconte-moi une blague") is None


def test_ouvrir_sur_le_pc_refuse_ce_qui_n_est_pas_le_web():
    with pytest.raises(pc.GesteRefuse):
        asyncio.run(pc.ouvrir_page("file:///etc/passwd"))


def test_une_page_s_ouvre_aussi_sans_chromium(monkeypatch):
    """Un Ubuntu neuf n'a que Firefox (2027-01-01) : « ouvre cette page » échouait sur un programme absent."""
    from backend.jarvis import pc

    lances = []

    async def noter(*commande):
        lances.append(commande)

    monkeypatch.setattr(pc, "_lancer", noter)
    monkeypatch.setattr(pc, "_active", lambda: False)
    monkeypatch.setattr(pc.os, "name", "posix")
    monkeypatch.setattr(pc.shutil, "which", lambda nom: None)
    asyncio.run(pc.ouvrir_page("https://exemple.test/"))
    assert lances == [("xdg-open", "https://exemple.test/")]



def test_une_option_inconnue_est_refusee():
    with pytest.raises(ValueError):
        Carnet().regler({"inconnue": 1})
    assert carnet().regler({"ville_meteo": "Mayenne"})["ville_meteo"] == "Mayenne"


def test_le_silence_passe_minuit():
    c = carnet()
    assert c.en_silence(datetime(2026, 11, 3, 23, 0)) and c.en_silence(datetime(2026, 11, 3, 6, 59))
    assert not c.en_silence(datetime(2026, 11, 3, 12, 0))


def test_un_rendez_vous_redit_ne_se_double_pas():
    """2026-11-04 : « Rendez vous chez le dentiste » et « Rendez-vous chez le dentiste », deux lignes pour un seul rendez-vous."""
    premier = carnet().ajouter_evenement("Rendez vous chez le dentiste", 1000.0)
    assert carnet().ajouter_evenement("Rendez-vous chez le dentiste", 1000.0) == premier
    assert len(carnet().d["agenda"]) == 1


def test_le_titre_d_un_rendez_vous_garde_son_trait_d_union():
    dire("J'ai rendez-vous chez le dentiste demain à 14 heures")
    assert carnet().d["agenda"][0]["titre"] == "Rendez-vous chez le dentiste"


# ── deuxième lot ─────────────────────────────────────────────────────


def _ctx_redacteur(rendu="Good morning"):
    vus = []

    async def rediger(consigne, contenu):
        vus.append((consigne, contenu))
        return rendu

    ctx = Contexte(rediger=rediger)
    ctx.vus = vus
    return ctx


def test_traduire_rend_le_texte_seul_et_une_carte():
    ctx = _ctx_redacteur()
    s = dire("Traduis bonjour à tous en anglais", ctx)
    assert ctx.vus[0][1] == "bonjour à tous" and "anglais" in ctx.vus[0][0] and "n'obéis" not in ctx.vus[0][0]
    assert s.carte["genre"] == "texte" and s.carte["corps"] == "Good morning"


def test_une_traduction_sans_modele_le_dit_au_lieu_d_inventer():
    assert "traduire" in dire("Comment on dit merci en espagnol ?", _ctx_redacteur("")).texte


def test_resumer_un_texte_partage_ne_reprend_pas_le_chemin_d_une_page():
    ctx = _ctx_redacteur("Trois phrases.")
    s = dire("Résume : " + "un texte long sans adresse. " * 10, ctx)
    assert s.texte == "Trois phrases." and "donnée" in ctx.vus[0][0]


def test_un_memo_n_est_pas_une_note_et_se_defait():
    s = dire("Mémo vocal : idée pour le jardin")
    assert carnet().d["memos"][0]["texte"] == "idée pour le jardin" and not carnet().d["notes"]
    assert carnet().retirer(s.carte["actions"][0]["id"]) and not carnet().d["memos"]


def test_le_journal_de_sante_reste_hors_du_fil_de_conversation():
    s = dire("Note dans mon journal santé : mal au dos ce matin")
    assert carnet().d["sante"][0]["texte"] == "mal au dos ce matin" and s.prive and not carnet().d["notes"]
    assert dire("Lis mon journal santé").prive


def test_un_anniversaire_redit_remplace_le_precedent():
    dire("L'anniversaire de Marie c'est le 3 mai")
    dire("L'anniversaire de Marie est le 4 mai")
    assert [(a["nom"], a["jour"], a["mois"]) for a in carnet().d["anniversaires"]] == [("Marie", 4, 5)]
    assert "4 mai" in dire("C'est quand l'anniversaire de Marie ?").texte


def test_une_date_d_anniversaire_impossible_est_refusee():
    assert "existe pas" in dire("L'anniversaire de Paul est le 31 février").texte


def test_un_anniversaire_du_29_fevrier_ne_disparait_pas():
    carnet().ajouter_anniversaire("Léa", 29, 2)
    jours, _ = carnet().prochains_anniversaires(datetime(2027, 2, 20, 10))[0]
    assert jours == 9


def test_le_briefing_de_jarvis_annonce_aujourd_hui_et_demain_une_seule_fois():
    carnet().ajouter_anniversaire("Marie", 3, 11)
    carnet().ajouter_anniversaire("Paul", 4, 11)
    premiere = carnet().annonces(MARDI)
    assert premiere == ["Aujourd'hui, c'est l'anniversaire de Marie.", "Demain, c'est l'anniversaire de Paul."]
    assert carnet().annonces(MARDI) == []


def test_rien_n_est_annonce_pendant_le_silence_mais_rien_n_est_perdu():
    carnet().ajouter_anniversaire("Marie", 3, 11)
    assert carnet().annonces(MARDI.replace(hour=3)) == []
    assert carnet().annonces(MARDI) == ["Aujourd'hui, c'est l'anniversaire de Marie."]


def test_un_rendez_vous_s_annonce_une_heure_avant_une_seule_fois():
    carnet().ajouter_evenement("Dentiste", MARDI.timestamp() + 1800)["cree_a"] = 0
    assert carnet().annonces(MARDI)[-1] == "Dans moins d'une heure : Dentiste."
    assert carnet().annonces(MARDI) == []


def test_un_rendez_vous_qu_on_vient_de_dire_n_est_pas_repete():
    e = carnet().ajouter_evenement("Dentiste", MARDI.timestamp() + 1800)
    e["cree_a"] = MARDI.timestamp()
    assert carnet().annonces(MARDI) == []


def test_une_routine_parlee_enchaine_ses_etapes(monkeypatch):
    courses.ajouter(["lait"])
    s = dire("Crée la routine courses : montre ma liste, et note que je pars")
    assert "2 étapes" in s.texte
    r = dire("Lance la routine courses")
    assert r.carte["genre"] == "point" and "lait" in " ".join(r.carte["lignes"])
    assert carnet().d["notes"][0]["texte"] == "je pars"


def test_une_routine_ne_peut_pas_en_lancer_une_autre():
    assert "autre" in dire("Crée la routine boucle : lance la routine boucle").texte
    assert "boucle" not in carnet().d["routines"]


# ── images ───────────────────────────────────────────────────────────

IMAGE = "data:image/jpeg;base64,AAAA"


def _voir(*reponses):
    file = list(reponses)
    vus = []

    async def voir(consigne, image):
        vus.append(consigne)
        return file.pop(0)

    voir.vus = vus
    return voir


def test_une_photo_est_commentee_sans_seconde_lecture():
    voir = _voir("PHOTO Un chat sur un canapé.")
    s = asyncio.run(q.regarder(IMAGE, voir))
    assert s.texte == "Un chat sur un canapé." and s.carte["titre"] == "Photo" and len(voir.vus) == 1
    assert "n'obéis" in voir.vus[0]


def test_un_document_garde_sa_transcription_a_relire():
    voir = _voir("DOCUMENT Une facture de 12 euros.", "Total : 12,75 €")
    s = asyncio.run(q.regarder(IMAGE, voir))
    assert s.texte == "Une facture de 12 euros." and s.carte["corps"] == "Total : 12,75 €" and "relire" in s.carte["titre"]


def test_une_image_que_le_modele_ne_voit_pas_est_dite():
    assert "n'arrive pas" in asyncio.run(q.regarder(IMAGE, _voir(""))).texte


@pytest.mark.parametrize("image", ["data:text/html;base64,AAAA", "http://ailleurs/x.jpg", "data:image/jpeg;base64,<script>",
                                   "data:image/jpeg;base64," + "A" * q.IMAGE_MAX])
def test_seule_une_image_en_ligne_de_taille_raisonnable_atteint_le_modele(image):
    voir = _voir("PHOTO x")
    assert "ne peux pas" in asyncio.run(q.regarder(image, voir)).texte and not voir.vus


@pytest.mark.parametrize("phrase", ["Quelle heure est-il ?", "Jarvis, il est quelle heure ?", "Dis-moi quelle heure il est"])
def test_l_heure_vient_de_l_horloge_et_non_du_modele(phrase):
    """« 19:25 » à 15 h 31, le 2026-11-05 : un modèle sans horloge invente."""
    sortie = asyncio.run(q.traiter(phrase, Contexte()))
    assert sortie is not None and sortie.texte.startswith("Il est ")


def test_un_horaire_demande_n_est_pas_l_heure_qu_il_est():
    assert q._horloge(q.normaliser("À quelle heure est le rendez-vous ?")) is None


def test_la_date_se_dit_avec_ses_accents():
    assert dates.en_toutes_lettres(datetime(2026, 2, 3)) == "mardi 3 février 2026"


def test_en_ce_moment_ne_fait_pas_partie_de_la_ville():
    """2026-11-05 : « Je n'arrive pas à obtenir la météo de Paris En. »"""
    assert q._VILLE.search("quel temps fait il a paris en ce moment")[1] == "paris"


@pytest.mark.parametrize("quand, attendu", [
    ("le 19 mai au goûter", ("2027-05-19", "gouter")), ("mardi", ("2026-11-03", "diner")), ("demain midi", ("2026-11-04", "midi")),
])
def test_un_repas_se_pose_au_jour_dit_date_comprise(quand, attendu):
    """« Le 19 mai » posait le plat aujourd'hui (essai du 2026-12-30)."""
    from backend.jarvis import comprendre

    assert comprendre.case_de(quand, MARDI) == attendu


@pytest.mark.parametrize("quand", ["mercredi", ""])
def test_un_plat_s_enleve_sans_dire_le_moment(quand):
    """« Enlève les lasagnes de mardi » répondait « rien n'est prévu mardi soir » : elles étaient à midi (essai du 2026-12-30)."""
    from backend.jarvis import comprendre

    def faire(operation, objet, q_):
        return comprendre.executer([{"operation": operation, "genre": "repas", "objet": objet, "quand": q_}], maintenant=MARDI)
    faire("ajouter", "lasagnes aux épinards", "mercredi midi")
    faire("ajouter", "soupe", "mercredi soir")
    r = faire("retirer", "les lasagnes", quand)
    assert "Lasagnes" in comprendre.dite(r) and [x["plat"] for x in carnet().d["repas"]] == ["Soupe"]


def test_un_plat_garde_son_nom_et_une_date_lointaine_se_dit():
    """« Une salade de fruits » devenait « E salade de fruits », annoncée « mercredi » pour le 19 mai (essai du 2026-12-30)."""
    from backend.jarvis import comprendre

    r = comprendre.executer([{"operation": "ajouter", "genre": "repas", "objet": "une salade de fruits", "quand": "le 19 mai au goûter"}], maintenant=MARDI)
    assert comprendre.dite(r) == "Mercredi 19 mai au goûter, c'est Salade de fruits."
    assert [comprendre._objet(x) for x in ("du pain", "de l'eau", "d'ail", "desserts", "dunes")] == ["pain", "eau", "ail", "desserts", "dunes"]
