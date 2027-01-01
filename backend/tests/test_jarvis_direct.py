"""La conversation directe : aiguillage, confirmation parlée, coupure, commentaires. Chaque test nomme l'incident évité."""
from __future__ import annotations

import asyncio
import time
import io
import json
import re
import wave
from typing import Any
from unittest.mock import MagicMock

import pytest

from backend.jarvis import commentaires
from backend.jarvis.cerveau import Cerveau, CerveauIndisponible, Decision
from backend.jarvis.reglages import reglages
from backend.mobile import commandes
from backend.voice import jarvis_direct, parole
from backend.voice.jarvis_direct import Direct, juger_confirmation
from backend.voice.oreille import Entendu
from backend.voice.parole import Phraseur

pytestmark = pytest.mark.usefixtures("modeles_sur_le_disque")


class SessionFactice:
    """Une session `/v1/realtime` qui rejoue ce qu'un test lui fait dire."""

    def __init__(self, journal: list, reponses: list[list[dict]]):
        self.journal, self.reponses = journal, reponses
        self.ws = None
        self.file: asyncio.Queue = asyncio.Queue()

    async def envoyer(self, **ev: Any) -> None:
        self.journal.append(ev)
        if ev["type"] == "response.create":
            for e in (self.reponses.pop(0) if self.reponses else [{"type": "response.done", "response": {}}]):
                self.file.put_nowait(e)
        elif ev["type"] == "response.cancel":
            self.file.put_nowait({"type": "response.done", "response": {}})

    async def recevoir(self) -> dict:
        return await self.file.get()

    async def attendre(self, *types: str) -> dict:
        while True:
            ev = await self.recevoir()
            if ev["type"] in types:
                return ev

    async def pousser_audio(self, pcm: bytes) -> None:
        self.journal.append({"type": "audio", "n": len(pcm)})

    async def fermer(self) -> None:
        self.journal.append({"type": "fermee"})


PCM_D_UNE_PHRASE = b"\1\0"
PRECHAUFFEES = {"Bonjour.", *reglages()["attentes"].values()}


class OutilsFactices:
    complet = True

    def __init__(self, etat: dict | None = None):
        self.proposes: list = []
        self.confirmes: list = []
        self._etat = etat or {"tache": None, "constats": []}
        self.fins = ""
        self.consignes: list = []
        self.requetes: list = []
        self.resultats: Any = []

    def derniere_synthese(self) -> str:
        return ""

    async def chercher_web(self, requete: str) -> list:
        self.requetes.append(requete)
        if isinstance(self.resultats, Exception):
            raise self.resultats
        return self.resultats

    async def proposer(self, commande: str, arguments: dict) -> dict:
        self.proposes.append((commande, arguments))
        return {"ok": True, "message": "Lancer ? ", "proposition": {"id": "p1", "libelle": "Lancer"}}

    async def confirmer(self, proposition_id: str) -> dict:
        self.confirmes.append(proposition_id)
        return {"ok": True, "message": "C'est parti.", "commande": "jarvis.tache"}

    def etat(self) -> dict:
        return self._etat

    def a_annoncer(self) -> str:
        fins, self.fins = self.fins, ""
        return fins

    def consigne(self, texte: str) -> bool:
        self.consignes.append(texte)
        return True


class CerveauFactice:
    """Le modèle principal : ce qu'il décide et ce qu'il rédige, sans carte graphique."""

    def __init__(self, decision: Decision, reponse: str):
        self.decision, self.reponse = decision, reponse
        self.aiguillages: list = []
        self.redactions: list = []
        self.panne = False

    pret = True

    async def prechauffer(self, messages: list) -> None:
        pass

    async def aiguiller(self, phrase: str, dernier_echange: str, avant_travail: Any = None) -> Decision:
        self.aiguillages.append((phrase, dernier_echange))
        if self.decision.intention == "travail" and avant_travail is not None:
            await avant_travail()
        return self.decision

    async def rediger(self, messages: list):
        self.redactions.append(messages)
        if self.panne:
            raise CerveauIndisponible("pris")
        for mot in re.findall(r"\S+\s*", self.reponse):
            yield mot


def _monter(monkeypatch, outils=None, *, pcm=PCM_D_UNE_PHRASE, voix_entendues=None, transcription="", decision=None,
            conversation=None, lecture_texte=None):
    """Un relais dont les sessions éphémères sont scriptées selon leur réglage."""
    voix_entendues = [] if voix_entendues is None else voix_entendues
    journal: list = []
    sorties: list = []
    audio: list = []

    async def ouvrir(url: str, reglage: dict):
        if reglage.get("type") == "transcription":
            s = SessionFactice(journal, [])
            s.file.put_nowait({"type": "conversation.item.input_audio_transcription.completed",
                               "transcript": transcription})
            return s
        if reglage.get("instructions", "").startswith("Réponds à l'utilisateur"):
            return SessionFactice(journal, conversation or [])
        if reglage.get("output_modalities") == ["text"]:
            return SessionFactice(journal, [[{"type": "response.output_text.delta", "delta": lecture_texte or ""},
                                             {"type": "response.done", "response": {}}]])
        return SessionFactice(journal, conversation or [])

    monkeypatch.setattr(jarvis_direct.SessionRealtime, "ouvrir", staticmethod(ouvrir))
    redige = lecture_texte or "".join(e.get("delta", "") for tour in conversation or [] for e in tour)
    faux_cerveau = CerveauFactice(decision or Decision("discuter"), redige)
    monkeypatch.setattr(jarvis_direct, "cerveau", lambda: faux_cerveau)
    monkeypatch.setattr(jarvis_direct.fiche, "notes_du_tour", lambda q: "")
    monkeypatch.setattr(jarvis_direct.fiche, "fiche", lambda *a, **k: "")
    monkeypatch.setattr(jarvis_direct, "_preparer_l_oreille", lambda: None)
    monkeypatch.setattr(jarvis_direct.oreille, "transcrire", lambda pcm: Entendu(transcription, not transcription))

    async def en_json(m: dict) -> None:
        sorties.append(m)

    async def en_audio(pcm: bytes) -> None:
        audio.append(pcm)

    def prononcer(texte: str, voix: str) -> bytes:
        if texte not in PRECHAUFFEES:  # chargées à l'ouverture
            journal.append({"type": "lecture"})
            voix_entendues.append((texte, voix))
        return pcm

    d = Direct("ws://omni", en_json, en_audio, outils or OutilsFactices(), prononcer=prononcer)
    d.cerveau_factice = faux_cerveau
    return d, journal, sorties, audio


