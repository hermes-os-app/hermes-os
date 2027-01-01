"""Onglet Personnalisation : un réglage vaut pour l'usage réel (2026-10-14).

Deux défauts empêchaient qu'un réglage de l'onglet atteigne l'assistant,
les missions et l'autonome :

* la fenêtre de contexte posée par l'opérateur cédait devant le `num_ctx`
  de l'appelant — et tous les chemins réels en passent un (le broker celui
  du rôle, le client llama.cpp son défaut, `servir()` celui du bail) : elle
  ne s'appliquait qu'aux benchmarks ;
* une réassignation de rôle posée dans le seul `ModelRouter` aurait laissé
  plus de vingt lecteurs directs de `["roles"]`, et les routeurs construits
  au démarrage, sur l'ancien modèle.
"""
from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.core.config import _ConfigModeles
from backend.runtime import role_overrides
from backend.runtime.llamacpp_overrides import get_override_store
from backend.runtime.role_overrides import compatibilite, get_role_override_store

GEN, CODE, HERETIC, VL, RERANK = (
    "ornith-mtp", "qwen27-iq3", "heretic-9b", "qwen-vl", "reranker-06")


def _catalogue(gguf_dir: str) -> dict:
    def entree(**champs):
        return {"gguf": "m.gguf", "gguf_dir": gguf_dir, "ctk": "f16", "ctv": "f16", **champs}

    return {
        "roles": {
            "standard": {"model": GEN, "tier": "standard", "vram_gb": 14.21, "num_ctx": 196608},
            "code": {"model": CODE, "tier": "quality", "vram_gb": 14.16, "num_ctx": 65536,
                     "reasoning_effort": "medium", "reasoning_budget_tokens": 1800},
            "vision": {"model": VL, "tier": "quality", "vram_gb": 13.41, "num_ctx": 131072},
            "reranker": {"model": RERANK, "tier": "turbo", "vram_gb": 2.45, "num_ctx": 4096},
            "embedding": {"model": "embed-4b", "tier": "turbo", "vram_gb": 0.0,
                          "resident_service": True, "num_ctx": 4096},
        },
        "routing": {"conversation": ["standard"], "code_generation": ["code"]},
        "llamacpp": {
            GEN: entree(context=196608, context_max=196608, context_native=262144,
                        vram_gb=14.21, thinking_control="switch"),
            CODE: entree(context=65536, context_max=65536, context_native=262144,
                         vram_gb=14.16, thinking_control="model",
                         reasoning_efforts=["low", "medium"]),
            HERETIC: entree(context=131072, context_max=131072, context_native=262144,
                            vram_gb=12.54, thinking_control="switch"),
            VL: entree(context=131072, context_max=131072, vram_gb=13.41, mmproj="mmproj.gguf",
                       thinking_control="switch"),
            RERANK: entree(context=4096, context_max=4096, vram_gb=2.45,
                           extra_args=["--reranking"], thinking_control="none"),
            "retire": {"available": False, "reason": "GGUF absent"},
        },
    }


@pytest.fixture
def config(monkeypatch, tmp_path):
    (tmp_path / "m.gguf").write_bytes(b"")
    (tmp_path / "mmproj.gguf").write_bytes(b"")
    cfg = _ConfigModeles(_catalogue(str(tmp_path)))
    for cible in ("backend.core.config.load_models_config",
                  "backend.runtime.llamacpp_catalog.load_models_config",
                  "backend.api.routes.system.load_models_config"):
        monkeypatch.setattr(cible, lambda: cfg)
    return cfg


# ── Rôles ────────────────────────────────────────────────────────────────


def test_un_role_reassigne_vaut_tout_de_suite_pour_un_routeur_construit_au_demarrage(config):
    """Le planificateur de missions et le registre d'agents gardent le
    routeur créé au démarrage : figé, il aurait servi l'ancien modèle
    jusqu'au redémarrage suivant."""
    from backend.core.router import ModelRouter

    routeur = ModelRouter(config)
    assert routeur.model_for_role("standard") == GEN

    get_role_override_store().set("standard", HERETIC)

    assert routeur.model_for_role("standard") == HERETIC
    assert config["roles"]["standard"]["model"] == HERETIC  # lecteurs directs


def test_retablir_un_role_rend_le_modele_du_catalogue_sans_redemarrage(config):
    from backend.core.router import ModelRouter

    routeur = ModelRouter(config)
    get_role_override_store().set("standard", HERETIC)
    get_role_override_store().clear("standard")

    assert routeur.model_for_role("standard") == GEN


def test_un_role_reassigne_prend_la_vram_et_la_fenetre_du_nouveau_modele(config):
    """La VRAM de l'ancien modèle fausserait l'admission ; sa fenêtre
    (196608) dépasserait le plafond du nouveau (131072)."""
    get_role_override_store().set("standard", HERETIC)

    role = config["roles"]["standard"]
    assert role["vram_gb"] == 12.54
    assert role["num_ctx"] == 131072
    assert role["tier"] == "standard"


