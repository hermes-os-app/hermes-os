"""Le carnet compris par le sens, les rappels qui reviennent, l'état de Hermes OS et la réponse coupée (2026-12-25)."""
from __future__ import annotations

import asyncio
from datetime import datetime

import pytest

from backend.jarvis import comprendre, dates, maison
from backend.jarvis import carnet as module_carnet
from backend.jarvis.carnet import Carnet, carnet
from backend.voice import jarvis_quotidien as q
from backend.voice.jarvis_quotidien import Contexte

MARDI = datetime(2026, 11, 3, 10, 0)


@pytest.fixture(autouse=True)
def carnet_vide(tmp_path, monkeypatch):
    from backend.core import etat

    monkeypatch.setattr(etat, "chemin", lambda *p: _chemin(tmp_path, *p))
    module_carnet.remplacer(None)
    yield
    module_carnet.remplacer(None)


def _chemin(racine, *parties):
    p = racine.joinpath(*parties)
    p.parent.mkdir(parents=True, exist_ok=True)
    return p


def d(operation, genre, objet="", quand=""):
    return {"operation": operation, "genre": genre, "objet": objet, "quand": quand}


def faire(*demandes, **k):
    return comprendre.executer(list(demandes), maintenant=MARDI, **k)


# ── le moment ────────────────────────────────────────────────────────

@pytest.mark.parametrize("phrase, attendu", [
    ("dans un quart d heure", datetime(2026, 11, 3, 10, 15)),
    ("dans une demi heure", datetime(2026, 11, 3, 10, 30)),
    ("dans trois quarts d heure", datetime(2026, 11, 3, 10, 45)),
    ("dans deux heures et demie", datetime(2026, 11, 3, 12, 30)),
    # « huit heures du soir » donnait 8 h du matin.
    ("a huit heures du soir", datetime(2026, 11, 3, 20, 0)),
    ("a trois heures de l apres midi", datetime(2026, 11, 3, 15, 0)),
    ("jeudi soir a dix neuf heures trente", datetime(2026, 11, 5, 19, 30)),
    ("demain soir", datetime(2026, 11, 4, 19, 0)),
    ("a huit heures moins le quart", datetime(2026, 11, 4, 7, 45)),
    ("midi et demi", datetime(2026, 11, 3, 12, 30)),
    ("ce week end", datetime(2026, 11, 7, 9, 0)),
    # Dit en novembre, « le 31 » levait une erreur ou ne se comprenait pas.
    ("le 31", datetime(2026, 12, 31, 9, 0)),
    ("le 29 fevrier", datetime(2028, 2, 29, 9, 0)),
])
def test_le_moment_dit_comme_on_parle(phrase, attendu):
    assert dates.quand(phrase, MARDI)[0] == attendu


@pytest.mark.parametrize("phrase, premieres, rythme", [
    ("tous les lundis a huit heures", [datetime(2026, 11, 9, 8, 0)], "semaine"),
    ("chaque matin a sept heures", [datetime(2026, 11, 4, 7, 0)], "jour"),
    ("le cinq de chaque mois", [datetime(2026, 11, 5, 9, 0)], "mois"),
    ("du lundi au vendredi a 7h30", [datetime(2026, 11, 4, 7, 30)], "jours ouvrés"),
    ("tous les lundis et jeudis a 18 h", [datetime(2026, 11, 9, 18, 0), datetime(2026, 11, 5, 18, 0)], "semaine"),
    ("demain matin", [datetime(2026, 11, 4, 9, 0)], ""),
    # Un rythme inconnu se dit : un rappel qui ne sonnerait qu'une fois serait un rappel manqué.
    ("tous les deux jours", [], "?"),
])
def test_les_rythmes(phrase, premieres, rythme):
    assert dates.echeances(phrase, MARDI) == (premieres, rythme)


def test_le_31_revient_le_dernier_jour_des_mois_courts():
    assert dates.suivante(datetime(2027, 1, 31, 9), "mois") == datetime(2027, 2, 28, 9)
    assert dates.suivante(datetime(2026, 11, 6, 9), "jours ouvrés") == datetime(2026, 11, 9, 9)


# ── les rappels qui reviennent ───────────────────────────────────────

