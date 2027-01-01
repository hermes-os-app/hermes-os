"""Le Studio assisté (2026-12-23, audit D1 à D9 et C5) : conversation, méthode, contrôle des rendus, verdicts, publication.

Aucun modèle n'est chargé et ComfyUI n'est jamais appelé : le réécrivain est remplacé par une réponse écrite ici. Les
vidéos, elles, sont de vrais fichiers fabriqués par ffmpeg : un défaut se mesure sur des images, pas sur un simulacre.
"""
from __future__ import annotations

import json
import os
import subprocess
import time
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.studio import (consigne, controle, conversation, declinaison, defauts, emplacements, methode, projets, publication,
                            rendus, reveil, tableau, verdicts, vignettes)
from backend.studio.relecteur import duree_s, ffmpeg

besoin_ffmpeg = pytest.mark.skipif(not ffmpeg(), reason="ffmpeg absent")


@pytest.fixture()
def racine(tmp_path, monkeypatch):
    monkeypatch.setenv("HERMES_STUDIO_GENERATIONS", str(tmp_path))
    projets.creer("Film")
    return tmp_path


@pytest.fixture()
def client(racine):
    from backend.studio.routes import router

    app = FastAPI()
    app.include_router(router)
    return TestClient(app)


@pytest.fixture()
def modele(monkeypatch):
    """Le réécrivain simulé : rend ce qu'on lui dit, et garde ce qu'il a reçu."""
    recu: list[list[dict]] = []
    faux = SimpleNamespace(reponse="{}", recu=recu)

    def demander(nom, num_ctx, messages, delai):
        recu.append(messages)
        if isinstance(faux.reponse, Exception):
            raise faux.reponse
        return faux.reponse if isinstance(faux.reponse, str) else json.dumps(faux.reponse, ensure_ascii=False)

    monkeypatch.setattr(consigne, "_modele", lambda: ("reecrivain-test", 8192))
    monkeypatch.setattr(consigne, "_demander", demander)
    return faux


def _poser(racine, relatif: str, contenu: bytes = b"x") -> str:
    p = racine / relatif
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(contenu)
    return str(p)


def _recette(identifiant: str, workflow: str, fichier: str, texte: str = "", **parametres) -> None:
    rendus.memoriser(SimpleNamespace(fin=time.time(), identifiant=identifiant, gabarit=workflow, consigne=texte or f"consigne {identifiant}",
                                     parametres=parametres, jeton="", fichiers=[fichier], duree_s=60.0))


def _ff(*args: str) -> None:
    subprocess.run([ffmpeg(), "-v", "error", "-y", *args], check=True, timeout=60)


def _bloc(id_: str, plan: str, colonne: str, workflow: str, texte: str = "", fichiers=(), **parametres) -> dict:
    return {"id": id_, "plan": plan, "colonne": colonne, "workflow": workflow, "source": "", "rendus": [], "fichiers": list(fichiers),
            "choisi": fichiers[-1] if fichiers else "",
            "fiche": {"nom": "", "consigne": texte, "source": "", "minutes": "", "parametres": parametres}}


@pytest.fixture()
def film(racine):
    """Un projet de deux plans : le premier a son image clé et sa vidéo, le second rien encore."""
    video = _poser(racine, "Projets/Film/brouillons/chute.mp4")
    t = {**tableau.vide(), "plans": [{"id": "plan_1", "nom": "La chute", "texte": "Icare tombe."}, {"id": "plan_2", "nom": "La mer"}],
         "blocs": [_bloc("bloc_1", "plan_1", "image", "h3_image_cle", "Icarus stands on the cliff, bright noon light."),
                   _bloc("bloc_2", "plan_1", "video", "h3_brouillon", "Icarus falls.", [video], secondes=4.0, graine=9101,
                         loras=[{"nom": "h3/combat.safetensors", "force": 0.8}])],
         "bibliotheque": [{**_bloc("fiche_1", "", "image", "krea2_image", "Icarus, a young man."), "genre": "personnage", "nom": "Icare"}]}
    assert tableau.ecrire("Film", t, 0)["success"]
    return SimpleNamespace(video=video, tableau=t)


# ── D1 : la conversation propose, l'opérateur applique ───────────────────


def test_une_demande_devient_une_consigne_avec_avant_et_apres(client, film, modele):
    modele.reponse = {"reponse": "J'assombris la lumière.", "actions": [
        {"type": "consigne", "bloc": "bloc_1", "consigne": "Icarus stands on the cliff, deep dusk light.", "raison": "plus sombre"}]}
    r = client.post("/studio/chat/Film", json={"texte": "Refais le plan 1 plus sombre"}).json()
    assert r["success"], r
    moi, lui = r["messages"]
    assert (moi["role"], lui["role"], lui["texte"]) == ("moi", "studio", "J'assombris la lumière.")
    a = lui["actions"][0]
    assert a["avant"] == "Icarus stands on the cliff, bright noon light." and a["apres"].endswith("deep dusk light.")
    assert a["etat"] == "proposee"
    # Rien n'est appliqué par le serveur : le tableau est celui d'avant.
    assert tableau.lire("Film")["blocs"][0]["fiche"]["consigne"] == a["avant"]
    assert tableau.lire("Film")["revision"] == 1