async def _tour(d: Direct, pcm: bytes = b"\0\0" * 8000) -> None:
    await d.demarrer()
    d.tour_voix(pcm)
    await d._tour


@pytest.mark.parametrize("texte,attendu", [
    ("Oui.", True), ("Oui, vas-y.", True), ("non", False), ("laisse tomber", False),
    # D8 : le doute est un refus d'agir.
    ("oui mais non", None), ("peut-être", None), ("", None),
    ("lance la recherche tout de suite maintenant s'il te plaît", None),
])
def test_un_oui_parle_se_juge_sur_une_regle_fixe(texte, attendu):
    assert juger_confirmation(texte) is attendu


def test_une_question_libre_va_a_omni_sans_outil(monkeypatch):
    """2026-11-04 : une session unique voix et outils routait la capitale de l'Espagne vers `etat_mission`."""
    conversation = [[{"type": "response.output_text.delta", "delta": "Madrid."},
                     {"type": "response.done", "response": {"usage": {"output_tokens": 9}}}]]
    outils = OutilsFactices()
    d, journal, sorties, audio = _monter(monkeypatch, outils, transcription="Quelle est la capitale de l'Espagne ?",
                                         conversation=conversation)

    asyncio.run(_tour(d))

    assert audio == [b"\1\0"] and not outils.proposes
    assert {"type": "reponse", "texte": "Madrid.", "fin": True} in sorties
    assert "tools" not in d._reglage_conversation()


def test_un_travail_de_lecture_part_sans_attendre_un_oui(monkeypatch):
    """2026-11-05 : « on dirait un formulaire ». La lecture ne risque rien : Jarvis prévient, et la conversation continue."""
    outils = OutilsFactices()
    d, journal, sorties, _ = _monter(monkeypatch, outils, transcription="Analyse mon projet GestStock",
                                     decision=Decision("travail", "analyse_projet", "analyser GestStock"))

    asyncio.run(_tour(d))

    assert outils.proposes == [("jarvis.tache", {"recette": "analyse_projet", "objectif": "analyser GestStock", "projet": "",
                                                 "phrase": "Analyse mon projet GestStock"})]
    assert outils.confirmes == ["p1"] and d.proposition is None
    assert {"type": "reponse", "texte": "C'est parti.", "fin": True} in sorties


def test_une_tache_reconnue_coupe_la_redaction_et_previent_aussitot(monkeypatch):
    """2026-11-06 : 10,8 s de silence avant « C'est parti », le temps de nommer le travail, à côté d'une rédaction jetée."""
    d, _, _, _ = _monter(monkeypatch, OutilsFactices(), transcription="Analyse mon projet GestStock",
                         decision=Decision("travail", "analyse_projet", "analyser GestStock"))
    dits: list[str] = []

    async def patienter(cle: str) -> None:
        dits.append(cle)
        assert d._flux_tache is None

    d._patienter = patienter
    d._flux_tache = MagicMock()
    asyncio.run(d._annoncer_travail())

    assert dits == ["mission"]


def test_aiguiller_previent_avant_de_nommer_le_travail():
    ordre: list[str] = []

    class Faux(Cerveau):
        pret = True

        async def _json(self, consigne, contenu, schema):
            ordre.append("nommer" if "recette" in schema["properties"] else "aiguiller")
            return {"intention": "travail", "recette": "recherche", "requete": "x"}

    async def avant() -> None:
        ordre.append("prevenir")

    decision = asyncio.run(Faux().aiguiller("Compare ces deux outils", "", avant_travail=avant))

    assert ordre == ["aiguiller", "prevenir", "nommer"] and decision.intention == "travail"


def test_la_fin_d_une_tache_se_dit_d_apres_les_verdicts(monkeypatch):
    """2026-11-06 : l'annonce répétait le compte rendu du petit modèle, chiffre inversé compris."""
    outils = OutilsFactices()
    outils.etat = lambda: {"constats": [{"etape": "sources", "fait": "brouillon faux"},
                                        {"etape": "verification", "fait": "FAUX : llama.cpp mène de 11 %"}]}
    d, _, _, _ = _monter(monkeypatch, outils)
    vu: list[str] = []

    async def rediger(consigne: str, texte: str) -> str:
        vu.append(texte)
        return "llama.cpp mène de 11 %."

    d._rediger = rediger
    assert asyncio.run(d._annonce_redigee("gabarit", "compte rendu")) == "llama.cpp mène de 11 %."
    assert vu == ["FAUX : llama.cpp mène de 11 %"]


def _relecture(monkeypatch, reponse: str):
    outils = OutilsFactices()
    outils.etat = lambda: {"constats": [{"etape": "verification", "fait": "VRAI : llama.cpp mène de 11 %", "source": "https://d.org"}]}
    remplacees: list[tuple[str, str]] = []
    outils.remplacer_synthese = lambda a, n: remplacees.append((a, n))
    d, _, sorties, _ = _monter(monkeypatch, outils)
    d.cerveau_factice.reponse = reponse
    asyncio.run(d._relire_resultat("brouillon"))
    return remplacees, [m for m in sorties if m["type"] == "carte"], d


