"""La Factory voit ce qu'elle construit et connaît ses outils — sans modèle ni navigateur.

Incident du 2026-10-22 : le même modèle (Qwen3.8-27B Q3) rend un site de présentation nettement
plus abouti dans le chat que par la Factory. Le chat regardait ses images, ouvrait la page et se
corrigeait ; le spécifieur de la Factory écrivait « Vision is blocked… j'infère depuis les noms de
fichiers », le constructeur ne recevait que « Fondations : charte visuelle » et la revue d'interface
rendait un verdict sans ouvrir la page. Sur 114 sessions de test, les outils de Hermes OS (mémoire du
projet, tests, dépendances) n'étaient presque jamais appelés : différés, l'agent ne les connaissait pas.
"""
from __future__ import annotations

import asyncio
import textwrap
from pathlib import Path

import pytest

from backend.factory import consignes, vision
from backend.factory.orchestrateur import DemandeRole, Orchestrateur, ResultatRole
from backend.factory.roles import registre
from backend.factory.store import StoreFactory
from backend.memory.db import init_db, make_engine, make_session_factory
from backend.tests.test_software_factory import (CHANGES, PASS, PLAN, SPEC, VERIF_OK, FauxExecuteur)


@pytest.fixture
def store(tmp_path):
    moteur = make_engine(str(tmp_path / "factory.db"))
    init_db(moteur)
    return StoreFactory(make_session_factory(moteur))


def _travail(store, ws, titre="Crée un site de présentation", demande="Crée un site vitrine premium"):
    return store.creer(titre=titre, demande=demande, projet_id="p1", workspace=str(ws),
                       criteres=[], contraintes=[], max_reprises=2, proprietaire="moi")


# ── outils par rôle ──────────────────────────────────────────────────


def test_chaque_role_connait_des_outils_qui_existent_vraiment():
    """Une consigne qui cite un outil inexistant fait perdre un tour d'agent à le chercher."""
    from backend.mcp_server import server

    for rid, role in registre().roles.items():
        if role.declenchement == "jarvis":
            continue  # hors du parcours d'un travail : `read_file` et `search_files` suffisent, et sont natifs
        assert role.outils, f"{rid} n'a aucun outil de Hermes OS : l'agent ne les découvrira pas seul"
        for nom in role.outils:
            assert callable(getattr(server, nom, None)), f"{rid} : l'outil {nom} n'existe pas dans le serveur MCP"
        texte = consignes.consigne(rid)
        assert all(f"mcp__hermes_ollama__{o}" in texte for o in role.outils)
        assert "tool_describe" in texte


def test_aucun_role_en_lecture_ne_recoit_un_outil_d_ecriture():
    from backend.factory.roles import OUTILS_D_ECRITURE

    interdits = {x.removeprefix("mcp__hermes_ollama__") for x in OUTILS_D_ECRITURE}
    for rid, role in registre().roles.items():
        if not role.ecrit:
            assert not interdits & set(role.outils), f"{rid} : outil d'écriture proposé à un rôle en lecture"


# ── travail visuel ───────────────────────────────────────────────────


def test_un_site_est_un_travail_visuel_et_un_correctif_ne_l_est_pas():
    assert consignes.est_visuel("Crée un site internet de présentation de Hermes OS Omarchy, premium.")
    assert consignes.est_visuel("", "refais l'interface du tableau de bord")
    assert not consignes.est_visuel("Ajouter une fonction", "Ajoute add(a, b)")
    assert consignes.est_page_unique("un site vitrine")
    assert not consignes.est_page_unique("refais l'interface")


def test_le_constructeur_d_un_travail_visuel_doit_charger_claude_design(bibliotheque_des_roles):
    visuel = consignes.consigne("FACTORY_BUILDER", visuel=True)
    assert "claude-design" in visuel and "obligatoires ici" in visuel and "aucune n'est obligatoire" not in visuel
    assert "obligatoires ici" not in consignes.consigne("FACTORY_BUILDER")
    assert "Rendu" in consignes.consigne("UI_REVIEW", visuel=True)
    assert "se juge à l'œil" in consignes.consigne("SPEC_WRITER", visuel=True)
    assert "se juge à l'œil" not in consignes.consigne("CODE_REVIEW", visuel=True)