def test_le_modele_recoit_le_projet_ouvert_et_les_verdicts(client, film, modele):
    _recette("chute", "h3_brouillon", film.video, "Icarus falls.", graine=9101)
    controle.ecrire(film.video, "refaire", "l'aile traverse le bras")
    client.post("/studio/chat/Film", json={"texte": "que penses-tu du plan 1 ?"})
    systeme, demande = modele.recu[0][0]["content"], modele.recu[0][-1]["content"]
    assert "un plan à la fois" in systeme.lower() and "subject_definitions" in systeme, "la méthode est donnée au modèle"
    for attendu in ("La chute", "Icare tombe.", "Icare (personnage)", "bloc_2", "chute.mp4", "l'aile traverse le bras", "à refaire",
                    "Icarus stands on the cliff, bright noon light."):
        assert attendu in demande, attendu
    assert demande.endswith("que penses-tu du plan 1 ?")


def test_un_rendu_se_propose_mais_ne_part_jamais(client, film, modele, monkeypatch):
    from backend.studio import routes

    monkeypatch.setattr(routes, "nuit", lambda *a, **k: pytest.fail("un rendu est parti sans clic"))
    modele.reponse = {"reponse": "Je peux les refaire.", "actions": [{"type": "rendu", "bloc": "bloc_2"}, {"type": "rendu", "bloc": "bloc_1"}]}
    lui = client.post("/studio/chat/Film", json={"texte": "refais tout"}).json()["messages"][1]
    assert [a["type"] for a in lui["actions"]] == ["rendu"], "un plan à la fois, puis son verdict"
    assert "un plan à la fois" in lui["refus"][0]


@pytest.mark.parametrize("action, raison", [
    ({"type": "consigne", "bloc": "bloc_9", "consigne": "x"}, "bloc inconnu"),
    ({"type": "reglage", "bloc": "bloc_2", "reglages": {"secondes": 90}}, "hors des bornes"),
    ({"type": "reglage", "bloc": "bloc_2", "reglages": {"premiere_image": "/etc/passwd"}}, "ne se change pas d'ici"),
    ({"type": "reglage", "bloc": "bloc_2", "reglages": {"modele": "invente.safetensors"}}, "ne se change pas d'ici"),
    ({"type": "reglage", "bloc": "bloc_2", "reglages": {"loras": [{"nom": "inventee.safetensors", "force": 1}]}}, "à choisir à l'écran"),
    ({"type": "effacer", "bloc": "bloc_2"}, "action inconnue"),
    ({"type": "plan", "nom": ""}, "sans nom"),
    ("n'importe quoi", "bloc inconnu"),
])
def test_une_action_inventee_est_refusee_avec_sa_raison(client, film, modele, action, raison):
    modele.reponse = {"reponse": "Voilà.", "actions": [action]}
    lui = client.post("/studio/chat/Film", json={"texte": "vas-y"}).json()["messages"][1]
    assert lui["actions"] == [] and raison in lui["refus"][0]


def test_les_reglages_montrent_ce_qui_change(client, film, modele):
    modele.reponse = {"reponse": "Plus court.", "actions": [
        {"type": "reglage", "bloc": "bloc_2", "reglages": {"secondes": 3, "graine": 9101, "loras": [{"nom": "h3/combat.safetensors", "force": 0.5}]}}]}
    a = client.post("/studio/chat/Film", json={"texte": "plus court"}).json()["messages"][1]["actions"][0]
    assert a["reglages"] == {"secondes": 3.0, "loras": [{"nom": "h3/combat.safetensors", "force": 0.5}]}, "la graine ne change pas"
    assert "4" in a["avant"] and "0.8" in a["avant"] and "3" in a["apres"] and "0.5" in a["apres"]


def test_un_plan_neuf_se_place_apres_celui_nomme(client, film, modele):
    modele.reponse = {"reponse": "Un plan de plus.", "actions": [
        {"type": "plan", "nom": "Le cri", "texte": "Dédale crie.", "apres": "plan_1", "etape": "h3_image_cle"}]}
    a = client.post("/studio/chat/Film", json={"texte": "ajoute le cri de Dédale"}).json()["messages"][1]["actions"][0]
    assert (a["nom"], a["apres_plan"], a["workflow"]) == ("Le cri", "plan_1", "h3_image_cle")


def test_la_conversation_se_garde_par_projet_et_suit_son_dossier(client, film, modele):
    projets.creer("Autre")
    modele.reponse = {"reponse": "Oui.", "actions": [{"type": "rendu", "bloc": "bloc_2"}]}
    lui = client.post("/studio/chat/Film", json={"texte": "rends la vidéo"}).json()["messages"][1]
    assert client.post("/studio/chat/Film/action", json={"message": lui["id"], "action": lui["actions"][0]["id"], "etat": "ecartee"}).json()["success"]
    assert client.get("/studio/chat/Autre").json()["messages"] == []
    projets.renommer("Film", "Icare")
    gardes = client.get("/studio/chat/Icare").json()["messages"]
    assert [m["role"] for m in gardes] == ["moi", "studio"] and gardes[1]["actions"][0]["etat"] == "ecartee"
    # Au message suivant, le modèle sait ce que l'opérateur a fait de sa proposition.
    client.post("/studio/chat/Icare", json={"texte": "et maintenant ?"})
    assert "écarté" in modele.recu[-1][2]["content"]
    assert client.post("/studio/chat/Icare/clear").json()["success"] and client.get("/studio/chat/Icare").json()["messages"] == []


def test_une_reponse_hors_format_reste_lisible(client, film, modele):
    modele.reponse = "Je ne sais pas faire ça."
    lui = client.post("/studio/chat/Film", json={"texte": "x"}).json()["messages"][1]
    assert lui["texte"] == "Je ne sais pas faire ça." and lui["actions"] == []
    modele.reponse = 'Voici :\n```json\n{"reponse": "Oui {vraiment}.", "actions": []}\n```'
    assert client.post("/studio/chat/Film", json={"texte": "y"}).json()["messages"][1]["texte"] == "Oui {vraiment}."