def test_tous_les_lundis_sonne_chaque_lundi():
    """« Tous les lundis à 8 h » ne posait qu'un rappel, qui ne revenait jamais."""
    r = faire(d("ajouter", "rappel", "sortir le bac jaune", "tous les lundis à huit heures"))
    assert "chaque semaine" in comprendre.dite(r)
    lundi = datetime(2026, 11, 9, 8, 0).timestamp()
    assert [e["texte"] for e in carnet().echus(lundi)] == ["sortir le bac jaune"]
    assert carnet().echus(lundi + 60) == []
    assert Carnet().rappels()[0]["echeance"] == datetime(2026, 11, 16, 8, 0).timestamp()


def test_un_pc_eteint_dix_jours_ne_sonne_qu_une_fois():
    carnet().ajouter_rappel("vitamines", datetime(2026, 11, 4, 7).timestamp(), repete="jour")
    assert len(carnet().echus(datetime(2026, 11, 14, 12).timestamp())) == 1
    assert carnet().rappels()[0]["echeance"] == datetime(2026, 11, 15, 7).timestamp()


# ── les demandes ─────────────────────────────────────────────────────

def test_plusieurs_choses_en_une_phrase_s_annulent_ensemble():
    r = faire(d("ajouter", "article", "des tomates"), d("ajouter", "article", "du café"), d("ajouter", "minuteur", "", "huit minutes"))
    assert comprendre.dite(r) == "Tomates et café ajoutés à la liste. Minuteur lancé pour 8 minutes."
    ident = comprendre.carte(r)["actions"][0]["id"]
    assert len(ident.split(",")) == 3 and all(carnet().retirer(x) for x in ident.split(","))


def test_sans_moment_on_demande_puis_la_reponse_complete():
    r = faire(d("ajouter", "rappel", "appeler le garage"))
    assert r.en_attente and carnet().rappels() == [] and "quand" in comprendre.dite(r).lower()
    assert comprendre.completer(r.en_attente, "raconte-moi une blague") is None
    demande = comprendre.completer(r.en_attente, "demain à dix heures")
    faire(demande)
    assert carnet().rappels()[0]["texte"] == "appeler le garage"


def test_plutot_a_19_heures_garde_le_jour_et_c_est_jeudi_garde_l_heure():
    r = faire(d("ajouter", "evenement", "dentiste", "mercredi à quinze heures"))
    faire(d("modifier", "evenement", "", "dix-neuf heures"), dernier_id=r.dernier)
    assert carnet().d["agenda"][0]["debut"] == datetime(2026, 11, 4, 19).timestamp()
    faire(d("modifier", "evenement", "", "jeudi"), dernier_id=r.dernier)
    assert carnet().d["agenda"][0]["debut"] == datetime(2026, 11, 5, 19).timestamp()
    assert len(carnet().d["agenda"]) == 1


def test_rappelle_le_moi_dans_dix_minutes_reprend_le_rappel_sonne():
    """Il enregistrait « ton rappel », sans dire lequel."""
    faire(d("ajouter", "rappel", "", "dans dix minutes"), dernier_rappel=("sortir le linge", MARDI.timestamp() - 30))
    assert carnet().rappels()[0]["texte"] == "sortir le linge"


def test_retirer_par_le_nom_par_le_jour_et_jamais_au_hasard():
    faire(d("ajouter", "rappel", "sortir les poubelles", "ce soir"), d("ajouter", "rappel", "payer la cantine", "demain"),
          d("ajouter", "evenement", "garagiste", "vendredi à 14 h"), d("ajouter", "souvenir", "la chaudière a été révisée"))
    assert "Dis-moi lequel" in comprendre.dite(faire(d("retirer", "rappel")))
    assert "ne trouve pas" in comprendre.dite(faire(d("retirer", "rappel", "le dentiste")))
    faire(d("retirer", "rappel", "poubelles"), d("retirer", "evenement", "mon rendez-vous", "de vendredi"), d("retirer", "note", "chaudière"))
    assert [e["texte"] for e in carnet().rappels()] == ["payer la cantine"]
    assert carnet().d["agenda"] == [] and carnet().d["souvenirs"] == []


def test_lire_une_periode():
    faire(d("ajouter", "evenement", "garagiste", "vendredi à 14 h"), d("ajouter", "evenement", "piscine", "le 25 novembre"))
    dit = comprendre.dite(faire(d("lire", "evenement", "", "cette semaine")))
    assert "garagiste" in dit.lower() and "piscine" not in dit.lower()
    assert "rien" in comprendre.dite(faire(d("lire", "evenement", "", "demain")))


