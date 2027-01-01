"""Tout événement que la Factory publie est déclaré.

`publier("ecart_modele", …)` existait dans l'orchestrateur sans clé dans `FACTORY_EVENTS` : le `KeyError` était avalé par
le `except` de `publier`, et l'écart entre le modèle demandé et le modèle servi n'est jamais parvenu à personne. Le
défaut est invisible à l'exécution (une observation ne casse pas un travail) : seul un test sur le code le voit.
"""
from __future__ import annotations

import re
from pathlib import Path

from backend.core.event_topics import FACTORY_TOPICS
from backend.factory.evenements import FACTORY_EVENTS


def test_chaque_evenement_publie_par_la_factory_est_declare():
    publies = set()
    for f in Path("backend/factory").glob("*.py"):
        publies |= set(re.findall(r'publier\(\s*"([a-z_]+)"', f.read_text(encoding="utf-8")))
    assert publies - {"nom"}, "le motif ne trouve plus aucun appel : le test ne prouve plus rien"
    assert publies <= set(FACTORY_EVENTS), f"événements publiés mais non déclarés : {sorted(publies - set(FACTORY_EVENTS))}"


def test_chaque_evenement_declare_est_un_sujet_connu_du_hub():
    assert set(FACTORY_EVENTS.values()) <= FACTORY_TOPICS
