"""La file de nuit ne doit pas mentir au matin (HOS-191).

Une nuit de rendus coûte huit heures. Le rapport qu'on lit au réveil est
donc la seule chose qui reste, et sa seule valeur tient à ce qu'il ne
dise pas de bien de ce qu'il n'a pas vérifié.

Les cas éprouvés ici sont ceux où la file pourrait embellir : un plan
terminé mais non relu, un plan relu et refusé, une carte occupée, et une
série d'échecs qui ne s'arrête pas. Chacun a un précédent dans ce dépôt.

Rien ici ne demande de GPU, de ComfyUI ni d'Ollama — c'est délibéré : une
file qui ne se testerait que par des nuits entières ne serait jamais
testée.
"""

from __future__ import annotations

import json
import os
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Optional

import pytest

from backend.studio.file_de_nuit import (ECHECS_AVANT_ARRET, Etat, Plan,
                                         derouler)


@dataclass
class FauxRendu:
    acheve: bool = True
    fichiers: list = field(default_factory=lambda: ["/faux/plan.mp4"])
    duree_s: float = 251.0
    pic_vram_octets: int = 8_150_000_000
    erreur: str = ""


@dataclass
class FauxVerdict:
    correspond: Optional[bool] = None
    confiance: int = 0
    defauts: list = field(default_factory=list)
    raison: str = ""


@dataclass
class FausseOccupation:
    obtenu: bool = True
    liberation_douteuse: bool = False
    detail: str = ""


def _plans(combien: int = 2) -> list[Plan]:
    return [Plan(identifiant=f"p{i}", consigne=f"consigne {i}",
                 graphe={"n": i}) for i in range(combien)]


def _rend_tout(_graphe):
    return "id"


def test_un_plan_relu_conforme_est_retenu():
    r = derouler(_plans(1), soumettre=_rend_tout,
                 attendre=lambda _: FauxRendu(),
                 relire=lambda f, c: FauxVerdict(correspond=True, confiance=92))
    p = r.plans[0]
    assert p.etat is Etat.RETENU
    assert p.confiance == 92
    assert p.duree_s == 251.0 and p.pic_vram_octets == 8_150_000_000


def test_un_plan_rendu_mais_non_relu_nest_pas_une_reussite():
    """Le défaut central de ce dépôt, transposé à la vidéo.

    ComfyUI rend un MP4 valide quel que soit le contenu. Sans relecteur,
    la file n'a aucun moyen de savoir si le plan correspond — et le dire
    est la seule réponse honnête.
    """
    r = derouler(_plans(1), soumettre=_rend_tout,
                 attendre=lambda _: FauxRendu(), relire=None)
    assert r.plans[0].etat is Etat.INDETERMINE
    assert r.compte().get(Etat.RETENU.value, 0) == 0
    assert "aucun relecteur" in r.plans[0].raison


def test_un_plan_refuse_par_le_relecteur_est_rejete():
    r = derouler(_plans(1), soumettre=_rend_tout,
                 attendre=lambda _: FauxRendu(),
                 relire=lambda f, c: FauxVerdict(
                     correspond=False, defauts=["le plan dérive"],
                     raison="2 image(s) sur 3 ne correspondent pas"))
    p = r.plans[0]
    assert p.etat is Etat.REJETE
    assert "le plan dérive" in p.defauts


def test_un_relecteur_qui_na_pas_pu_juger_ne_rejette_pas():
    """`None` n'est pas `False`, ici comme dans le relecteur.

    Les confondre ferait jeter au matin des plans corrects rendus pendant
    qu'Ollama était occupé — au même prix qu'une acceptation à tort.
    """
    r = derouler(_plans(1), soumettre=_rend_tout,
                 attendre=lambda _: FauxRendu(),
                 relire=lambda f, c: FauxVerdict(
                     correspond=None, raison="la fenêtre s'est fermée"))
    assert r.plans[0].etat is Etat.INDETERMINE
    assert r.plans[0].etat is not Etat.REJETE


def test_un_relecteur_qui_tombe_ne_fait_pas_tomber_la_nuit():
    r = derouler(_plans(2), soumettre=_rend_tout,
                 attendre=lambda _: FauxRendu(),
                 relire=lambda f, c: (_ for _ in ()).throw(
                     ConnectionError("Ollama injoignable")))
    assert [p.etat for p in r.plans] == [Etat.INDETERMINE, Etat.INDETERMINE]
    assert "ConnectionError" in r.plans[0].raison