def test_la_carte_prise_se_dit_sans_perdre_le_message(client, film, modele):
    from backend.runtime.execution_lease import BailOccupe

    modele.reponse = BailOccupe("tenue par un rendu")
    r = client.post("/studio/chat/Film", json={"texte": "assombris le plan 1"}).json()
    assert r["messages"][0]["texte"] == "assombris le plan 1" and "La carte est prise" in r["messages"][1]["erreur"]
    assert len(client.get("/studio/chat/Film").json()["messages"]) == 2


def test_la_conversation_ne_sort_pas_des_projets(client, film):
    assert client.post("/studio/chat/..%2F..", json={"texte": "x"}).status_code in (200, 404)
    assert client.get("/studio/chat/Inconnu").status_code == 404
    assert client.post("/studio/chat/Film", json={"texte": " "}).json()["success"] is False


# ── D2 : la méthode, cochée d'après la fiche ─────────────────────────────

_H3 = ("subject_definitions: <Subject 1> is the woman in <Picture 1>.\nsummary: she turns.\nretention_analysis: <Picture 1>: fully_preserved.\n"
       "detailed_description: [Shot 1] The camera stands at eye level two metres in front of her and pushes in toward her at a steady pace, "
       "keeping her centred. " + "Her cloak hangs heavy in the warm light of the hearth, and the woman in <Picture 1> breathes. " * 6
       + "At 00:01.500, the woman turns her head to the door.\noverall_soundscape: no music, wind.\nnon_diegetic_music: N/A")


def _regles(workflow, texte, p=None, **k):
    return {r["id"]: r for r in methode.controler(workflow, texte, p or {}, deja=lambda *a: None, **k)}


def test_une_consigne_conforme_est_toute_verte(racine):
    r = _regles("h3_brouillon", _H3, {"references": ["a.png"], "secondes": 3, "loras": []})
    assert [x["id"] for x in r.values() if x["etat"] != "ok"] == []
    assert all(x["source"] for x in r.values()), "chaque règle cite sa source"


@pytest.mark.parametrize("avant, apres, regle", [
    ("steady pace", "steady pace with no wind", "positif"),
    ("her head to the door", "her eyes to the door", "lexique"),
    ("in the warm light", "in the warm light of an off-screen fire", "visible"),
    ("the woman turns her head", "she turns her head", "qui_agit"),
    ("breathes. ", "breathes with each step. ", "geste_unique"),
    ("At 00:01.500", "At 00:09.500", "reperes"),
    (" at a steady pace", "", "camera"),
    ("non_diegetic_music: N/A", "", "sections"),
    ("<Picture 1>", "<Picture 2>", "citations"),
])
def test_chaque_ecart_a_sa_regle_son_explication_et_sa_correction(racine, avant, apres, regle):
    r = _regles("h3_brouillon", _H3.replace(avant, apres), {"references": ["a.png"], "secondes": 3, "loras": []})[regle]
    assert r["etat"] == "a_revoir" and r["explication"] and r["correction"]


def test_les_repliques_et_la_piste_son_ont_droit_a_non(racine):
    texte = _H3.replace("breathes. ", "breathes. ", 1).replace("the woman turns", "the woman says <d>No, never.</d> and turns")
    r = _regles("h3_brouillon", texte, {"references": ["a.png"], "secondes": 3, "loras": [], "voix": "myrine.wav"})
    assert r["positif"]["etat"] == "ok" and r["voix"]["etat"] == "ok"
    assert _regles("h3_brouillon", texte, {"references": ["a.png"], "secondes": 3})["voix"]["etat"] == "a_revoir"


def test_la_correction_des_mots_ne_touche_pas_aux_repliques(racine):
    c = _regles("h3_brouillon", 'Her eyes shine. <d>Open your eyes.</d> She slowly rises.')["lexique"]["correction"]
    assert c["champ"] == "consigne" and c["valeur"] == "Her irises shine. <d>Open your eyes.</d> She rises."


def test_l_image_cle_montre_l_etat_de_depart(racine):
    bon = "The knight holds his blade low, both feet on the ground, eye level, wide shot."
    assert _regles("h3_image_cle", bon)["etat_de_depart"]["etat"] == "ok"
    rate = _regles("h3_image_cle", bon.replace("holds his blade low", "has just struck, mid-air"))["etat_de_depart"]
    assert rate["etat"] == "a_revoir" and "has just" in rate["mots"] and "2026-12-18" in rate["source"]


def test_la_duree_se_choisit_et_reste_entre_deux_et_sept_secondes(racine):
    defaut = _regles("h3_brouillon", _H3, {"references": ["a.png"]})["duree"]
    assert defaut["etat"] == "a_revoir" and defaut["correction"]["valeur"] == 3.0, "1,5 s après le dernier repère"
    assert _regles("h3_brouillon", _H3, {"secondes": 12})["duree"]["correction"]["valeur"] == 7.0


