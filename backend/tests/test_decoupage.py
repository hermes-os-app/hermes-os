"""Découpage par structure (§9.3 Lot B, item 8).

Chaque test nomme le défaut qu'il empêche : l'ancien `chunk_text` coupait
tous les 512 mots, au milieu d'une phrase et à cheval sur deux sections.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from backend.memory.decoupage import MAX_CARACTERES, MAX_MOTS, decouper

RACINE = Path(__file__).resolve().parents[2]


def test_texte_vide_ne_rend_rien():
    assert decouper("") == []
    assert decouper("   \n\n ") == []


def test_une_section_courte_est_un_seul_morceau_sous_son_titre():
    morceaux = decouper("# Marge\n\nElle est portée à 95 %.")
    assert len(morceaux) == 1
    assert morceaux[0].section == "Marge"
    # Le titre en tête : sans lui, « Elle est portée à 95 % » ne dit pas
    # de quoi il parle.
    assert morceaux[0].contenu.startswith("Marge\n\n")


def test_un_commentaire_bash_dans_un_bloc_de_code_n_ouvre_pas_de_section():
    texte = "# Install\n\n```bash\n# installer les dépendances\npip install x\n```\n"
    morceaux = decouper(texte)
    assert {m.section for m in morceaux} == {"Install"}


def test_les_titres_imbriques_forment_un_chemin():
    texte = ("# Doc\n\n" + "intro " * 300 + "\n\n## Partie\n\n" + "corps " * 300
             + "\n\n### Détail\n\n" + "fin " * 300)
    sections = {m.section for m in decouper(texte)}
    assert "Doc > Partie > Détail" in sections


def test_deux_grandes_sections_ne_partagent_jamais_un_morceau():
    """L'ancien découpage mêlait la fin d'une section au début de la
    suivante ; ce morceau-là décrivait deux sujets à moitié."""
    texte = "# A\n\n" + "alpha " * 500 + "\n\n# B\n\n" + "beta " * 500
    for m in decouper(texte):
        assert not ("alpha" in m.contenu and "beta" in m.contenu)


def test_les_petites_sections_voisines_sont_regroupees():
    """Mesuré sur le corpus de /research : section médiane de 35 mots. Un
    morceau par section en faisait 613, dont des titres seuls."""
    texte = "\n\n".join(f"## S{i}\n\nUne phrase courte numéro {i}." for i in range(10))
    morceaux = decouper(texte)
    assert len(morceaux) == 1
    assert "S3" in morceaux[0].contenu and "numéro 7" in morceaux[0].contenu


def test_une_coupe_tombe_entre_deux_phrases():
    phrases = " ".join(f"Phrase numéro {i} qui dit une chose précise." for i in range(400))
    for m in decouper(phrases, format="text", recouvrement=0):
        assert m.contenu.rstrip().endswith(".")


def test_une_liste_repliee_se_coupe_entre_ses_elements_pas_entre_ses_lignes():
    elements = [f"- **Élément {i}** — une explication repliée sur deux\n  lignes, qui continue ici."
                for i in range(80)]
    for m in decouper("\n".join(elements), format="text", recouvrement=0):
        assert m.contenu.lstrip().startswith("- **Élément")


@pytest.mark.parametrize("texte", [
    "x" * 20000,                                         # un seul « mot » géant
    "https://exemple.org/" + "a" * 9000 + " suite",       # URL sans espace
    " ".join(["mot"] * 5000),                             # beaucoup de mots courts
    "| a | b |\n" * 2000,                                 # table
    "# T\n\n" + ("ligne de code;\n" * 3000),              # un bloc sans phrase
])
def test_aucun_morceau_ne_depasse_les_deux_plafonds(texte):
    """Le service d'embedding refuse toute entrée de plus de 2 048 jetons ;
    un plafond en mots seul laissait passer une URL de 9 000 caractères."""
    morceaux = decouper(texte)
    assert morceaux
    for m in morceaux:
        assert len(m.contenu) <= MAX_CARACTERES
        assert len(m.contenu.split()) <= MAX_MOTS


def test_le_corpus_reel_tient_sous_les_plafonds_et_perd_aucun_mot():
    """Sur les documents que /research indexe réellement : plafonds tenus,
    et chaque mot du document se retrouve dans un morceau."""
    fichiers = sorted((RACINE / "docs").glob("*.md"))
    assert fichiers
    for f in fichiers:
        texte = f.read_text(encoding="utf-8")
        morceaux = decouper(texte, recouvrement=0)
        for m in morceaux:
            assert len(m.contenu) <= MAX_CARACTERES
            assert len(m.contenu.split()) <= MAX_MOTS
        vus = set(" ".join(m.contenu for m in morceaux).split())
        # Les titres comptent : ils voyagent dans l'entête des morceaux.
        manquants = {m for m in texte.split() if m not in vus and set(m) != {"#"}}
        assert not manquants, f"{f.name} : {sorted(manquants)[:5]}"
