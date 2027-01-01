"""Ce que Jarvis répond sur les affaires de l'opérateur, et les gestes qu'il fait dans Hermes OS. Chaque cas vient de l'essai réel du 2026-12-27."""
from __future__ import annotations

import asyncio
from datetime import date, datetime

import pytest

from backend.jarvis import dates, foyer, gestes
from backend.jarvis.cerveau import Decision
from backend.mobile.commandes import normaliser
from backend.tests.test_jarvis_direct import _monter, _tour
from backend.voice import jarvis_direct, jarvis_quotidien
from backend.voice.jarvis_quotidien import Contexte

DIMANCHE = datetime(2026, 12, 27, 18, 0)


async def _rien(_consigne: str, _contenu: str) -> str:
    raise AssertionError("rien à rédiger : la réponse est un fait, ou une absence")


def _dire(sujet: str, phrase: str = "?", *, complet: bool = True, cherche: str = "", jour: str = "", rediger=_rien) -> foyer.Dit:
    return asyncio.run(foyer.dire({"sujet": sujet, "cherche": cherche, "jour": jour}, phrase, rediger, complet=complet))


@pytest.mark.parametrize("phrase", ["Est-ce que j'ai reçu des mails importants ?", "Je crois que j'ai compris.", "Qu'est-ce que j'ai mal au dos !"])
def test_que_j_ai_ne_suffit_pas_a_demander_l_agenda(phrase):
    assert asyncio.run(jarvis_quotidien.traiter(phrase, Contexte())) is None


@pytest.mark.parametrize("phrase, debut, nom", [
    ("J'ai quelque chose de prévu samedi ?", datetime(2027, 1, 2), "Samedi 2"), ("Qu'est-ce que j'ai demain ?", datetime(2026, 12, 28), "Demain"),
    ("Qu'ai-je après-demain ?", datetime(2026, 12, 29), "Après-demain"), ("Mon agenda", datetime(2026, 12, 27), "Aujourd'hui"),
    ("Mon agenda de la semaine", datetime(2026, 12, 27), "Cette semaine"), ("Et le week-end prochain ?", datetime(2027, 1, 2), "Ce week-end")])
def test_l_agenda_porte_sur_le_jour_dit(phrase, debut, nom):
    trouve, _fin, dit = dates.periode_ou_aujourdhui(normaliser(phrase), DIMANCHE)
    assert (trouve, dit) == (debut, nom)


def test_ce_qui_n_est_pas_relie_se_dit(monkeypatch):
    from backend.quotidien import connexions

    monkeypatch.setattr(connexions, "lire", lambda genre: {})
    assert "n'est pas reliée" in _dire("courriels").texte
    assert "n'est pas reliée" in _dire("appareils", "Éteins la lumière du salon.").texte


def test_sans_menu_prevu_jarvis_n_en_invente_pas(monkeypatch):
    from backend.quotidien import semaine

    vide = {"jours": [{"date": date.today().isoformat(), "nom": "Dimanche", "moments": {"diner": None}}]}
    monkeypatch.setattr(semaine, "lire", lambda *_a: vide)
    assert _dire("repas", "Qu'est-ce qu'on mange ce soir ?").texte.startswith("Rien n'est prévu pour ce soir")


def test_le_repas_prevu_se_dit(monkeypatch):
    from backend.quotidien import semaine

    prevu = {"jours": [{"date": date.today().isoformat(), "nom": "Dimanche", "moments": {"diner": {"plat": "Gratin de courge"}}}]}
    monkeypatch.setattr(semaine, "lire", lambda *_a: prevu)
    assert _dire("repas").texte == "Pour ce soir, c'est Gratin de courge."