def test_l_anime_se_rend_couche_et_ses_loras_se_disent(racine):
    r = _regles("h3_brouillon", "2D anime style duel.", {"largeur": 544, "hauteur": 960})
    assert r["format"]["correction"] == {"libelle": "Retourner en 960×544", "champ": "taille", "valeur": [960, 544]}
    assert r["loras"]["etat"] == "a_revoir" and r["loras"]["correction"]["valeur"] == []
    assert "format" not in _regles("h3_brouillon", "A live-action duel.", {"largeur": 544, "hauteur": 960})
    assert _regles("h3_brouillon", "The duel.", {"largeur": 544, "hauteur": 960}, anime=True)["format"]["etat"] == "a_revoir"
    cle = _regles("h3_image_cle", "x")["loras"]
    assert "Sh4rpD3tails" in cle["explication"], "le réglage par défaut est nommé, pas caché"


def test_un_plan_s_agrandit_apres_son_verdict(racine, film):
    assert _regles("recavsr", "", {"video": film.video})["juge"]["etat"] == "a_revoir"
    controle.ecrire(film.video, "ok")
    assert _regles("recavsr", "", {"video": film.video})["juge"]["etat"] == "ok"
    # Le même rendu, sous sa copie déposée dans l'entrée de ComfyUI.
    assert _regles("recavsr", "", {"video": "studio_chute_0a1b2c3d.mp4"})["juge"]["etat"] == "ok"


def test_la_route_dit_les_regles_et_ne_bloque_rien(client, film):
    r = client.post("/studio/method", json={"gabarit": "h3_brouillon", "consigne": "her eyes open", "parametres": {}, "references": 0, "projet": "Film"}).json()
    assert r["success"] and next(x for x in r["regles"] if x["id"] == "lexique")["mots"] == "eyes"
    assert r["regles"][0]["etat"] == "a_revoir", "les règles ratées d'abord"


# ── D5 : ce que les verdicts ont appris ──────────────────────────────────


def _juger(racine, nom, verdict, note="", texte="The two swords clash, he parries the blow.", **p):
    f = _poser(racine, f"Projets/Film/brouillons/{nom}.mp4")
    _recette(nom, "h3_brouillon", f, texte, **p)
    controle.ecrire(f, verdict, note)
    return f


def test_les_reglages_gardes_se_proposent_pour_le_meme_type_de_plan(racine):
    _juger(racine, "a", "ok", pas=8, graine=1)
    _juger(racine, "b", "ok", pas=8, graine=2)
    _juger(racine, "c", "refaire", "bras tordu", pas=4, graine=3)
    r = verdicts.ce_qui_marche("h3_brouillon", "The sword strikes, a second blow lands.", {}, "Film")
    assert r["type"] == "combat" and (r["gardes"], r["refuses"]) == (2, 1)
    assert [(x["nom"], x["valeur"], x["gardes"]) for x in r["reglages"]] == [("pas", 8, 2)], "ni la graine ni le réglage refusé"
    assert r["raisons"][0]["note"] == "bras tordu"
    assert verdicts.ce_qui_marche("h3_brouillon", "A <d>word</d>.", {}, "Film")["reglages"] == [], "une réplique n'est pas un combat"


def test_un_reglage_deja_refuse_se_reconnait(racine):
    _juger(racine, "a", "refaire", "main à six doigts", graine=9101)
    texte = "The two swords clash, he parries the blow."
    r = next(x for x in methode.controler("h3_brouillon", texte, {"graine": 9101}) if x["id"] == "deja_refuse")
    assert "main à six doigts" in r["explication"] and r["correction"]["valeur"] != 9101
    assert not any(x["id"] == "deja_refuse" for x in methode.controler("h3_brouillon", texte, {"graine": 9202}))


def test_un_verdict_suit_le_rush_renomme_et_sa_version_sonore(racine):
    f = _poser(racine, "Projets/Film/brouillons/p1.mp4")
    _poser(racine, "Projets/Film/brouillons/p1-audio.mp4")
    controle.ecrire(f, "reserve", "main floue")
    assert controle.lire(f.replace("p1.mp4", "p1-audio.mp4"))["verdict"] == "reserve"
    projets.renommer_rush("Projets/Film/brouillons/p1.mp4", "chute")
    assert controle.lire(str(racine / "Projets/Film/brouillons/chute.mp4"))["note"] == "main floue"
    projets.renommer("Film", "Icare")
    assert controle.lire(str(racine / "Projets/Icare/brouillons/chute.mp4"))["note"] == "main floue"


# ── D3 : toute l'image, toute la durée ───────────────────────────────────


def _clip(racine, nom, graphe: str, son: str = "sine=440:d=3", *, options=()) -> str:
    f = racine / "Projets/Film/brouillons" / nom
    f.parent.mkdir(parents=True, exist_ok=True)
    _ff("-f", "lavfi", "-i", graphe, *(["-f", "lavfi", "-i", son] if son else []), *options, "-pix_fmt", "yuv420p", "-c:v", "libx264", "-crf", "12", str(f))
    return str(f)


#: Un décor fixe devant lequel la caméra glisse : du mouvement partout, sans aucun défaut.
_SAIN = "testsrc2=s=960x320:r=24,trim=end_frame=1,loop=loop=71:size=1,setpts=N/24/TB,crop=320:180:'40+t*48':40"


@besoin_ffmpeg
def test_un_plan_sain_ne_signale_rien(racine):
    r = defauts.analyser(_clip(racine, "sain.mp4", _SAIN))
    assert r["defauts"] == [] and r["images"] == 72 and r["coupes_s"] == []
    assert r["non_mesure"], "une liste vide dit aussi ce qui n'a pas été regardé"