def test_un_plan_sans_consigne_nest_pas_soumis_au_relecteur():
    """Juger une image contre une invite vide produirait une réponse.

    C'est exactement le danger : le modèle répondrait, avec une
    confiance, et ce chiffre ne voudrait rien dire. Mieux vaut dire
    qu'on n'avait rien à comparer.
    """
    interroge = []
    r = derouler([Plan(identifiant="sans", consigne="   ", graphe={"n": 1})],
                 soumettre=_rend_tout, attendre=lambda _: FauxRendu(),
                 relire=lambda f, c: interroge.append(c) or FauxVerdict(
                     correspond=True, confiance=99))
    assert r.plans[0].etat is Etat.INDETERMINE
    assert interroge == [], "le relecteur ne doit pas être appelé"
    assert "aucune consigne" in r.plans[0].raison


def test_un_rendu_sans_fichier_est_un_echec_pas_une_reussite():
    """`acheve` seul ne prouve rien : c'est le fichier qui prouve."""
    r = derouler(_plans(1), soumettre=_rend_tout,
                 attendre=lambda _: FauxRendu(acheve=True, fichiers=[]),
                 relire=lambda f, c: FauxVerdict(correspond=True))
    assert r.plans[0].etat is Etat.ECHOUE
    assert "aucun fichier" in r.plans[0].raison


def test_la_carte_occupee_arrete_le_plan_sans_le_rendre():
    """Un rendu lancé sans la carte ne lève pas : il déborde en silence.

    Dix-sept fois le temps, mesuré, aucune erreur. La file doit donc
    refuser plutôt que d'essayer.
    """
    lances = []

    @contextmanager
    def occupee(_besoin):
        yield FausseOccupation(obtenu=False, detail="la carte est déjà réservée")

    r = derouler(_plans(1),
                 soumettre=lambda g: lances.append(g) or "id",
                 attendre=lambda _: FauxRendu(),
                 reserver=occupee)
    assert r.plans[0].etat is Etat.ECHOUE
    assert lances == [], "aucun rendu ne doit partir sans la carte"


def test_une_liberation_douteuse_vaut_un_refus():
    """Décharger et croire que c'est fait, c'est l'erreur d'un cran plus haut.

    `carte_reservee` relit le compteur ; quand la VRAM n'est pas revenue,
    lancer quand même produirait le débordement silencieux.
    """
    lances = []

    @contextmanager
    def douteuse(_besoin):
        yield FausseOccupation(liberation_douteuse=True,
                               detail="4,20 Gio libres, 10,73 demandés")

    r = derouler(_plans(1), soumettre=lambda g: lances.append(g) or "id",
                 attendre=lambda _: FauxRendu(), reserver=douteuse)
    assert r.plans[0].etat is Etat.ECHOUE
    assert "10,73 demandés" in r.plans[0].raison
    assert lances == []


def test_la_carte_est_rendue_entre_deux_plans():
    """Sinon une mission ne reprendrait jamais la main avant le matin."""
    journal_reservations = []

    @contextmanager
    def suivie(besoin):
        journal_reservations.append(("prise", besoin))
        try:
            yield FausseOccupation()
        finally:
            journal_reservations.append(("rendue", besoin))

    derouler(_plans(2), soumettre=_rend_tout, attendre=lambda _: FauxRendu(),
             reserver=suivie, besoin_octets=42)
    assert [e for e, _ in journal_reservations] == [
        "prise", "rendue", "prise", "rendue"]


def test_trois_echecs_consecutifs_arretent_la_file():
    """Au-delà, la nuit ne sert plus qu'à confirmer le même défaut.

    Huit heures pour réapprendre ce que le troisième échec disait déjà.
    """
    r = derouler(_plans(6), soumettre=_rend_tout,
                 attendre=lambda _: (_ for _ in ()).throw(
                     RuntimeError("ComfyUI injoignable")))
    etats = [p.etat for p in r.plans]
    assert etats[:ECHECS_AVANT_ARRET] == [Etat.ECHOUE] * ECHECS_AVANT_ARRET
    assert all(e is Etat.ABANDONNE for e in etats[ECHECS_AVANT_ARRET:])
    assert "échecs consécutifs" in r.arret_anticipe


def test_un_succes_remet_le_compteur_dechecs_a_zero():
    """Deux pannes isolées séparées par une réussite ne sont pas une série."""
    resultats = iter([RuntimeError("x"), FauxRendu(), RuntimeError("y"),
                      FauxRendu(), FauxRendu()])

    def attendre(_):
        r = next(resultats)
        if isinstance(r, Exception):
            raise r
        return r

    r = derouler(_plans(5), soumettre=_rend_tout, attendre=attendre,
                 relire=lambda f, c: FauxVerdict(correspond=True))
    assert not r.arret_anticipe
    assert [p.etat for p in r.plans] == [
        Etat.ECHOUE, Etat.RETENU, Etat.ECHOUE, Etat.RETENU, Etat.RETENU]


