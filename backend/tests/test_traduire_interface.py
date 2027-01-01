"""La traduction de l'interface : un trou perdu afficherait un chiffre à la place d'un autre (2026-12-26)."""
import json

from scripts.traduire_interface import accepter, traduire


def test_un_texte_dont_un_trou_manque_est_refuse():
    assert accepter("{} sur {}", "{} of {}")
    assert not accepter("{} sur {}", "{} of all")
    assert not accepter("Garde", "")
    assert not accepter("Garde", None)


def test_chaque_lot_accepte_est_garde_et_le_refuse_revient():
    gardes: dict[str, str] = {}
    faits, refuses = traduire(["Garde", "{} plans"], lambda q: "Voici : " + json.dumps({"1": "Guard", "2": "shots"}), garder=gardes.update)
    assert (faits, refuses, gardes) == (1, ["{} plans"], {"Garde": "Guard"})


def test_une_reponse_illisible_ne_garde_rien():
    assert traduire(["Garde"], lambda q: "désolé", garder=lambda b: None) == (0, ["Garde"])