@besoin_ffmpeg
@pytest.mark.parametrize("filtre, attendu, seconde", [
    (",eq=brightness=0.12:enable='gte(t,1.5)'", "saut_lumiere", 1.5),
    (",hue=h=50:enable='gte(t,1.5)'", "saut_couleur", 1.5),
    (",eq=brightness='if(gt(t,1),if(lt(t,2.2),0.06*(1-2*mod(n,2)),0),0)':eval=frame", "scintillement", 1.0),
    (",gblur=sigma=9:enable='between(t,1.2,1.8)'", "flou", 1.2),
    (",drawbox=0:0:iw:22:black:fill,drawbox=0:ih-22:iw:22:black:fill", "bandes", 0.0),
    (",loop=loop=20:size=1:start=30", "figee", 1.29),
])
def test_chaque_defaut_se_mesure_a_sa_seconde_avec_sa_vignette(racine, filtre, attendu, seconde):
    r = defauts.analyser(_clip(racine, "defaut.mp4", _SAIN + filtre))
    trouves = [d for d in r["defauts"] if d["id"] == attendu]
    assert trouves, (attendu, r["defauts"])
    assert abs(trouves[0]["debut_s"] - seconde) < 0.45
    assert os.path.isfile(trouves[0]["vignette"]) and trouves[0]["vignette"].startswith(str(racine / ".travail"))


@besoin_ffmpeg
def test_une_coupe_n_est_pas_un_saut_de_lumiere(racine):
    f = str(racine / "Projets/Film/brouillons/coupe.mp4")
    _ff("-f", "lavfi", "-i", "testsrc2=s=320x180:r=24:d=1.5", "-f", "lavfi", "-i", "mandelbrot=s=320x180:r=24", "-f", "lavfi", "-i", "sine=440:d=3",
        "-filter_complex", "[1:v]trim=duration=1.5,setpts=PTS-STARTPTS[b];[0:v][b]concat=n=2:v=1:a=0[v]", "-map", "[v]", "-map", "2:a", "-pix_fmt", "yuv420p", f)
    r = defauts.analyser(f)
    assert r["coupes_s"] == [1.5] and not [d for d in r["defauts"] if d["id"].startswith("saut")]


@besoin_ffmpeg
@pytest.mark.parametrize("son, options, attendu", [
    ("", (), "son_absent"),
    ("anullsrc=d=3", (), "son_absent"),
    ("sine=440:d=3", ("-af", "volume=40dB"), "son_fort"),
    ("sine=440:d=3", ("-af", "volume=-20dB"), "son_faible"),
    ("sine=440:d=1.5", (), "son_decale"),
])
def test_le_son_absent_trop_fort_ou_trop_court_se_dit(racine, son, options, attendu):
    assert attendu in [d["id"] for d in defauts.analyser(_clip(racine, "son.mp4", _SAIN, son, options=options))["defauts"]]


@besoin_ffmpeg
def test_la_version_muette_d_un_plan_sonore_n_est_pas_un_defaut(racine):
    muet = _clip(racine, "p.mp4", _SAIN, "")
    _clip(racine, "p-audio.mp4", _SAIN)
    assert defauts.analyser(muet)["defauts"] == []


@besoin_ffmpeg
@pytest.mark.parametrize("filtre, images", [
    (",eq=brightness=0.6:enable='between(n,36,43)'", 8), (",negate=enable='eq(n,36)'", 1)])
def test_une_image_qui_part_et_revient_est_signalee_une_fois(racine, filtre, images):
    """Essai d'écran du 2026-12-23 : un éclair brûlé passait pour deux changements de plan, et ne se signalait pas."""
    r = defauts.analyser(_clip(racine, "eclair.mp4", _SAIN + filtre))
    assert [d["id"] for d in r["defauts"]] == ["aller_retour"], r["defauts"]
    d = r["defauts"][0]
    assert abs(d["debut_s"] - 1.5) < 0.05 and abs(d["fin_s"] - d["debut_s"] - (images - 1) / 24) < 0.05
    assert os.path.isfile(d["vignette"])


@besoin_ffmpeg
def test_le_raccord_compare_les_plans_voisins(client, racine):
    sombre = _clip(racine, "sombre.mp4", _SAIN + ",eq=brightness=-0.3")
    clair = _clip(racine, "clair.mp4", _SAIN)
    r = client.get("/studio/defects", params={"chemin": clair, "avant": sombre, "nom_avant": "La nuit"}).json()
    assert r["success"] and [d["id"] for d in r["defauts"]] == ["raccord"] and "La nuit" in r["defauts"][0]["texte"]
    assert r["defauts"][0]["debut_s"] == 0 and os.path.isfile(r["defauts"][0]["vignette"]), "le raccord se regarde à la première image"
    assert client.get("/studio/defects", params={"chemin": "/etc/hostname"}).json()["success"] is False


@besoin_ffmpeg
def test_un_rendu_fini_prepare_sa_vignette_et_son_controle(racine, monkeypatch):
    f = _clip(racine, "fini.mp4", _SAIN)
    defauts.apres_rendu(SimpleNamespace(identifiant="fini", fichiers=[f], parametres={})).join(60)
    assert os.path.isfile(vignettes.chemin_de(f)) and defauts.garde(f)["defauts"] == []
    monkeypatch.setattr(defauts, "analyser", lambda v: (_ for _ in ()).throw(RuntimeError("illisible")))
    defauts.apres_rendu(SimpleNamespace(identifiant="fini", fichiers=[f], parametres={})).join(60)  # n'échoue jamais
    assert defauts.apres_rendu(SimpleNamespace(identifiant="m1", fichiers=[f], parametres={"visages_de": "p"})) is None, "un morceau n'est pas un rendu"