def test_un_effort_que_le_nouveau_gabarit_n_accepte_pas_est_retire(config):
    """Qwen3.8-27B IQ3 répond HTTP 500 à un effort hors de son gabarit :
    le rôle `code` (`medium`) ne doit pas l'envoyer à un modèle qui n'en
    déclare aucun."""
    get_role_override_store().set("code", HERETIC)

    role = config["roles"]["code"]
    assert "reasoning_effort" not in role
    assert role["reasoning_budget_tokens"] == 1800  # gabarit switch : il raisonne


def test_un_override_vers_un_modele_indisponible_est_ignore(config):
    get_role_override_store().set("standard", "retire")

    assert config["roles"]["standard"]["model"] == GEN


@pytest.mark.parametrize("role,tag,refuse", [
    ("reranker", GEN, True),
    ("reranker", RERANK, False),
    ("vision", HERETIC, True),
    ("vision", VL, False),
    ("standard", RERANK, True),
    ("embedding", HERETIC, True),
    ("standard", HERETIC, False),
])
def test_un_role_specialise_n_accepte_que_des_modeles_compatibles(config, role, tag, refuse):
    spec = dict.__getitem__(config, "roles")[role]
    entree = dict.__getitem__(config, "llamacpp")[tag]

    assert (compatibilite(role, spec, tag, entree) is not None) is refuse


def test_un_override_incompatible_pose_a_la_main_est_ignore(config):
    """Un fichier d'overrides édité à la main ne doit pas router la vision
    vers un modèle sans projection d'image."""
    get_role_override_store().set("vision", HERETIC)

    assert config["roles"]["vision"]["model"] == VL


# ── Fenêtre de contexte ──────────────────────────────────────────────────


def test_la_fenetre_posee_par_l_operateur_l_emporte_sur_celle_de_l_appelant(config):
    """Le broker passe la fenêtre du rôle, le client llama.cpp son défaut,
    `servir()` celle du bail : avec l'ancienne priorité, l'override ne
    servait que les benchmarks."""
    from backend.runtime.llamacpp_catalog import resolve_profile

    get_override_store().set(HERETIC, num_ctx=40960)

    assert resolve_profile(HERETIC, 131072).context == 40960
    assert resolve_profile(HERETIC, 8192).context == 40960


def test_la_fenetre_posee_est_bornee_au_natif_pas_au_plafond_mesure(config):
    """Un KV quantifié peut tenir au-delà du plafond mesuré sous f16."""
    from backend.runtime.llamacpp_catalog import resolve_profile

    get_override_store().set(HERETIC, num_ctx=200000, ctk="q4_0", ctv="q4_0")
    assert resolve_profile(HERETIC, 65536).context == 200000

    get_override_store().set(HERETIC, num_ctx=999999)
    assert resolve_profile(HERETIC, None).context == 262144


def test_un_natif_sous_le_plafond_mesure_ne_rogne_pas_la_fenetre_servie(config):
    """lfm2.5-8b : 128000 dans le GGUF, 131072 servis depuis le sweep."""
    from backend.runtime.llamacpp_catalog import context_native_ceiling, resolve_profile

    dict.__getitem__(config, "llamacpp")[HERETIC]["context_native"] = 128000
    get_override_store().set(HERETIC, num_ctx=131072)

    assert context_native_ceiling(HERETIC) == 131072
    assert resolve_profile(HERETIC, None).context == 131072


def test_sans_fenetre_posee_l_appelant_reste_borne_au_plafond_mesure(config):
    from backend.runtime.llamacpp_catalog import resolve_profile

    assert resolve_profile(HERETIC, 200000).context == 131072


def test_le_plafond_et_le_contexte_d_agent_disent_la_fenetre_servie(config):
    """Un routeur qui croirait à plus que ce que `resolve_profile` servira
    enverrait une requête que le profil ne peut pas tenir."""
    from backend.runtime.llamacpp_catalog import agent_context, context_ceiling

    get_override_store().set(HERETIC, num_ctx=40960)

    assert context_ceiling(HERETIC) == 40960
    assert agent_context(HERETIC) == 40960


def test_le_routeur_voit_une_fenetre_reduite_par_l_operateur(config):
    from backend.core.router import ModelRouter

    routeur = ModelRouter(config)
    assert routeur._window("standard") == 196608

    get_override_store().set(GEN, num_ctx=32768)

    assert routeur._window("standard") == 32768


def test_la_configuration_servie_rapporte_les_reglages_de_l_operateur(config, monkeypatch):
    """Le journal des décisions et le routeur adaptatif lisaient le seul
    catalogue : une configuration qui n'était plus celle servie."""
    from backend.model_intelligence import served_config

    monkeypatch.setattr("backend.connectors.inference_client.resolved_backend_for",
                        lambda settings, tag: "llamacpp")
    get_override_store().set(HERETIC, num_ctx=200000, ctk="q4_0", ctv="q8_0")

    conf = served_config.served_configuration(HERETIC)

    assert conf["kv_cache"] == "q4_0/q8_0"
    assert conf["supported_context"] == 200000
    assert conf["served_context"] == 200000


