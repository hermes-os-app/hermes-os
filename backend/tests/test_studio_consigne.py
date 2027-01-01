"""La réécriture de la consigne (2026-11-14) : une proposition, jamais une substitution silencieuse."""

from __future__ import annotations

from backend.studio import consigne, routes
from backend.studio.consigne import enrichir


def _avec_modele(monkeypatch):
    monkeypatch.setattr(consigne, "_modele", lambda: ("vision-test", 8192))


def test_la_proposition_garde_le_guide_du_moteur(monkeypatch):
    _avec_modele(monkeypatch)
    vus = {}

    def demander(modele, num_ctx, messages, delai):
        vus.update(modele=modele, systeme=messages[0]["content"], user=messages[1])
        return '"A lighthouse stands in thick fog at dusk."'

    p = enrichir("un phare dans la brume", secondes=5, demander=demander)
    assert p.reussie and p.consigne == "A lighthouse stands in thick fog at dusk."
    assert vus["modele"] == "vision-test" and "sound" in vus["systeme"]
    assert "images" not in vus["user"]


def test_une_image_de_depart_est_montree_au_modele(monkeypatch, tmp_path):
    _avec_modele(monkeypatch)
    image = tmp_path / "depart.png"
    image.write_bytes(b"png")
    vus = {}
    enrichir("x", images=[str(image)],
             demander=lambda m, n, msgs, d: vus.update(user=msgs[1]) or "ok")
    assert vus["user"]["images"] == ["cG5n"]


def test_une_reponse_vide_est_une_erreur_pas_une_consigne(monkeypatch):
    _avec_modele(monkeypatch)
    p = enrichir("x", demander=lambda *a: "  ")
    assert not p.reussie and p.erreur


def test_la_route_refuse_un_chemin_d_image(monkeypatch):
    monkeypatch.setenv("HERMES_COMFYUI_INPUT", "/tmp/entree")
    r = routes.enrichir_consigne({"phrase": "x", "images": ["../../etc/passwd"]})
    assert r["success"] is False and "refusée" in r["error"]


def test_les_rushes_ne_servent_rien_hors_des_generations(monkeypatch, tmp_path):
    racine = tmp_path / "gen"
    (racine / "Essais").mkdir(parents=True)
    (racine / "Essais" / "p1.mp4").write_bytes(b"x")
    (tmp_path / "secret.png").write_bytes(b"x")
    monkeypatch.setenv("HERMES_STUDIO_GENERATIONS", str(racine))
    r = routes.rushes()
    assert [f["chemin"] for f in r["fichiers"]] == ["Essais/p1.mp4"]
    assert routes._dans_les_generations("Essais/p1.mp4")
    assert routes._dans_les_generations("../secret.png") == ""


def test_une_image_televersee_garde_un_nom_sur(monkeypatch, tmp_path):
    import asyncio
    import io

    from fastapi import UploadFile

    monkeypatch.setattr(routes, "DOSSIER_ENTREE_COMFY", str(tmp_path))
    r = asyncio.run(routes.televerser_image(UploadFile(io.BytesIO(b"png"), filename="../../Ma photo.PNG")))
    assert r["success"] and "/" not in r["nom"] and r["nom"].endswith(".png")
    assert (tmp_path / r["nom"]).read_bytes() == b"png"
    refus = asyncio.run(routes.televerser_image(UploadFile(io.BytesIO(b"x"), filename="a.sh")))
    assert refus["success"] is False


# 2026-12-13 : Bonzai réécrivait les consignes H3 avec la méthode Wuli, mais sans notre check-list (« eyes », négations,
# « slowly » relevés seulement après coup), et l'image clé et Krea 2 recevaient un paragraphe générique.

def _systeme_et_user(monkeypatch, **kw):
    _avec_modele(monkeypatch)
    vus = {}
    enrichir("Furie avance vers la caméra", demander=lambda m, n, msgs, d: vus.update(s=msgs[0]["content"],
             u=msgs[1]["content"]) or "summary:\nx", **kw)
    return vus["s"], vus["u"]


def test_la_check_list_est_donnee_au_reecrivain_avant_qu_il_ecrive(monkeypatch):
    systeme, _ = _systeme_et_user(monkeypatch, gabarit="h3_brouillon")
    assert "subject_definitions" in systeme or "retention_analysis" in systeme  # la méthode Wuli reste
    for regle in ("irises", "collarbone", "five elements", "film grain", "slowly"):
        assert regle in systeme


def test_l_image_cle_et_krea2_ont_leur_guide(monkeypatch):
    systeme, user = _systeme_et_user(monkeypatch, gabarit="h3_image_cle", sortie="image", pose=True)
    assert "keyframe" in systeme and "irises" in systeme
    assert "<Picture 1>: mannequin" in user  # sans référence, la pose est la première image
    systeme, _ = _systeme_et_user(monkeypatch, gabarit="krea2_image", sortie="image")
    assert "(illustration:-1.0)" in systeme and "solid grey background" in systeme


def test_la_planche_a_cinq_vues_et_son_gros_plan_touche_le_bord(monkeypatch):
    """2026-12-17 (Thétis) : sans bord fixé au gros plan, Krea 2 comblait la bande libre par un second dos ; sans « from
    the top of the head to the feet », il coupait les jambes."""
    krea, _ = _systeme_et_user(monkeypatch, gabarit="krea2_image", sortie="image")
    for vue in ("direct frontal view", "three-quarter view", "profile side view", "single back view", "close up portrait"):
        assert vue in krea
    assert "up to the right edge" in krea and "to the feet on the floor" in krea
    # Même jour : Qwen4 dessinait Hector en « illustration » sans qu'on le demande.
    assert "is a photograph unless the user's own words say" in krea