def test_saluki_recrit_le_resultat_d_apres_les_verdicts(monkeypatch):
    remplacees, cartes_vues, d = _relecture(monkeypatch, "llama.cpp mène de 11 %.")
    assert remplacees == [("brouillon", "llama.cpp mène de 11 %.")] and cartes_vues[0]["carte"]["corps"] == "llama.cpp mène de 11 %."
    assert "VRAI : llama.cpp mène de 11 % | https://d.org" in d.cerveau_factice.redactions[0][1]["content"]


def test_une_relecture_qui_invente_un_chiffre_est_ecartee(monkeypatch):
    """Le résultat de l'agent, même maladroit, vaut mieux qu'un chiffre sorti de nulle part."""
    remplacees, cartes_vues, _ = _relecture(monkeypatch, "llama.cpp mène de 42 %.")
    assert not remplacees and not cartes_vues


def test_une_commande_qui_modifie_reste_a_confirmer(monkeypatch):
    outils = OutilsFactices()
    monkeypatch.setattr(jarvis_direct, "_commande_pilote", lambda t: commandes.Interpretation("projet.creer", {"nom": "x"}))
    d, _, _, _ = _monter(monkeypatch, outils, transcription="Crée le projet x")

    asyncio.run(_tour(d))

    assert not outils.confirmes and d.proposition == {"id": "p1", "libelle": "Lancer"}
    assert not d.cerveau_factice.aiguillages


def test_une_phrase_sans_demande_laisse_jarvis_silencieux(monkeypatch):
    """« Léa, viens manger ! » n'est pas pour lui : le modèle la classe, et Jarvis se tait."""
    d, journal, sorties, audio = _monter(monkeypatch, transcription="Léa, viens manger !", decision=Decision("rien"))

    asyncio.run(_tour(d))

    assert not d.cerveau_factice.redactions and not audio
    assert not [m for m in sorties if m.get("type") == "reponse"]


@pytest.mark.parametrize("phrase, honnete", [("Quels sont mes rappels ?", True), ("Quelle est la capitale du Pérou ?", False)])
def test_sans_son_modele_jarvis_ne_pretend_pas_ne_pas_avoir_de_carnet(monkeypatch, phrase, honnete):
    """2026-12-25 : Omni, seul, a répondu « je n'ai pas accès aux données de votre compte » à « quels sont mes rappels »."""
    d, _, sorties, _ = _monter(monkeypatch, transcription=phrase, lecture_texte="Lima.")
    d.cerveau_factice.pret = False

    asyncio.run(_tour(d))

    dites = [m["texte"] for m in sorties if m.get("type") == "reponse"]
    assert any("modèle principal" in t for t in dites) is honnete and bool(d.cerveau_factice.aiguillages) is not honnete


def test_ecrite_une_phrase_a_toujours_une_reponse(monkeypatch):
    d, _, sorties, _ = _monter(monkeypatch, decision=Decision("rien"), lecture_texte="Salut.")

    async def scenario() -> None:
        await d.demarrer()
        d.tour_texte("merci")
        await d._tour

    asyncio.run(scenario())
    assert {"type": "reponse", "texte": "Salut.", "fin": True} in sorties


def test_annuler_arrete_la_tache_sans_confirmation(monkeypatch):
    outils = OutilsFactices({"tache": {"recette": "recherche", "statut": "en_cours", "etapes": []}, "constats": []})
    d, _, _, _ = _monter(monkeypatch, outils, transcription="Laisse tomber cette recherche", decision=Decision("annuler"))

    asyncio.run(_tour(d))

    assert outils.proposes == [("jarvis.annuler", {})] and outils.confirmes == ["p1"]


def test_le_contexte_de_la_conversation_suit_chaque_tour(monkeypatch):
    d, _, _, _ = _monter(monkeypatch, transcription="Et pour demain ?", lecture_texte="Des restes.")
    d._echanges = [("Tu proposes quoi ce soir ?", "Un poulet.")]

    asyncio.run(_tour(d))

    messages = d.cerveau_factice.redactions[0]
    assert [m["content"] for m in messages[1:3]] == ["Tu proposes quoi ce soir ?", "Un poulet."]
    assert messages[3]["content"].endswith("Et pour demain ?")
    assert "Tu proposes quoi ce soir ?" in d.cerveau_factice.aiguillages[0][1]


def test_une_transcription_faite_a_la_pause_sert_au_tour(monkeypatch):
    """Whisper prend 0,7 s : à la pause, elles sont prises sur le silence qu'on attend de toute façon."""
    d, _, sorties, _ = _monter(monkeypatch, transcription="ne doit pas servir", lecture_texte="Salut.")

    async def scenario() -> None:
        await d.demarrer()
        d._ecoute_avancee = asyncio.ensure_future(asyncio.sleep(0, Entendu("Dit à la pause")))
        d.tour_voix(PCM_D_UNE_PHRASE, apres_pause=True)
        await d._tour

    asyncio.run(scenario())
    assert {"type": "transcription", "texte": "Dit à la pause"} in sorties


def test_si_la_parole_reprend_la_transcription_avancee_ne_sert_pas(monkeypatch):
    d, _, sorties, _ = _monter(monkeypatch, transcription="La phrase entière", lecture_texte="Salut.")

    async def scenario() -> None:
        await d.demarrer()
        d._ecoute_avancee = asyncio.ensure_future(asyncio.sleep(0, Entendu("La phrase")))
        d.tour_voix(PCM_D_UNE_PHRASE, apres_pause=False)
        await d._tour

    asyncio.run(scenario())
    assert {"type": "transcription", "texte": "La phrase entière"} in sorties


