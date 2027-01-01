"""m4 du 2026-11-14 : SECURITY_REVIEW (Tiel) a bouclé sur « / ». Le relais d'inférence a coupé la génération six fois avec sa
propre note, « [Hermes OS : génération coupée, le modèle répétait … en boucle …] », mais la Factory ne la reconnaissait pas
comme une boucle : la panne était classée « illisible », le second essai repartait sans allègement ni consigne de conclure
court, et le travail (23/23 au juge caché) s'est bloqué en `verdict_invalide`."""
from backend.factory import revues
from backend.runtime.relais_agent import _fin_de_boucle


def _note_du_relais() -> str:
    import json

    ligne = _fin_de_boucle("/ / / /").decode().split("\n")[0].removeprefix("data: ")
    return json.loads(ligne)["choices"][0]["delta"]["content"]


def test_la_coupure_du_relais_est_une_boucle_de_repetition():
    code, _ = revues.classer_panne("J'examine app/auth.py\n" + _note_du_relais())
    assert code == "boucle_repetition"


def test_le_verdict_dit_boucle_et_non_illisible():
    v = revues.lire_verdict(_note_du_relais())
    assert v.verdict == "INVALIDE"
    assert v.raison.startswith("boucle_repetition")


def test_mots_cles_traduits_retablis_sans_toucher_aux_chaines():
    """Même m4 : `en` et `pas en` dans les tests de TEST_DESIGNER, refusés deux fois pour « invalid syntax »."""
    from backend.factory import acceptation

    code = ('def test_x():\n    titres = {"en", "pas en"}\n    for valeur en titres:\n        assert valeur\n'
            '    assert "Chien" pas en titres  # en français\n')
    lu = acceptation.lire_par_fichier(f"FICHIER: test_t2_notes.py\n```python\n{code}```\n")
    assert lu["refus"] == {}
    pose = lu["fichiers"]["test_t2_notes.py"]
    assert "for valeur in titres:" in pose and '"Chien" not in titres  # en français' in pose
    assert '{"en", "pas en"}' in pose
    assert any("mots-clés" in x for x in lu["tolere"])
