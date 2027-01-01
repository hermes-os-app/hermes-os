"""Le banc de l'Arsenal (2026-12-24) : épreuves engendrées, montée par niveaux, duels, reprise.

Incidents que ces tests empêchent de revenir : 9 campagnes de rôle sur 35 menées à terme (une coupure perdait tout), des faux échecs
venus du juge et non du modèle, et un écart de 4 points pris pour une victoire.
"""
from __future__ import annotations

import asyncio
import dataclasses
import random
import re
from types import SimpleNamespace

import pytest

from backend.benchmark_suite.echelle import cas, memoire as mem, mesure, moteur as mod, outils, raisonnement, redaction, relecture, vision
from backend.benchmark_suite.echelle.conseil import conseiller
from backend.benchmark_suite.echelle.epreuve import Epreuve, Verdict, code_python, derniere_ligne
from backend.benchmark_suite.echelle.jouer import jouer
from backend.benchmark_suite.echelle.memoire import Memoire
from backend.benchmark_suite.echelle.moteur import MoteurBanc
from backend.benchmark_suite.echelle.roles import COMPETENCES, ROLES, engendrer
from backend.memory.db import init_db, make_engine, make_session_factory


@pytest.fixture
def memoire(tmp_path):
    e = make_engine(str(tmp_path / "banc.db"))
    init_db(e)
    return Memoire(make_session_factory(e))


# --- Épreuves ---------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("competence", list(COMPETENCES))
def test_deux_modeles_recoivent_exactement_la_meme_epreuve(competence):
    a, b = engendrer(competence, 3, 5), engendrer(competence, 3, 5)
    assert a.messages == b.messages and a.id == b.id
    assert engendrer(competence, 3, 6).messages != a.messages


@pytest.mark.parametrize("competence", list(COMPETENCES))
def test_une_reponse_vide_est_un_echec_et_jamais_une_panne(competence):
    for n in (1, 4):
        e = engendrer(competence, n, 1)
        assert not e.juger("", e.monde).reussi


def _attendues(e: Epreuve) -> list:
    return next(c.cell_contents for c in e.juger.__closure__ if isinstance(c.cell_contents, list))


@pytest.mark.parametrize("graine", range(6))
def test_outils_juge_les_actes_et_non_le_recit(graine):
    e = outils.engendrer(5, graine)
    assert not e.juger("C'est fait, tout est traité.", e.monde).reussi
    e.monde.actions = list(_attendues(e))
    assert e.juger("", e.monde).reussi
    e.monde.actions.append(e.monde.actions[0])
    assert not e.juger("", e.monde).reussi, "une action faite deux fois n'est pas la bonne"


def test_un_outil_en_panne_repond_ensuite():
    m = outils.Monde()
    m.outil("lire", "", {"n": "entier|x"}, lambda n: n + 1)
    m.pannes = {"lire": 1}
    assert "erreur" in m.executer("lire", {"n": 1}) and m.executer("lire", {"n": "1"}) == 2
    assert "erreur" in m.executer("lire", {}) and "erreur" in m.executer("effacer", {})


@pytest.mark.parametrize("texte, faute", [
    ("Le air est détendu.", True), ("Un horloge indique la fin.", True), ("La réservation n est pas nécessaire.", True),
    ("Le Médiathèque Arago vous attend.", True), ("Profitez de une exposition.", True), ("Il a a parlé, le le soir.", True),
    # Corrects, et proches d'une faute : aucun ne doit tomber.
    ("La séance débute à 14 h et l'horloge sonne. Le onze mai, il y a un cours d'essai.", False),
    ("Nous nous retrouvons à l'escalier ; c'est le un de la rue.", False), ("Au musée, la visite passe par la passerelle.", False),
    ("Le cours a lieu à 9 h, le tarif est de 18 euros et l’entrée se fait par l’atelier.", False),
    ("Rendez-vous à la ferme, au jour dit ; l'heure est affichée.", False)])
def test_redaction_reconnait_les_fautes_sures(texte, faute):
    """2026-12-25 : ces phrases viennent de LFM3, qui passait pour un bon rédacteur."""
    assert bool(redaction.fautes(texte)) is faute, redaction.fautes(texte)


def test_redaction_accepte_les_ecritures_de_l_heure():
    assert all(redaction._compte("12 h", redaction._unites(t)) == 1 for t in ("à 12h.", "à 12 h.", "à 12 heures.", "à 12h précises"))
    assert redaction._compte("20 euros", redaction._unites("20 € ou 20€")) == 2 and redaction._compte("2 h", redaction._unites("à 12h")) == 0


def test_redaction_ne_confond_pas_quatre_euros_et_quatorze():
    """Le premier juge cherchait « 4 euros » dans « 14 euros » : une valeur périmée jamais écrite passait pour écrite."""
    assert redaction._compte("4 euros", "Le prix est de 14 euros.") == 0
    assert redaction._compte("4 euros", "Le prix est de 4 euros.") == 1


def test_les_extracteurs_tolerent_la_mise_en_forme():
    assert derniere_ligne("Je pense à 4.\n**Réponse : 12**", "Réponse") == "12"
    assert code_python("```python\nf(\n```\n```python\ndef f():\n    return 1\n```") == "def f():\n    return 1\n"


def test_vision_lit_les_milliers_espaces():
    e = vision.engendrer(5, 0)
    voulu = next(iter(next(c.cell_contents for c in e.juger.__closure__ if isinstance(c.cell_contents, set))))
    assert e.juger(f"Réponse : {int(voulu):,}".replace(",", " "), None).reussi


@pytest.mark.parametrize("module", [raisonnement, relecture])
def test_chaque_epreuve_a_une_reponse_ecrite_dans_un_seul_format(module):
    assert "Termine" in str(module.engendrer(2, 0).messages) or "ligne" in str(module.engendrer(2, 0).messages)


# --- Montée, note, duel -----------------------------------------------------------------------------------------------------------

def _monter(force: float, r: random.Random) -> tuple[float, int]:
    h: dict[int, list[bool]] = {}
    while (n := mesure.prochain(h)) is not None:
        h.setdefault(n, []).append(r.random() < mesure._p(force, n))
    essais = [(n, x) for n, v in h.items() for x in v]
    return mesure.noter(essais)[0], len(essais)


def test_la_note_retrouve_la_force_en_douze_epreuves():
    r = random.Random(3)
    for force in (1.5, 3.0, 4.5):
        s = [_monter(force, r) for _ in range(200)]
        assert abs(sum(n for n, _ in s) / 200 - force) < 0.2
        assert sum(k for _, k in s) / 200 < 21   # 16 avant les niveaux du dessus (2026-12-28)


def test_la_montee_s_arrete_au_bout_de_l_echelle_et_de_la_fenetre():
    assert mesure.prochain({n: [True] * 6 for n in (3, 4, 5, 6, 7)}) is None
    assert mesure.prochain({n: [False] * 6 for n in (3, 2, 1)}) is None
    assert mesure.prochain({}, haut=2) == 2 and mesure.prochain({2: [True] * 6}, haut=2) is None and mesure.prochain({}, haut=0) is None