def test_une_hesitation_ne_coupe_pas_la_phrase_en_deux_demandes(monkeypatch):
    """Essai réel du 2026-11-05 : « comparer Ollama et llama… » puis « …cpp » ont fait deux tours, et la recherche est perdue."""
    d, _, sorties, _ = _monter(monkeypatch, lecture_texte="Salut.")
    entendus: list[bytes] = []

    def entendre(pcm: bytes) -> Entendu:
        entendus.append(pcm)
        return Entendu("Une phrase")

    monkeypatch.setattr(jarvis_direct.oreille, "transcrire", entendre)

    async def scenario() -> None:
        await d.demarrer()
        d.tour_voix(b"\1\0" * 100)
        await asyncio.sleep(0)
        d.tour_voix(b"\2\0" * 100)
        await d._tour

    asyncio.run(scenario())
    assert entendus[-1] == b"\1\0" * 100 + b"\2\0" * 100


def test_une_nouvelle_phrase_apres_un_vrai_silence_reste_une_nouvelle_demande(monkeypatch):
    d, _, _, _ = _monter(monkeypatch, lecture_texte="Salut.")
    entendus: list[bytes] = []

    def entendre(pcm: bytes) -> Entendu:
        entendus.append(pcm)
        return Entendu("Une phrase")

    monkeypatch.setattr(jarvis_direct.oreille, "transcrire", entendre)

    async def scenario() -> None:
        await d.demarrer()
        d._dernier_pcm, d._dernier_fin = b"\1\0" * 100, time.monotonic() - 10
        d.tour_voix(b"\2\0" * 100)
        await d._tour

    asyncio.run(scenario())
    assert entendus == [b"\2\0" * 100]


def test_une_phrase_qui_finit_sur_et_est_inachevee():
    assert jarvis_direct.est_inachevee("Compare Ollama et")
    assert jarvis_direct.est_inachevee("Rappelle-moi pour")
    assert not jarvis_direct.est_inachevee("Qui a écrit Dune ?")
    assert not jarvis_direct.est_inachevee("et")


def test_une_redaction_vide_laisse_omni_repondre(monkeypatch):
    """Banc du 2026-11-05 : Saluki s'est arrêté au premier jeton une fois, et Jarvis serait resté muet."""
    conversation = [[{"type": "response.output_text.delta", "delta": "Je reprends."},
                     {"type": "response.done", "response": {"usage": {"output_tokens": 3}}}]]
    d, _, sorties, _ = _monter(monkeypatch, transcription="Résume ce qu'on s'est dit.", conversation=conversation)
    d.cerveau_factice.reponse = ""

    asyncio.run(_tour(d))

    assert any(m.get("texte") == "Je reprends." for m in sorties if m["type"] == "reponse")


def test_si_whisper_tombe_omni_ecoute(monkeypatch):
    """Une oreille moins fine vaut mieux qu'un Jarvis sourd."""
    d, journal, sorties, _ = _monter(monkeypatch, transcription="Tu m'entends ?", lecture_texte="Oui.")

    def panne(pcm: bytes) -> Entendu:
        raise RuntimeError("modèle Whisper absent")

    monkeypatch.setattr(jarvis_direct.oreille, "transcrire", panne)
    asyncio.run(_tour(d))

    assert {"type": "transcription", "texte": "Tu m'entends ?"} in sorties
    assert sum(e["type"] == "audio" for e in journal) == 1


def test_ce_que_whisper_prend_pour_du_bruit_ne_fait_pas_de_tour(monkeypatch):
    d, _, sorties, audio = _monter(monkeypatch, transcription="Musique douce")
    monkeypatch.setattr(jarvis_direct.oreille, "transcrire", lambda pcm: Entendu("Musique douce", True))

    asyncio.run(_tour(d))

    assert not audio and not d.cerveau_factice.aiguillages


def test_la_redaction_lancee_d_avance_s_arrete_si_ce_n_est_pas_une_conversation(monkeypatch):
    outils = OutilsFactices()
    outils.resultats = _METEO
    d, _, sorties, _ = _monter(monkeypatch, outils, transcription="Il pleut à Lyon ?", decision=Decision("web"),
                               lecture_texte="À Lyon, 14 degrés et de la pluie.")

    asyncio.run(_tour(d))

    assert d._flux is None and sum(m["type"] == "reponse" and m.get("fin", False) for m in sorties) == 1


def test_le_debut_du_prompt_ne_change_pas_d_un_tour_a_l_autre(monkeypatch):
    """L'heure dans la consigne faisait relire 2 900 jetons chaque minute, à 390 jetons par seconde."""
    d, _, _, _ = _monter(monkeypatch)
    premier, second = d._messages("a", "")[0], d._messages("b", "")[0]
    assert premier == second and "Nous sommes" not in premier["content"]
    assert "Nous sommes" in d._messages("a", "")[-1]["content"]


def test_un_petit_modele_ne_peut_pas_annuler_sans_mot_d_arret(monkeypatch):
    """2026-11-05 : « Qui a écrit d'une ? » pendant une recherche : « J'annule la mission. »"""
    outils = OutilsFactices({"tache": {"recette": "recherche", "statut": "en_cours", "etapes": []}, "constats": []})
    d, _, _, _ = _monter(monkeypatch, outils, transcription="Qui a écrit Dune ?", decision=Decision("annuler"),
                         lecture_texte="Frank Herbert.")

    asyncio.run(_tour(d))

    assert not outils.proposes


def test_le_modele_pris_laisse_omni_repondre(monkeypatch):
    """Une mission tient la carte : Jarvis répond moins bien, il ne se tait pas."""
    conversation = [[{"type": "response.output_text.delta", "delta": "Madrid."},
                     {"type": "response.done", "response": {"usage": {"output_tokens": 9}}}]]
    d, _, sorties, _ = _monter(monkeypatch, transcription="Capitale de l'Espagne ?", conversation=conversation)
    d.cerveau_factice.panne = True

    asyncio.run(_tour(d))

    assert {"type": "reponse", "texte": "Madrid.", "fin": True} in sorties