# ── Routes ───────────────────────────────────────────────────────────────


@pytest.fixture
def client(config, monkeypatch):
    from backend.api.routes import system as system_routes

    async def _pas_de_rechargement(tag):
        return {"tag": tag, "status": "en_attente", "reload_triggered": False, "reloaded": False}

    monkeypatch.setattr(system_routes, "_appliquer_override_et_recharger", _pas_de_rechargement)
    app = FastAPI()
    app.include_router(system_routes.router)
    return TestClient(app)


def test_la_liste_des_roles_ne_propose_que_des_candidats_compatibles(client):
    roles = {r["role"]: r for r in client.get("/system/roles").json()["roles"]}

    assert roles["reranker"]["candidats"] == [RERANK]
    assert roles["vision"]["candidats"] == [VL]
    assert RERANK not in roles["standard"]["candidats"]
    assert roles["embedding"]["reassignable"] is False


def test_reassigner_puis_retablir_un_role_par_la_route(client, config):
    r = client.post("/system/roles/standard", json={"model": HERETIC})
    assert r.status_code == 200
    vue = {x["role"]: x for x in client.get("/system/roles").json()["roles"]}["standard"]
    assert (vue["model"], vue["model_defaut"], vue["override"]) == (HERETIC, GEN, True)

    assert client.delete("/system/roles/standard").json()["efface"] is True
    assert config["roles"]["standard"]["model"] == GEN


def test_revenir_au_modele_du_catalogue_retire_l_override(client):
    client.post("/system/roles/standard", json={"model": HERETIC})
    client.post("/system/roles/standard", json={"model": GEN})

    assert get_role_override_store().all() == {}


def test_une_reassignation_incompatible_est_refusee_par_la_route(client):
    assert client.post("/system/roles/vision", json={"model": HERETIC}).status_code == 422
    assert client.post("/system/roles/embedding", json={"model": HERETIC}).status_code == 422
    assert client.post("/system/roles/standard", json={"model": "retire"}).status_code == 404
    assert client.post("/system/roles/inconnu", json={"model": HERETIC}).status_code == 404
    assert get_role_override_store().all() == {}


def test_la_route_de_contexte_accepte_au_dela_du_mesure_jusqu_au_natif(client):
    assert client.post(f"/system/model-runtime/context-override/{HERETIC}",
                       json={"num_ctx": 200000}).status_code == 200
    assert get_override_store().get(HERETIC).num_ctx == 200000

    r = client.post(f"/system/model-runtime/context-override/{HERETIC}",
                    json={"num_ctx": 300000})
    assert r.status_code == 422
    assert "natif" in r.json()["detail"]


def test_le_magasin_de_test_est_jetable():
    """Garde de l'isolation (conftest) : un rôle réassigné depuis l'interface
    de la machine ne doit jamais changer le routage d'un test."""
    assert role_overrides.get_role_override_store().all() == {}


def test_un_modele_sans_fichier_ou_a_usage_propre_n_est_pas_propose(client, config):
    """Le Qwen4 de Windows, sans fichier ici, et le lecteur de documents étaient proposés pour le code (2026-12-27)."""
    catalogue = dict.__getitem__(config, "llamacpp")
    catalogue["windows"] = {**catalogue[HERETIC], "gguf": "absent.gguf"}
    catalogue["documents"] = {**catalogue[VL], "reserve_a": ["ocr"]}
    catalogue["strata"] = {**catalogue[HERETIC], "images": True}

    roles = {r["role"]: r["candidats"] for r in client.get("/system/roles").json()["roles"]}

    assert not {"windows", "documents"} & set(roles["code"])
    assert set(roles["vision"]) == {VL, "strata"}, "Mistral et Heretic lisent les images sans projection à part"


def test_un_role_annonce_la_fenetre_que_son_modele_sert(config):
    """Qwen4, servi à 1 048 576 jetons, annonçait les 196 608 du rôle : le chat résumait trop tôt (2026-12-27)."""
    dict.__getitem__(config, "llamacpp")[HERETIC].update(context=1048576, context_max=1048576)
    get_role_override_store().set("standard", HERETIC)

    assert config["roles"]["standard"]["num_ctx"] == 1048576


def test_l_historique_garde_qui_servait_quoi(client):
    client.post("/system/roles/standard", json={"model": HERETIC})
    client.post("/system/roles/standard", json={"model": HERETIC})
    client.delete("/system/roles/standard")

    lignes = client.get("/system/roles").json()["historique"]
    assert [(x["role"], x["avant"], x["apres"]) for x in lignes] == [("standard", HERETIC, GEN), ("standard", GEN, HERETIC)]
    assert lignes[0]["le"] >= lignes[1]["le"] > 0


def test_un_historique_illisible_n_empeche_pas_de_changer_de_modele(client):
    get_role_override_store()._fichier_historique().write_text("{cassé", encoding="utf-8")
    assert client.post("/system/roles/standard", json={"model": HERETIC}).status_code == 200
    assert len(get_role_override_store().historique()) == 1