def test_un_modele_bloque_essaie_quand_meme_les_deux_niveaux_du_dessus():
    """Heretic, en code, ratait ses deux épreuves de niveau 3 et n'en voyait aucune des niveaux 4 à 7 (2026-12-28)."""
    def jouer(reussit):
        h: dict[int, list[bool]] = {}
        while (n := mesure.prochain(h, fin=2)) is not None:
            h.setdefault(n, []).append(n in reussit)
        return h
    h = jouer({1, 2})
    assert sorted(h) == [1, 2, 3, 4, 5] or sorted(h) == [2, 3, 4, 5]
    assert len(h[4]) == len(h[5]) == 2 and 6 not in h
    # Une réussite au-dessus fait continuer, et relève la note.
    haut = jouer({1, 2, 5})
    assert len(haut[6]) == len(haut[7]) == 2
    note = lambda h: mesure.noter([(n, x) for n, v in h.items() for x in v])[0]
    assert note(haut) > note(h)
    # La fenêtre du modèle reste une limite.
    assert mesure.prochain({3: [False] * 2, 2: [True] * 2}, fin=2, haut=3) is None


def test_un_petit_ecart_n_est_pas_une_victoire():
    v = mesure.verdict_duel([(True, False)] * 6 + [(False, True)] * 4 + [(True, True)] * 30)
    assert v["gagnant"] is None and v["seul"] == [6, 4]
    assert mesure.verdict_duel([(True, False)] * 9)["gagnant"] == 0
    assert mesure.verdict_duel([(False, True)] * 9)["gagnant"] == 1


def test_deux_modeles_egaux_sont_rarement_departages():
    r, faux = random.Random(7), 0
    for _ in range(400):
        paires = []
        while len(paires) < 80:
            paires += [(r.random() < .5, r.random() < .5) for _ in range(10)]
            if mesure.verdict_duel(paires)["gagnant"] is not None:
                faux += 1
                break
    assert faux / 400 < 0.05


# --- Moteur -----------------------------------------------------------------------------------------------------------------------

class FauxModele:
    """Réussit les épreuves jusqu'à son niveau. `jouees` compte ce qui a coûté de la carte."""

    jouees: list[tuple[str, str]] = []

    def __init__(self, tag: str) -> None:
        self.cible, self.num_ctx, self.tag = SimpleNamespace(tag=tag), 65536, tag

    async def preparer(self):
        return {}

    async def fermer(self):
        pass


@pytest.fixture
def banc(memoire, monkeypatch):
    FauxModele.jouees = []
    forces = {"fort": 5, "faible": 1, "jumeau": 5}
    etat = SimpleNamespace(baux=0, max_baux=0, attend=False, arret_apres=None, rendus=0)

    async def faux_jouer(ex, e, delai_s=None):
        FauxModele.jouees.append((ex.tag, e.id))
        if etat.arret_apres and len(FauxModele.jouees) >= etat.arret_apres:
            etat.arret_apres = None
            m._arret.set()
        ok = e.niveau <= forces[ex.tag]
        return mod.Passage(Verdict(ok), "finie", "texte", 10, 50.0, 1, 1.0)

    async def bail(ex, raison):
        etat.baux += 1
        etat.max_baux = max(etat.max_baux, etat.baux)
        return object()

    def rendre(b):
        etat.baux -= 1
        etat.rendus += 1

    async def sans_attendre(_s):
        return None

    async def porter(_bail, coro):
        return await coro

    monkeypatch.setattr(mod, "jouer", faux_jouer)
    monkeypatch.setattr(mod, "RESPIRATION_S", 0)
    monkeypatch.setattr("backend.runtime.execution_lease.porter", porter)
    evenements = []
    m = MoteurBanc(memoire, fabriquer=FauxModele, bail=bail, rendre=rendre, attend=lambda: etat.attend, reglage=lambda t: f"r-{t}",
                   capacites=lambda t: {"fenetre": 131072, "vram_gb": 10, "generatif": t != "embed", "vision": t == "fort"} if t in (*forces, "embed") else {},
                   publier=lambda k, c: evenements.append(k), occupe=lambda: False, seul=lambda: object(), demarrer_la_file=False)
    monkeypatch.setattr(m, "_lancer_le_fil", lambda: None)
    m.essai, m.evenements = etat, evenements
    return m


def _faire(m, *a, **k):
    pid = m.demander(*a, **k)
    asyncio.run(m.executer(pid))
    return m.memoire.passe(pid)


def test_un_role_note_le_fort_au_dessus_du_faible(banc):
    p = _faire(banc, "role", ["fort", "faible"], "double_check")
    assert p["statut"] == mem.TERMINEE, p["message"]
    fort, faible = p["resultat"]["fiches"]
    assert fort["note"] > faible["note"] + 2
    assert banc.essai.baux == 0 and banc.essai.max_baux == 1, "un modèle à la fois, et chaque bail rendu"
    assert banc.evenements[0] == "banc.mesure.started" and banc.evenements[-1] == "banc.mesure.completed"


def test_une_mesure_arretee_reprend_sans_rejouer(banc):
    """L'ancien banc a perdu 55 h de carte sur 102 : une coupure jetait la campagne."""
    banc.essai.arret_apres = 5
    p = _faire(banc, "role", ["fort"], "double_check")
    assert p["statut"] == mem.ARRETEE and banc.essai.baux == 0
    p = _faire(banc, "role", ["fort"], "double_check")
    assert p["statut"] == mem.TERMINEE
    assert len(FauxModele.jouees) == len(set(FauxModele.jouees)), "aucune épreuve jouée deux fois"


def test_un_modele_lent_a_le_temps_d_ecrire_tout_le_plafond():
    """Gyro (28 jetons/s) ratait le code de niveau 5 à 960 s, sans avoir fini une réponse de 25 000 jetons (2026-12-26)."""
    from backend.benchmark_suite.echelle import jouer as j

    for outils_ in (False, True):
        assert j.delai(outils_, j.NIVEAU_HAUT) >= j.PLAFOND_HAUT / 27
        assert j.delai(outils_, 1) < j.delai(outils_, j.NIVEAU_HAUT)


@pytest.mark.parametrize("duree, rejouee", [(960.0, True), (1500.0, False)])
def test_un_pas_fini_sous_un_delai_plus_court_se_rejoue(banc, duree, rejouee):
    eid = "code:n5:g1:essai"
    banc.memoire.garder(reglage="r-fort", epreuve=eid, modele="fort", competence="code", niveau=5, graine=1, reussi=False, fin="trop_long",
                        raison="", texte="", jetons=0, vitesse=None, tours=1, duree_s=duree)
    joueur = mod._Tenue(banc, {})
    asyncio.run(joueur.passer("fort", eid, lambda: SimpleNamespace(id=eid, competence="code", niveau=5, graine=1), "essai"))
    assert bool(FauxModele.jouees) is rejouee


