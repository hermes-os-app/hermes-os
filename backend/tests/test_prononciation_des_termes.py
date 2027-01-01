"""Le briefing disait « lama, cup » pour llama.cpp et « Hermès Ouest » pour Hermes OS (écouté le 2026-12-30)."""
import pytest

from backend.voice import prononciation, termes


def lu(texte, regles=()):
    return prononciation.appliquer(texte, "fr", list(regles))


@pytest.mark.parametrize("ecrit, dit", [
    ("llama.cpp b13808", "lama point cé pé pé b treize mille huit cent huit"), ("jeuxvideo.com", "jeux vidéo point comme"), ("sur gamekult.com", "sur gamekult point comme"),
    ("le paquet ROCm pour Ubuntu", "le paquet rokème pour oubountou"), ("Hermes OS", "Hermes o èsse"), ("Nova AI", "Nova a i"),
    ("Qwen4", "Kouenne quatre"), ("Q4_K_M", "Q quatre K M"), ("12 tokens/s", "douze tokennes par seconde"),
    ("Ryzen 7 9800X3D", "Raïzène sept neuf mille huit cents X trois D"), ("patch 2.07.02", "patch deux point zéro sept point zéro deux"), ("mode 0600", "mode zéro six cents"),
])
def test_un_terme_se_lit_comme_il_se_dit(ecrit, dit):
    assert lu(ecrit) == dit


@pytest.mark.parametrize("texte", ["J'ai vu les os du chien.", "Il a dit oui. non, peut-être.", "Trois games sur dix"[:5], "Les apis et les moe.", "etc. et ainsi de suite"])
def test_un_mot_francais_ne_change_pas(texte):
    assert lu(texte) == texte


def test_la_regle_de_l_utilisateur_gagne():
    regle = {"motif": "llama.cpp", "remplacement": "lama cépépé", "langue": "fr", "mot_entier": True, "sensible_casse": False}
    assert lu("llama.cpp sort", [regle]) == "lama cépépé sort"


def test_l_anglais_reste_en_anglais():
    assert prononciation.appliquer("Gemma tokens/s", "en", []) == "Gemma tokens/s"


def test_les_milliers_ne_mangent_pas_un_nombre_voisin():
    assert lu("844 000 euros") == "huit cent quarante-quatre mille euros"


def test_un_terme_n_est_jamais_reecrit_deux_fois():
    assert not {t.lower() for t in termes._EXACTS} & set(termes._PAR_MINUSCULE)


@pytest.mark.parametrize("ecrit, dit", [
    ("les cartes NVIDIA et Nvidia", "les cartes enne vidia et enne vidia"), ("la licence MIT", "la licence ème, i, té"),
    ("GTA VI sur PlayStation 5", "GTA six sur plé stécheune cinq"), ("la RTX 5070 Ti", "la RTX cinq mille soixante-dix té-i"),
    ("sur r/LocalLLaMA", "sur rédite, local lama"), ("le subreddit r/selfhosted", "le subreddit selfhosted"),
    ("l'Epic Games Store", "le store épik guéïmz"), ("34 tok/s", "trente-quatre tokennes par seconde"),
    ("C'est sorti. DokeV arrive", "C'est sorti. Doquévi arrive"),
])
def test_les_mots_releves_dans_cinquante_briefings(ecrit, dit):
    """2026-12-30 : « MIT » s'entendait « mythique », « driver » « drivet », « Tencent » « temps sans », « l'Epic Games » « les pig game »."""
    assert lu(ecrit) == dit


@pytest.mark.parametrize("ecrit, dit", [
    ("Va sur amazon.com.", "Va sur amazon point comme."), ("Resident Evil", "Rézidènnte ivol"), ("chez Tencent", "chez tène sènnte"),
    ("L'Epic Games Store offre", "Le store épik guéïmz offre"), ("les jeux de l’Epic Games Store", "les jeux du store épik guéïmz"),
    ("la RX 9070 GRE", "la ère ixe neuf mille soixante-dix G R E"), ("un modèle Nemotron", "un modèle némotronne"), ("Terminal-Bench", "Terminal-bènnche"),
    ("un benchmark", "un benchmark"), ("Comme hier", "Comme hier"),
])
def test_une_fin_de_mot_ne_se_lit_pas_du_nez(ecrit, dit):
    """2026-12-30 : l'opérateur entend « point con » pour « .com » ; « Resident Evil » sortait « résidents y veulent », « Nemotron » « ne motron »."""
    assert lu(ecrit) == dit


@pytest.mark.parametrize("ecrit, dit", [
    ("en promotion à -70 %", "en promotion à moins soixante-dix pour cent"), ("entre 10-20 %", "entre dix à vingt pour cent"), ("+15 %", "plus quinze pour cent"),
    ("la PR #33626", "la PR numéro trente-trois mille six cent vingt-six"), ("750 W", "sept cent cinquante watts"), ("120 Hz", "cent vingt hertz"),
    ("en 1440p", "en mille quatre cent quarante pé"), ("262k", "deux cent soixante-deux mille"), ("1 M de contexte", "un million de contexte"),
    ("2.5x plus vite", "deux point cinq fois plus vite"), ("35B paramètres", "trente-cinq milliards de paramètres"), ("100 M€", "cent millions d'euros"),
    ("5 M$", "cinq millions de dollars"), ("21h30", "vingt et une heures trente"), ("M4 et 4K", "M quatre et quatre K"),
])
def test_un_signe_ou_une_unite_se_dit_en_entier(ecrit, dit):
    """« -70 % » perdait son « moins » ; « 750 W », « 262k » et « 2.5x » se lisaient à la lettre."""
    assert lu(ecrit) == dit