def test_une_longue_reponse_reste_entiere_a_l_ecran_mais_pas_a_la_voix(monkeypatch):
    long = " ".join(f"Phrase numéro {i} de la réponse qui continue encore un peu." for i in range(60))
    voix: list = []
    d, _, sorties, _ = _monter(monkeypatch, transcription="Raconte", lecture_texte=long, voix_entendues=voix)

    asyncio.run(_tour(d))

    assert {"type": "reponse", "texte": long, "fin": True} in sorties
    assert voix[-1][0] == reglages()["cerveau"]["suite_a_l_ecran"]
    assert sum(len(t.split()) for t, _ in voix) < reglages()["cerveau"]["voix_max_mots"] + 25


_METEO = [{"title": "Météo Lyon", "url": "https://www.meteo.fr/lyon", "snippet": "À Lyon, 14 degrés et de la pluie."}]


def test_la_requete_ne_contient_que_la_question():
    assert jarvis_direct._requete_web("Peux-tu chercher sur internet le prix du cuivre ?") == "le prix du cuivre"
    assert jarvis_direct._requete_web("Quelle est la météo à Lyon ?") == "Quelle est la météo à Lyon"


def test_une_question_web_repond_depuis_les_extraits_sans_toucher_la_conversation(monkeypatch):
    """2026-11-04 : Omni n'a pas internet et répondait de mémoire aux questions du moment, sans erreur."""
    outils = OutilsFactices()
    outils.resultats = _METEO
    d, journal, sorties, audio = _monter(monkeypatch, outils, transcription="Cherche sur internet les prévisions à Lyon ?",
                                         decision=Decision("web"), lecture_texte="À Lyon, il fait 14 degrés avec de la pluie.")

    asyncio.run(_tour(d))

    assert outils.requetes == ["les prévisions à Lyon"]
    # Sans cette activité, la figure montrait une réflexion pendant que Jarvis était sur internet.
    assert {"type": "activite", "activite": "recherche"} in sorties
    assert not outils.proposes
    assert audio and {"type": "lecture"} in journal
    assert {"type": "reponse", "texte": "À Lyon, il fait 14 degrés avec de la pluie.", "fin": True} in sorties
    assert next(m for m in sorties if m["type"] == "carte")["carte"]["titre"] == "1 sources"


def test_un_chiffre_absent_des_extraits_ne_se_dit_pas(monkeypatch):
    outils = OutilsFactices()
    outils.resultats = _METEO
    d, _, sorties, _ = _monter(monkeypatch, outils, transcription="Cherche sur internet les prévisions à Lyon ?",
                               decision=Decision("web"), lecture_texte="À Lyon, il fait 27 degrés.")

    asyncio.run(_tour(d))

    assert any(m.get("texte", "").startswith("D'après meteo.fr : À Lyon, 14 degrés") for m in sorties)


def test_un_prix_sans_chiffre_dans_les_extraits_renvoie_vers_le_site(monkeypatch):
    """2026-11-04 : « Le prix du cuivre est actuellement au kilo », fluide et vide, sur des extraits sans aucun cours."""
    outils = OutilsFactices()
    outils.resultats = [{"title": "Cuivre", "url": "https://cuivre.net/cours", "snippet": "Cours du cuivre en direct."}]
    d, _, sorties, _ = _monter(monkeypatch, outils, transcription="Cherche sur internet le prix du cuivre",
                               decision=Decision("web"), lecture_texte="Le prix du cuivre est actuellement au kilo.")

    asyncio.run(_tour(d))

    assert any("Regarde sur cuivre.net" in m.get("texte", "") for m in sorties)


@pytest.mark.parametrize("resultats,attendu", [
    ([], "Je n'ai rien trouvé"),
    (PermissionError("web_search"), "Aegis n'autorise pas"),
    (OSError("hors ligne"), "n'a pas abouti"),
])
def test_une_recherche_sans_resultat_le_dit_au_lieu_de_laisser_omni_inventer(monkeypatch, resultats, attendu):
    outils = OutilsFactices()
    outils.resultats = resultats
    d, journal, sorties, _ = _monter(monkeypatch, outils, transcription="Cherche sur internet les prévisions à Lyon ?",
                                     decision=Decision("web"))

    asyncio.run(_tour(d))

    assert any(attendu in m.get("texte", "") for m in sorties)


def test_omni_n_entend_jamais_le_oui_qui_valide_sa_proposition(monkeypatch):
    """D8 : le audio d'un « oui » ne part pas vers la conversation, sinon Omni y répondrait et se validerait."""
    outils = OutilsFactices()
    d, journal, sorties, _ = _monter(monkeypatch, outils, transcription="Oui, vas-y.")
    d.proposition = {"id": "p1"}

    asyncio.run(_tour(d))

    assert outils.confirmes == ["p1"]
    assert d.proposition is None
    assert not any(e["type"] == "audio" for e in journal)


def test_un_doute_laisse_la_proposition_ouverte_et_la_conversation_continue(monkeypatch):
    outils = OutilsFactices()
    d, _, _, _ = _monter(monkeypatch, outils, transcription="Il fait beau aujourd'hui, tu ne trouves pas ?")
    d.proposition = {"id": "p1"}

    asyncio.run(_tour(d))

    assert not outils.confirmes and d.proposition == {"id": "p1"}


def test_l_etat_d_une_mission_inventee_retombe_sur_le_gabarit(monkeypatch):
    """La promesse de l'opérateur : jamais une affirmation qui ne vient pas d'un événement réel."""
    etat = {"tache": {"recette": "analyse_projet", "statut": "en_cours", "etapes": [
        {"titre": "Structure", "statut": "en_cours"}, {"titre": "Code", "statut": "attente"}]}, "constats": []}
    d, _, sorties, _ = _monter(monkeypatch, OutilsFactices(etat), transcription="Où en est la mission ?",
                               decision=Decision("etat"), lecture_texte="J'ai trouvé 12 failles dans Postgres, l'analyse est terminée.")

    asyncio.run(_tour(d))

    dit = next(m["texte"] for m in sorties if m["type"] == "reponse")
    assert "12" not in dit and "Postgres" not in dit
    assert "0 étapes sur 2" in dit