def test_un_papier_se_cherche_sur_la_phrase_et_se_repond_d_apres_son_texte(monkeypatch):
    from backend.quotidien import papiers

    rangs = [{"nom": "Facture eau", "origine": "", "texte": "Eau, 41 euros", "echeance": "", "montant": 41, "regle": False, "le": 1, "fichier": "a"},
             {"nom": "Assurance auto", "origine": "MAAF", "texte": "Échéance le 14 mars 2027", "echeance": "2027-03-14", "montant": 512, "regle": False, "le": 2, "fichier": "b"}]
    monkeypatch.setattr(papiers, "_lire", lambda: rangs)
    recu: list[str] = []

    async def rediger(_consigne: str, contenu: str) -> str:
        recu.append(contenu)
        return "Ton assurance auto arrive à échéance le 14 mars 2027."

    dit = _dire("papiers", "Quand est-ce que mon assurance auto expire ?", cherche="facture eau", rediger=rediger)
    assert "14 mars 2027" in dit.texte and "MAAF" not in dit.texte
    assert "Assurance auto" in recu[0] and dit.lignes[0] == "Assurance auto"
    assert "pas trouvé" in _dire("papiers", "Et la garantie du lave-linge ?").texte


def test_les_mails_et_les_papiers_restent_aux_appareils_complets():
    assert _dire("courriels", complet=False).texte == foyer.REFUS
    assert _dire("papiers", complet=False).texte == foyer.REFUS


def test_une_source_en_panne_ne_laisse_pas_inventer(monkeypatch):
    from backend.services import briefing

    def panne():
        raise OSError("disque")

    monkeypatch.setattr(briefing, "dernier", panne)
    assert "Je n'arrive pas" in _dire("briefing").texte


def _avec(monkeypatch, intention: str, **reponses):
    d, journal, sorties, audio = _monter(monkeypatch, transcription="Suspends la routine du briefing.", decision=Decision(intention))
    for nom, valeur in reponses.items():
        async def rendre(*_a, _v=valeur):
            return _v
        setattr(d.cerveau_factice, nom, rendre)

    async def reperes(_lire):
        return "routine : b20a, Briefing quotidien ; c31f, Veille"

    monkeypatch.setattr(gestes, "reperes", reperes)
    return d, sorties


def test_un_geste_attend_un_oui_et_se_dit_avec_son_nom(monkeypatch):
    d, _ = _avec(monkeypatch, "agir", geste={"action": "routines.suspendre", "parametres": [{"nom": "routine", "valeur": "b20a"}]})
    faits: list = []
    monkeypatch.setattr(gestes, "faire", lambda *a: faits.append(a))
    asyncio.run(_tour(d))
    commande, arguments = d.outils.proposes[0]
    assert commande == "cockpit.agir" and arguments["params"] == {"routine": "b20a"} and not faits
    assert gestes.decrire("routines.suspendre", {"routine": "b20a"}, arguments["reperes"]) == "Suspendre une routine : Briefing quotidien"


@pytest.mark.parametrize("choix", [{"action": "routines.suspendre", "parametres": [{"nom": "routine", "valeur": "inventee"}]},
                                   {"action": "routines.suspendre", "parametres": []}])
def test_un_identifiant_invente_ou_absent_ne_part_pas(monkeypatch, choix):
    d, sorties = _avec(monkeypatch, "agir", geste=choix)
    asyncio.run(_tour(d))
    assert not d.outils.proposes
    assert any("précision" in str(m.get("texte")) for m in sorties)


def test_un_appareil_restreint_n_agit_pas(monkeypatch):
    d, sorties = _avec(monkeypatch, "agir", geste={"action": "studio.file", "parametres": []})
    d.outils.complet = False
    asyncio.run(_tour(d))
    assert not d.outils.proposes and any(m.get("texte") == foyer.REFUS for m in sorties)


def test_le_catalogue_vocal_existe_et_n_ecrit_ni_code_ni_document():
    assert set(gestes._catalogue()) == set(gestes.PERMISES)
    assert not [n for n in gestes.PERMISES if n.split(".")[0] in ("amelioration", "fichiers", "applications", "chat")]


def test_une_action_hors_de_la_liste_vocale_est_refusee():
    assert asyncio.run(gestes.faire("amelioration.installer", {}))[0] is False