def test_le_journal_est_ecrit_apres_chaque_plan(tmp_path):
    """Une nuit coupée à la sixième heure doit laisser cinq plans lisibles."""
    chemin = str(tmp_path / "nuit" / "rapport.json")
    vus = []

    def attendre(_):
        if os.path.exists(chemin):
            vus.append(json.load(open(chemin, encoding="utf-8"))["compte"])
        return FauxRendu()

    derouler(_plans(3), soumettre=_rend_tout, attendre=attendre,
             relire=lambda f, c: FauxVerdict(correspond=True), journal=chemin)

    # Depuis le 2026-12-11, le plan qui commence est consigné `en_cours` : l'écran dit lequel tient la carte.
    assert [v.get(Etat.RETENU.value, 0) for v in vus] == [0, 1, 2]
    assert [v.get(Etat.EN_COURS.value) for v in vus] == [1, 1, 1]
    final = json.load(open(chemin, encoding="utf-8"))
    assert final["compte"][Etat.RETENU.value] == 3
    assert final["duree_s"] >= 0


def test_le_resume_ne_compte_que_les_plans_retenus():
    """Le chiffre du matin porte sur ce qui est utilisable, pas sur ce qui
    s'est terminé — la distinction est tout l'objet de ce module."""
    r = derouler(_plans(2), soumettre=_rend_tout,
                 attendre=lambda _: FauxRendu(), relire=None)
    assert r.resume().startswith("0/2 plan(s) retenu(s)")
    assert Etat.INDETERMINE.value in r.resume()


def test_aucun_plan_ne_demarre_s_il_finirait_apres_le_briefing():
    """Un rendu commencé à 4 h tiendrait encore la carte quand le briefing de 5 h
    charge son modèle (carte libre exigée avant 4 h 30, 2026-10-22)."""
    heure = {"t": 1000.0}

    def attendre(_):
        heure["t"] += 40 * 60
        return FauxRendu()

    r = derouler(_plans(3), soumettre=_rend_tout, attendre=attendre,
                 relire=lambda f, c: FauxVerdict(correspond=True),
                 echeance=1000.0 + 100 * 60, duree_plan_s=45 * 60,
                 horloge=lambda: heure["t"])
    assert [p.etat for p in r.plans] == [Etat.RETENU, Etat.RETENU, Etat.ABANDONNE]
    assert "briefing" in r.plans[2].raison and "briefing" in r.arret_anticipe


def test_l_echeance_vient_de_la_routine_du_briefing(monkeypatch):
    import datetime

    from backend.services import routines_agent
    from backend.studio.file_de_nuit import echeance_du_briefing

    monkeypatch.setattr(routines_agent, "genre_de", lambda jid: "briefing" if jid == "b" else "")
    routines = {"b": {"schedule": {"expr": "0 5 * * *"}, "enabled": True}}
    soir = datetime.datetime(2026, 11, 14, 22, 0).timestamp()
    e = datetime.datetime.fromtimestamp(echeance_du_briefing(soir, routines))
    assert (e.day, e.hour, e.minute) == (15, 4, 30)
    assert echeance_du_briefing(soir, {}) is None


def test_un_plan_ajoute_pendant_un_rendu_est_rendu_a_sa_suite():
    """2026-12-11 : une file lancée refusait tout nouveau plan jusqu'à sa fin."""
    from backend.studio.file_de_nuit import FileVivante

    file = FileVivante(_plans(1))
    nouveaux = iter([_plans(2)[1:]])

    def attendre(_):
        for p in nouveaux:
            assert file.ajouter(p)
        return FauxRendu()

    r = derouler([], soumettre=_rend_tout, attendre=attendre, relire=lambda f, c: FauxVerdict(correspond=True), file=file)
    assert [p.etat for p in r.plans] == [Etat.RETENU, Etat.RETENU]
    assert not file.ajouter(_plans(1)), "une file finie prendrait un plan que personne ne rendrait"


def test_un_plan_retire_avant_son_tour_n_est_pas_rendu():
    from backend.studio.file_de_nuit import FileVivante

    plans = _plans(3)
    file = FileVivante(plans)
    soumis = []

    def attendre(_):
        assert not file.retirer(plans[0].identifiant), "le plan en cours ne se retire pas"
        file.retirer(plans[1].identifiant)
        return FauxRendu()

    r = derouler([], soumettre=lambda g: soumis.append(g) or "id", attendre=attendre,
                 relire=lambda f, c: FauxVerdict(correspond=True), file=file)
    assert [p.etat for p in r.plans] == [Etat.RETENU, Etat.ABANDONNE, Etat.RETENU] and len(soumis) == 2