def test_parler_coupe_jarvis_et_son_audio_deja_parti(monkeypatch):
    """L'audio part plus vite que le temps réel : le téléphone a de l'avance après la fin de la génération."""
    conversation = [[{"type": "response.output_text.delta", "delta": "Bonjour à toi."},
                     {"type": "response.done", "response": {}}]]
    d, _, sorties, _ = _monter(monkeypatch, pcm=b"\0" * 480000, transcription="Bonjour", conversation=conversation)

    async def scenario():
        await _tour(d)
        assert d.jarvis_parle
        await d.interrompre()

    asyncio.run(scenario())
    assert {"type": "couper"} in sorties


def test_un_commentaire_attend_que_l_operateur_ait_fini(monkeypatch):
    """D16 : jamais par-dessus lui, et une fin de mission ne se perd pas."""
    outils = OutilsFactices()
    outils.fins = "Analyse terminée."
    d, journal, sorties, _ = _monter(monkeypatch, outils)
    d.operateur_parle = lambda: True

    async def scenario():
        await d.demarrer()
        d.noter_evenement("jarvis.tache.terminee", {"recette": "recherche"})
        await asyncio.sleep(0)
        await d.vider_commentaires()
        assert {"type": "lecture"} not in journal
        d.operateur_parle = lambda: False
        await d.vider_commentaires()
        await d._tour

    asyncio.run(scenario())
    assert {"type": "reponse", "texte": "Analyse terminée.", "fin": True} in sorties


def test_deux_etapes_ne_font_qu_une_prise_de_parole_par_minute(monkeypatch):
    d, journal, sorties, _ = _monter(monkeypatch)
    # Sans cela, le test échoue pendant les heures de silence réelles : 22 h - 7 h, le 2026-11-04.
    monkeypatch.setattr(jarvis_direct.carnet(), "en_silence", lambda _maintenant: False)

    async def scenario():
        await d.demarrer()
        charge = {"recette": "recherche", "titre": "Sources", "statut_etape": "faite", "constats": [{}]}
        d.noter_evenement("jarvis.tache.etape", charge)
        await asyncio.sleep(0.01)
        await d._tour
        d._parle_jusqua = 0
        d.noter_evenement("jarvis.tache.etape", {**charge, "titre": "Angles"})
        await asyncio.sleep(0.01)

    asyncio.run(scenario())
    dits = [m["texte"] for m in sorties if m["type"] == "reponse"]
    assert dits == ["Sources faite : 1 constat."]


@pytest.mark.parametrize("texte,ok", [
    ("La mission est en cours.", True),
    ("Deux étapes sur cinq sont faites.", True),
    ("J'ai trouvé 12 failles.", False),
    ("Le fichier auth.py pose problème.", False),
    ("L'analyse est terminée.", False),
    ("", False),
])
def test_le_controle_compare_le_texte_aux_faits(texte, ok):
    etat = {"tache": {"recette": "analyse_projet", "statut": "en_cours", "etapes": [
        {"titre": "a", "statut": "faite" if i < 2 else "attente"} for i in range(5)]}, "constats": []}
    etat["tache"]["etapes"][0]["statut"] = "attente" if texte.startswith("L'analyse") else "faite"
    etat["tache"]["etapes"][1]["statut"] = "attente" if texte.startswith("L'analyse") else "faite"
    assert commentaires.controler(texte, etat) is ok


def test_une_tache_finie_en_partie_dit_ce_qui_manque():
    tache = {"recette": "recherche", "statut": "partielle", "etapes": [
        {"titre": "Sources", "statut": "faite"}, {"titre": "Synthèse", "statut": "echouee"}]}
    assert "Synthèse" in commentaires.gabarit_fin(tache, 1)


def test_un_serveur_voix_perdu_renvoie_le_telephone_sur_la_chaine_simple(monkeypatch):
    """D3 : sans ce message, chaque tour suivant échouait sans que l'écran change."""
    import websockets

    d, _, sorties, _ = _monter(monkeypatch)

    async def scenario():
        async def tombe():
            raise websockets.ConnectionClosedError(None, None)

        t = d._lancer(tombe())
        await asyncio.gather(t, return_exceptions=True)
        await asyncio.sleep(0)

    asyncio.run(scenario())
    assert sorties == [{"type": "degrade", "raison": "serveur voix perdu"}]


def _phrases(*morceaux: str) -> tuple[list[str], str]:
    p = Phraseur()
    return [x for m in morceaux for x in p.pousser(m)], p.vider()


def test_une_phrase_part_des_que_la_suivante_commence():
    """La voix ne se synthétise pas en flux : attendre la fin de la réponse repousserait le premier son d'autant."""
    assert _phrases("Il fait ", "14 degrés. Ton ", "rendez-vous est demain.") == (["Il fait 14 degrés."],
                                                                                  "Ton rendez-vous est demain.")


def test_un_nombre_a_virgule_ne_coupe_pas_la_phrase():
    assert _phrases("Le cours est à 3.5 euros.") == ([], "Le cours est à 3.5 euros.")


def test_une_longue_phrase_part_a_sa_virgule():
    phrases, reste = _phrases("x" * 95 + ", et la suite arrive")
    assert phrases == ["x" * 95 + ","] and reste == "et la suite arrive"


def test_le_francais_part_a_la_voix_du_chat(monkeypatch):
    """2026-11-04 : Omni gardait le même timbre pour « male » et « female », avec un accent anglais."""
    entendues: list = []
    conversation = [[{"type": "response.output_text.delta", "delta": "Madrid."},
                     {"type": "response.done", "response": {}}]]
    d, _, _, audio = _monter(monkeypatch, voix_entendues=entendues, transcription="La capitale ?", conversation=conversation)

    asyncio.run(_tour(d))

    assert entendues == [("Madrid.", "chat")] and audio == [PCM_D_UNE_PHRASE]
    assert d._reglage_conversation()["output_modalities"] == ["text"]


