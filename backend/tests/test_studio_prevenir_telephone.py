"""La fin d'un rendu du Studio prévient le téléphone (2026-12-16).

L'incident que ce module empêche : une file de rendus finie ou en échec depuis une heure, découverte en revenant devant
l'écran. Les notifications existaient pour les missions et les bancs ; le Studio n'annonçait rien.
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from backend.core.event_topics import STUDIO_TOPICS
from backend.mobile import notifications as n
from backend.studio import rendus
from backend.studio.file_de_nuit import Etat, Plan, derouler


@pytest.fixture
def annonces(monkeypatch):
    recues: list[tuple[str, dict]] = []
    monkeypatch.setattr("backend.core.event_hub.get_event_hub",
                        lambda: SimpleNamespace(publish=lambda sujet, charge: recues.append((sujet, charge))))
    return recues


def _rendre(plans, echoue=()):
    def attendre(i, *_):
        if i in echoue:
            raise RuntimeError("carte pleine")
        return SimpleNamespace(acheve=True, fichiers=[f"{i}.mp4"], duree_s=780.0, pic_vram_octets=0, erreur="")
    return derouler(plans, soumettre=lambda g, *_: g["id"], attendre=attendre, signaler=rendus.prevenir)


def _plan(nom, **kw):
    return Plan(identifiant=nom, consigne="", graphe={"id": nom}, **kw)


def test_chaque_plan_est_annonce_une_fois_echec_compris(annonces):
    _rendre([_plan("a"), _plan("b"), _plan("c")], echoue=("b",))
    assert [(s, c["identifiant"], c["en_attente"]) for s, c in annonces] == [
        ("studio.rendu.termine", "a", 2), ("studio.rendu.echoue", "b", 1), ("studio.rendu.termine", "c", 0)]
    assert {s for s, _ in annonces} == STUDIO_TOPICS == set(rendus.STUDIO_EVENTS.values())
    assert "carte pleine" in annonces[1][1]["raison"]


def test_un_morceau_de_visages_ne_sonne_pas_sauf_le_dernier(annonces):
    _rendre([_plan("v_m1", parametres={"visages_de": "v"}),
             _plan("v_m2", parametres={"visages_de": "v", "visages_morceaux": ["v_m1", "v_m2"]})])
    assert [c["identifiant"] for _, c in annonces] == ["v_m2"]


def test_un_plan_abandonne_ne_sonne_pas(annonces):
    rendus.prevenir(SimpleNamespace(etat=Etat.ABANDONNE, parametres={}, identifiant="x"))
    assert annonces == []


def test_une_annonce_en_panne_ne_coute_pas_la_file(monkeypatch):
    def panne():
        raise RuntimeError("hub absent")
    monkeypatch.setattr("backend.core.event_hub.get_event_hub", panne)
    assert len([p for p in _rendre([_plan("a"), _plan("b")]).plans if p.fichiers]) == 2


def test_le_telephone_lit_le_nom_la_duree_et_ce_qui_reste():
    fini = n._TRADUCTEURS["studio.rendu.termine"]({"identifiant": "orphee_b3", "duree_s": 780, "en_attente": 2})
    rate = n._TRADUCTEURS["studio.rendu.echoue"]({"identifiant": "orphee_c1", "raison": "carte pleine", "en_attente": 0})
    assert fini == ("missions", "Rendu terminé", "orphee_b3 · 13 min · encore 2 en file", "accueil")
    assert rate == ("missions", "Rendu en échec", "orphee_c1 · carte pleine · file terminée", "accueil")
