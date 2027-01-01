"""Un site statique ouvert proprement au navigateur est vérifié, pas « partiel ».

Chaque site de la Factory (essais du 2026-10-21) finissait `WAITING_APPROVAL` sur
« validations : qualité partielle, pas verifiee » : aucun runner de tests ne
s'applique à un site, donc la qualité ne pouvait jamais dépasser « partielle »,
même quand `site_statique` avait ouvert la page à deux largeurs sans la moindre
erreur — la seule mesure qu'un site admette.
"""
from __future__ import annotations

from backend.mission.verification import qualite_de

BASE = {"verified": True, "measured": True, "contradicted": False, "manifeste": None, "imports": None}
SITE_OK = {"ran": True, "pages": ["index.html"], "defauts": [], "avertissements": []}


def test_un_site_ouvert_sans_defaut_est_verifie():
    assert qualite_de({**BASE, "tests": {"ran": False, "reason": "aucun runner"}, "site": SITE_OK}) == "verifiee"


def test_un_avertissement_seul_ne_declasse_pas():
    site = {**SITE_OK, "avertissements": [{"genre": "debordement", "detail": "12 px"}]}
    assert qualite_de({**BASE, "tests": {"ran": False}, "site": site}) == "verifiee"


def test_un_defaut_au_navigateur_contredit_toujours():
    site = {**SITE_OK, "defauts": [{"genre": "image_illisible", "detail": "images/a.png"}]}
    v = {**BASE, "tests": {"ran": False}, "site": site, "contradicted": True}
    assert qualite_de(v) == "contredite"


def test_un_site_non_ouvert_reste_partiel():
    # Chromium absent : on ne conclut pas de ce qu'on n'a pas mesuré.
    assert qualite_de({**BASE, "tests": {"ran": False}, "site": {"ran": False, "reason": "x"}}) == "partielle"
    assert qualite_de({**BASE, "tests": {"ran": False}, "site": None}) == "partielle"


def test_des_tests_qui_echouent_l_emportent_sur_un_site_propre():
    v = {**BASE, "tests": {"ran": True, "passed": False}, "site": SITE_OK}
    assert qualite_de(v) == "contredite"
