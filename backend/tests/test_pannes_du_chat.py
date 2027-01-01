"""Sans modèle, le chat disait « LlamaCppCatalogError: … GGUF not found at /home/… » (parcours « modele-absent », 2026-12-31)."""
from backend.conversation import pannes
from backend.runtime.llamacpp_catalog import LlamaCppCatalogError


def test_un_modele_absent_dit_quoi_faire_sans_chemin_ni_nom_de_classe():
    dit = pannes.dire(LlamaCppCatalogError("'bonsai2.5': GGUF not found at /home/x/AI/m.gguf"))
    assert "bonsai2.5" in dit and "Garde, Installation" in dit and "/home" not in dit and "Error" not in dit


def test_une_panne_inconnue_garde_son_nom():
    assert pannes.dire(ValueError("x")) == "ValueError: x"