def test_jarvis_parle_avec_la_voix_du_chat_et_jamais_dans_le_vide(monkeypatch, tmp_path):
    """2026-12-28 : Supertonic retiré, « male » et « female » ne nomment plus un moteur qui n'existe plus."""
    from backend.tests.voix_factice import poser
    from backend.voice import parole

    monkeypatch.setenv("HERMES_DATA_DIR", str(tmp_path / "etat"))
    worker = poser(tmp_path, monkeypatch)
    try:
        # La voix du chat est un profil pas prêt : la voix toute faite prend sa place.
        from backend.voice import preferences as vp
        p = vp.lire()
        p.voix_serveur = "profil/" + "a" * 32
        vp.ecrire(p)
        assert parole.identifiant("chat") == "pocket/estelle" == parole.identifiant("pocket/estelle")
        parole.reveiller()
        assert worker._proc is not None
        assert len(parole.synthetiser("Bonjour.", "chat")) == 2 * int(24000 * (1 + parole.PAUSE_S))
    finally:
        worker.arreter()


def test_une_voix_en_panne_laisse_la_reponse_a_l_ecran(monkeypatch):
    conversation = [[{"type": "response.output_text.delta", "delta": "Madrid."},
                     {"type": "response.done", "response": {}}]]
    d, _, sorties, audio = _monter(monkeypatch, transcription="La capitale ?", conversation=conversation)

    def en_panne(texte: str, voix: str) -> bytes:
        raise OSError("modèle absent")

    d._prononcer = en_panne
    asyncio.run(_tour(d))

    assert not audio and {"type": "reponse", "texte": "Madrid.", "fin": True} in sorties
    assert any(m.get("detail", "").startswith("voix indisponible") for m in sorties)


def test_parler_arrete_aussi_les_phrases_en_attente(monkeypatch):
    """Couper Omni ne suffit plus : la synthèse tourne à part, et une phrase en file parlerait par-dessus l'opérateur."""
    conversation = [[{"type": "response.output_text.delta", "delta": "Une. Deux. Trois."}]]
    d, journal, _, audio = _monter(monkeypatch, transcription="Compte", conversation=conversation)

    async def scenario():
        await d.demarrer()
        d.tour_voix(b"\0\0" * 8000)
        await asyncio.sleep(0.05)
        await d.interrompre()
        dites = len(audio)
        await asyncio.sleep(0.05)
        assert len(audio) == dites

    asyncio.run(scenario())


def test_la_prononciation_vaut_pour_toute_phrase_dite(monkeypatch):
    """2026-11-04 : « Coupe du Monde 2026 » relue « Nomad Cécex ». Vrai pour Omni, gardé sur toute lecture de chiffres."""
    lu: list = []

    class Moteur:
        def synthesize(self, texte: str) -> bytes:
            lu.append(texte)
            tampon = io.BytesIO()
            with wave.open(tampon, "wb") as w:
                w.setnchannels(1), w.setsampwidth(2), w.setframerate(44100)
                w.writeframes(bytes(4410))
            return tampon.getvalue()

    monkeypatch.setitem(parole._moteurs, ("pocket/essai", 1.0), Moteur())
    monkeypatch.setattr(parole, "identifiant", lambda voix: "pocket/essai")
    pcm = parole.synthetiser("L'Espagne a gagné la Coupe du Monde 2026.", "chat")

    assert "2026" not in lu[0] and "deux mille" in lu[0]
    # 0,05 s à 24 kHz, plus la pause de fin de phrase.
    assert len(pcm) == 2 * (round(2205 * 24000 / 44100) + int(parole.PAUSE_S * 24000))


def test_une_recherche_dit_pourquoi_on_attend_avant_de_chercher(monkeypatch):
    """2026-11-04 : plusieurs secondes de silence avant une réponse web, sans savoir si Jarvis avait entendu."""
    ordre: list[str] = []

    class Outils(OutilsFactices):
        async def chercher_web(self, requete: str) -> list[dict[str, str]]:
            ordre.append("recherche")
            return []

    d, _, sorties, _ = _monter(monkeypatch, outils=Outils())
    entendues: list[str] = []
    prononcer = d._prononcer

    def noter(texte: str, voix: str) -> bytes:
        if texte not in ("Bonjour.", *reglages()["attentes"].values()) or d.conv is not None and "recherche" not in ordre:
            ordre.append(texte)
        entendues.append(texte)
        return prononcer(texte, voix)

    d._prononcer = noter

    async def scenario():
        d.conv = object()
        await d._repondre_web("Qui a gagné la Coupe du Monde ?")

    asyncio.run(scenario())
    assert ordre[:2] == [reglages()["attentes"]["web"], "recherche"]
    assert reglages()["attentes"]["web"] not in [m.get("texte") for m in sorties if m["type"] == "reponse"]


def test_les_phrases_d_attente_sont_chargees_a_l_ouverture(monkeypatch):
    d, _, _, _ = _monter(monkeypatch)
    vues: list[str] = []
    d._prononcer = lambda texte, voix: vues.append(texte) or b""
    d._prechauffer("M3")
    assert set(reglages()["attentes"].values()) <= set(vues)


def test_lire_une_page_dit_pourquoi_on_attend(monkeypatch):
    from backend.voice import jarvis_quotidien

    dites: list[str] = []

    async def patienter(cle: str) -> None:
        dites.append(cle)

    async def lire_page(url: str, ctx: Any) -> Any:
        return jarvis_quotidien.Sortie("Lu.")

    monkeypatch.setattr(jarvis_quotidien, "lire_page", lire_page)
    ctx = jarvis_quotidien.Contexte(liens=[{"url": "https://exemple.fr", "title": "Exemple"}], patienter=patienter)
    sortie = asyncio.run(jarvis_quotidien.traiter("Lis la page", ctx))
    assert sortie is not None and sortie.texte == "Lu." and dites == ["page"]