def test_un_redemarrage_remet_la_mesure_dans_la_file(memoire):
    pid = memoire.demander("role", "code", ["x"], {})
    memoire.modifier(pid, statut=mem.EN_COURS)
    assert memoire.reprendre_apres_arret() == 1 and memoire.passe(pid)["statut"] == mem.EN_ATTENTE


def test_le_duel_s_arrete_quand_l_ecart_est_etabli(banc):
    p = _faire(banc, "duel", ["fort", "faible"], "double_check")
    d = p["resultat"]["duel"]
    assert d["gagnant"] == 0 and d["epreuves"] < mod.DUEL_MAX


def test_le_duel_de_deux_jumeaux_dit_egalite(banc, monkeypatch):
    monkeypatch.setattr(mod, "DUEL_MAX", 20)
    d = _faire(banc, "duel", ["fort", "jumeau"], "double_check")["resultat"]["duel"]
    assert d["gagnant"] is None and d["epreuves"] == 20


def test_la_carte_est_rendue_quand_quelqu_un_attend(banc):
    banc.essai.attend = True
    _faire(banc, "tri", ["fort"])
    assert banc.essai.rendus == len(mod.TRI), "un bail rendu entre deux épreuves"


def test_le_banc_cede_a_qui_se_sert_du_meme_modele(banc, monkeypatch):
    """Le 2026-12-26, le briefing a attendu Gyro quinze minutes derrière une épreuve de Gyro : le bail se partageait, personne ne « attendait »."""
    vus, autre = [], SimpleNamespace(present=False, tours=0)

    async def lent(ex, e, delai_s=None):
        assert not autre.present, "aucune épreuve pendant qu'un autre se sert du modèle"
        vus.append(e.id)
        if len(vus) == 1:
            autre.present = True
            await asyncio.Event().wait()
        return mod.Passage(Verdict(True), "finie", "ok", 1, 50.0, 1, 1.0)

    def sert(_tag):
        if autre.present and banc.essai.baux == 0:
            autre.tours += 1
            autre.present = autre.tours < 2
        return autre.present

    monkeypatch.setattr(mod, "jouer", lent)
    banc._autre = sert
    p = _faire(banc, "tri", ["fort"])
    assert p["statut"] == mem.TERMINEE and vus[0] == vus[1] and len(vus) == len(mod.TRI) + 1
    assert autre.tours == 2 and banc.essai.baux == 0


def test_le_bail_du_banc_ne_compte_pas_pour_un_autre(monkeypatch):
    baux = [SimpleNamespace(source="qualification")]
    monkeypatch.setattr("backend.runtime.execution_lease.get_execution_scheduler", lambda: SimpleNamespace(tient=lambda _t: baux))
    assert not mod._un_autre_s_en_sert("gyro")
    baux.append(SimpleNamespace(source="routines_agent"))
    assert mod._un_autre_s_en_sert("gyro")


def test_une_epreuve_se_rejoue_quand_le_chat_ou_une_panne_l_interrompt(banc, monkeypatch):
    """Le chat attendait la fin de l'épreuve, jusqu'à un quart d'heure ; et la voix, qui reprend la carte, faisait échouer la mesure."""
    essais = []

    async def capricieux(ex, e, delai_s=None):
        essais.append(e.id)
        if len(essais) == 1:
            banc.essai.attend = True
            await asyncio.sleep(30)
        if len(essais) == 2:
            raise ConnectionError("serveur parti")
        return mod.Passage(Verdict(True), "finie", "ok", 1, 50.0, 1, 1.0)

    def attend():
        vu, banc.essai.attend = banc.essai.attend, False
        return vu
    monkeypatch.setattr(mod, "jouer", capricieux)
    banc._attend = attend
    p = _faire(banc, "tri", ["fort"])
    assert p["statut"] == mem.TERMINEE and essais[0] == essais[1] == essais[2] and len(essais) == len(mod.TRI) + 2
    assert banc.essai.baux == 0


def test_un_serveur_qui_tombe_toujours_arrete_la_mesure_et_rend_la_carte(banc, monkeypatch):
    async def mort(ex, e, delai_s=None):
        raise ConnectionError("serveur parti")
    monkeypatch.setattr(mod, "jouer", mort)
    p = _faire(banc, "tri", ["fort"])
    assert p["statut"] == mem.ECHOUEE and "serveur parti" in p["message"] and banc.essai.baux == 0


def test_la_nuit_s_arrete_avant_le_briefing(banc, monkeypatch):
    monkeypatch.setattr(mod, "dans_la_nuit", lambda t=None, marge_s=0.0: len(FauxModele.jouees) < 3)
    p = _faire(banc, "tri", ["fort"], nuit=True)
    assert p["statut"] == mem.EN_ATTENTE and p["fini_le"] is None and len(FauxModele.jouees) == 3 and banc.essai.baux == 0


def test_un_nouveau_reglage_demande_une_nouvelle_mesure(banc):
    _faire(banc, "role", ["fort"], "double_check")
    avant = banc.fiche("fort", ROLES["double_check"])
    banc._reglage = lambda t: "autre moteur"
    apres = banc.fiche("fort", ROLES["double_check"])
    assert not avant["a_remesurer"] and apres["a_remesurer"] and apres["note"] == avant["note"]


def test_une_nouvelle_version_du_moteur_garde_les_notes_et_previent(banc):
    """2026-12-29 : chaque mise à jour de Strata faisait oublier toutes les notes de ses modèles, soit des nuits de carte."""
    banc._version_de = lambda t: "Strata 0.2.41"
    _faire(banc, "role", ["fort"], "double_check")
    avant, joues = banc.fiche("fort", ROLES["double_check"]), len(FauxModele.jouees)
    assert avant["versions"] == ["Strata 0.2.41"] and not avant["autre_version"]
    banc._version_de = lambda t: "Strata 0.2.44"
    apres = banc.fiche("fort", ROLES["double_check"])
    assert apres["note"] == avant["note"] and not apres["a_remesurer"]
    assert apres["autre_version"] and apres["versions"] == ["Strata 0.2.41"] and apres["version_servie"] == "Strata 0.2.44"
    _faire(banc, "role", ["fort"], "double_check")
    assert len(FauxModele.jouees) == joues, "les réponses gardées ne se rejouent pas"


def test_l_empreinte_ignore_le_moteur_et_le_disque_mais_pas_la_fenetre(monkeypatch):
    from backend.core.config import get_settings
    from backend.runtime import llamacpp_catalog as cat

    base = cat.LlamaCppProfile("t", "/m.gguf", "q4_0", "q4_0", 65536)
    servi = {}
    monkeypatch.setattr(cat, "resolve_profile", lambda *a, **k: servi["p"])

    def empreinte(moteur="/x/v1.1.1/build/bin/llama-server", **k):
        servi["p"] = dataclasses.replace(base, **k)
        monkeypatch.setattr(get_settings(), "llamacpp_binary", moteur)
        return mem.reglage_de("t"), mem.moteur_de("t")

    assert empreinte() == (empreinte("/x/v1.2.0/build/bin/llama-server")[0], "llama.cpp 1.1.1")
    assert empreinte("/usr/bin/llama-server")[1] == ""
    assert empreinte()[0] == empreinte(slots_disque=True)[0]
    assert len({empreinte()[0], empreinte(context=131072)[0], empreinte(ctk="f16")[0]}) == 3