def test_une_reponse_recopiee_de_la_precedente_est_redemandee(monkeypatch):
    ancienne = "Salut Camille, ça va bien. Et toi, tout roule après cette semaine de fin d'année ?"
    d, _, sorties, _ = _monter(monkeypatch, transcription="Explique-moi comment fonctionne une éolienne.", lecture_texte=ancienne)
    vus: list = []

    async def rediger(messages: list):
        vus.append(messages[-1]["content"])
        for mot in (ancienne if len(vus) == 1 else "Le vent pousse les pales, qui font tourner un alternateur.").split(" "):
            yield mot + " "

    d.cerveau_factice.rediger = rediger
    d._echanges = [("Salut Jarvis, ça va ?", ancienne)]
    asyncio.run(_tour(d))
    dits = [m["texte"] for m in sorties if m.get("type") == "reponse"]
    assert len(vus) == 2 and "autre question" in vus[1]
    assert not any("tout roule" in t for t in dits) and "alternateur" in dits[-1]


def test_repete_a_le_droit_de_repeter(monkeypatch):
    ancienne = "Le Stade Lavallois a fait match nul à Annecy, trois partout, lors de la quatorzième journée."
    d, _, sorties, _ = _monter(monkeypatch, transcription="Tu peux répéter ?", lecture_texte=ancienne)
    d._echanges = [("Le résultat ?", ancienne)]
    asyncio.run(_tour(d))
    assert len(d.cerveau_factice.redactions) == 1 and "Lavallois" in [m["texte"] for m in sorties if m.get("type") == "reponse"][-1]


def test_deux_reponses_qui_commencent_pareil_sortent_entieres(monkeypatch):
    d, _, sorties, _ = _monter(monkeypatch, transcription="Et la nuit ?", lecture_texte="Parce que la lumière du soleil n'éclaire plus notre côté.")
    d._echanges = [("Pourquoi le ciel est bleu ?", "Parce que la lumière bleue se disperse bien plus que la rouge dans l'atmosphère.")]
    asyncio.run(_tour(d))
    assert [m["texte"] for m in sorties if m.get("type") == "reponse"][-1].strip() == "Parce que la lumière du soleil n'éclaire plus notre côté."
    assert jarvis_direct._recopie("Parce que la lumière", d._echanges[0][1])


def test_l_historique_redit_ce_qui_a_ete_envoye(monkeypatch):
    """Remis sans ses notes, l'échange d'avant échappait au cache et se relisait à chaque tour (2026-12-27)."""
    d, _, _, _ = _monter(monkeypatch, transcription="Et la nuit ?", lecture_texte="Il fait noir.")
    premier = d._messages("Pourquoi le ciel est bleu ?", "des notes")
    asyncio.run(_deux_tours(d, "Pourquoi le ciel est bleu ?", "des notes"))
    suivant = d._messages("Et la nuit ?", "")
    assert suivant[1]["content"].split("\n\n")[1:] == premier[-1]["content"].split("\n\n")[1:]


async def _deux_tours(d, question, notes):
    d._lancer_flux(question, notes)
    d._abandonner_flux()
    d._echanges = [(question, "Parce que.")]


@pytest.mark.parametrize("notes, avant", [("", True), ("x" * 2000, False)])
def test_beaucoup_de_notes_laissent_passer_l_aiguillage_d_abord(monkeypatch, notes, avant):
    d, _, _, _ = _monter(monkeypatch, transcription="Le briefing parlait de quoi ?", lecture_texte="De jeux.")

    async def du_tour(_q):
        return notes

    vus = []
    vrai = d.cerveau_factice.aiguiller

    async def aiguiller(*a, **k):
        vus.append(d._flux is not None)
        return await vrai(*a, **k)

    monkeypatch.setattr(d, "_notes_du_tour", du_tour)
    monkeypatch.setattr(d.cerveau_factice, "aiguiller", aiguiller)
    asyncio.run(_tour(d))
    assert vus == [avant]
