"""Les critères d'une spécification : une puce de premier niveau = un critère.

Incident 2026-10-21 (premier travail Factory réel) : la spécification de
SPEC_WRITER avait deux critères, chacun avec une sous-puce « Vérifié par : »
et un bloc de code. Le lecteur en comptait trois (la sous-puce), dépassait le
seuil du parcours court et lançait une mission de planification inutile.
"""
from backend.factory.consignes import lire_specification

SPEC = """# T
## Critères d'acceptation
- **Module fonctionnel** : l'import ne lève pas d'erreur.
  - Vérifié par :
    ```bash
    - ceci n'est pas une puce
    python -c "import convertir"
    ```
- **Tests passants** : pytest retourne 0.
  - Vérifié par : `pytest test_convertir.py`
## Tests attendus
- hors section
"""


def test_les_sous_puces_et_les_blocs_de_code_ne_font_pas_des_criteres():
    _, criteres = lire_specification(SPEC)
    assert len(criteres) == 2
    assert criteres[0].startswith("**Module fonctionnel**")
    assert "Vérifié par" in criteres[0]
    assert "ceci n'est pas une puce" not in " ".join(criteres)


def test_les_criteres_numerotes_et_a_cocher_restent_lus():
    _, criteres = lire_specification("## Critères d'acceptation\n1. a\n2) b\n- [ ] c\n- [x] d\n")
    assert criteres == ["a", "b", "c", "d"]


def test_l_apostrophe_typographique_du_titre_n_est_pas_une_absence_de_criteres():
    """Incident 2026-10-21 : « ## Critères d’acceptation » (U+2019) donnait
    `sortie illisible : aucun critère d'acceptation` sur une spécification
    correcte rendue par gpt-oss-20b — travail bloqué par l'instrument."""
    spec = "# T\n\n## Critères d’acceptation  \n- Le module s'importe.  \n- pytest passe.  \n\n## Tests attendus\n"
    _, criteres = lire_specification(spec)
    assert criteres == ["Le module s'importe.", "pytest passe."]


def test_un_livrable_declare_avec_le_point_de_montage_devient_relatif():
    """Travail Factory réel (2026-10-21) : le plan listait `/workspace/convertir.py` ;
    le manifeste comparait au disque hôte et déclarait ces livrables manquants."""
    from backend.factory.consignes import lire_plan

    plan = lire_plan('```json\n{"taches": [{"id": "t1", "titre": "a", "objectif": "b", "depend_de": [], '
                     '"livrables": ["/workspace/convertir.py", "./test_x.py", "src/ok.py"], "validation": "v"}]}\n```')
    assert plan[0]["livrables"] == ["convertir.py", "test_x.py", "src/ok.py"]


def test_chaque_consigne_dit_qu_aucun_interlocuteur_ne_repondra():
    """Deux travaux réels (2026-10-21) : SPEC_WRITER, puis MISSION_PLANNING, ont répondu
    par une question issue de la skill de brainstorming de l'agent ; la sortie
    illisible bloquait le travail."""
    from backend.factory.consignes import CONSIGNES, consigne

    for role in CONSIGNES:
        texte = consigne(role)
        assert "ne pose aucune question" in texte
        assert texte.endswith(CONSIGNES[role])


def test_le_cumul_des_changements_ne_compte_pas_le_bytecode(monkeypatch):
    """Rapport du premier travail Factory réel : quatre `.pyc` parmi les fichiers créés."""
    from types import SimpleNamespace

    from backend.checkpoints import checkpoint as cp
    from backend.factory import changements

    monkeypatch.setattr(cp, "apercu", lambda _c: SimpleNamespace(
        a_supprimer=["convertir.py", "__pycache__/convertir.cpython-314.pyc", "x/__pycache__/y.pyc",
                     ".pytest_cache/README.md"],
        a_restaurer=[], a_recreer=[]))
    assert changements.cumul("cp1")["created"] == ["convertir.py"]


def test_un_livrable_irrealisable_ne_part_pas_au_manifeste():
    """Carnet (fact_45f0e4fc68b7, 2026-10-30) : `backend/.venv` et `backend/app/main.py (ajout routes auth)` étaient
    déclarés ; le manifeste les disait manquants et chaque tâche repartait en réparation (~11-16 min de GPU, sans effet)."""
    from backend.factory import consignes

    plan = consignes.lire_plan(
        '```json\n{"taches": [{"id": "t1", "titre": "T", "objectif": "o", "depend_de": [], '
        '"livrables": ["backend/.venv", "backend/app/main.py (ajout routes auth)", "backend/app/main.py", '
        '"node_modules/x/index.js", "backend/README.md", "  "], "validation": "v"}]}\n```')
    assert plan[0]["livrables"] == ["backend/app/main.py", "backend/README.md"]


def test_v4b5_le_planificateur_n_est_pas_menace_d_un_refus_qu_il_ne_peut_eviter():
    """Banc v4b5 du 2026-11-15 : le socle de m4_api porte 5 des 6 à 7 livrables, la règle de la moitié est intenable, et la
    consigne disait « Hermes OS refuse un plan qui ne le respecte pas ». Le 27B-bs a recompté les fichiers jusqu'à son
    budget de raisonnement, douze tours de suite, et la planification a expiré à 516 s (travail en
    `service_indisponible`). Hermes OS redécoupe pourtant lui-même un plan refusé (`_plan_acceptable`)."""
    from backend.factory.consignes import CONSIGNES

    planif = CONSIGNES["MISSION_PLANNING"]
    assert "refuse un plan" not in planif
    assert "rends ton plan tel quel" in planif
