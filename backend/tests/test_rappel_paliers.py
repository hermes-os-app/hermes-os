"""Le rappel se lit palier par palier (2026-11-06).

`experiments/kv-reel/mesure.py` ne regardait que 2k, 32k et plein : tout
l'intervalle où travaille un agent restait non mesuré.
"""
from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from backend.benchmark_suite.qualif import definitions
from backend.benchmark_suite.qualif.adaptateurs import ADAPTATEURS
from backend.benchmark_suite.qualif.adaptateurs.base import AdaptateurIndisponible
from backend.benchmark_suite.qualif.adaptateurs.rappel_paliers import (
    CHOSES, POSITIONS, ajuster, aiguilles, cible_du_palier, composer, foin, lire_paliers, retrouves,
)

SOURCE = "mot " * 5000




def _note(palier, score, debit=30.0, perdues=()):
    return SimpleNamespace(score=score, mesures={"generation_tokens_per_s": debit},
                           detail={"palier": palier, "positions_perdues": list(perdues)})


def _passe(debit_plein=30.0, **remplacer):
    notes = {p: _note(p, 1.0, debit_plein if p == 100 else 30.0) for p in (0, 25, 50, 75, 100)}
    notes.update({int(k[1:]): v for k, v in remplacer.items()})
    return list(notes.values())


def test_le_banc_est_inscrit_au_catalogue_de_qualification():
    assert "rappel_paliers" in ADAPTATEURS
    assert definitions.catalogue().benchmark("rappel_paliers").adaptateur == "rappel_paliers"


def test_le_palier_0_ne_porte_que_les_aiguilles():
    texte, attendus = composer(0, 7, SOURCE)
    assert "mot" not in texte.split("---")[0]
    assert all(code in texte for code in attendus)


def test_les_aiguilles_tombent_sur_les_positions_annoncees():
    caracteres = 20_000
    texte, attendus = composer(caracteres, 7, SOURCE)
    corps = texte.split("\n\n---\n")[0]
    for position, code in zip(POSITIONS, attendus):
        assert abs(corps.index(code) / len(corps) - position / 100) < 0.02


def test_un_code_change_avec_la_graine_et_reste_reproductible():
    # Un code figé finit dans la doc du dépôt, donc dans le foin.
    assert aiguilles(1) == aiguilles(1) != aiguilles(2)


def test_le_foin_ne_cite_pas_les_choses_a_retrouver():
    assert CHOSES[0] not in foin()[:2_000_000]


def test_ajuster_approche_sans_jamais_depasser():
    # Au palier 100 %, un jeton de trop et llama-server refuse la requête.
    async def compter(t: str):
        return len(t) // 3
    texte, _, n = asyncio.run(ajuster(30_000, 7, compter, SOURCE))
    assert 29_000 <= n <= 30_000 and len(texte) // 3 == n


def test_sans_tokenizer_le_banc_est_indisponible_pas_le_modele_mauvais():
    async def compter(t: str):
        return None
    with pytest.raises(AdaptateurIndisponible):
        asyncio.run(ajuster(30_000, 7, compter, SOURCE))


def test_palier_0_reste_a_zero_jeton_de_foin():
    assert cible_du_palier(0, 60_000) == 0 and cible_du_palier(100, 60_000) == 60_000


def test_un_tiret_typographique_n_est_pas_une_aiguille_perdue():
    # LFM3, 2026-10-28 : U+2011 notait 0/3 une réponse exacte.
    assert retrouves("7394‑KESTREL", ["7394-KESTREL"]) == {"7394-KESTREL": True}


def test_une_fenetre_saine_est_validee():
    v = lire_paliers(_passe(), jouables=5)
    assert v["rappel_complet"] and v["palier_decrochage"] is None and v["rappel_moyen"] == 1.0


def test_le_decrochage_dit_le_palier_et_la_position():
    v = lire_paliers(_passe(p75=_note(75, 0.6, perdues=[0, 25])), jouables=5)
    assert v["palier_decrochage"] == 75
    assert v["positions_perdues"] == {"75": [0, 25]}
    assert not v["rappel_complet"]


def test_le_debit_se_lit_sans_entrer_dans_le_verdict():
    # Bonsai 2 à 128k, 2026-11-06 : 8,8 tok/s à plein. Le seuil de 15 tok/s
    # vise les MoE qui débordent, pas un dense (décision de l'opérateur).
    v = lire_paliers(_passe(debit_plein=8.8), jouables=5)
    assert v["rappel_complet"] and v["debit_plein_tps"] == 8.8


def test_un_palier_non_note_ne_valide_rien():
    # Une réponse tronquée est écartée de la note : elle ne prouve rien.
    v = lire_paliers(_passe()[:-1], jouables=5)
    assert not v["rappel_complet"]
