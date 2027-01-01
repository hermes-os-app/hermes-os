"""Une spécification ne porte pas le raisonnement du modèle qui l'a écrite.

Rejeu du 2026-10-22 : `gpt-oss-20b` (spécifieur) a fait précéder son document de son raisonnement ;
la Factory l'a persisté puis transmis à chaque rôle comme « Spécification ». La revue UX, croyant
sa consigne ce raisonnement, a rédigé une spécification au lieu d'un verdict (deux fois : le travail
s'est bloqué en `verdict_invalide`).
"""
from backend.factory import consignes

RAISONNEMENT = ("We need to produce a spec markdown. Must use writing-plans? Let's invoke "
                "superpowers:using-superpowers first.\n\n")
DOC = """# Site vitrine

## Contexte
index.html

## Critères d'acceptation
- la page s'affiche — vérifié par : rendu
"""


def test_le_raisonnement_avant_le_premier_titre_n_entre_pas_dans_la_specification():
    spec, criteres = consignes.lire_specification(RAISONNEMENT + DOC)
    assert spec.startswith("# Site vitrine")
    assert "We need to produce" not in spec and "superpowers" not in spec
    assert criteres == ["la page s'affiche — vérifié par : rendu"]


def test_une_specification_propre_n_est_pas_modifiee():
    spec, _ = consignes.lire_specification(DOC)
    assert spec == DOC.strip()


def test_sans_titre_le_texte_reste_tel_quel_et_la_regle_des_criteres_s_applique():
    import pytest

    with pytest.raises(consignes.SortieIllisible):
        consignes.lire_specification("juste du raisonnement sans titre ni critère")
