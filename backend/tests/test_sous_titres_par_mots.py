"""Les sous-titres se découpent sur les mots, pas sur les segments de Whisper.

Incident nommé : montage d'essai Icare du 2026-12-13. La narration avait trois répliques posées sous leurs plans,
séparées par 8 s de silence (Dédale parlait à l'image entre les deux). Whisper en a fait un seul segment de 0 à 16,8 s :
le premier sous-titre restait affiché pendant tout le plan de Dédale et coupait la réplique suivante au milieu
(« … but the sky was wider than » / « any prison… »). Les bornes par mot étaient demandées puis jetées.
"""
from backend.studio.montage import decouper_en_sous_titres


def _mots(*triplets):
    return [{"debut": d, "fin": f, "mot": m} for d, f, m in triplets]


def test_un_silence_coupe_le_sous_titre():
    mots = _mots((0.6, 1.0, "A"), (1.0, 1.3, "boy"), (1.3, 1.6, "is"), (1.6, 2.0, "falling."),
                 (15.1, 15.4, "But"), (15.4, 15.6, "the"), (15.6, 16.0, "sky"))
    st = decouper_en_sous_titres(mots)
    assert [s["texte"] for s in st] == ["A boy is falling.", "But the sky"]
    assert st[0]["fin"] <= 2.5, "le premier sous-titre ne doit pas couvrir le silence qui suit"
    assert st[1]["debut"] >= 15.0


def test_un_mot_etire_sur_le_silence_ne_le_cache_pas():
    # Mesuré sur la narration d'Icare : sans point avant lui, « but » commençait juste après « flying, » et finissait
    # 11 s plus tard, à la reprise de la voix.
    mots = _mots((3.6, 4.1, "flying,"), (4.1, 15.3, "but"), (15.3, 15.5, "the"), (15.5, 15.8, "sky"))
    st = decouper_en_sous_titres(mots)
    assert [s["texte"] for s in st] == ["flying,", "but the sky"]
    assert st[0]["fin"] <= 4.2 and st[1]["debut"] >= 14.5


def test_une_fin_de_phrase_coupe_meme_sans_silence():
    mots = _mots((0.0, 0.3, "He"), (0.3, 0.6, "was"), (0.6, 1.0, "flying."), (1.05, 1.3, "But"), (1.3, 1.6, "then"))
    assert [s["texte"] for s in decouper_en_sous_titres(mots)] == ["He was flying.", "But then"]


def test_une_phrase_longue_tient_sur_deux_lignes_de_telephone():
    mots = _mots(*[(i * 0.3, i * 0.3 + 0.28, "word") for i in range(30)])
    for s in decouper_en_sous_titres(mots):
        assert len(s["texte"]) <= 42


def test_un_dernier_mot_seul_reste_avec_sa_phrase():
    # Relevé sous Windows le 2026-12-28 : le dernier mot, seul sur son sous-titre, passait en un quart de seconde.
    mots = _mots(*[(i * 0.3, i * 0.3 + 0.28, "word") for i in range(8)], (2.4, 2.65, "end."))
    assert [s["texte"] for s in decouper_en_sous_titres(mots)] == [" ".join(["word"] * 8) + " end."]
