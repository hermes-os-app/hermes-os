"""Ce que l'opérateur lit d'une tâche : mesuré le 2026-11-04 sur des synthèses réelles."""
from __future__ import annotations

from backend.jarvis.constats import adresses, est_une_panne, extraire, nettoyer_synthese, uniques, verdicts


def test_le_recit_de_travail_du_modele_ne_s_affiche_pas():
    brut = ("I'll inspect the actual project files in `/workspace/atelier/`.\n\nI have enough to compile.\n\n"
            "**Résultat**\n- Injection SQL | `/workspace/atelier/base.py:12`\n\nNow write the file.\n\n## Constats\n\n- doublon | x")
    assert nettoyer_synthese(brut) == "**Résultat**\n- Injection SQL | `atelier/base.py:12`"


def test_une_synthese_reduite_a_ses_constats_reste_lisible():
    assert "Injection" in nettoyer_synthese("## Constats\n- Injection SQL | base.py:12")


def test_une_reformulation_ne_compte_qu_une_fois():
    a = {"fait": "Division par zéro dans `duree_moyenne()` sur liste vide"}
    b = {"fait": "Division par zéro dans duree_moyenne() sur une liste vide"}
    c = {"fait": "Secret écrit en clair dans config.py"}
    assert uniques([a, b, c]) == [a, c]


def test_deux_defauts_voisins_restent_deux():
    a = {"fait": "Injection SQL dans interventions_de"}
    b = {"fait": "Pagination décalée dans page()"}
    assert uniques([a, b]) == [a, b]


def test_une_erreur_du_fournisseur_n_est_pas_une_synthese():
    assert est_une_panne("custom didn't answer after 3 attempts — it looks temporarily unavailable.")
    assert est_une_panne("Provider said: HTTP 400: Unable to generate parser")
    assert not est_une_panne("Le serveur répond HTTP 400 quand le champ manque (app.py:12).")


def _fin(synthese: str) -> str:
    from backend.jarvis.commentaires import gabarit_fin

    return gabarit_fin({"recette": "analyse_projet", "statut": "terminee", "synthese": synthese, "etapes": []}, 3)


def test_la_fin_d_une_analyse_dit_le_plus_grave():
    fin = _fin("Résultat\n\n1. **Injection SQL classique** — `base.py:12` utilise un f-string.\n2. **Autre** — x\n" + "y" * 300)
    assert "Le plus important : Injection SQL classique." in fin


def test_un_repere_de_fichier_ne_se_lit_pas_a_la_place_du_defaut():
    assert "Le plus important : Injection SQL critique" in _fin("1. base.py:11-12 — Injection SQL critique\n2. x\n" + "y" * 300)


def test_une_reponse_courte_est_dite_en_entier():
    assert "Le dossier contient cinq fichiers." in _fin("Le dossier contient cinq fichiers.")


def test_un_doublon_signale_par_le_modele_disparait():
    assert nettoyer_synthese("1. **Port** — x\n2. **Axios** — même que #1\n3. **Autre** (même remarque que #1)\n4. Bon") == (
        "1. **Port** — x\n4. Bon")


def test_un_nom_de_projet_colle_par_la_transcription_se_retrouve():
    from backend.mobile.commandes import _projets_proches

    banc = {"id": "1", "name": "banc relais"}
    assert _projets_proches("", [banc, {"id": "2", "name": "aube dossier test"}],
                            "combien de fichiers contient le dossier cerc du projet banrelais") == [banc]


def test_un_verdict_en_gras_n_est_pas_le_point_le_plus_important():
    """2026-11-05 : « Recherche terminée : 17 constats. Le plus important : Vrai. »"""
    from backend.jarvis.commentaires import point_fort

    assert point_fort("- Fichier : article AMD — **Vrai**. Ollama utilise llama.cpp sous ROCm.") == "Ollama utilise llama.cpp sous ROCm"
    assert point_fort("- **Injection SQL** dans base.py") == "Injection SQL"


def test_un_verdict_rendu_en_tableau_n_est_pas_perdu():
    """2026-11-06 : quinze verdicts lus en « aucun constat », deux fois, et la synthèse a gardé `LLAMA_HIP=1`."""
    brut = ("## Constats\n\n| # | Affirmation | Verdict | Source |\n|---|---|---|---|\n"
            "| 1 | Compile avec `LLAMA_HIP=1` | **FAUX** | [docs](https://exemple.org/build) : c'est `GGML_HIP` |\n"
            "| 2 | Exige ROCm v7 | **VRAI** | https://docs.ollama.com/gpu |\n")
    assert extraire(brut) == [
        {"fait": "FAUX : Compile avec `LLAMA_HIP=1`", "source": "[docs](https://exemple.org/build) : c'est `GGML_HIP`"},
        {"fait": "VRAI : Exige ROCm v7", "source": "https://docs.ollama.com/gpu"}]


def test_une_note_numerotee_devient_la_source_du_constat():
    """2026-11-06 : `[1]` sans sa liste, le vérificateur repartait chercher sur le web sans savoir où lire."""
    brut = ("## Constats\n- Ollama exige ROCm v7. [1][3]\n- Sans note [9]\n- Déjà sourcé [1] | ailleurs\n\n## Sources\n\n"
            "[1] AMD — guide : https://amd.com/guide  \n[3] Docs : https://docs.ollama.com/gpu\n")
    assert extraire(brut) == [
        {"fait": "Ollama exige ROCm v7.", "source": "https://amd.com/guide https://docs.ollama.com/gpu"},
        {"fait": "Sans note [9]", "source": ""}, {"fait": "Déjà sourcé [1]", "source": "ailleurs"}]


def test_les_verdicts_ne_restent_pas_au_bout_des_lignes_du_resultat():
    assert nettoyer_synthese("- ROCm v7 est requis — [docs](https://d.org) — VRAI.\n- Autre — **VRAI**") == "- ROCm v7 est requis — [docs](https://d.org)\n- Autre"


def test_un_verdict_en_gras_reste_un_verdict_et_le_resume_sans_verdict_tombe():
    """2026-11-06 : `VRAI** : …` et un résumé anglais répété : 42 constats pour 14 points."""
    brut = "## Constats\n- **VRAI** : ROCm v7 requis | https://d.org\n- ROCm v7 required.\n"
    assert verdicts(extraire(brut)) == [{"fait": "VRAI : ROCm v7 requis", "source": "https://d.org"}]


def test_sans_aucun_verdict_les_constats_restent():
    assert verdicts([{"fait": "a.py:1 divise par zéro", "source": ""}]) == [{"fait": "a.py:1 divise par zéro", "source": ""}]


def test_les_adresses_se_retrouvent_dans_le_texte_des_constats():
    faits = [{"fait": "Vulkan par défaut. Source: docs.ollama.com/gpu"}, {"fait": "ROCm [guide](https://amd.com/guide)."},
             {"fait": "Rien ici, version 7.14.0 de ROCm", "source": "https://amd.com/guide"}]
    assert adresses(faits) == ["docs.ollama.com/gpu", "https://amd.com/guide"]