# ── C5 : les vignettes avant qu'on les regarde ───────────────────────────


@besoin_ffmpeg
def test_les_vignettes_d_un_projet_se_preparent_d_une_traite(client, racine, film):
    image = str(racine / "Projets/Film/cles/c.png")
    os.makedirs(os.path.dirname(image), exist_ok=True)
    _ff("-f", "lavfi", "-i", "testsrc2=s=640x360", "-frames:v", "1", image)
    t = tableau.lire("Film")
    t["blocs"][0].update(fichiers=[image], choisi=image)
    tableau.ecrire("Film", t, t["revision"])
    assert client.post("/studio/thumbs/prepare", json={"projet": "Film"}).json()["manquantes"] == 2
    fin = time.time() + 20
    while not os.path.isfile(vignettes.chemin_de(image)) and time.time() < fin:
        time.sleep(0.05)
    r = client.get("/studio/thumb", params={"chemin": image})
    assert r.status_code == 200 and "max-age" in r.headers["cache-control"]
    assert vignettes.preparer([film.video]) == 0, "un fichier illisible est sauté, pas fatal"


# ── D7 : le paquet de publication, jamais publié ─────────────────────────


@besoin_ffmpeg
def test_le_paquet_se_pose_a_cote_de_l_export_et_le_suit(client, racine):
    film = str(racine / "Projets/Film/exports/Icare.mp4")
    os.makedirs(os.path.dirname(film), exist_ok=True)
    _ff("-f", "lavfi", "-i", "testsrc2=s=180x320:r=24:d=3", "-pix_fmt", "yuv420p", film)
    assert client.get("/studio/publication/exports", params={"projet": "Film"}).json()["exports"] == [film]
    r = client.post("/studio/publication", json={"chemin": film, "titre": "La chute d'Icare", "legende": "Il volait trop haut.",
                                                 "mots_cles": "#mythe, Grèce antique, #mythe", "date": "2026-12-24T18:30", "couverture_s": 1}).json()
    assert r["success"], r
    base = film.removesuffix(".mp4")
    assert open(base + ".txt", encoding="utf-8").read() == "La chute d'Icare\n\nIl volait trop haut.\n\n#mythe #Grèceantique\n"
    assert os.path.getsize(base + "_couverture.jpg") > 0 and r["mots_cles"] == ["mythe", "Grèce antique"] and r["date"] == "2026-12-24T18:30"
    points = {p["id"]: p["ok"] for p in r["points"]}
    assert points["titre"] and points["couverture"] and points["duree"] is False, "trois secondes ne font pas un Short monétisable"
    assert points["ia"] is None, "ce que le Studio ne peut pas vérifier n'est pas coché"
    projets.renommer_rush("Projets/Film/exports/Icare.mp4", "Icare_fini")
    assert publication.lire(str(racine / "Projets/Film/exports/Icare_fini.mp4"))["titre"] == "La chute d'Icare"
    assert client.post("/studio/publication", json={"chemin": film.replace("Icare.", "Icare_fini."), "date": "demain"}).json()["success"] is False


@besoin_ffmpeg
def test_un_texte_ecrit_a_la_main_a_cote_de_l_export_n_est_jamais_ecrase(client, racine):
    film = str(racine / "Projets/Film/exports/Icare.mp4")
    os.makedirs(os.path.dirname(film), exist_ok=True)
    _ff("-f", "lavfi", "-i", "testsrc2=s=180x320:r=24:d=1", "-pix_fmt", "yuv420p", film)
    with open(film.removesuffix(".mp4") + ".txt", "w", encoding="utf-8") as f:
        f.write("mes notes")
    r = client.post("/studio/publication", json={"chemin": film, "titre": "Icare"}).json()
    assert r["success"] is False and "existe déjà" in r["error"]
    assert open(film.removesuffix(".mp4") + ".txt", encoding="utf-8").read() == "mes notes"


def test_le_paquet_part_sur_le_telephone_et_dit_ce_qui_n_est_pas_parti(client, racine, monkeypatch):
    from backend.services import telegram

    envois = []

    def faux(chemin, legende=""):
        envois.append(chemin.name)
        return {"envoye": False, "raison": "trop gros pour Telegram : 80 Mo (limite 50 Mo)"} if chemin.suffix == ".mp4" else {"envoye": True}

    monkeypatch.setattr(telegram, "envoyer_fichier", faux)
    film = _poser(racine, "Projets/Film/exports/Icare.mp4")
    assert "enregistre d'abord" in client.post("/studio/publication/send", json={"chemin": film}).json()["error"]
    assert envois == []
    _poser(racine, "Projets/Film/exports/Icare.txt", b"Icare")
    r = client.post("/studio/publication/send", json={"chemin": film}).json()
    assert envois == ["Icare.mp4", "Icare.txt"] and not r["success"] and "80 Mo" in r["error"]


def test_la_legende_proposee_ne_s_ecrit_pas_toute_seule(client, racine, film, modele):
    modele.reponse = {"titre": "Icare", "legende": "Il tombe.", "mots_cles": ["mythe"]}
    r = client.post("/studio/publication/propose", json={"projet": "Film"}).json()
    assert r["success"] and r["titre"] == "Icare" and "Icare tombe." in modele.recu[0][1]["content"]
    assert not [f for f in os.listdir(racine / "Projets/Film/exports")]


# ── D8 : décliner sans refaire un plan ───────────────────────────────────


