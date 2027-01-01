"""« Quand… alors… » (audit E7) : un événement déclenche un geste, une fois, et chaque passage laisse une trace."""
from __future__ import annotations

import asyncio
import types
from datetime import datetime
from pathlib import Path

import pytest
from fastapi import HTTPException

from backend.automatismes import moteur, regles


@pytest.fixture(autouse=True)
def _etat(tmp_path, monkeypatch):
    monkeypatch.setattr(regles, "_fichier", lambda: tmp_path / "regles.json")
    moteur._recents.clear()
    envois: list[str] = []
    monkeypatch.setitem(moteur.GESTES, "telephone", lambda r, t: (envois.append(t), (True, "téléphone prévenu"))[1])
    return envois


def _regle(**v):
    return regles.enregistrer({"quand": "file_terminee", "alors": "telephone", **v})


def test_la_file_terminee_n_attend_que_le_dernier_rendu(_etat):
    _regle()
    moteur._traiter("studio.rendu.termine", {"identifiant": "icare_1", "en_attente": 3})
    assert _etat == []
    moteur._traiter("studio.rendu.echoue", {"identifiant": "icare_4", "en_attente": 0})
    assert _etat == ["La file du Studio est terminée : icare_4"]
    assert regles.lister()[0]["dernier"]["fait"] is True


def test_le_filtre_par_nom_et_l_interrupteur(_etat):
    r = _regle(quand="rendu_termine", contient="Icare")
    moteur._traiter("studio.rendu.termine", {"identifiant": "promethee_2"})
    regles.basculer(r["id"], False)
    moteur._traiter("studio.rendu.termine", {"identifiant": "icare_2"})
    assert _etat == []
    regles.basculer(r["id"], True)
    moteur._traiter("studio.rendu.termine", {"identifiant": "icare_2"})
    assert len(_etat) == 1


def test_une_file_de_quarante_plans_n_envoie_pas_quarante_messages(_etat):
    _regle(quand="rendu_termine")
    for i in range(40):
        moteur._traiter("studio.rendu.termine", {"identifiant": f"p{i}"})
    assert len(_etat) == moteur.PAR_HEURE
    assert "la règle attend" in regles.passages(1)[0]["detail"]


def test_un_geste_en_panne_se_consigne_et_n_arrete_pas_les_autres(_etat, monkeypatch):
    def casse(r, t):
        raise OSError("réseau absent")
    monkeypatch.setitem(moteur.GESTES, "telegram", casse)
    _regle(alors="telegram")
    _regle()
    moteur._traiter("studio.rendu.termine", {"identifiant": "x", "en_attente": 0})
    assert len(_etat) == 1
    assert [p["fait"] for p in regles.passages()] == [True, False]
    assert "réseau absent" in regles.passages()[1]["detail"]


def test_aegis_garde_la_sortie_vers_telegram(monkeypatch):
    """Un automatisme ne contourne pas le verrou réseau : refusé, il le dit et rien ne part."""
    from backend.services import telegram

    monkeypatch.setattr(moteur, "_permis", lambda description: "autonomie insuffisante")
    monkeypatch.setattr(telegram, "envoyer", lambda *a, **k: pytest.fail("envoyé malgré le refus"))
    assert moteur._telegram({}, "bonjour") == (False, "Aegis : autonomie insuffisante")


def test_l_heure_et_les_jours():
    regles.enregistrer({"quand": "horaire", "alors": "telephone", "heure": "18:30", "jours": [2], "texte": "Pause"})
    assert len(regles.a_l_heure(datetime(2026, 12, 23, 18, 30))) == 1  # un mercredi
    assert regles.a_l_heure(datetime(2026, 12, 24, 18, 30)) == []
    assert regles.lister()[0]["phrase"] == "À 18 h 30, le mercredi, prévenir le téléphone."


def test_l_essai_a_blanc_n_envoie_ni_ne_consigne(_etat):
    d = moteur.executer({"id": "essai", **regles.valider({"quand": "rendu_termine", "alors": "telephone"})}, essai=True)
    assert "exemple" in d["detail"] and _etat == [] and regles.passages() == []


@pytest.mark.parametrize("v", [{"quand": "nimporte"}, {"quand": "horaire", "heure": "25:00"}, {"quand": "horaire", "heure": "08:00"}])
def test_une_regle_incomplete_est_refusee_en_clair(v):
    with pytest.raises(regles.RegleRefusee):
        _regle(**v)


