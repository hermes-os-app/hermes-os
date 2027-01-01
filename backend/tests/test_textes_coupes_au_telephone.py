"""Sur téléphone, trois textes se coupaient au milieu d'un mot (2026-12-31) : « Résul / tats », « Renomme / r », « 15:5 / 0 »."""
import re
from pathlib import Path

RACINE = Path(__file__).resolve().parents[2] / "frontend/src/features"


def _telephone(fichier: str, largeur: int) -> str:
    return (RACINE / fichier).read_text(encoding="utf-8").split(f"@media (max-width: {largeur}px) {{", 1)[1]


def test_les_boutons_du_studio_partent_de_la_largeur_de_leur_texte():
    css = _telephone("studio/studio.css", 900)
    for cible in (r"\.st-tete > \.st-rang > \.b-bouton", r"\.st-titre \.b-bouton"):
        regle = re.search(cible + r" \{([^}]*)\}", css)
        assert regle and "white-space: nowrap" in regle[1], cible
        assert "flex: 1;" not in regle[1], "une base nulle empêche les boutons de passer à la ligne"


def test_l_heure_du_quotidien_a_la_largeur_de_l_anneau():
    regle = re.search(r"\.centre \{ width: calc\(var\(--r\) \* ([\d.]+)\)", _telephone("quotidien/onglets.module.css", 820))
    assert regle and float(regle[1]) >= 1.2