# ── yeux : images du workspace ───────────────────────────────────────


def _png(chemin: Path, taille=64):
    chemin.parent.mkdir(parents=True, exist_ok=True)
    chemin.write_bytes(b"\x89PNG\r\n\x1a\n" + b"0" * taille)


def test_les_images_du_workspace_sont_trouvees_sans_les_dossiers_de_travail(tmp_path):
    _png(tmp_path / "images" / "chat.png")
    _png(tmp_path / ".hermes" / "rendu" / "x.png")
    _png(tmp_path / "node_modules" / "m" / "y.png")
    (tmp_path / "notes.txt").write_text("x")
    assert [p.name for p in vision.images_du_workspace(tmp_path)] == ["chat.png"]


def test_les_descriptions_d_images_ne_sont_faites_qu_une_fois(tmp_path):
    _png(tmp_path / "images" / "chat.png")
    appels = []

    async def faux(chemin, prompt, contexte):
        appels.append(chemin.name)
        return "Une conversation sombre", "vl-faux"

    premier = asyncio.run(vision.decrire_images(tmp_path, "site", decrire=faux))
    second = asyncio.run(vision.decrire_images(tmp_path, "site", decrire=faux))
    assert appels == ["chat.png"], "la description est refaite à chaque rôle : un modèle de vision chargé pour rien"
    assert "Une conversation sombre" in premier and premier == second


def test_une_description_manquee_est_dite_jamais_inventee(tmp_path):
    _png(tmp_path / "images" / "a.png")

    async def panne(chemin, prompt, contexte):
        return "", "Hermes Eyes indisponible (BailRefuse)"

    texte = asyncio.run(vision.decrire_images(tmp_path, "site", decrire=panne))
    assert "Pas de description : Hermes Eyes indisponible" in texte


def test_pas_d_image_pas_de_segment(tmp_path):
    assert asyncio.run(vision.decrire_images(tmp_path, "x")) == ""


# ── yeux : rendu du site ─────────────────────────────────────────────


def test_le_rendu_est_photographie_puis_decrit_vue_par_vue(tmp_path):
    cap = tmp_path / ".hermes" / "rendu" / "index-bureau-1.png"
    _png(cap)
    vus = []

    def capturer(racine, touches):
        return {"ran": True, "captures": [{"fichier": cap, "page": "index.html", "vue": "bureau", "largeur": 1440,
                                           "hauteur": 900, "y": 0, "page_hauteur": 3000}]}

    async def decrire(chemin, prompt, contexte):
        vus.append(prompt)
        return "Hero sombre, titre « La machine décide. »", "vl"

    res = asyncio.run(vision.decrire_rendu(tmp_path, ["index.html"], "site", capturer=capturer, decrire=decrire))
    assert res["ran"] and "La machine décide" in res["texte"] and "bureau 1440 px" in vus[0]
    assert res["captures"] == [{"fichier": ".hermes/rendu/index-bureau-1.png", "vue": "bureau", "decrite": True}]


def test_sans_chromium_le_rendu_le_dit_au_lieu_de_laisser_juger_a_l_aveugle(tmp_path):
    res = asyncio.run(vision.decrire_rendu(tmp_path, ["index.html"], "x",
                                           capturer=lambda r, t: {"ran": False, "reason": "pas de Chromium"}))
    assert not res["ran"] and "Ne juge pas ce que tu n'as pas vu" in res["texte"]
    rien = asyncio.run(vision.decrire_rendu(tmp_path, [], "x", capturer=lambda r, t: None))
    assert rien["texte"] == ""


# ── perception : où est le bandeau ───────────────────────────────────
# Incident nommé : le site Aube de Tiel-Coder (2026-10-31) est sorti `COMPLETED` avec un bandeau fixe `inset: 0 auto 0 0`
# (colonne pleine hauteur qui floute la page). Et, le 2026-11-01, WeVisOne placé en rapporteur de la revue d'interface
# répondait une phrase sans verdict (`verdict_invalide`) : il mesure, il ne juge pas.


def _capture(tmp_path, vue="bureau", y=0):
    f = tmp_path / ".hermes" / "rendu" / f"index-{vue}-{y}.png"
    _png(f)
    return {"fichier": f, "page": "index.html", "vue": vue, "largeur": 1440, "hauteur": 900, "y": y, "page_hauteur": 3000}


