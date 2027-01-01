"""Le choix de la prise au Studio (2026-12-13, montage-video §4).

Écrits pour la voix clonée par Qwen3-TTS et pour ZONOS3, ces contrats valent pour Drama 3 (2026-12-17). Une prise sur trois ajoute ou mange un mot ; la prise retenue est celle que Whisper réentend juste.
"""
from __future__ import annotations

import io
import wave

from backend.studio import narration


def _wav(chemin, secondes):
    with wave.open(str(chemin), "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(24000)
        w.writeframes(b"\0\0" * int(24000 * secondes))


def test_la_prise_juste_gagne_sur_la_plus_rapide():
    texte = "Elle monte vers le trône."  # 7 syllabes
    prises = [{"sortie": "a", "duree_s": 1.9}, {"sortie": "b", "duree_s": 2.0}]
    entendu = {"a": "Elle monte vers le trône et puis.", "b": "Elle monte vers le trône."}
    choisie = narration.choisir_prise(texte, prises, entendu.get)
    assert choisie["sortie"] == "b" and choisie["juste"]


def test_entre_deux_prises_justes_le_debit_vise_gagne():
    texte = "Elle monte vers le trône."
    prises = [{"sortie": "lente", "duree_s": 4.0}, {"sortie": "posee", "duree_s": 2.0}]
    choisie = narration.choisir_prise(texte, prises, lambda _: "elle monte vers le trone")
    assert choisie["sortie"] == "posee" and choisie["dans_la_plage"]


def test_une_difference_d_orthographe_qui_ne_s_entend_pas_ne_rejette_pas_la_prise():
    """Prométhée, 2026-12-17 : cinq prises justes sur cinq auraient été rejetées pour un pluriel muet."""
    for texte, entendu in (("Il nous avait façonnés.", "Il nous avait façonné."), ("Il m'a regardée.", "Il m'a regardé."),
                           ("To a neighbour.", "To a neighbor.")):
        assert narration.choisir_prise(texte, [{"sortie": "a", "duree_s": 1.5}], lambda _: entendu)["juste"], texte
    assert not narration.choisir_prise("Elle monte.", [{"sortie": "a", "duree_s": 1}], lambda _: "Elle mente.")["juste"]


def test_trois_graines_par_phrase_et_la_prise_retenue_est_copiee(tmp_path):
    vu = []

    def generer(lignes, **_):
        vu.extend(lignes)
        for l in lignes:
            _wav(l["sortie"], 2.0)
        return {"prises": [{"sortie": l["sortie"], "duree_s": 2.0} for l in lignes]}

    n = narration._synthetiser_prises([("a", "Elle monte vers le trône."), ("b", "Puis elle se tait.")], str(tmp_path),
                                      voix=narration.VOIX_DEFAUT, langue="fr", generer=generer, ecouter=lambda c: "Elle monte vers le trône." if "_a_" in c
                                      else "Puis elle se tait.")
    assert len(vu) == 6 and {l["graine"] for l in vu} == set(narration.GRAINES)
    assert n.reussie and n.voix == narration.VOIX_DEFAUT
    assert [s.chemin.rsplit("/", 1)[1] for s in n.segments] == ["000_a.wav", "001_b.wav"]
    assert n.complete and len(n.segments[0].prises) == 3


def test_une_phrase_jamais_reentendue_juste_est_dite(tmp_path):
    def generer(lignes, **_):
        for l in lignes:
            _wav(l["sortie"], 2.0)
        return {"prises": [{"sortie": l["sortie"], "duree_s": 2.0} for l in lignes]}

    n = narration._synthetiser_prises([("a", "Elle monte.")], str(tmp_path), voix=narration.VOIX_DEFAUT, langue="fr",
                                      generer=generer, ecouter=lambda c: "Elle mente.",
                                      horodater=lambda c, l: [("Elle", 0.0, 0.3), ("mente", 0.3, 0.8)])
    assert not n.reussie and "réentendue juste" in n.segments[0].erreur
    assert n.segments[0].chemin, "la meilleure prise reste utilisable, mais signalée"


def test_une_prise_qui_continue_apres_le_texte_est_coupee_puis_reecoutee(tmp_path):
    """2026-12-13, essai depuis l'écran : ZONOS3 a dit « Then he turned around, then a people fee. » dans les trois
    prises. Le texte est juste en tête ; la prise est coupée dans le silence qui suit, puis réécoutée."""
    def generer(lignes, **_):
        for l in lignes:
            _wav(l["sortie"], 2.6)
        return {"prises": [{"sortie": l["sortie"], "duree_s": 2.6} for l in lignes]}

    mots = [(" Then", 0.0, 0.44), (" he", 0.44, 0.62), (" turned", 0.62, 0.9), (" around,", 0.9, 1.28),
            (" then", 1.84, 1.98), (" a", 1.98, 2.08), (" people", 2.08, 2.32), (" fee.", 2.32, 2.64)]
    ecouter = lambda c: "Then he turned around." if c.endswith("_coupee.wav") else "Then he turned around, then a people fee."
    n = narration._synthetiser_prises([("b", "Then he turned around.")], str(tmp_path), voix="drama/rupert", langue="en",
                                      generer=generer, ecouter=ecouter, horodater=lambda c, l: mots)
    s = n.segments[0]
    assert n.reussie, s.erreur
    retenue = next(p for p in s.prises if p.get("retenue"))
    assert retenue["coupee"] and retenue["juste"] and abs(retenue["duree_s"] - 1.53) < 0.01


def test_une_prise_fausse_des_le_debut_n_est_pas_coupee(tmp_path):
    _wav(tmp_path / "p.wav", 2.0)
    prise = {"sortie": str(tmp_path / "p.wav"), "duree_s": 2.0}
    assert not narration.rogner_debord(prise, "Then he turned around.", "en",
                                       lambda c, l: [(" When", 0, 0.4), (" he", 0.4, 0.6), (" turned", 0.6, 0.9),
                                                     (" around", 0.9, 1.2), (" fast", 1.5, 1.8)])
