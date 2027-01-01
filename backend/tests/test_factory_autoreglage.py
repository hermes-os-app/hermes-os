"""L'auto-réglage de la conduite propose, l'opérateur décide (proposition 12 du 2026-11-11).

`config/factory_conduite.yaml` a été réglé à la main d'après un seul banc (2026-11-07 : m9, deux réflexions du spécifieur
arrêtées au plafond, où la spécification était déjà rédigée). Ces tests empêchent qu'un réglage change sans accord, qu'une
hausse acceptée se repropose sur les mêmes saturations, et qu'un fichier versionné soit réécrit.
"""
from __future__ import annotations

import pytest

from backend.factory import autoreglage, conduite, telemetrie


@pytest.fixture(autouse=True)
def _reglage(tmp_path, monkeypatch):
    f = tmp_path / "factory_conduite.yaml"
    f.write_text("modeles:\n  lent:\n    debit_tok_s: 30\n", encoding="utf-8")
    monkeypatch.setattr(conduite, "FICHIER", f)
    monkeypatch.setattr(autoreglage, "fichier_applique", lambda: tmp_path / "conduite-appliquee.yaml")
    monkeypatch.setattr(autoreglage, "_fichier_decisions", lambda: tmp_path / "decisions.json")
    conduite._reinitialiser_pour_tests()
    yield f
    conduite._reinitialiser_pour_tests()


def _appels(role: str, modele: str, n: int, *, fin: str = "stop", derniere: str = "texte", tok_s: float = 30.0) -> None:
    c = conduite.pour(role, modele)
    queue = {"reflexion": '"reasoning_content"', "texte": '"delta":{"content"', "outil": '"tool_calls"'}[derniere]
    for _ in range(n):
        telemetrie.noter(f"travail:fact_x:{role}", modele, {"sortie": 900, "generation_tok_s": tok_s, "entree": 5000},
                         queue=f'{queue} "finish_reason":"{fin}"', plafonds=(c.raisonnement, c.sortie_totale))


def test_une_reflexion_saturee_propose_une_hausse_qui_ne_s_applique_qu_avec_accord(_reglage):
    conduite.annoncer("travail:fact_x:SPEC_WRITER", "SPEC_WRITER")
    avant = conduite.pour("SPEC_WRITER", "lent").raisonnement
    _appels("SPEC_WRITER", "lent", 3, fin="length", derniere="reflexion")
    _appels("SPEC_WRITER", "lent", 3)
    (p,) = [x for x in autoreglage.propositions() if x["chemin"][-1] == "raisonnement"]
    assert (p["chemin"], p["actuel"], p["etat"]) == (["modeles", "lent", "cadrage", "raisonnement"], avant, "en_attente")
    assert p["propose"] > avant
    assert conduite.pour("SPEC_WRITER", "lent").raisonnement == avant  # rien sans accord
    texte_versionne = _reglage.read_text(encoding="utf-8")
    autoreglage.appliquer(p["id"])
    assert conduite.pour("SPEC_WRITER", "lent").raisonnement == p["propose"]
    assert _reglage.read_text(encoding="utf-8") == texte_versionne
    assert conduite.pour("SPEC_WRITER", "lent").sortie == conduite.pour("SPEC_WRITER").sortie
    # Les saturations qui ont justifié la hausse étaient servies sous l'ancien plafond : pas de seconde hausse.
    assert not [x for x in autoreglage.propositions() if x["chemin"][-1] == "raisonnement"]


def test_une_ecriture_saturee_propose_la_sortie_et_un_debit_faux_sa_valeur_mesuree():
    _appels("CODE_REVIEW", "lent", 10, fin="length", derniere="texte", tok_s=12.0)
    chemins = {tuple(p["chemin"]): p for p in autoreglage.propositions()}
    assert ("modeles", "lent", "jugement", "sortie") in chemins
    assert ("modeles", "lent", "jugement", "raisonnement") not in chemins
    assert chemins[("modeles", "lent", "debit_tok_s")]["propose"] == 12


def test_peu_d_appels_ne_proposent_rien_et_un_rejet_reste_rejete():
    _appels("CODE_REVIEW", "lent", autoreglage.APPELS_MIN - 1, fin="length", derniere="texte")
    assert autoreglage.propositions() == []
    _appels("CODE_REVIEW", "lent", 1, fin="length", derniere="texte")
    (p,) = [x for x in autoreglage.propositions() if x["chemin"][-1] == "sortie"]
    autoreglage.rejeter(p["id"])
    assert [x["etat"] for x in autoreglage.propositions() if x["id"] == p["id"]] == ["rejetee"]


def test_des_sorties_illisibles_sans_saturation_sont_un_constat_qui_ne_s_applique_pas():
    class Store:
        def executions_depuis(self, depuis):
            return ([{"role": "TEST_DESIGNER", "statut": "termine", "erreur": "sortie illisible : aucun bloc"}] * 3
                    + [{"role": "TEST_DESIGNER", "statut": "termine", "erreur": ""}] * 2)

    (c,) = autoreglage.propositions(store=Store())
    assert c["chemin"] == ["constat", "TEST_DESIGNER"] and c["propose"] is None
    with pytest.raises(ValueError):
        autoreglage.appliquer(c["id"], store=Store())
