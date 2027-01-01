"""La source des deux modules découpés le 2026-12-28, toutes parties réunies.

Des garde-fous lisent le code de l'exécuteur et du chat (« aucun routeur consulté ici », « un seul arbitre »). Depuis le
découpage, lire le seul fichier d'origine les laisserait verts sans regarder la moitié du code : ils passent par ici.
"""
from __future__ import annotations

from pathlib import Path

RACINE = Path(__file__).resolve().parents[2]
CHAT = ("routes", "chemin_du_tour", "contexte_du_tour", "outils_du_tour", "tour_par_l_agent", "trace_du_tour")
EXECUTEUR = ("task_executor", "admission_de_tache", "appel_du_modele", "objectif_et_mesure", "reglages_executeur",
             "resultat_de_tache", "tache_par_l_agent")


def _reunir(dossier: str, modules: tuple[str, ...]) -> str:
    return "\n".join((RACINE / dossier / f"{m}.py").read_text(encoding="utf-8") for m in modules)


def source_du_chat() -> str:
    return _reunir("backend/conversation", CHAT)


def source_de_l_executeur() -> str:
    return _reunir("backend/execution", EXECUTEUR)