def test_une_boite_lisible_est_ramenee_a_des_fractions():
    assert vision.lire_boite("[0, 0, 1000, 80]") == (0.0, 0.0, 1.0, 0.08)
    assert vision.lire_boite("none") is None and vision.lire_boite("[0, 0, 5000, 80]") is None
    assert vision.lire_boite("[500, 0, 100, 80]") is None


def test_un_bandeau_pleine_hauteur_est_signale_comme_fait_chiffre(tmp_path):
    async def colonne(chemin, prompt, contexte):
        assert "navigation bar" in prompt
        return "[0, 0, 300, 1000]", "wevisone-vl-4b"

    texte = asyncio.run(vision.percevoir_rendu(tmp_path, [_capture(tmp_path)], percevoir=colonne))
    assert "30% de la largeur et 100% de la hauteur" in texte and "ce n'est pas une barre" in texte


def test_une_vraie_barre_n_est_pas_signalee(tmp_path):
    async def barre(chemin, prompt, contexte):
        return "[0, 0, 1000, 80]", "wevisone-vl-4b"

    texte = asyncio.run(vision.percevoir_rendu(tmp_path, [_capture(tmp_path)], percevoir=barre))
    assert "100% de la largeur et 8% de la hauteur" in texte and "ce n'est pas une barre" not in texte


def test_la_perception_manquee_est_dite_et_une_seule_capture_par_vue_est_interrogee(tmp_path):
    appels = []

    async def muette(chemin, prompt, contexte):
        appels.append(chemin)
        return "", "le modèle ne répond pas"

    captures = [_capture(tmp_path, "bureau", 0), _capture(tmp_path, "bureau", 900), _capture(tmp_path, "mobile", 0)]
    texte = asyncio.run(vision.percevoir_rendu(tmp_path, captures, percevoir=muette))
    assert len(appels) == 2 and texte.count("perception indisponible (le modèle ne répond pas)") == 2


def test_le_rendu_ne_perçoit_qu_en_production_ou_sur_demande(tmp_path):
    cap = _capture(tmp_path)

    def capturer(racine, touches):
        return {"ran": True, "captures": [cap]}

    async def decrire(chemin, prompt, contexte):
        return "Hero sombre", "vl"

    async def percevoir(chemin, prompt, contexte):
        return "[0, 0, 300, 1000]", "wevisone-vl-4b"

    sans = asyncio.run(vision.decrire_rendu(tmp_path, ["index.html"], "x", capturer=capturer, decrire=decrire))
    avec = asyncio.run(vision.decrire_rendu(tmp_path, ["index.html"], "x", capturer=capturer, decrire=decrire,
                                            percevoir=percevoir))
    assert "Perception" not in sans["texte"] and "ce n'est pas une barre" in avec["texte"]


def test_une_perception_qui_plante_ne_prive_pas_la_revue_de_ses_captures(tmp_path):
    cap = _capture(tmp_path)

    async def decrire(chemin, prompt, contexte):
        return "Hero sombre", "vl"

    async def casse(chemin, prompt, contexte):
        raise RuntimeError("bail refusé")

    res = asyncio.run(vision.decrire_rendu(tmp_path, ["index.html"], "x",
                                           capturer=lambda r, t: {"ran": True, "captures": [cap]}, decrire=decrire,
                                           percevoir=casse))
    assert res["ran"] and "Hero sombre" in res["texte"]


def test_les_mesures_du_navigateur_disent_le_bandeau_envahissant():
    texte = vision.formater_mesures([{"page": "index.html", "vue": "bureau", "largeur": 1440, "h1": 1, "langue": "fr",
                                      "viewport": True, "bandeaux_envahissants": [
                                          {"balise": "header", "largeur": 709, "hauteur": 900, "fenetre": 900}]}])
    assert "bandeau fixe `header` de 709×900 px sur une fenêtre de 900 px de haut" in texte


# ── orchestrateur ────────────────────────────────────────────────────


def _orch(store, ex, **kw):
    return Orchestrateur(store, ex, checkpoint=lambda w, t: "cp1", **kw)


