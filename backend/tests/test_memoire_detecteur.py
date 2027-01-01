"""Le détecteur propose, ne tranche pas, et ne perd aucune réponse brute (modèle simulé : le banc réel est dans
experiments/contradictions)."""
from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace

import pytest

from backend.memory import contradictions, detecteur_contradictions as det, episodic
from backend.memory.confiance import Origine, Provenance
from backend.memory.db import init_db, make_engine, make_session_factory


@pytest.fixture
def session(tmp_path):
    engine = make_engine(str(tmp_path / "m.db"))
    init_db(engine)
    with make_session_factory(engine)() as s:
        yield s


def _m(s, texte):
    return episodic.add_memory(s, type_="decision", content=texte, provenance=Provenance.depuis(Origine.HUMAIN, "t"))


def _chat(reponses):
    appels = []

    async def chat(messages, **kw):
        appels.append(messages[0]["content"])
        return SimpleNamespace(content=reponses.pop(0), metadata={})
    chat.appels = appels
    return chat


def test_une_passe_signale_seulement_les_oui_et_journalise_le_brut(session, tmp_path):
    a, b = _m(session, "le cache ram de llama-server reste à 8 Gio"), _m(session, "le cache ram de llama-server est à 2 Gio")
    _m(session, "idée de cadeau pour mars")  # aucun terme en commun : jamais jugée
    j = tmp_path / "j.jsonl"
    r = asyncio.run(det.passe(session, _chat(['{"contradiction": true, "raison": "8 Gio contre 2 Gio"}']), journal=j))
    assert r == {"juges": 1, "signales": 1, "illisibles": 0, "panne": ""}
    ouv = contradictions.ouvertes(session)
    assert len(ouv) == 1 and ouv[0].detectee_par.startswith("modele:") and "8 Gio" in ouv[0].raison
    assert json.loads(j.read_text().splitlines()[0])["brut"].startswith('{"contradiction": true')
    assert {a.id, b.id} == {ouv[0].a_id, ouv[0].b_id}


def test_une_paire_jugee_n_est_pas_rejugee_mais_une_reponse_illisible_se_rejuge(session, tmp_path):
    _m(session, "le briefing part avant sept heures du matin"), _m(session, "le briefing part à neuf heures du matin")
    j = tmp_path / "j.jsonl"
    r1 = asyncio.run(det.passe(session, _chat(["je ne sais pas"]), journal=j))
    assert r1["illisibles"] == 1 and contradictions.ouvertes(session) == []
    r2 = asyncio.run(det.passe(session, _chat(['{"contradiction": false, "raison": "non"}']), journal=j))
    assert r2["juges"] == 1 and r2["signales"] == 0
    chat3 = _chat([])
    assert asyncio.run(det.passe(session, chat3, journal=j)) == {"juges": 0, "signales": 0, "illisibles": 0, "panne": ""}
    assert chat3.appels == []


def test_une_panne_du_modele_n_invente_aucun_verdict(session, tmp_path):
    _m(session, "le backend se redémarre sans demander"), _m(session, "ne jamais redémarrer le backend sans demander")

    async def casse(messages, **kw):
        raise RuntimeError("bail refusé")

    r = asyncio.run(det.passe(session, casse, journal=tmp_path / "j.jsonl"))
    assert r == {"juges": 0, "signales": 0, "illisibles": 0, "panne": "RuntimeError : bail refusé"} and contradictions.ouvertes(session) == []


def test_un_json_mal_ferme_mais_juste_n_est_pas_jete_comme_illisible():
    """Réponse brute réelle d'Ornith en production (2026-11-14) : guillemet final absent."""
    brut = '{"contradiction": true, "raison": "le même serveur (zircon) écoute sur un seul port (443 vs 80)}'
    assert det.lire_verdict(brut) == (True, "le même serveur (zircon) écoute sur un seul port (443 vs 80)")
    assert det.lire_verdict('{"contradiction": false, "raison": "deux services"}') == (False, "deux services")
    assert det.lire_verdict("je ne sais pas") == (None, "")
