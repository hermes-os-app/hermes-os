"""Briefing du 2026-10-29 : Pocket TTS recevait « 844 000 », « 5,33 », « Nemotron 3.5 » en chiffres bruts
et les lisait n'importe comment. Les nombres doivent arriver en lettres, sur le chemin du briefing comme du chat."""
import pytest

from backend.voice import nombres, prononciation


@pytest.mark.parametrize("texte, attendu", [
    ("844 000 heures de parole", "huit cent quarante-quatre mille heures de parole"),
    ("un taux de 5,33 %", "un taux de cinq virgule trente-trois pour cent"),
    ("Nemotron 3.5", "Nemotron trois point cinq"),
    ("le lundi 2 novembre", "le lundi deux novembre"),
    ("à 14h30 ou 5h", "à quatorze heures trente ou cinq heures"),
    ("le 29/10/2026", "le vingt-neuf octobre deux mille vingt-six"),
    ("1er, 2e, 21e", "premier, deuxième, vingt et unième"),
    ("42 €, 18 °C", "quarante-deux euros, dix-huit degrés Celsius"),
    ("71, 80, 81, 91", "soixante et onze, quatre-vingts, quatre-vingt-un, quatre-vingt-onze"),
    ("200, 201, 1000, 1980", "deux cents, deux cent un, mille, mille neuf cent quatre-vingts"),
    ("1 234 567", "un million deux cent trente-quatre mille cinq cent soixante-sept"),
    ("0,05", "zéro virgule zéro cinq"),
    ("Qwen3 sur H800", "Qwen trois sur H huit cents"),
    # Briefing du 2026-12-25 : « Qwen quatre-vingt-sept B », « un point un.1 », le dollar et le « Go » muets.
    ("Qwen4-27B", "Qwen quatre, vingt-sept B"),
    ("Llama-3.3-70B", "Llama trois point trois, soixante-dix B"),
    ("GLM-5.1-Flash", "GLM cinq point un Flash"),
    ("Hermes Agent v1.1.1.", "Hermes Agent version un point un point un."),
    ("la version v1.2", "la version un point deux"),
    ("60 $, $60, $1.5B", "soixante dollars, soixante dollars, un point cinq milliards de dollars"),
    ("2 millions $", "deux millions de dollars"),
    ("16 Go, 128GB, 2 To", "seize gigaoctets, cent vingt-huit gigaoctets, deux téraoctets"),
    ("le 2026-12-25", "le vingt-cinq décembre deux mille vingt-six"),
    ("de 10-15 jours", "de dix à quinze jours"),
    ("sur r/LocalLLM, 3 avis", "sur LocalLLM, trois avis"),
])
def test_nombres_en_lettres(texte, attendu):
    assert nombres.normaliser(texte, "fr") == attendu


def test_langue_etrangere_et_texte_sans_chiffre_intacts():
    assert nombres.normaliser("5,33 percent in 2026", "en") == "5,33 percent in 2026"
    assert nombres.normaliser("Bonjour Camille", "fr") == "Bonjour Camille"


def test_trop_grand_pour_etre_enonce_se_lit_chiffre_a_chiffre():
    assert nombres.normaliser("1" + "0" * 12, "fr").startswith("un zéro zéro")


def test_appliquer_normalise_sans_regle_et_apres_les_regles():
    assert prononciation.appliquer("48 langues", "fr", regles=[]) == "quarante-huit langues"
    regles = [{"motif": "RX 6800", "remplacement": "Radeon six mille huit cents", "langue": "*"}]
    assert prononciation.appliquer("la RX 6800 et 3 modèles", "fr", regles=regles) == \
        "la radéone six mille huit cents et trois modèles"