def test_un_rappel_montre_sa_carte_meme_si_quelqu_un_parle(monkeypatch):
    """2026-11-04 : un minuteur de 10 s n'apparaissait qu'à 112 s, retenu pendant que l'opérateur parlait."""
    d, _, sorties, _ = _monter(monkeypatch)
    monkeypatch.setattr(jarvis_direct.carnet(), "en_silence", lambda _maintenant: False)
    parle = [True]
    d.operateur_parle = lambda: parle[0]

    async def scenario():
        await d.demarrer()
        d.noter_evenement("jarvis.rappel.echu", {"texte": "Thé prêt"})
        await asyncio.sleep(0.01)
        assert [m for m in sorties if m["type"] == "carte"], "la carte n'attend personne"
        assert not [m for m in sorties if m["type"] == "reponse"], "la voix, si"
        parle[0] = False
        await d.vider_commentaires()
        await d._tour

    asyncio.run(scenario())
    assert {"type": "reponse", "texte": "Thé prêt.", "fin": True} in sorties


@pytest.mark.parametrize("texte", ["Merci.", "merci", "Voilà.", "Hum.", "Sous-titres réalisés par la communauté d'Amara.org"])
def test_le_bruit_transcrit_ne_fait_pas_un_tour(monkeypatch, texte):
    """2026-11-05 : onze « Merci. » inventés d'un bruit, onze « Je suis Jarvis » dits micro ouvert."""
    d, journal, sorties, audio = _monter(monkeypatch, transcription=texte)

    async def scenario() -> None:
        await d.demarrer()
        d.tour_voix(PCM_D_UNE_PHRASE)
        await d._tour

    asyncio.run(scenario())
    assert not [s for s in sorties if s.get("type") in ("reponse", "transcription")]
    assert not [e for e in journal if e["type"] == "response.create"]


def test_une_vraie_phrase_de_merci_n_est_pas_un_fantome():
    assert not jarvis_direct.est_fantome("Merci pour l'explication")
    assert jarvis_direct.est_fantome("Merci !")


def test_un_bruit_ne_coupe_pas_jarvis_qui_parle(monkeypatch):
    """Le début d'un énoncé suffisait à le faire taire : une toux coupait la réponse, sans rien mettre à la place."""
    d, _, _, _ = _monter(monkeypatch, transcription="Merci.")

    async def scenario() -> None:
        await d.demarrer()
        attente = asyncio.Event()

        async def reponse_en_cours() -> None:
            await attente.wait()

        d._tour = d._lancer(reponse_en_cours())
        tour = d._tour
        d.tour_voix(PCM_D_UNE_PHRASE)
        await d._tour if d._tour is not tour else asyncio.sleep(0.05)
        await asyncio.sleep(0.05)
        assert not tour.cancelled() and not tour.done()
        attente.set()
        await tour

    asyncio.run(scenario())


def test_les_noms_mal_entendus_se_corrigent_avant_tout():
    assert jarvis_direct.corriger("Compare Olama et la Masson P") == "Compare Ollama et llama.cpp"


def test_la_fin_d_une_tache_se_dit_comme_a_quelqu_un(monkeypatch):
    """2026-11-05 : « Recherche terminée : 17 constats. Le plus important : Vrai. »"""
    d, _, _, _ = _monter(monkeypatch, lecture_texte="Pour ta carte AMD, prends llama.cpp.")
    assert asyncio.run(d._annonce_redigee("Le plus important : Vrai.", "llama.cpp gagne sur AMD.")) == "Pour ta carte AMD, prends llama.cpp."


def test_une_annonce_avec_un_chiffre_invente_retombe_sur_le_gabarit(monkeypatch):
    d, _, _, _ = _monter(monkeypatch, lecture_texte="Il tourne à 900 tok/s.")
    assert asyncio.run(d._annonce_redigee("Recherche terminée.", "llama.cpp gagne sur AMD.")) == "Recherche terminée."


def test_ou_en_est_un_projet_ne_ressort_pas_une_vieille_tache(monkeypatch):
    """2026-12-23 : « Où en est le projet Hermes OS ? » recevait « Recherche terminée : 34 constats », vieille de 47 jours."""
    vieille = {"tache": {"recette": "recherche", "statut": "terminee", "fini_a": time.time() - 47 * 86400, "etapes": []},
               "constats": []}
    for phrase in ("Où en est le projet Hermes OS ?", "Où on est le projet Hermes OS ?"):
        d, _, sorties, _ = _monter(monkeypatch, OutilsFactices(vieille), transcription=phrase, decision=Decision("etat"),
                                   conversation=[[{"type": "response.output_text.delta", "delta": "D'après tes notes, ça avance."},
                                                  {"type": "response.done", "response": {}}]])
        asyncio.run(_tour(d))
        dits = [m["texte"] for m in sorties if m["type"] == "reponse"]
        assert dits and not any("constat" in t or "terminée" in t for t in dits), dits


def test_une_tache_finie_a_l_instant_se_dit_encore():
    assert jarvis_direct.tache_a_dire({"tache": {"statut": "terminee", "fini_a": time.time() - 60}})
    assert not jarvis_direct.tache_a_dire({"tache": {"statut": "terminee", "fini_a": 0.0}})
    assert not jarvis_direct.tache_a_dire({"tache": None})


@pytest.mark.parametrize("phrase, attendu", [
    ("Stop, arrête-toi.", True), ("Tais-toi", True), ("Ok stop merci", True), ("Chut !", True),
    ("Merci", False), ("Arrête la recherche", False), ("Attends, je cherche une idée de cadeau", False)])
def test_un_ordre_de_silence_n_appelle_aucune_reponse(monkeypatch, phrase, attendu):
    assert jarvis_direct.demande_le_silence(phrase) is attendu
    if attendu:
        d, _, sorties, _ = _monter(monkeypatch, OutilsFactices(), transcription=phrase, decision=Decision("annuler"))
        asyncio.run(_tour(d))
        assert not [m for m in sorties if m["type"] == "reponse"]
