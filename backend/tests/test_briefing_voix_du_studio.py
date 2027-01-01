"""Le briefing dit par Drama 3 (2026-12-25) : une réplique ratée est rejouée, et un échec laisse parler la voix locale."""
from __future__ import annotations

import asyncio
import wave
from pathlib import Path
from types import SimpleNamespace

import pytest

from backend.services import briefing, voix_du_briefing
from backend.studio import drama3
from backend.voice import contextes

PHRASE = "Le modèle tient sur la carte et répond vite."


@pytest.fixture(autouse=True)
def _etat_isole(monkeypatch, tmp_path):
    monkeypatch.setattr(contextes, "_fichier", lambda: tmp_path / "contextes.json")
    monkeypatch.setattr(drama3, "fiche", lambda voix: {"id": voix, "nom": "x", "langue": "fr"})


def _wav(chemin: str, trames: int = 4410) -> None:
    with wave.open(chemin, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(44100)
        w.writeframes(b"\1\0" * trames)


def _moteur(appels: list, manque: tuple[str, ...] = ()):
    def generer(lignes, *, voix):
        appels.append([(l["texte"], l["graine"]) for l in lignes])
        faites = [l for l in lignes if l["texte"] not in manque]
        for l in faites:
            _wav(l["sortie"])
        return {"prises": [{"sortie": l["sortie"]} for l in faites]}
    return generer


def test_les_repliques_restent_sous_le_plafond_et_gardent_tout_le_texte():
    # Au-delà de 120 syllabes, Drama 3 répète des phrases entières.
    longue = "Voici une nouvelle, " * 40 + "fin."
    texte = f"{PHRASE} {PHRASE}\n\n{longue}\n\n" + "mot " * 200
    lignes = voix_du_briefing.repliques(texte)
    assert max(voix_du_briefing._syllabes(l) for l, _ in lignes) <= voix_du_briefing.SYLLABES
    assert " ".join(l for l, _ in lignes).split() == texte.split()
    assert lignes[0] == (f"{PHRASE} {PHRASE}", voix_du_briefing.PAUSE_PARAGRAPHE_S)


def test_un_crochet_du_texte_ne_devient_pas_une_consigne_de_jeu():
    assert voix_du_briefing.repliques("[Résolu] La panne est finie.")[0][0] == "Résolu La panne est finie."


def test_un_nombre_reentendu_en_chiffres_compte_comme_juste():
    assert voix_du_briefing.ressemblance("vingt-sept milliards", "27 milliards") == 1.0


def test_seule_la_replique_mal_dite_est_rejouee(tmp_path):
    appels: list = []
    rate = "La seconde nouvelle parle d'un jeu."

    def ecouter(chemin, langue):
        nom = Path(chemin).stem
        return PHRASE if nom.startswith("000") else (rate if nom.endswith("_13") else "charabia sans rapport")

    r = voix_du_briefing.dire(f"{PHRASE}\n\n{rate}", "drama/chaine", tmp_path / "s.wav", generer=_moteur(appels), ecouter=ecouter)
    assert appels == [[(PHRASE, 11), (rate, 11)], [(rate, 12), (rate, 13)]]
    assert r == {"repliques": 2, "reprises": 1, "douteuses": []}
    with wave.open(str(tmp_path / "s.wav")) as w:
        assert w.getnframes() == 2 * 4410 + 2 * int(voix_du_briefing.PAUSE_PARAGRAPHE_S * 44100)


def test_une_replique_sans_aucune_prise_fait_echouer_la_lecture(tmp_path):
    # Un briefing amputé d'une nouvelle passerait pour complet.
    with pytest.raises(drama3.Drama3Refuse):
        voix_du_briefing.dire(f"{PHRASE}\n\nPerdue.", "drama/chaine", tmp_path / "s.wav",
                              generer=_moteur([], ("Perdue.",)), ecouter=lambda c, l: PHRASE)
    assert not (tmp_path / "s.wav").exists()


def test_la_voix_du_studio_ne_se_donne_qu_au_briefing_et_ne_touche_pas_la_voix_locale():
    contextes.enregistrer({"briefing": {"voix_serveur": "drama/chaine", "debit": None, "profil_id": None}})
    assert contextes.voix_studio("briefing") == "drama/chaine"
    from backend.voice.preferences import Preferences

    preferences = Preferences()
    assert contextes.appliquer("briefing", preferences)[0] == preferences
    with pytest.raises(contextes.ContexteInvalide):
        contextes.enregistrer({"nuit": {"voix_serveur": "drama/chaine", "debit": None, "profil_id": None}})


@pytest.mark.parametrize("carte_prise", [True, False])
def test_carte_prise_la_voix_locale_lit_le_briefing_et_la_fiche_le_dit(monkeypatch, tmp_path, carte_prise):
    contextes.enregistrer({"briefing": {"voix_serveur": "drama/chaine", "debit": None, "profil_id": None}})
    locale = SimpleNamespace(is_available=lambda: True, synthesize=lambda *a: b"\0" * 100, get_name=lambda: "locale")
    monkeypatch.setattr(briefing, "_voix_du_briefing", lambda: SimpleNamespace(fournisseur=locale, langue="fr"))

    def dire(texte, voix, sortie):
        if carte_prise:
            raise drama3.Drama3Refuse("la carte est prise")
        sortie.write_bytes(b"\0" * 100)
        return {"repliques": 1}

    monkeypatch.setattr(voix_du_briefing, "dire", dire)
    fiche: dict = {}
    asyncio.run(briefing._dire("Bonjour.", tmp_path / "b.wav", fiche))
    assert fiche["wav"] == str(tmp_path / "b.wav") and "erreur" not in fiche
    assert fiche["voix"] == ("locale" if carte_prise else "drama/chaine")
    assert fiche.get("voix_repli") == ("la carte est prise" if carte_prise else None)


@pytest.mark.parametrize("ecrite, fait, repris", [(1000.0, 500.0, True), (1000.0, 1010.0, False), (-20000.0, -30000.0, False)])
def test_un_briefing_coupe_par_un_redemarrage_est_dit_au_retour(monkeypatch, tmp_path, ecrite, fait, repris):
    """Les 9 et 15 décembre 2026 : texte écrit, aucun audio. Déjà dit, ou trop vieux, il n'est pas redit."""
    import os

    from backend.runtime import ticker_routines
    from backend.services import routines_agent

    base = 1_800_000_000.0
    sortie = tmp_path / "s.md"
    sortie.write_text("## Response\nBonjour.")
    os.utime(sortie, (base + ecrite, base + ecrite))
    monkeypatch.setattr(routines_agent, "routines_du_disque", lambda: {"autre": {}, "j1": {}})
    monkeypatch.setattr(routines_agent, "genre_de", lambda j: briefing.GENRE if j == "j1" else "")
    monkeypatch.setattr(ticker_routines, "derniere_sortie", lambda j: sortie)
    monkeypatch.setattr(briefing, "dernier", lambda: {"a": base + fait})
    dits: list[str] = []

    async def preparer(job_id, arret=None):
        assert arret  # « Bonjour. » n'est pas un briefing : repris, il se dit en échec
        dits.append(job_id)
        return {}

    monkeypatch.setattr(briefing, "preparer", preparer)
    asyncio.run(briefing.reprendre(base + 1500.0))
    assert dits == (["j1"] if repris else [])


def test_les_sources_sont_les_pages_vraiment_lues(monkeypatch, tmp_path):
    """Ni une adresse refusée (Reddit, 403), ni celles d'une autre routine de la même heure, ni une page lue deux fois."""
    import json
    import subprocess

    sortie = tmp_path / "s.md"
    sortie.write_text("x")
    t = sortie.stat().st_mtime
    bonne = {"url": "https://exemple.org/a", "title": "Un  article", "content": "texte"}
    refusee = {"url": "https://www.reddit.com/r/x", "title": "", "content": "", "error": "HTTP 403"}

    def lu(*resultats):
        return {"tool_name": "web_extract", "content": "<untrusted>\n" + json.dumps({"results": list(resultats)}) + "\n</untrusted>"}

    sessions = [{"started_at": t - 900, "ended_at": t - 2, "messages": [lu(bonne, refusee), lu(bonne), {"tool_name": "web_extract", "content": "illisible"}]},
                {"started_at": t - 800, "ended_at": t - 600, "messages": [lu({**bonne, "url": "https://exemple.org/autre"})]}]
    commandes: list[list[str]] = []

    def run(commande, **k):
        commandes.append(commande)
        return SimpleNamespace(stdout="avertissement\n" + "\n".join(json.dumps(s) for s in sessions))

    monkeypatch.setattr(subprocess, "run", run)
    assert briefing.sources_lues(briefing._conversation_du_passage(sortie)) == [("Un article", "https://exemple.org/a")]
    assert commandes[0][3:6] == ["sessions", "export", "-"] and "--source" in commandes[0]


def test_la_consigne_repond_aux_defauts_du_25_decembre():
    # Nombres écrits en lettres, Reddit illisible, version « impossible à vérifier », modèle NVIDIA dit compatible.
    for attendu in ("en chiffres", "N'ouvre pas de page de reddit.com", "hermes_agent_version", "gpu_cards", "aujourd_hui", "« billion » anglais",
                    "Le premier paragraphe est l'essentiel"):
        assert attendu in briefing.CONSIGNE


def test_la_consigne_nomme_ses_rubriques_et_un_volume():
    """2026-12-30 : 310 mots avec Mistral, 850 avec Gyro ; jeux offerts, prix du matériel et Strata avaient disparu."""
    for attendu in ("entre 900 et 1300 mots", "Epic Games Store", "prix des cartes graphiques", "Strata", "les jeux que l'opérateur suit",
                    "Ne relance jamais une recherche déjà faite", "25 appels d'outils en tout", "n'écris jamais « le briefing précédent »", "six articles différents"):
        assert attendu in briefing.CONSIGNE


def test_la_voix_attend_la_carte_au_lieu_de_renoncer(monkeypatch, tmp_path):
    """Le 2026-12-26, un banc a repris la carte trois secondes après le texte : la voix locale a lu le briefing."""
    attentes: list = []

    def generer(lignes, *, voix, reserver):
        reserver()
        return _moteur([])(lignes, voix=voix)

    monkeypatch.setattr(drama3, "generer", generer)
    monkeypatch.setattr("backend.studio.arbitrage.carte_reservee", lambda besoin, **k: attentes.append(k["attente_max_s"]))
    voix_du_briefing.dire(PHRASE, "drama/chaine", tmp_path / "s.wav", ecouter=lambda c, l: PHRASE)
    assert attentes == [drama3.ATTENTE_MAX_S] and drama3.ATTENTE_MAX_S >= 600