def test_chaque_evenement_ecoute_est_publie_quelque_part():
    """Une règle sur un événement que personne ne publie ne se déclencherait jamais, sans une erreur."""
    from backend.core.event_hub import EVENT_TYPES

    assert moteur._ecoutes - moteur.DIRECTS <= EVENT_TYPES
    assert not moteur.DIRECTS & EVENT_TYPES
    racine = Path(moteur.__file__).parents[1]
    sources = "".join((racine / f).read_text(encoding="utf-8") for f in ("quotidien/courriels_gestes.py", "automatismes/routes.py"))
    assert all(f'moteur.observer("{e}"' in sources for e in moteur.DIRECTS)


def test_un_signal_reveille_seulement_la_regle_qui_le_nomme(_etat):
    from backend.automatismes.routes import signaler

    _regle(quand="signal", contient="coolify", texte="Déploiement")
    assert signaler({"nom": "porte du garage", "message": "ouverte"})["regles"] == []
    d = signaler({"nom": "Coolify", "message": "site en ligne"})
    assert d["sujet"] == "Coolify, site en ligne" and len(d["regles"]) == 1
    moteur._traiter("automatismes.signal", {"sujet": d["sujet"]})
    assert _etat == ["Déploiement : Coolify, site en ligne"]
    with pytest.raises(HTTPException):
        signaler({"message": "sans nom"})


def test_un_mail_arrive_reveille_sa_regle_sans_entrer_dans_le_concentrateur(monkeypatch):
    """Ce qui était là au démarrage se tait, un mail neuf se dit une fois, et son objet ne va qu'aux règles."""
    from backend.automatismes import regles as R
    from backend.quotidien import courriels_gestes as G

    boite = [{"id": "1", "de": "Banque", "objet": "Relevé", "classe": "a_lire", "lu": False}]
    vus: list[dict] = []
    tours = iter([boite, [*boite, {"id": "2", "de": "Léa", "objet": "Dîner ?", "classe": G.courriels.REPONDRE, "lu": False}]] * 2)

    async def lire(*, neuf=False):
        return {"erreur": "", "messages": next(tours)}

    async def dormir(_):
        if len(tour) == 2:
            raise asyncio.CancelledError
        tour.append(1)
    tour: list[int] = []
    monkeypatch.setattr(G.courriels, "lire", lire)
    monkeypatch.setattr(G.connexions, "lire", lambda g: {"x": 1})
    monkeypatch.setattr(G, "asyncio", types.SimpleNamespace(sleep=dormir, to_thread=asyncio.to_thread))
    monkeypatch.setattr(moteur, "observer", lambda e, c: vus.append({"e": e, **c}))
    monkeypatch.setattr(R, "ecoute", lambda *q: True)
    faux = types.SimpleNamespace(options=lambda: {"alerte_mails": False}, en_silence=lambda t: False)
    monkeypatch.setattr("backend.jarvis.carnet.carnet", lambda: faux)
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(G.boucle())
    assert vus == [{"e": "courriels.recu", "sujet": "Léa, Dîner ?", "a_repondre": True}]


def test_les_phrases_des_jours():
    f = lambda j: regles.phrase({"quand": "horaire", "alors": "planche", "heure": "07:00", "jours": j})  # noqa: E731
    assert f([]) == "À 07 h 00, tous les jours, envoyer la planche des rendus sur Telegram."
    assert "le lundi, le mardi et le vendredi," in f([0, 1, 4])


def test_un_automatisme_peut_faire_parler_jarvis(monkeypatch):
    """« Quand la file du Studio est finie, dis-le-moi » : le même chemin qu'un rappel, donc muet la nuit et montré sur le téléphone."""
    from backend.automatismes import moteur
    from backend.core import event_hub

    partis = []
    monkeypatch.setattr(event_hub, "get_event_hub", lambda: type("Bus", (), {"publish": lambda self, t, c: partis.append((t, c))})())
    ok, _ = moteur.GESTES["jarvis"]({}, "La file du Studio est terminée")
    assert ok and partis == [("jarvis.rappel.echu", {"id": "", "texte": "La file du Studio est terminée", "genre": "annonce"})]