@besoin_ffmpeg
def test_un_plan_couche_devient_debout_autour_de_ce_qui_bouge(client, racine):
    f = str(racine / "Projets/Film/agrandis/duel.mp4")
    # Un fond uni, et un carré détaillé qui bouge à droite : le cadre debout doit aller le chercher.
    _ff("-f", "lavfi", "-i", "color=c=0x404040:s=640x360:r=24:d=2", "-f", "lavfi", "-i", "testsrc2=s=120x120:r=24:d=2", "-f", "lavfi", "-i", "sine=440:d=2",
        "-filter_complex", "[0:v][1:v]overlay=x=470:y=120+20*sin(6*t)[v]", "-map", "[v]", "-map", "2:a", "-pix_fmt", "yuv420p", f)
    plan = client.post("/studio/decline/study", json={"plans": [f], "format": "9:16"}).json()["plans"][0]
    assert plan["position"] > 0.7 and plan["sens"] == "horizontal" and plan["garde"] == pytest.approx(0.316, abs=0.01)
    avant = os.path.getmtime(f)
    r = client.post("/studio/decline/frame", json={"plans": [{"chemin": f, "position": plan["position"]}], "format": "9:16", "projet": "Film"}).json()
    assert r["success"], r
    from backend.studio.montage import _a_du_son, _taille

    copie = r["chemins"][0]
    assert _taille(copie) == (1080, 1920) and _a_du_son(copie) and abs(duree_s(copie) - 2) < 0.1
    assert copie.startswith(str(racine / "Projets/Film/montage")) and os.path.getmtime(f) == avant
    assert client.post("/studio/decline/study", json={"plans": [f], "format": "4:5"}).json()["success"] is False


def test_les_repliques_se_traduisent_une_pour_une(client, racine, modele):
    modele.reponse = {"lignes": ["He falls.", "The sea waits."]}
    r = client.post("/studio/decline/translate", json={"lignes": ["Il tombe.", "La mer attend."], "langue": "en"}).json()
    assert r["success"] and r["lignes"] == ["He falls.", "The sea waits."]
    modele.reponse = {"lignes": ["He falls."]}
    r = client.post("/studio/decline/translate", json={"lignes": ["Il tombe.", "La mer attend."], "langue": "en"}).json()
    assert not r["success"] and "1 lignes pour 2" in r["error"], "une ligne de moins décalerait toutes les suivantes"


def test_la_voix_soeur_joue_le_meme_role():
    connues = [{"id": f"drama/{n}", "langue": l} for n, l in (("chaine", "fr"), ("rupert", "en"), ("myrine", "fr"), ("myrine-en", "en"))]
    assert declinaison.voix_soeur("drama/myrine", "en", connues) == "drama/myrine-en"
    assert declinaison.voix_soeur("drama/chaine", "en", connues) == "drama/rupert"
    assert declinaison.voix_soeur("drama/myrine-en", "fr", connues) == "drama/myrine"
    assert declinaison.voix_soeur("drama/chaine", "de", connues) == ""


# ── D9 : la nuit en une phrase et une planche ────────────────────────────


@besoin_ffmpeg
def test_le_matin_dit_ce_qui_est_fini_ce_qui_a_echoue_et_montre_les_images(client, racine):
    f = _clip(racine, "chute.mp4", _SAIN)
    _recette("chute", "h3_brouillon", f)
    _recette("perdu", "h3_brouillon", str(racine / "disparu.mp4"))
    dossier = emplacements.travail("nuit")
    with open(os.path.join(dossier, "rapport.json"), "w", encoding="utf-8") as j:
        json.dump({"debut": time.time() - 60, "fin": time.time(), "plans": [
            {"identifiant": "envol", "gabarit": "h3_brouillon", "etat": "echoue", "raison": "carte pleine", "fin": time.time(),
             "parametres": {"prefixe": "Projets/Film/brouillons/envol"}},
            {"identifiant": "chute", "gabarit": "h3_brouillon", "etat": "echoue", "raison": "premier essai", "fin": time.time(), "parametres": {}}]}, j)
    r = client.get("/studio/morning").json()
    assert [x["identifiant"] for x in r["finis"]] == ["chute"] and r["finis"][0]["projet"] == "Film"
    assert [(x["identifiant"], x["raison"], x["projet"]) for x in r["echecs"]] == [("envol", "carte pleine", "Film")], "un plan relancé et réussi n'est plus un échec"
    assert "1 rendu fini (1 pour Film)" in r["texte"] and "envol, carte pleine" in r["texte"]
    assert os.path.isfile(client.get("/studio/morning/sheet").json()["planche"])
    assert client.get("/studio/morning", params={"projet": "Film"}).json()["finis"]
    assert client.get("/studio/morning", params={"depuis": time.time() + 10}).json()["texte"] == ""


def test_la_nuit_commence_a_vingt_heures():
    import datetime as dt

    matin = dt.datetime(2026, 12, 23, 8, 0).timestamp()
    assert dt.datetime.fromtimestamp(reveil.hier_soir(matin)) == dt.datetime(2026, 12, 22, 20, 0)
    soir = dt.datetime(2026, 12, 23, 22, 0).timestamp()
    assert dt.datetime.fromtimestamp(reveil.hier_soir(soir)) == dt.datetime(2026, 12, 23, 20, 0)


def test_extraire_json_saute_ce_qui_n_en_est_pas():
    assert conversation.extraire_json("{pas du json} puis {\"a\": 1}") == {"a": 1}
    assert conversation.extraire_json("rien") is None


# ── D6 : un rush et un rendu portent le nom de leur plan et de leur projet ──