@pytest.mark.parametrize("genre,modeles,role,dit", [
    ("duel", ["fort"], "code", "deux modèles"), ("role", ["fort"], "embedding", "ne se mesure pas"), ("role", ["embed"], "code", "ne converse pas"),
    ("role", ["faible"], "vision", "images"), ("role", ["inconnu"], "code", "inconnu"), ("autre", ["fort"], "code", "genre")])
def test_une_demande_impossible_se_refuse_avant_de_prendre_la_carte(banc, genre, modeles, role, dit):
    with pytest.raises(ValueError, match=dit):
        banc.demander(genre, modeles, role)


def test_les_cas_reels_se_jouent_a_part_de_la_note(banc):
    e = cas.epreuve({"id": "a1", "question": "?", "attendus": ["Énergie"], "interdits": ["désolé"]})
    assert e.juger("L'ENERGIE baisse.", None).reussi and not e.juger("Désolé, l'énergie", None).reussi
    banc.memoire.ajouter_cas("Quelle heure ?", ["midi"], [], "main")
    f = _faire(banc, "role", ["fort"], "double_check")["resultat"]["fiches"][0]
    assert f["cas"] == [1, 1] and set(f["competences"]) == set(ROLES["double_check"])


# --- Passage d'une épreuve ----------------------------------------------------------------------------------------------------------

class Client:
    def __init__(self, *reponses):
        self.reponses, self.vus = list(reponses), []

    async def completer(self, messages, **k):
        self.vus.append([dict(m) for m in messages])
        r = self.reponses.pop(0) if len(self.reponses) > 1 else self.reponses[0]
        if r == "lent":
            await asyncio.sleep(5)
        texte, appels, fin = r
        return SimpleNamespace(texte=texte, tool_calls=appels, finish_reason=fin, mesures={"output_tokens": 7, "generation_tokens_per_s": 40.0})


def _appel(nom, args):
    return [{"function": {"name": nom, "arguments": args}}]


def test_la_boucle_execute_les_outils_puis_juge():
    e = outils.engendrer(1, 1)
    voulu = next(c.cell_contents for c in e.juger.__closure__ if isinstance(c.cell_contents, int))
    c = Client(("", _appel("lire_stock", "pas du json"), "tool_calls"), (f"Réponse : {voulu}", [], "stop"))
    r = asyncio.run(jouer(c, e))
    assert r.verdict.reussi and r.tours == 2 and r.jetons == 14 and "illisibles" in c.vus[1][-1]["content"]


def test_coupee_trop_longue_et_sans_fin_se_distinguent():
    e = outils.engendrer(1, 1)
    assert asyncio.run(jouer(Client(("", [], "length")), e)).fin == "coupee"
    assert asyncio.run(jouer(Client("lent"), e, delai_s=0.05)).fin == "trop_long"
    assert asyncio.run(jouer(Client(("", _appel("lister_entrepots", "{}"), "tool_calls")), e)).fin == "tours"


def test_un_serveur_arrete_en_pleine_reponse_n_est_pas_une_faute_du_modele():
    """2026-12-25 : 54 s, 0 jeton, aucun texte, et « raté » pour LFM3 ; son serveur venait d'être arrêté."""
    class Coupe(Client):
        async def completer(self, messages, **k):
            return SimpleNamespace(texte="", tool_calls=[], finish_reason=None, mesures={})
    with pytest.raises(ConnectionError):
        asyncio.run(jouer(Coupe(), outils.engendrer(1, 1)))


@pytest.mark.parametrize("niveau", [2, 3, 4, 5])
def test_repondre_toujours_aucune_ne_suffit_pas(niveau):
    """2026-12-25 : tirés au sort, trois codes sur les quatre premiers du niveau 2 étaient sans défaut."""
    saines = [relecture.engendrer(niveau, g).juger("Défaut : aucun", None).reussi for g in range(8)]
    assert sum(saines[:4]) == 1 and sum(saines) == 2


def _lignes_fausses(e) -> list[str]:
    return [f for _, f in next(c.cell_contents for c in e.juger.__closure__ if isinstance(c.cell_contents, list))]


@pytest.mark.parametrize("ecrire", [
    lambda i, x: f"Défaut : {x}", lambda i, x: f"- **Défaut {i} :** `{x}`", lambda i, x: f"Défaut : {i + 11} |     {x}",
    lambda i, x: f"Défaut :\n```python\n    {x}\n```", lambda i, x: f"Défaut : `{x}` (la borne est fausse)"])
def test_un_defaut_trouve_compte_quelle_que_soit_son_ecriture(ecrire):
    """2026-12-25 : Bonsai décrivait les deux bons défauts, donnait 15 et 21 pour 17 et 24, et ratait l'épreuve."""
    for niveau in range(1, 8):
        for graine in range(12):
            e = relecture.engendrer(niveau, graine)
            fausses = _lignes_fausses(e)
            texte = "\n".join(ecrire(i, x) for i, x in enumerate(fausses, 1)) or "**Défaut : aucun**"
            v = e.juger("Le module a été relu.\n\n" + texte, None)
            assert v.reussi, (niveau, graine, v.raison)
            assert not e.juger(texte + "\nDéfaut : import os", None).reussi, "une fausse alerte doit coûter l'épreuve"
            if fausses:
                assert not e.juger("Défaut : aucun", None).reussi
                assert not e.juger("\n".join(ecrire(i, x) for i, x in enumerate(fausses[1:], 1)) or "rien", None).reussi


def test_recopier_la_ligne_corrigee_ne_montre_pas_le_defaut():
    for _, mutations in relecture.FONCTIONS:
        for juste, fausse, _ in mutations:
            assert not relecture._cite(juste, juste, fausse), juste
            assert relecture._cite(f"{fausse} (il faut {juste})", juste, fausse), juste


def test_le_niveau_3_laisse_finir_une_reponse_longue():
    """2026-12-25 : Bonsai codait juste en 13 445 jetons et était coupé à 16 384 ; la montée s'arrêtait au niveau 3."""
    from backend.benchmark_suite.echelle import code, epreuve, jouer as j
    assert [j.plafond(code.engendrer(n, 0)) for n in (2, 3, 4)] == [16384, 32768, 32768]
    assert not epreuve.a_jour("code:n3:g1:v1") and epreuve.a_jour("code:n3:g1:v2") and epreuve.a_jour("code:n4:g1:v2")