def test_ce_qui_n_est_pas_pour_le_carnet_ne_s_y_ecrit_pas():
    """« … et dis-moi quel temps il fera demain » s'écrivait aussi comme une note."""
    demandes, reste = comprendre.propres({"demandes": [d("ajouter", "minuteur", "", "dix minutes"), d("ajouter", "autre", "quel temps fera-t-il ?"),
                                                       d("ajouter", "minuteur", "", "dix minutes"), {"genre": "inconnu"}]})
    assert [x["genre"] for x in demandes] == ["minuteur"] and reste == "quel temps fera-t-il ?"


# ── la règle rapide ou le sens ───────────────────────────────────────

@pytest.mark.parametrize("phrase, regle", [
    ("mets un minuteur de dix minutes", True), ("ajoute du lait à la liste de courses", True),
    ("rappelle-moi de sortir les poubelles ce soir à vingt heures", True), ("lis ma liste de courses", True),
    # Chacune de ces phrases a été mal servie par les règles.
    ("n'oublie pas de me dire à dix-huit heures de sortir le linge", False),
    ("pourquoi on n'a plus de dinosaures", False), ("explique-moi pourquoi on oublie ses rêves", False),
    ("tous les lundis à huit heures rappelle-moi de sortir le bac jaune", False),
    ("mets un minuteur de huit minutes et ajoute des tomates à la liste", False),
    ("rappelle-moi demain à dix heures d'appeler la banque et ajoute du café sur la liste", False),
    ("c'est quoi un minuteur pomodoro", False),
    # La météo répondait, et le minuteur se perdait.
    ("mets un minuteur de deux minutes et dis-moi quel temps il fera demain", False),
])
def test_une_phrase_ambigue_va_au_sens(phrase, regle):
    assert (asyncio.run(q.traiter(phrase, Contexte(), au_sens=True)) is not None) is regle


def test_sans_modele_les_regles_servent_encore():
    assert asyncio.run(q.traiter("on n'a plus de beurre", Contexte())) is not None


# ── l'état de Hermes OS ──────────────────────────────────────────────

ETATS = {"/studio/queue": {"en_cours": 1, "en_attente": 3}, "/studio/night": {}, "/factory/etat": {"actifs": 0, "par_etat": {"BLOCKED": 18}},
         "/stockage": {"disque": {"libre": 80e9, "total": 690e9}}, "/security/approvals": [{"status": "used"}],
         "/bridge/agent/routines": {"elements": []}, "/banc": {"active": {"id": "x"}, "passes": [{"statut": "en_attente"}]}}


async def _lire(chemin):
    return ETATS[chemin]


def test_l_etat_de_hermes_os_vient_des_routes_pas_du_modele():
    dit = " ".join(asyncio.run(maison.dire("tout", _lire)))
    for morceau in ("1 rendu en cours, 3 en attente", "18 bloqués", "80 gigaoctets", "Rien n'attend ton accord", "1 mesure en attente"):
        assert morceau in dit, dit


def test_un_service_muet_se_dit():
    async def panne(chemin):
        raise OSError("coupé")

    assert asyncio.run(maison.dire("studio", panne)) == ["Je n'arrive pas à lire l'état pour le Studio."]


# ── le tour complet ──────────────────────────────────────────────────

def _direct(monkeypatch, transcription, decision, demandes=(), reste="", **k):
    from backend.tests.test_jarvis_direct import _monter

    d_, journal, sorties, audio = _monter(monkeypatch, transcription=transcription, decision=decision, **k)

    async def lire(phrase, dernier):
        return list(demandes), reste

    async def sujet(phrase):
        return "disque"

    d_.cerveau_factice.demandes, d_.cerveau_factice.sujet = lire, sujet
    return d_, sorties


def _dits(sorties):
    return [s["texte"] for s in sorties if s.get("type") == "reponse" and s.get("fin")]


def test_une_demande_libre_arrive_au_carnet(monkeypatch):
    from backend.jarvis.cerveau import Decision
    from backend.tests.test_jarvis_direct import _tour

    d_, sorties = _direct(monkeypatch, "Il faudrait racheter du sel.", Decision("carnet"), [d("ajouter", "article", "du sel")])
    asyncio.run(_tour(d_))
    assert [a["texte"] for a in carnet().a_acheter()] == ["sel"]
    assert _dits(sorties) == ["Sel ajouté à la liste."]