def test_un_plan_court_passe_la_ou_un_long_ne_tient_pas():
    """Une image clé de 5 min n'a pas à réserver les 90 min d'un brouillon avant le briefing."""
    plans = _plans(2)
    plans[0].minutes, plans[1].minutes = 90, 5
    r = derouler(plans, soumettre=lambda g, m: "id", attendre=lambda i, m: FauxRendu(),
                 relire=lambda f, c: FauxVerdict(correspond=True), echeance=lambda: 1000.0 + 20 * 60, horloge=lambda: 1000.0)
    assert [p.etat for p in r.plans] == [Etat.ABANDONNE, Etat.RETENU]


def test_l_agrandissement_recoit_la_video(monkeypatch):
    from backend.studio import file_de_nuit
    from backend.studio.file_de_nuit import Plan

    monkeypatch.setattr(file_de_nuit, "deposer", lambda source, gabarit="": f"copie_de_{os.path.basename(source)}")
    plans = [Plan(identifiant="a", consigne="x", gabarit="h3_brouillon"),
             Plan(identifiant="b", consigne="", gabarit="recavsr", depend_de="a")]
    vus = {}
    derouler(plans, soumettre=_rend_tout, attendre=lambda _: FauxRendu(),
             composer=lambda g, c, **p: vus.update({g: p}) or {"g": g})
    assert vus["recavsr"]["video"].startswith("copie_de_")


def test_l_echeance_se_lit_avec_la_duree_attendue_pas_le_delai_maximal():
    """2026-12-12 : un correcteur de visages de 17 min, lancé à 03:34, était refusé : la file comptait ses 102 min de
    délai maximal (six fois l'habituelle) contre la carte libre à 04:30."""
    plans = _plans(1)
    plans[0].minutes, plans[0].minutes_prevues = 102.0, 17.0
    r = derouler(plans, soumettre=lambda *_: "id", attendre=lambda *_: FauxRendu(),
                 relire=lambda f, c: FauxVerdict(correspond=True),
                 echeance=1000.0 + 56 * 60, horloge=lambda: 1000.0)
    assert r.plans[0].etat is Etat.RETENU


def test_un_plantage_de_comfyui_est_relance_une_fois():
    """2026-12-12 : « GPU coredump » pendant la 2e continuation de la Furie ; la relance à la main est passée."""
    essais, relances = [], []

    def soumettre(_g, *_):
        essais.append(1)
        if len(essais) == 1:
            raise RuntimeError("EtapeEchouee: rendu jusqu'aux latents : ComfyUI ne connaît plus ce rendu (serveur redémarré ?)")
        return "id"

    r = derouler(_plans(1), soumettre=soumettre, attendre=lambda *_: FauxRendu(), apres_plantage=lambda: relances.append(1))
    p = r.plans[0]
    assert len(essais) == 2 and relances == [1]
    assert p.etat != Etat.ECHOUE and "relancé une fois" in p.raison


def test_un_second_plantage_fait_echouer_le_plan():
    def soumettre(_g, *_):
        raise RuntimeError("ComfyUI ne connaît plus ce rendu (serveur redémarré ?)")
    r = derouler(_plans(1), soumettre=soumettre, attendre=lambda *_: FauxRendu())
    assert r.plans[0].etat == Etat.ECHOUE


def test_un_graphe_refuse_n_est_pas_relance():
    essais = []

    def soumettre(_g, *_):
        essais.append(1)
        raise ValueError("graphe refusé : nœud inconnu")
    derouler(_plans(1), soumettre=soumettre, attendre=lambda *_: FauxRendu())
    assert len(essais) == 1


@pytest.mark.parametrize("muet", ["exception", "rendu"])
def test_tout_arreter_ne_relance_pas_le_rendu_coupe(muet):
    """2026-12-16 : « Tout arrêter » redémarre ComfyUI, et la file y voyait un plantage : le rendu repartait de zéro."""
    from backend.studio import file_de_nuit
    soumis, perdu = [], "ComfyUI ne connaît plus ce rendu (serveur redémarré ?)"

    def attendre(*_):
        file_de_nuit.ARRET.set()
        if muet == "exception":
            raise RuntimeError(perdu)
        return FauxRendu(acheve=False, fichiers=[], erreur=perdu)

    assert file_de_nuit.plantage_comfy(perdu)
    try:
        r = derouler(_plans(2), soumettre=lambda *_: soumis.append(1) or "id", attendre=attendre)
    finally:
        file_de_nuit.ARRET.clear()
    assert len(soumis) == 1
    assert [p.etat for p in r.plans] == [Etat.ABANDONNE, Etat.ABANDONNE]
    assert "opérateur" in r.plans[0].raison
