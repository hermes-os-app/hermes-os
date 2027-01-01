"""Le tri par groupe de la quarantaine : il propose, il ne décide rien.

Incident : 45 souvenirs en attente du 2026-09-30 au 2026-12-23, présentés un par un ;
aucun n'avait été tranché en dix semaines."""
from __future__ import annotations

import pytest

from backend.memory.tri import classer, grouper


@pytest.mark.parametrize("contenu, groupe", [
    ("L'utilisateur reprend.", "passager"),
    ("L'utilisateur reprend ou il était.", "passager"),
    ("L'utilisateur mentionne 'option 1'.", "passager"),
    ("L'utilisateur autorise à le faire.", "passager"),
    ("L'utilisateur veut un logiciel fonctionnel sur Windows 10 et Windows 11.", "consigne"),
    ("L'utilisateur a exécuté `npm install` dans le projet `site`.", "consigne"),
    ("L'utilisateur a un second écran Samsung Odyssey G9.", "durable"),
    ("L'utilisateur décrit son style comme décontracté mais pro.", "durable"),
    ("L'utilisateur a déjà un bot configuré.", "durable"),
])
def test_classement(contenu, groupe):
    assert classer(contenu).groupe == groupe


def _s(ident, contenu, jour, quarantaine=True, etat="actif"):
    return {"id": ident, "content": contenu, "created_at": f"2026-10-{jour:02d}",
            "en_quarantaine": quarantaine, "etat": etat}


def test_un_doublon_montre_le_souvenir_qu_il_repete():
    groupes = grouper([
        _s("garde", "L'utilisateur a un écran Samsung Odyssey G9.", 1, quarantaine=False),
        _s("double", "L'utilisateur a un écran Samsung Odyssey G9", 5),
    ])
    assert [g["groupe"] for g in groupes] == ["doublon"]
    assert groupes[0]["souvenirs"][0]["double_de"] == "garde"


def test_le_plus_ancien_de_deux_doubles_en_attente_reste_a_lire():
    groupes = grouper([
        _s("recent", "L'utilisateur code surtout en Rust.", 9),
        _s("ancien", "L'utilisateur code surtout en Rust.", 2),
    ])
    par_groupe = {g["groupe"]: [x["id"] for x in g["souvenirs"]] for g in groupes}
    assert par_groupe == {"doublon": ["recent"], "durable": ["ancien"]}


def test_un_souvenir_valide_ou_perime_n_est_pas_propose_au_tri():
    assert grouper([
        _s("valide", "L'utilisateur vit en France.", 1, quarantaine=False),
        _s("perime", "L'utilisateur reprend.", 2, etat="obsolete"),
    ]) == []


def test_seul_le_groupe_durable_ne_propose_pas_d_ecarter():
    groupes = grouper([_s("a", "L'utilisateur reprend.", 1),
                       _s("b", "L'utilisateur a deux écrans.", 2)])
    assert {g["groupe"]: g["ecarter"] for g in groupes} == {"passager": True, "durable": False}
