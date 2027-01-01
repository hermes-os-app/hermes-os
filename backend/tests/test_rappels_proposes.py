"""Un rappel se propose sur une échéance dite, et sur rien d'autre (2026-12-26)."""
from datetime import datetime

import pytest

from backend.quotidien import rappels

LA = datetime(2026, 12, 26, 14)


@pytest.mark.parametrize("dit, texte, quand", [
    ("Je dois rendre le dossier avant jeudi.", "Rendre le dossier avant jeudi", datetime(2026, 12, 31, 9)),
    ("Salut ! J'ai rdv chez le dentiste mardi 5 janvier à 14h30", "Rdv chez le dentiste mardi 5 janvier à 14h30", datetime(2027, 1, 5, 14, 30)),
    ("Il faut payer la facture le 12. Tu as une idée de recette ?", "Payer la facture le 12", datetime(2027, 1, 12, 9))])
def test_une_echeance_dite_se_propose(dit, texte, quand):
    p = rappels.proposer(dit, LA)
    assert p and p["texte"] == texte and datetime.fromtimestamp(p["echeance"]) == quand


@pytest.mark.parametrize("dit", ["Quels films passent vendredi soir ?", "Explique-moi la Révolution de 1789", "Il fait beau aujourd'hui",
                                 "Fais un site avec 3 pages", "Je dois comprendre ce code", "Il faut que tu corriges le bug", "x" * 500, ""])
def test_le_reste_ne_propose_rien(dit):
    assert rappels.proposer(dit, LA) is None


def test_un_moment_passe_ou_vide_se_refuse():
    from backend.quotidien.semaine import SaisieRefusee

    for texte, quand in (("a", 1.0), ("", 9e12)):
        with pytest.raises(SaisieRefusee):
            rappels.ajouter(texte, quand)
