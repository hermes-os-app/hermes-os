"""§9.3 A-4 — doc_qa porté d'OpenJarvis, juge LFM2.5-2.6B en CPU.

Incidents empêchés :
- un score qui dérive de la référence (pondération, seuils de réussite,
  barème des faits) sans qu'on le sache — les chiffres ne seraient plus
  comparables à ceux d'OpenJarvis ;
- un juge en panne qui efface 20 % du score en silence : il note 0 comme
  la référence, mais `erreurs_juge` le compte et `score_sans_juge` le
  contourne (CLAUDE.md, « ni un échec sur parole ») ;
- un second LLM qui se greffe sur un port occupé : on ne saurait pas quel
  modèle a jugé.
"""
from __future__ import annotations

import asyncio

import pytest

from backend.benchmark_suite.reconnues import doc_qa, second_llm


def test_les_30_taches_de_la_reference():
    t = doc_qa.taches()
    assert len(t) == 30
    assert [x["difficulte"] for x in t].count("hard") == 10
    assert all(x["required_facts"] and 3 <= len(x["documents"]) <= 6 for x in t)


def test_bareme_des_faits_et_citations_fidele():
    faits = [{"fact": "reclaims storage from dead tuples", "source_doc_index": 0},
             {"fact": "forks child process", "source_doc_index": 1}]
    rep = "VACUUM reclaims storage occupied by dead tuples [Doc 1]."
    s, det = doc_qa.score_faits(rep, faits)
    assert s == 0.5 and det[0]["trouve"] and not det[1]["trouve"]
    assert doc_qa.score_citations(rep, faits) == 0.5
    # Pas de citation : 0, même avec tous les faits (référence).
    assert doc_qa.score_citations("reclaims storage dead tuples", faits) == 0.0


def _tache():
    return doc_qa.taches()[0]


async def _juge_oui(prompt, systeme):
    return "\n".join(f"{i}. yes — ok" for i in range(1, 6))


def test_reussite_selon_les_seuils_de_la_reference():
    t = _tache()
    rep = ("VACUUM reclaims storage from dead tuples [Doc 1]. Deleted or updated "
           "tuples remain until VACUUM runs [Doc 1].")
    n = asyncio.run(doc_qa.noter_tache(t, rep, _juge_oui))
    assert n["correct"] and n["score"] == 1.0 and n["checklist"] == 1.0


def test_juge_en_panne_compte_et_contourne():
    async def panne(prompt, systeme):
        raise ConnectionError("refusé")

    t = _tache()
    rep = ("VACUUM reclaims storage from dead tuples [Doc 1]. Deleted or updated "
           "tuples remain until VACUUM runs [Doc 1].")
    n = asyncio.run(doc_qa.noter_tache(t, rep, panne))
    assert n["checklist"] == 0.0 and n["score"] == 0.8
    assert n["score_sans_juge"] == 1.0 and n["erreur_juge"].startswith("ConnectionError")
    agg = doc_qa.noter([{**n, "difficulte": "easy"}])
    assert agg["erreurs_juge"] == 1


def test_reponse_vide_echoue_sans_juger():
    appels = []

    async def juge(p, s):
        appels.append(p)
        return ""

    n = asyncio.run(doc_qa.noter_tache(_tache(), "  ", juge))
    assert n["correct"] is False and appels == []


def test_second_llm_refuse_un_port_occupe(monkeypatch):
    import httpx

    class _Occupe:
        def __init__(self, *a, **k): ...
        async def __aenter__(self): return self
        async def __aexit__(self, *a): return False
        async def get(self, url): return httpx.Response(200)

    monkeypatch.setattr(second_llm.httpx, "AsyncClient", _Occupe)

    async def essai():
        async with second_llm.second_llm(port=8098):
            pass

    with pytest.raises(RuntimeError, match="déjà occupé"):
        asyncio.run(essai())


def test_second_llm_en_cpu_pur_sans_raisonnement():
    cmd = second_llm.commande(8098)
    assert cmd[cmd.index("-ngl") + 1] == "0" and cmd[cmd.index("-dev") + 1] == "none"
    assert cmd[cmd.index("--reasoning-budget") + 1] == "0"
    assert cmd[cmd.index("--port") + 1] == "8098"


def test_juge_qui_s_arrete_au_premier_item_est_relance():
    """Mesuré le 2026-09-29 : LFM2.5-2.6B ne répond qu'à l'item 1. Sans
    relance, la check-list plafonnait à 0,2 pour tout modèle évalué."""
    appels = []

    async def juge_laconique(prompt, systeme):
        appels.append(prompt)
        return "1. YES — grounded" if len(appels) == 1 else "YES — fine"

    rep = ("VACUUM reclaims storage from dead tuples [Doc 1]. Deleted or updated "
           "tuples remain until VACUUM runs [Doc 1].")
    n = asyncio.run(doc_qa.noter_tache(_tache(), rep, juge_laconique))
    assert len(appels) == 5 and n["checklist"] == 1.0 and n["juge_illisible"] == 0
    assert sum(1 for i in n["juge"] if i.get("relance")) == 4