def test_rushes_et_file_disent_le_plan_et_le_projet(client, racine, film, monkeypatch):
    from backend.studio import routes

    t = tableau.lire("Film")
    t["blocs"][0]["rendus"] = ["Promethee_agrandi_m16"]
    tableau.ecrire("Film", t, t["revision"])
    f = next(x for x in client.get("/studio/outputs", params={"projet": "Film"}).json()["fichiers"] if x["chemin"].endswith("chute.mp4"))
    assert f["plan"] == "La chute"
    journal = str(racine / "rapport.json")
    monkeypatch.setattr(routes, "JOURNAL_NUIT", journal)
    with open(journal, "w", encoding="utf-8") as j:
        json.dump({"debut": 1, "fin": 2, "plans": [
            {"identifiant": "Promethee_agrandi_m16", "etat": "rendu", "parametres": {"prefixe": "Projets/Film/cles/x"}, "fichiers": []},
            {"identifiant": "ailleurs", "etat": "rendu", "parametres": {}, "fichiers": [str(racine / "Projets/Bleach/brouillons/a.mp4")]},
            {"identifiant": "seul", "etat": "rendu", "parametres": {"prefixe": "Studio-sans-projet/cles/x"}, "fichiers": []}]}, j)
    situations = client.get("/studio/night").json()["situations"]
    assert situations == {"Promethee_agrandi_m16": {"projet": "Film", "plan": "La chute"}, "ailleurs": {"projet": "Bleach", "plan": ""},
                          "seul": {"projet": "", "plan": ""}}


# ── Deux films, un même nom de rendu (2026-12-30) ────────────────────────


def _deux_films(racine):
    chez_bleach = _poser(racine, "Projets/Bleach/brouillons/Plan_2_Video_00001.mp4")
    chez_film = _poser(racine, "Projets/Film/brouillons/Plan_2_Video_00001.mp4")
    return chez_bleach, chez_film


def test_un_film_ne_montre_pas_la_video_du_plan_2_d_un_autre(racine, film):
    """Le Plan 2 de « test » affichait la vidéo du Plan 2 de Bleach : les deux rendus s'appelaient « Plan_2_Video »."""
    chez_bleach, chez_film = _deux_films(racine)
    _recette("Plan_2_Video", "h3_brouillon", chez_bleach)
    t = tableau.lire("Film")
    t["blocs"].append({**_bloc("bloc_3", "plan_2", "video", "h3_brouillon"), "rendus": ["Plan_2_Video"]})
    assert tableau.ecrire("Film", t, t["revision"])["success"]
    en_cours = tableau.lire("Film")["blocs"][-1]
    assert (en_cours["fichiers"], en_cours["choisi"]) == ([], ""), "son rendu à lui n'est pas fini"
    _recette("Plan_2_Video", "h3_brouillon", chez_film)
    _recette("Plan_2_Video", "h3_brouillon", chez_bleach)   # l'autre film rendu après : le plus récent ne l'emporte plus
    fini = tableau.lire("Film")["blocs"][-1]
    assert (fini["fichiers"], fini["choisi"]) == ([chez_film], chez_film)


def test_une_video_etrangere_deja_enregistree_s_en_va(racine, film):
    chez_bleach, chez_film = _deux_films(racine)
    _recette("Plan_2_Video", "h3_brouillon", chez_bleach)
    _recette("Plan_2_Video", "h3_brouillon", chez_film)
    t = tableau.lire("Film")
    t["blocs"].append({**_bloc("bloc_3", "plan_2", "video", "h3_brouillon", "", [chez_film, chez_bleach]), "rendus": ["Plan_2_Video"]})
    assert tableau.ecrire("Film", t, t["revision"])["success"]
    b = tableau.lire("Film")["blocs"][-1]
    assert (b["fichiers"], b["choisi"]) == ([chez_film], chez_film)


def test_un_rush_pris_expres_dans_un_autre_film_reste(racine, film):
    chez_bleach, _ = _deux_films(racine)
    _recette("Plan_2_Video", "h3_brouillon", chez_bleach)
    t = tableau.lire("Film")
    t["blocs"].append({**_bloc("bloc_3", "plan_2", "video", "h3_brouillon", "", [chez_bleach]), "rendus": ["Plan_2_Video"]})
    assert tableau.ecrire("Film", t, t["revision"])["success"]
    assert tableau.lire("Film")["blocs"][-1]["choisi"] == chez_bleach


def test_une_planche_de_personnage_n_est_pas_un_plan_du_film(client, film, modele):
    """« Crée-moi un plan de personnage » ouvrait un plan du film : l'assistant n'avait que cette action-là."""
    modele.reponse = {"reponse": "Voici sa fiche.", "actions": [
        {"type": "fiche", "genre": "personnage", "nom": "Vaina", "consigne": "A young Polynesian woman, three views."}]}
    a = client.post("/studio/chat/Film", json={"texte": "crée-moi un plan de personnage"}).json()["messages"][-1]["actions"][0]
    assert (a["type"], a["genre"], a["nom"], a["titre"]) == ("fiche", "personnage", "Vaina", "Nouveau personnage « Vaina »")
    assert "jamais dans les plans du film" in modele.recu[0][0]["content"]


@pytest.mark.parametrize("brut,raison", [({"genre": "robot", "nom": "R"}, "fiche inconnue"), ({"genre": "decor", "nom": ""}, "sans nom")])
def test_une_fiche_mal_dite_est_refusee(film, brut, raison):
    with pytest.raises(conversation.ConversationImpossible, match=raison):
        conversation._action(tableau.lire("Film"), {"type": "fiche", **brut})