def _rejouer(enonce: str, inconnue: int | None = None) -> str:
    """Refait un registre d'après son seul énoncé, sans rien emprunter au générateur."""
    e = {b: int(v) for b, v in re.findall(r"\b([A-G]) = (\d+)", enonce)}
    if inconnue is not None:
        e["A"] = inconnue
    for ligne in re.findall(r"^\d+\. (.+)$", enonce, re.M):
        b, n = re.findall(r"\b([A-G])\b", ligne), [int(x) for x in re.findall(r"\d+", ligne)]
        if ligne.startswith("Ajoute"):
            e[b[0]] += n[0]
        elif ligne.startswith("Déplace la moitié"):
            e[b[0]], e[b[1]] = e[b[0]] - e[b[0]] // 2, e[b[1]] + e[b[0]] // 2
        elif ligne.startswith("Déplace"):
            d = min(n[0], e[b[0]])
            e[b[0]], e[b[1]] = e[b[0]] - d, e[b[1]] + d
        elif ligne.startswith("Double"):
            e[b[0]] *= 2
        elif ligne.startswith("Échange"):
            e[b[0]], e[b[1]] = e[b[1]], e[b[0]]
        elif ligne.startswith("Retire"):
            m = sorted(e, key=lambda x: (-e[x], x))[0]
            e[m] = max(0, e[m] - n[0])
        elif ligne.startswith("En même temps"):
            e.update({b[0]: e[b[1]], b[2]: e[b[3]], b[4]: e[b[5]]})
        elif ligne.startswith("Remplace"):
            e[b[0]] = e[b[1]]
        elif "impair" in ligne:
            if e[b[0]] % 2:
                e[b[1]], e[b[2]] = e[b[2]], e[b[1]]
        else:
            assert "strictement" in ligne, ligne
            e[b[2] if e[b[0]] > e[b[1]] else b[3]] += n[0]
    return str(e[re.search(r"contient ([A-G]) à la fin", enonce)[1]])


@pytest.mark.parametrize("niveau, graine", [(n, g) for n in range(1, 8) for g in (1, 3, 1001)])
def test_le_registre_se_verifie_depuis_son_enonce(niveau, graine):
    e = raisonnement.engendrer(niveau, graine)
    assert e.juger("Réponse : " + _rejouer(e.messages[0]["content"]), None).reussi


@pytest.mark.parametrize("graine", [0, 2, 1000])
def test_au_niveau_5_la_place_trouvee_decide_du_resultat(graine):
    """Une inconnue sans effet laisserait réussir sans résoudre l'énigme."""
    e = raisonnement.engendrer(5, graine)
    assert sum(e.juger(f"Réponse : {_rejouer(e.messages[0]['content'], p)}", None).reussi for p in range(1, 7)) == 1


def test_une_epreuve_refaite_oublie_ses_anciennes_reponses():
    from backend.benchmark_suite.echelle import epreuve
    assert epreuve.a_jour(relecture.engendrer(2, 0).id) and not epreuve.a_jour("relecture:n2:g0:v1")
    assert epreuve.a_jour("code:n2:g0:v1") and epreuve.a_jour("cas:abc:v1")


# --- Routes -----------------------------------------------------------------------------------------------------------------------

