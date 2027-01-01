"""Barre de progression du Studio (demande de l'opérateur, 2026-12-12) : la file ne disait que « 12 min sur ≈ 17 »."""

from backend.studio import progression


def test_les_messages_de_comfyui_font_avancer_l_etat():
    e: dict = {}
    graphe = {"1": {"class_type": "VHS_LoadVideo"}, "2": {"class_type": "SamplerCustomAdvanced"}, "3": {"class_type": "SaveVideo"}}
    progression.appliquer({"type": "execution_start", "data": {"prompt_id": "p"}}, e, graphe)
    progression.appliquer({"type": "execution_cached", "data": {"prompt_id": "p", "nodes": ["1"]}}, e)
    progression.appliquer({"type": "executing", "data": {"prompt_id": "p", "node": "2"}}, e)
    progression.appliquer({"type": "progress", "data": {"prompt_id": "p", "node": "2", "value": 3, "max": 4}}, e)
    assert (e["classe"], e["valeur"], e["max"], e["faits"], e["total"]) == ("SamplerCustomAdvanced", 3, 4, ["1"], 3)
    # Un autre rendu ne brouille pas celui qu'on suit.
    progression.appliquer({"type": "progress", "data": {"prompt_id": "autre", "value": 9, "max": 9}}, e)
    assert e["valeur"] == 3
    progression.appliquer({"type": "executing", "data": {"prompt_id": "p", "node": "3"}}, e)
    assert e["faits"] == ["1", "2"] and e["valeur"] == 0
    progression.appliquer({"type": "execution_success", "data": {"prompt_id": "p"}}, e)
    assert e["fini"]


def test_un_rendu_deja_parti_est_suivi_des_la_connexion():
    """2026-12-12 : l'écouteur, lancé par la première demande de l'écran, restait muet sur le rendu en cours."""
    e: dict = {}
    progression.rejoindre(e, "p", {"1": {"class_type": "SamplerCustomAdvanced"}})
    progression.appliquer({"type": "progress", "data": {"prompt_id": "p", "node": "1", "value": 2, "max": 4}}, e)
    assert (e["prompt_id"], e["classe"], e["valeur"]) == ("p", "SamplerCustomAdvanced", 2)
    progression.rejoindre(e, "p", None)
    assert e["valeur"] == 2, "le même rendu n'est pas remis à zéro"