def test_la_question_pour_quand_se_complete_a_la_phrase_suivante(monkeypatch):
    from backend.jarvis.cerveau import Decision

    d_, sorties = _direct(monkeypatch, "", Decision("carnet"), [d("ajouter", "rappel", "appeler le garage")])

    async def scenario():
        await d_.demarrer()
        await d_._aiguiller("faudrait que tu me rappelles le garage", parle=False)
        await d_._aiguiller("demain à dix heures", parle=False)

    asyncio.run(scenario())
    assert [e["texte"] for e in carnet().rappels()] == ["appeler le garage"]
    assert len(d_.cerveau_factice.aiguillages) == 1


def test_l_etat_de_la_maison_ne_lance_pas_de_mission(monkeypatch):
    from backend.jarvis.cerveau import Decision
    from backend.tests.test_jarvis_direct import _tour

    async def dire(sujet):
        return [f"état : {sujet}"]

    monkeypatch.setattr(maison, "dire", dire)
    d_, sorties = _direct(monkeypatch, "Il reste de la place sur le disque ?", Decision("maison"))
    asyncio.run(_tour(d_))
    assert _dits(sorties) == ["état : disque"]


def test_une_reponse_coupee_reste_dans_le_fil(monkeypatch):
    """Coupé en pleine réponse, Jarvis perdait la question et ce qu'il avait dit : « continue » ne portait sur rien."""
    from backend.jarvis.cerveau import Decision

    d_, _ = _direct(monkeypatch, "Raconte la chute de Rome", Decision("discuter"),
                    lecture_texte="Rome tombe en 476. Le dernier empereur est déposé. Odoacre prend le pouvoir. ")

    async def scenario():
        await d_.demarrer()
        d_._memoire_factice = None
        d_.tour_voix(b"\0\0" * 8000)
        await d_._tour
        await asyncio.sleep(0)
        # Trois phrases envoyées ; la première seule a eu le temps de se jouer.
        import time
        maintenant = time.monotonic()
        d_._prononce = [("Rome tombe en 476.", maintenant - 1), ("Le dernier empereur est déposé.", maintenant + 2),
                        ("Odoacre prend le pouvoir.", maintenant + 4)]
        d_._parle_jusqua = maintenant + 4
        await d_.interrompre()

    asyncio.run(scenario())
    question, reponse = d_._echanges[-1]
    assert "Rome" in question and "déposé" in reponse and "Odoacre" not in reponse and "coupé" in reponse


def test_une_hesitation_ne_laisse_pas_de_trace(monkeypatch):
    from backend.jarvis.cerveau import Decision

    d_, _ = _direct(monkeypatch, "Bonjour", Decision("discuter"), lecture_texte="Bonjour.")
    d_._prononce = []
    d_._retenir_la_coupure("Compare Ollama et")
    assert d_._echanges == []


def test_annuler_le_linge_ne_retire_pas_le_bac_jaune():
    """Premier essai réel, 2026-12-25 : un seul mot commun, « sortir », suffisait à retirer le mauvais rappel."""
    faire(d("ajouter", "rappel", "sortir le bac jaune", "tous les lundis à huit heures"))
    assert "ne trouve pas" in comprendre.dite(faire(d("retirer", "rappel", "sortir le linge")))
    faire(d("ajouter", "rappel", "me dire de sortir le linge", "ce soir"))
    faire(d("retirer", "rappel", "le rappel du linge"))
    assert [e["texte"] for e in carnet().rappels()] == ["sortir le bac jaune"]


def test_un_modele_en_retard_n_affirme_pas_avoir_note(monkeypatch):
    """Premier essai réel : l'aiguillage a dépassé son délai, et la conversation a répondu « c'est noté » sans rien écrire."""
    from backend.jarvis.cerveau import Decision
    from backend.tests.test_jarvis_direct import _tour

    d_, sorties = _direct(monkeypatch, "On n'a plus de beurre.", Decision("discuter", sure=False), lecture_texte="C'est noté !")
    asyncio.run(_tour(d_))
    assert [a["texte"] for a in carnet().a_acheter()] == ["beurre"] and _dits(sorties) == ["Beurre ajouté à la liste."]
    from backend.jarvis.reglages import reglages

    assert "ne dis jamais que quelque chose est noté" in " ".join(reglages()["cerveau"]["consigne"].split())