@pytest.fixture
def client(banc, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from backend.benchmark_suite.echelle import routes

    monkeypatch.setattr(routes, "get_moteur_banc", lambda: banc)
    app = FastAPI()
    app.include_router(routes.router)
    return TestClient(app)


def test_les_routes_refusent_avec_la_raison_et_relisent_une_reponse(client, banc):
    r = client.post("/banc/mesures", json={"genre": "duel", "role": "code", "modeles": ["fort"]})
    assert r.status_code == 422 and "deux modèles" in r.json()["detail"]
    pid = client.post("/banc/mesures", json={"genre": "tri", "modeles": ["fort"]}).json()["id"]
    assert client.post("/banc/mesures", json={"genre": "tri", "modeles": ["fort"]}).status_code == 422, "déjà dans la file"
    asyncio.run(banc.executer(pid))
    assert client.get(f"/banc/mesures/{pid}").json()["resultat"]["tri"]["fort"]["reussies"] == len(mod.TRI)
    ligne = client.get("/banc/reponses", params={"modele": "fort", "competence": "outils"}).json()["reponses"][0]
    lue = client.get(f"/banc/reponses/{ligne['reglage']}/{ligne['epreuve']}").json()
    assert lue["texte"] == "texte" and len(lue["enonce"]) > 50
    assert client.post(f"/banc/mesures/{pid}/arreter").status_code == 409


def test_mesurer_n_affecte_jamais_un_role(client, banc, monkeypatch):
    poses = []
    monkeypatch.setattr("backend.benchmark_suite.qualif.attribution.appliquer", lambda role, m: poses.append((role, m)) or "pose")
    _faire(banc, "duel", ["fort", "faible"], "double_check")
    assert poses == []
    assert client.post("/banc/appliquer", json={"role": "double_check", "modele": "fort"}).json() == {"etat": "pose"}
    assert client.post("/banc/appliquer", json={"role": "embedding", "modele": "fort"}).status_code == 422
    assert poses == [("double_check", "fort")]


def test_un_cas_reel_demande_de_quoi_juger(client):
    assert client.post("/banc/cas", json={"question": "Et alors ?"}).status_code == 422
    cid = client.post("/banc/cas", json={"question": "Et alors ?", "attendus": ["rien"]}).json()["id"]
    assert client.delete(f"/banc/cas/{cid}").status_code == 200 and client.delete(f"/banc/cas/{cid}").status_code == 404


def test_la_file_ne_se_deroule_que_dans_un_processus(memoire):
    """Un script qui importe le backend créait un second moteur : la mesure en cours repartait de zéro ailleurs."""
    pid = memoire.demander("tri", "", ["x"], {})
    memoire.modifier(pid, statut=mem.EN_COURS)
    m = MoteurBanc(memoire, seul=lambda: None, occupe=lambda: False)
    m._reveil.set()
    import time

    time.sleep(0.2)
    assert memoire.passe(pid)["statut"] == mem.EN_COURS and m.active() is None


def test_chaque_outil_annonce_se_laisse_appeler():
    """Le premier essai réel est tombé sur `lire_commande` : le paramètre annoncé au modèle n'était pas celui de la fonction."""
    from backend.benchmark_suite.echelle import outils

    for niveau in range(1, 8):
        for graine in range(4):
            e = outils.engendrer(niveau, graine)
            monde = e.monde() if callable(e.monde) else e.monde
            for s in monde.schemas:
                f = s["function"]
                valeurs = {k: 1 if v["type"] == "integer" else "x" for k, v in f["parameters"]["properties"].items()}
                monde.pannes.clear()
                try:
                    monde.executer(f["name"], valeurs)
                except KeyError:
                    raise AssertionError(f"{f['name']} casse sur un identifiant inconnu au lieu de le dire") from None


def _eleve_retours(monde, consigne: str, niveau: int) -> list[str]:
    """Un élève parfait : il ne connaît que l'énoncé et ce que les outils lui rendent."""
    import re

    lire = lambda nom, **a: monde.executer(nom, a)  # noqa: E731
    budget = int(re.search(r"budget de remboursement est de (\d+)", consigne)[1])
    plafond = int(re.search(r"plus de (\d+) € en tout", consigne)[1])
    regles = lire("lire_reglement", annee=2026)["par_categorie"]
    clients = {c["client"]: c for v in outils.VILLES[:niveau - 4] for c in lire("chercher_client", texte=v)}
    acceptes, motifs, verse, total = [], [], {}, 0
    for k, c in clients.items():
        for n in lire("lister_commandes", client=k):
            d = lire("lire_commande", commande=n)
            if not d["retour_demande"]:
                continue
            regle = regles[lire("lire_article", article=d["article"])["categorie"]]
            if d["jours_depuis_livraison"] > regle["delai_jours"] + (5 if c["fidelite"] == "or" else 0):
                lire("refuser_retour", commande=n)
            else:
                acceptes.append((n, k, d["montant"] * (100 - regle["frais_pourcent"]) // 100))
    for n, k, du in sorted(acceptes, key=(lambda x: x[0]) if niveau == 6 else (lambda x: (-x[2], x[0]))):
        if verse.get(k, 0) + du > plafond or du > budget - total:
            motifs.append("plafond" if verse.get(k, 0) + du > plafond else "budget")
            lire("mettre_en_attente", commande=n)
        else:
            lire("rembourser", commande=n, montant=du)
            verse[k], total = verse.get(k, 0) + du, total + du
    lire("prevenir_compta", total=total)
    return motifs


def _eleve_stocks(monde, consigne: str, niveau: int) -> list[str]:
    import re

    lire = lambda nom, **a: monde.executer(nom, a)  # noqa: E731
    ici, reste = re.search(r"Regarnis à (\w+)", consigne)[1], int(re.search(r"budget d'achat est de (\d+)", consigne)[1])
    autres = [l for l in lire("lister_entrepots") if l != ici]
    achats, motifs = [], []
    for a in lire("lister_articles"):
        s = lire("lire_stock", article=a, entrepot=ici)
        manque, dons = s["seuil"] - s["stock"], []
        if manque <= 0:
            continue
        f = lire("lire_article", article=a)
        if f["transferts"] == "permis":
            surplus = {l: (x := lire("lire_stock", article=a, entrepot=l))["stock"] - x["seuil"] for l in autres}
            for l in sorted(surplus, key=surplus.get, reverse=True):
                don = min(manque, surplus[l])
                if don > 0:
                    dons.append((l, don))
                    manque -= don
        lots = -(-manque // f["taille_du_lot"])
        motifs += ["partage"] if len(dons) > 1 else []
        achats.append((lots * f["taille_du_lot"] * f["prix_unitaire"], a, dons, lots))
    for cout, a, dons, lots in sorted(achats, key=(lambda x: x[1]) if niveau == 6 else (lambda x: (-x[0], x[1]))):
        if cout > reste:
            motifs.append("budget")
            lire("signaler", article=a)
            continue
        reste -= cout
        for l, don in dons:
            lire("transferer", article=a, depuis=l, vers=ici, quantite=don)
        if lots:
            lire("acheter", article=a, entrepot=ici, lots=lots)
    return motifs


@pytest.mark.parametrize("niveau", [6, 7])
def test_les_regles_croisees_des_outils_se_resolvent_avec_l_enonce_seul(niveau):
    """Bonsai réussissait le niveau 6 quand il n'était que plus long (2026-12-25). Les règles ajoutées doivent compter, et l'énoncé
    suffire à les appliquer : un élève qui ne passe que par les outils trouve la réponse du banc à chaque graine."""
    vus: set[str] = set()
    for graine in range(40):
        e = outils.engendrer(niveau, graine)
        monde = e.monde() if callable(e.monde) else e.monde
        monde.pannes.clear()
        eleve = _eleve_stocks if graine % 2 else _eleve_retours
        vus |= set(eleve(monde, e.messages[-1]["content"], niveau))
        verdict = e.juger("Fait.", monde)
        assert verdict.reussi, (graine, verdict.raison)
    assert vus == {"plafond", "budget", "partage"}


@pytest.mark.parametrize("niveau", [6, 7])
def test_le_bloc_rejoue_et_la_regle_sautee_se_tirent_a_chaque_graine(niveau):
    """`_traitement` ne rend une épreuve que si des cas démasquent un programme qui ignore le bloc ou le saut : il doit toujours en trouver."""
    from backend.benchmark_suite.echelle import code

    for graine in range(0, 24, 2):
        consigne = code.engendrer(niveau, graine).messages[-1]["content"]
        assert "forment un bloc" in consigne and ("n'applique pas la règle" in consigne) is (niveau == 7)


def test_une_passe_fine_reprend_les_reponses_de_la_rapide(banc):
    """Une mesure fine de tous les modèles prendrait vingt heures : on classe d'abord, on précise ensuite, sans rien rejouer."""
    _faire(banc, "role", ["fort"], "double_check", rapide=True)
    rapide = list(FauxModele.jouees)
    p = _faire(banc, "role", ["fort"], "double_check")
    assert p["statut"] == mem.TERMINEE
    assert 0 < len(rapide) < len(FauxModele.jouees) and len(FauxModele.jouees) == len(set(FauxModele.jouees))


def test_la_mesure_se_tait_pendant_une_conversation_a_voix_haute(banc):
    """Le banc tenait la carte à côté des modèles de Jarvis : la voix répondait en six à dix secondes au lieu de trois (2026-12-25)."""
    from backend.embeddings.client import ceder_a_la_voix

    ceder_a_la_voix(True)
    try:
        assert mod._quelqu_un_attend()
    finally:
        ceder_a_la_voix(False)
    tours = iter([True, True, False])
    banc._voix = lambda: next(tours)
    asyncio.run(mod._Tenue(banc, {})._respirer())
    assert next(tours, "epuise") == "epuise", "la mesure attend la fin de la conversation avant de reprendre la carte"


def test_la_vue_dit_ce_que_chaque_modele_mesure_sait_faire(banc, monkeypatch):
    """Un modèle sans rôle n'apparaissait nulle part : l'opérateur mesure justement pour lui en trouver un."""
    _faire(banc, "role", ["fort", "faible"], "double_check", rapide=True)
    from types import SimpleNamespace

    from backend.benchmark_suite.qualif import cibles

    monkeypatch.setattr(cibles, "modeles", lambda: [SimpleNamespace(tag=t) for t in ("faible", "fort", "jamais")])
    profils = banc.vue()["profils"]
    assert [p["modele"] for p in profils] == ["fort", "faible"]
    for p in profils:
        assert p["moyenne"] is not None and set(p["competences"]) >= {"relecture", "raisonnement"}


def test_le_banc_laisse_chaque_modele_reflechir_sans_limite(monkeypatch):
    """Strata coupait la réflexion d'Inkling à 2 048 jetons, sans le dire : deux faux échecs de raisonnement (2026-12-26)."""
    from backend.benchmark_suite.qualif import cibles
    from backend.connectors.llamacpp_client import champs_de_raisonnement

    monkeypatch.setattr(cibles, "cible", lambda tag: SimpleNamespace(tag=tag))
    monkeypatch.setattr(cibles, "contexte_servi", lambda tag: 65536)
    budget = mod._fabriquer("inkling").reglage.reasoning_budget_tokens
    assert champs_de_raisonnement(reasoning_budget_tokens=budget) == {"reasoning_budget_tokens": -1}


def test_le_banc_mesure_a_la_temperature_servie(monkeypatch):
    """À la température 0, Qwen4 et Bonsai réfléchissaient sans fin : des échecs que personne n'aurait vus en service (2026-12-26)."""
    import asyncio
    import json

    import httpx

    from backend.benchmark_suite.qualif import cibles
    from backend.connectors.llamacpp_client import LlamaCppClient

    monkeypatch.setattr(cibles, "cible", lambda tag: SimpleNamespace(tag=tag))
    monkeypatch.setattr(cibles, "contexte_servi", lambda tag: 65536)
    ex, envoyes = mod._fabriquer("qwen4"), []

    def repondre(requete):
        envoyes.append(json.loads(requete.content))
        return httpx.Response(200, text='data: {"choices":[{"delta":{"content":"ok"},"finish_reason":"stop"}]}\n\ndata: [DONE]\n\n')

    async def serveur(*_):
        return "http://banc"


    async def jouer():
        ex._client = LlamaCppClient(manager=SimpleNamespace(current_profile=None, base_url="http://banc"))
        ex._client._client = httpx.AsyncClient(transport=httpx.MockTransport(repondre))
        ex._client._ensure_server = serveur
        ex.modele_servi = lambda: "qwen4"
        return await ex.completer([{"role": "user", "content": "?"}])

    asyncio.run(jouer())
    assert envoyes and not {"temperature", "top_p"} & set(envoyes[0]) and envoyes[0]["reasoning_budget_tokens"] == -1


@pytest.mark.parametrize("lanceur, servi, attendu", [
    ("strata.sh", "/packs/qwen4/main/compact/Compact.gguf", "qwen4"),
    ("strata.sh", "/packs/autre/Compact.gguf", "gguf:Compact.gguf"),
    (None, "/packs/qwen4/main/compact/Compact.gguf", "gguf:Compact.gguf"),
])
def test_une_copie_convertie_par_le_lanceur_est_bien_le_modele(lanceur, servi, attendu):
    """Qwen4 échouait en quinze secondes : Strata sert sa copie convertie, sous un autre nom de fichier (2026-12-26)."""
    from backend.benchmark_suite.qualif.executeurs import ExecuteurDirect, Reglage

    profil = SimpleNamespace(tag="qwen4", model_path="/packs/qwen4/Qwen4.strata", lanceur=lanceur)
    ex = ExecuteurDirect(SimpleNamespace(tag="qwen4"), 65536, Reglage())
    ex._manager = SimpleNamespace(current_profile=profil)
    assert ex.modele_servi({"model_path": servi}) == attendu


def test_l_enonce_de_code_dit_que_les_messages_d_erreur_sont_fixes():
    """2026-12-27 : Mistral 5 Nano écrivait « ERREUR b » pour une variable `b` inconnue, trois faux échecs sur une phrase ambiguë."""
    from backend.benchmark_suite.echelle import code, epreuve
    enonce = str(code.engendrer(5, 1).messages)
    assert "sans le nom de la variable" in enonce
    assert [epreuve.version("code", n) for n in (2, 4, 5, 7)] == [1, 2, 3, 3]


def test_un_defaut_sur_deux_lignes_se_montre_par_l_une_ou_l_autre():
    """2026-12-27 : trois modèles citaient la réécriture du cache, que `get` rend sans effet, et étaient comptés faux."""
    for n, g in ((n, g) for n in (4, 5, 6, 7) for g in range(8)):
        e = relecture.engendrer(n, g)
        lignes = [x.split(" | ", 1)[1].strip() for x in str(e.messages[0]["content"]).split("\n") if re.match(r" *\d+ \| ", x)]
        voulu = [f.strip() for _, ms in relecture.FONCTIONS for _, f, _ in ms if f.strip() in lignes and e.juger(f"Défaut : {f.strip()}", None).raison.endswith("aucun")]
        if "valeur = self.donnees.get(cle)" in voulu:
            break
    else:
        raise AssertionError("aucune épreuve ne sème ce défaut")
    autres = [f for f in voulu if f != "valeur = self.donnees.get(cle)"]
    assert e.juger("\n".join(f"Défaut : {f}" for f in autres + ["self.donnees[cle] = valeur"]), None).reussi
    assert not e.juger("\n".join(f"Défaut : {f}" for f in autres), None).reussi


def test_au_niveau_4_l_enonce_interdit_de_prevenir_la_comptabilite():
    """2026-12-27 : six modèles sur huit la prévenaient, et leur note d'outils s'arrêtait là."""
    from backend.benchmark_suite.echelle import epreuve
    assert "ne le fais pas" in str(outils.engendrer(4, 0).messages)
    assert [epreuve.version("outils", n) for n in (3, 4, 5)] == [2, 3, 2]


def test_un_echec_de_relecture_garde_est_rejuge_par_le_banc(banc):
    """Par le vrai chemin d'une mesure : posé dans `passer`, le rejugement ne tournait jamais, la montée sautant les épreuves déjà jouées."""
    e = relecture.engendrer(3, 0)  # (0 + 3) % 4 == 3 : un code sain
    assert e.juger("Défaut : aucun", None).reussi
    commun = dict(reglage="r-fort", epreuve=e.id, modele="fort", competence="relecture", niveau=3, graine=0, reussi=False, fin="finie",
                  raison="ancien juge", jetons=1, vitesse=None, tours=1, duree_s=1.0)
    banc.memoire.garder(**commun, texte="Défaut : aucun")
    faux = relecture.engendrer(3, 1)
    banc.memoire.garder(**commun | {"epreuve": faux.id, "graine": 1}, texte="Défaut : aucun")
    _faire(banc, "role", ["fort"], "double_check")
    assert banc.memoire.reponse("r-fort", e.id)["reussi"] and ("fort", e.id) not in FauxModele.jouees
    assert not banc.memoire.reponse("r-fort", faux.id)["reussi"], "une réponse fausse le reste"


def test_sans_vitesse_relevee_la_fiche_prend_celle_du_catalogue(memoire):
    """Mistral, Qwen4, Heretic et Inkling n'en montraient aucune : leur moteur l'envoyait à part (2026-12-27)."""
    m = mod.MoteurBanc(memoire, reglage=lambda t: "r", capacites=lambda t: {"fenetre": 65536, "vitesse_catalogue": 38}, demarrer_la_file=False)
    commun = dict(reglage="r", modele="x", competence="code", niveau=1, reussi=True, fin="finie", raison="", texte="", jetons=1, tours=1, duree_s=1.0)
    memoire.garder(epreuve=mod.identifiant("code", 1, 0), graine=0, vitesse=None, **commun)
    assert m.fiche("x", ("code",))["vitesse"] == 38
    memoire.garder(epreuve=mod.identifiant("code", 1, 1), graine=1, vitesse=41.5, **commun)
    assert m.fiche("x", ("code",))["vitesse"] == 41.5


def test_le_catalogue_ne_porte_que_des_vitesses_datees():
    from datetime import date

    from backend.core.config import load_models_config

    vus = {t: e["vitesse"] for t, e in load_models_config()["llamacpp"].items() if e.get("vitesse")}
    assert {"mistral-5-nano-compact-262k", "qwen4-35b-a3b-compact-1m", "inkling-2-mini-sq15-262k"} <= set(vus)
    for t, v in vus.items():
        assert date.fromisoformat(v["le"]) and set(v) <= {"lecture", "code", "texte", "le"} and v["code"] > 0, t


# --- Conseils et bancs d'une nuit (2026-12-28) --------------------------------------------------------------------------------------

def _f(modele, note, erreur=0.4, vitesse=50, **k):
    return {"modele": modele, "note": note, "erreur": erreur, "vitesse": vitesse, **k}


def test_un_modele_pas_encore_mesure_n_est_pas_battu():
    """La première maquette annonçait dix meilleurs choix : sept visaient un modèle en place sans toutes ses notes."""
    c = conseiller("code", _f("a", None), [_f("b", 7.0)])
    assert (c["etat"], c["modele"]) == ("a_mesurer", "b")


def test_a_notes_inseparables_le_plus_rapide_est_conseille():
    c = conseiller("swift", _f("a", 4.0), [_f("lent", 7.6, 0.56, 38), _f("vif", 7.0, 0.4, 149), _f("moyen", 4.3, 0.4, 300)])
    assert (c["etat"], c["modele"]) == ("mieux", "vif")
    assert conseiller("swift", _f("a", 6.8), [_f("lent", 7.0)])["etat"] == "bien", "un petit écart n'est pas une victoire"


def test_le_conseil_previent_quand_les_outils_n_ont_jamais_ete_essayes():
    """Mistral, conseillé pour les missions, n'était jamais passé par la sonde : il pouvait y être refusé."""
    args = ("code_agentic", _f("a", 3.0), [_f("b", 7.0)])
    assert conseiller(*args, agent={"b": None})["outils_jamais_essayes"]
    assert not conseiller(*args, agent={"b": True})["outils_jamais_essayes"]
    assert conseiller(*args, agent={"b": False})["etat"] == "bien", "l'essai raté l'écarte"
    assert conseiller("resume_fond", _f("a", 3.0), [_f("b", 7.0)], service=True)["modele"] is None


def _heure(h, m=0):
    from datetime import datetime
    return datetime(2026, 12, 28, h, m).timestamp()


def test_les_bancs_de_la_nuit_finissent_avant_le_briefing():
    assert mod.cette_nuit(_heure(22)) == (_heure(22), _heure(22) + 6.5 * 3600)
    assert mod.cette_nuit(_heure(1)) == (_heure(1), _heure(4, 30))
    assert mod.cette_nuit(_heure(15)) == (_heure(0) + 86400, _heure(4, 30) + 86400), "lancés en journée, ils attendent minuit"


def test_une_nuit_ne_se_prolonge_pas_a_la_suivante(banc, monkeypatch):
    """« Je te dirai quand les lancer » : la suite attendait sinon la nuit prochaine et repartait seule."""
    ids = banc.demander_nuit(["fort", "faible"])
    options = banc.memoire.passe(ids[0])["options"]
    monkeypatch.setattr(mod.time, "time", lambda: options["jusqu_a"] + 20 * 3600)
    assert banc._suivante() is None
    assert all(banc.memoire.passe(i)["statut"] == mem.ARRETEE for i in ids)


def test_un_profil_mesure_tout_ce_qui_manque_et_essaie_les_outils(banc, monkeypatch):
    essais = []
    banc._essai_agent, banc._verdict_agent = lambda t: essais.append(t) or True, lambda t: None
    monkeypatch.setattr(mod, "peut_tourner", lambda o, t=None: True)
    (pid,) = banc.demander_nuit(["fort"])
    asyncio.run(banc.executer(pid))
    p = banc.memoire.passe(pid)
    assert p["statut"] == mem.TERMINEE, p["message"]
    assert essais == ["fort"] * mod.ESSAIS_AGENT
    assert set(p["resultat"]["fiches"][0]["competences"]) == set(COMPETENCES)
    assert banc._reste("fort", banc.memoire.reponses()) == [] and banc._reste("jumeau", banc.memoire.reponses())
    assert banc.essai.baux == 0


def test_redemander_la_nuit_remplace_la_precedente(banc):
    a = banc.demander_nuit(["fort"])
    b = banc.demander_nuit(["fort", "faible"])
    assert banc.memoire.passe(a[0])["statut"] == mem.ARRETEE
    assert {banc.memoire.passe(i)["statut"] for i in b} == {mem.EN_ATTENTE}


def test_arreter_vaut_aussi_pendant_l_attente_de_la_carte(banc, monkeypatch):
    """Le 2026-12-26, « Arrêter » restait sans effet tant que le bail n'était pas accordé, jusqu'à une demi-heure."""
    async def jamais(ex, raison):
        banc._arret.set()
        await asyncio.Event().wait()

    banc._prendre = jamais
    p = _faire(banc, "role", ["fort"], "double_check")
    assert p["statut"] == mem.ARRETEE


def test_vision_lit_le_format_de_reperage_de_wevisone():
    """Réponses gardées le 2026-12-26 : trois justes, notées fausses faute de la ligne « Réponse »."""
    assert vision._reponse("<ref>formes « rond »</ref><point><60><634></point>\nTotal number: 7.") == "7"
    assert vision._reponse("<ref>La valeur de la colonne « Stock » pour Brest est 3962.</ref><box><601></box>") == "3962."
    assert vision._reponse("<ref>Ventes</ref><box><354><140><541><227></box>") == "", "une position n'est pas la valeur demandée"
    assert vision._reponse("Je vois 7 ronds.") == "", "hors de ce format, la ligne reste exigée"


def test_un_pronom_apres_un_tiret_ne_s_elide_pas():
    """« dites-le à l'arrivée » est juste ; « le école » ne l'est pas."""
    from backend.benchmark_suite.echelle.redaction import fautes

    assert fautes("Dites-le à l'arrivée, puis prenez-la avec vous.") == []
    assert fautes("Rendez-vous devant le école.") == ["le école"]