def test_le_nu_artistique_est_ouvert_aux_adultes_et_jamais_aux_mineurs(monkeypatch):
    """2026-12-17 : la règle « tout le monde est habillé » bloquait les Shorts de mythologie (Vénus au coquillage). Elle venait
    d'Icare, 15 ans : pour un mineur, elle ne bouge pas."""
    krea, _ = _systeme_et_user(monkeypatch, gabarit="krea2_image", sortie="image")
    assert "artistic nudity of an adult" in krea and "never a sexual act, pose or emphasis" in krea
    assert "anyone under 18 or whose age reads as young is always fully dressed, whatever the user writes" in krea


def test_continuation_camera_et_derniere_image_dans_le_contexte(monkeypatch, tmp_path):
    a, b = tmp_path / "depart.png", tmp_path / "fin.png"
    a.write_bytes(b"png"), b.write_bytes(b"png")
    _, user = _systeme_et_user(monkeypatch, gabarit="h3_brouillon", images=[str(a), str(b)], premiere=True,
                               suite_s=22 / 24, camera=True, derniere=True)
    assert "<Picture 1>: exact first frame" in user and "<Picture 2>" not in user  # la dernière n'est pas numérotée
    assert "At" not in user.split("User request")[0] or "00:00.917" in user
    assert "<Video 1>: grey previsualization" in user and "[video continuation]" in user and "Last frame" in user


def test_les_blocs_krea2_gardent_leurs_lignes(monkeypatch):
    _avec_modele(monkeypatch)
    p = enrichir("planche", gabarit="krea2_image", sortie="image",
                 demander=lambda *a: "(illustration:-1.0) Photo.\n\n{ left }\n{ middle }")
    assert p.consigne.count("\n") >= 2


def test_le_controle_ne_confond_pas_le_cadrage_avec_les_yeux_ni_la_pose_avec_une_reference_en_trop():
    """Essais du 2026-12-13 : « eye level » et la pose `<Picture 3>` (deux planches + mannequin) sortaient en écarts."""
    t = ("Generate … the woman in <Picture 1> in front of the throne in <Picture 2>. The camera stays static at eye level. "
         "The position of the arms, hands, legs, torso and head is exactly the pose of the mannequin in <Picture 3>.")
    assert consigne.controler(t, "h3_image_cle", 2) == []
    assert consigne.controler("Her eyes narrow. <Picture 1> <Picture 2>", "h3_image_cle", 2)[0]["mots"] == "eyes"


def test_les_guides_ne_poussent_plus_aux_defauts_de_la_planche_d_icare(monkeypatch):
    """2026-12-13 : une vue de dos non demandée (le guide la voulait dès qu'il y a des ailes), deux focales (l'objectif
    était réclamé à deux endroits) et « Icare » laissé en français."""
    krea, _ = _systeme_et_user(monkeypatch, gabarit="krea2_image", sortie="image")
    assert "only when the user's own words ask for one" in krea and "Icarus" in krea
    # 2026-12-16 : pour une tunique courte, le modèle écrivait « his hips are uncovered » d'un garçon de 15 ans.
    assert "Everybody is dressed" in krea and "never called bare, uncovered or exposed" in krea
    cle, _ = _systeme_et_user(monkeypatch, gabarit="h3_image_cle", sortie="image")
    assert cle.split("House rules")[0].count("lens") == 2, "la ligne de style seule : la focale, et l'interdiction d'en écrire une autre"
    assert "Icarus" in cle


def test_le_reecrivain_est_qwen4_et_le_role_vision_reprend_s_il_manque(monkeypatch):
    """2026-12-17 : Qwen4 remplace Bonzai pour les consignes seulement. Fichier absent du disque : la réécriture continue."""
    from backend.runtime import llamacpp_catalog as cat

    monkeypatch.setattr(cat, "resolve_profile", lambda tag, n: type("P", (), {"context": 16384})())
    assert consigne._modele() == (consigne.REECRIVAIN, 16384)

    def absent(tag, n):
        raise cat.LlamaCppCatalogError("GGUF not found")
    monkeypatch.setattr(cat, "resolve_profile", absent)
    monkeypatch.setattr("backend.studio.relecteur.modele_du_role", lambda: ("vision-test", 8192))
    assert consigne._modele() == ("vision-test", 8192)


def test_le_kv_du_reecrivain_n_est_pas_quantifie_sous_llamacpp():
    """2026-12-17 : sous llama.cpp, en KV q8_0, Qwen4 rendait « ///// » pendant 2 500 jetons, sans erreur.

    Depuis le 2026-12-20, le réécrivain est servi par Strata (`lanceur`), dont le KV int8 est mesuré propre (rappel 5/5
    jusqu'à 260k, experiments/qwen4-heretic-strata), puis q4_0 avec Swift-Heretic (5/5, 2026-12-30) : ce n'est plus la même pile. Un retour à llama.cpp retrouve la
    contrainte f16 ; un lanceur doit nommer son format de KV, pour qu'aucun réglage ne reste implicite."""
    from pathlib import Path

    from backend.runtime.llamacpp_catalog import _catalog

    entree = _catalog()[consigne.REECRIVAIN]
    if entree.get("lanceur"):
        script = (Path(__file__).resolve().parents[2] / entree["lanceur"]).read_text(encoding="utf-8")
        assert "STRATA_HERETIC_KV:-" in script
    else:
        assert (entree.get("ctk"), entree.get("ctv")) == ("f16", "f16")