async def _images(ws, demande):
    return "### `images/chat.png`\nDescription : une conversation"


async def _rendu(ws, chemins, demande):
    return {"texte": "### bureau 1440 px\nHero très sombre, texte coupé à droite", "captures": []}


def _ex_visuel():
    ex = FauxExecuteur({"SPEC_WRITER": [SPEC.replace("- add(2, 3) == 5 — vérifié par : pytest",
                                                     "- la page s'affiche — vérifié par : rendu")]})
    ex.verification = {**VERIF_OK, "created": ["index.html"]}
    return ex


def test_une_page_se_construit_d_un_seul_tenant_avec_la_demande_d_origine(store, tmp_path):
    """Essai 11 : le constructeur recevait « Fondations : charte visuelle et structure HTML » avant tout contenu."""
    t = _travail(store, tmp_path)
    ex = _ex_visuel()
    asyncio.run(_orch(store, ex, images=_images, rendu=_rendu).derouler(t["id"]))
    assert "MISSION_PLANNING" not in ex.roles()
    construction = next(a for a in ex.appels if a.role.id == "FACTORY_BUILDER")
    assert [x["objectif"] for x in construction.taches] == ["Crée un site vitrine premium"]
    assert "Crée un site vitrine premium" in construction.prompt  # la demande, mot pour mot, segment « demande »


def test_le_specifieur_et_le_constructeur_recoivent_la_description_des_images(store, tmp_path):
    t = _travail(store, tmp_path)
    ex = _ex_visuel()
    asyncio.run(_orch(store, ex, images=_images, rendu=_rendu).derouler(t["id"]))
    for rid in ("SPEC_WRITER", "FACTORY_BUILDER"):
        prompt = next(a for a in ex.appels if a.role.id == rid).prompt
        assert "Description : une conversation" in prompt, f"{rid} écrit sans voir les images"


def test_la_revue_d_interface_recoit_le_rendu_photographie_et_pas_les_autres_revues_de_code(store, tmp_path):
    t = _travail(store, tmp_path)
    ex = _ex_visuel()
    asyncio.run(_orch(store, ex, images=_images, rendu=_rendu).derouler(t["id"]))
    ui = next(a for a in ex.appels if a.role.id == "UI_REVIEW")
    assert "texte coupé à droite" in ui.prompt, "la revue d'interface juge sans avoir vu la page"
    code = next(a for a in ex.appels if a.role.id == "CODE_REVIEW")
    assert "texte coupé à droite" not in code.prompt
    assert store.lire(t["id"])["changements"]["rendu"]["texte"].startswith("### bureau")


def test_un_travail_sans_visuel_ne_declenche_ni_photographie_ni_decoupage_force(store, tmp_path):
    appels = []

    async def rendu(ws, chemins, demande):
        appels.append(chemins)
        return {"texte": "x", "captures": []}

    t = _travail(store, tmp_path, titre="Ajouter une fonction", demande="Ajoute add(a, b)")
    ex = FauxExecuteur()
    asyncio.run(_orch(store, ex, rendu=rendu).derouler(t["id"]))
    assert appels == [] and "MISSION_PLANNING" in ex.roles()


def test_m11_eyes_muet_n_est_pas_redemande_pour_chaque_image(tmp_path):
    """m11 du 2026-11-13 : sur une instance de Saluki dégénérée, les 12 images ont expiré l'une après l'autre, 240 s
    chacune, avant la première revue. Après un silence, les suivantes ne sont pas demandées, et rien n'est mis en cache."""
    for n in ("a", "b", "c"):
        _png(tmp_path / "images" / f"{n}.png")
    appels = []

    async def muet(chemin, prompt, contexte):
        appels.append(chemin.name)
        return "", "Hermes Eyes n'a pas répondu en 240 s"

    texte = asyncio.run(vision.decrire_images(tmp_path, "site", decrire=muet))
    assert appels == ["a.png"]
    assert texte.count("non demandée") == 2

    async def revenu(chemin, prompt, contexte):
        appels.append(chemin.name)
        return f"image {chemin.stem}", "vl"

    asyncio.run(vision.decrire_images(tmp_path, "site", decrire=revenu))
    assert appels == ["a.png", "a.png", "b.png", "c.png"]
