"""KV cache overrides (ctk/ctv) — volet frontend, chantier llama.cpp
(2026-09-26).

`resolve_profile()` reste le seul endroit qui applique un override : c'est
donc lui, et lui seul, que `ModelLease` et `LlamaServerManager` consultent
déjà (llamacpp_client.py, model_runtime_broker.py) — un test qui prouve
qu'il l'applique correctement couvre la chaîne entière sans avoir à la
rejouer par-dessus une vraie carte ou un vrai processus.
"""
from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.runtime.llamacpp_overrides import (
    KV_CACHE_TYPES,
    LlamaCppOverrideStore,
    OverrideInvalideError,
)


# ═══ Le magasin, seul ═══════════════════════════════════════════════

def test_set_puis_get_rendent_l_override(tmp_path):
    store = LlamaCppOverrideStore(chemin=tmp_path / "overrides.json")
    store.set("qwen3.8-27b-iq3s-64k", ctk="q4_0", ctv="q8_0")

    override = store.get("qwen3.8-27b-iq3s-64k")

    assert (override.ctk, override.ctv) == ("q4_0", "q8_0")


def test_get_sur_un_tag_jamais_pose_rend_none(tmp_path):
    store = LlamaCppOverrideStore(chemin=tmp_path / "overrides.json")
    assert store.get("jamais-vu") is None


def test_set_ne_touche_que_le_champ_fourni(tmp_path):
    """Poser seulement `ctk` ne doit pas effacer un `ctv` déjà réglé."""
    store = LlamaCppOverrideStore(chemin=tmp_path / "overrides.json")
    store.set("m", ctk="q4_0", ctv="q8_0")

    store.set("m", ctk="f16")

    override = store.get("m")
    assert (override.ctk, override.ctv) == ("f16", "q8_0")


def test_une_valeur_hors_kv_cache_types_est_refusee(tmp_path):
    store = LlamaCppOverrideStore(chemin=tmp_path / "overrides.json")

    with pytest.raises(OverrideInvalideError):
        store.set("m", ctk="fp8_invente")

    assert store.get("m") is None, (
        "un override invalide a quand même été persisté")


def test_la_persistance_survit_a_une_nouvelle_instance(tmp_path):
    fichier = tmp_path / "overrides.json"
    LlamaCppOverrideStore(chemin=fichier).set("m", ctk="q4_0", ctv="f16")

    relu = LlamaCppOverrideStore(chemin=fichier)

    assert (relu.get("m").ctk, relu.get("m").ctv) == ("q4_0", "f16")


def test_clear_efface_l_override_et_la_persistance(tmp_path):
    fichier = tmp_path / "overrides.json"
    store = LlamaCppOverrideStore(chemin=fichier)
    store.set("m", ctk="q4_0")

    store.clear("m")

    assert store.get("m") is None
    assert LlamaCppOverrideStore(chemin=fichier).get("m") is None


# ═══ num_ctx / extra_args / label (onglet Personnalisation, 2026-10-09) ═══

def test_num_ctx_extra_args_et_label_se_posent_independamment(tmp_path):
    """Poser `num_ctx` ne doit pas effacer un `ctk` déjà réglé, et
    réciproquement — même garantie que ctk/ctv entre eux."""
    store = LlamaCppOverrideStore(chemin=tmp_path / "overrides.json")
    store.set("m", ctk="q4_0", num_ctx=32768, extra_args=("--foo",), label="Mon alias")

    store.set("m", ctv="q8_0")

    override = store.get("m")
    assert override.ctk == "q4_0" and override.ctv == "q8_0"
    assert override.num_ctx == 32768
    assert override.extra_args == ("--foo",)
    assert override.label == "Mon alias"


def test_num_ctx_sous_le_plancher_est_refuse(tmp_path):
    store = LlamaCppOverrideStore(chemin=tmp_path / "overrides.json")

    with pytest.raises(OverrideInvalideError):
        store.set("m", num_ctx=1024)


def test_clear_num_ctx_efface_seulement_ce_champ(tmp_path):
    store = LlamaCppOverrideStore(chemin=tmp_path / "overrides.json")
    store.set("m", ctk="q4_0", num_ctx=32768)

    store.set("m", clear_num_ctx=True)

    override = store.get("m")
    assert override.num_ctx is None and override.ctk == "q4_0"


def test_clear_extra_args_et_clear_label(tmp_path):
    store = LlamaCppOverrideStore(chemin=tmp_path / "overrides.json")
    store.set("m", extra_args=("--foo",), label="alias")

    store.set("m", clear_extra_args=True, clear_label=True)

    override = store.get("m")
    assert override.extra_args is None and override.label is None


def test_num_ctx_extra_args_et_label_survivent_a_une_nouvelle_instance(tmp_path):
    fichier = tmp_path / "overrides.json"
    LlamaCppOverrideStore(chemin=fichier).set(
        "m", num_ctx=32768, extra_args=("--foo", "bar"), label="alias")

    relu = LlamaCppOverrideStore(chemin=fichier).get("m")

    assert relu.num_ctx == 32768
    assert relu.extra_args == ("--foo", "bar")
    assert relu.label == "alias"


def test_un_fichier_illisible_ne_leve_pas(tmp_path):
    fichier = tmp_path / "overrides.json"
    fichier.write_text("{ pas du json valide", encoding="utf-8")

    store = LlamaCppOverrideStore(chemin=fichier)

    assert store.get("m") is None


# ═══ resolve_profile() applique l'override, et rien d'autre ═══════════

_CATALOGUE = {
    "roles": {},
    "routing": {},
    "llamacpp": {
        "qwen3.8-27b-iq3s-64k": {
            "gguf": "qwen38-27b.gguf", "gguf_dir": "/fake",
            "ctk": "f16", "ctv": "f16", "context": 65536,
        },
    },
}


@pytest.fixture(autouse=True)
def _catalogue_et_gguf(monkeypatch, tmp_path):
    gguf_dir = tmp_path / "gguf"
    gguf_dir.mkdir()
    (gguf_dir / "qwen38-27b.gguf").write_bytes(b"")
    catalogue = {
        **_CATALOGUE,
        "llamacpp": {
            "qwen3.8-27b-iq3s-64k": {**_CATALOGUE["llamacpp"]["qwen3.8-27b-iq3s-64k"],
                               "gguf_dir": str(gguf_dir)},
        },
    }
    # `llamacpp_catalog.py` does `from backend.core.config import
    # load_models_config` — a name bound at import time. Patching
    # `backend.core.config.load_models_config` only reaches `_catalog()`
    # if `llamacpp_catalog` is imported *after* this patch runs, which is
    # true in an isolated run but false once any other test/module has
    # already imported it (the normal case in the full suite). Patch the
    # name `_catalog()` actually reads, so this fixture doesn't depend on
    # import order.
    monkeypatch.setattr(
        "backend.runtime.llamacpp_catalog.load_models_config", lambda: catalogue)

    from backend.runtime.llamacpp_overrides import reset_override_store_for_tests

    monkeypatch.setattr(
        "backend.runtime.llamacpp_overrides.get_override_store",
        lambda: LlamaCppOverrideStore(chemin=tmp_path / "overrides.json"))
    yield
    reset_override_store_for_tests()


def test_sans_override_le_catalogue_benchmarke_sert_tel_quel():
    from backend.runtime.llamacpp_catalog import resolve_profile

    profile = resolve_profile("qwen3.8-27b-iq3s-64k", None)

    assert (profile.ctk, profile.ctv) == ("f16", "f16")


def test_un_override_pose_se_reflete_dans_le_profil_resolu():
    from backend.runtime.llamacpp_catalog import resolve_profile
    from backend.runtime.llamacpp_overrides import get_override_store

    get_override_store().set("qwen3.8-27b-iq3s-64k", ctk="q4_0", ctv="q8_0")

    profile = resolve_profile("qwen3.8-27b-iq3s-64k", None)

    assert (profile.ctk, profile.ctv) == ("q4_0", "q8_0")


def test_un_override_partiel_laisse_l_autre_champ_au_catalogue():
    from backend.runtime.llamacpp_catalog import resolve_profile
    from backend.runtime.llamacpp_overrides import get_override_store

    get_override_store().set("qwen3.8-27b-iq3s-64k", ctk="q4_0")

    profile = resolve_profile("qwen3.8-27b-iq3s-64k", None)

    assert (profile.ctk, profile.ctv) == ("q4_0", "f16")


def test_un_num_ctx_pose_sert_sans_argument_explicite():
    from backend.runtime.llamacpp_catalog import resolve_profile
    from backend.runtime.llamacpp_overrides import get_override_store

    get_override_store().set("qwen3.8-27b-iq3s-64k", num_ctx=32768)

    assert resolve_profile("qwen3.8-27b-iq3s-64k", None).context == 32768


def test_un_num_ctx_pose_prime_sur_celui_de_l_appelant():
    """CONTRAT REMPLACÉ le 2026-10-14 (`resolve_profile`, commentaire « La
    fenêtre posée par l'opérateur l'emporte »). Ce test affirmait l'inverse :
    qu'un `num_ctx` explicite l'emporte sur l'override. Or tous les chemins
    réels passent un `num_ctx` (le broker celui du rôle, le client son défaut,
    `servir()` celui du bail) : avec l'ancien ordre, l'override ne s'appliquait
    qu'aux benchmarks, jamais à l'assistant, aux missions ni à l'autonome."""
    from backend.runtime.llamacpp_catalog import resolve_profile
    from backend.runtime.llamacpp_overrides import get_override_store

    get_override_store().set("qwen3.8-27b-iq3s-64k", num_ctx=32768)

    assert resolve_profile("qwen3.8-27b-iq3s-64k", 16384).context == 32768


def test_un_num_ctx_pose_reste_borne_au_plafond_catalogue():
    from backend.runtime.llamacpp_catalog import resolve_profile
    from backend.runtime.llamacpp_overrides import get_override_store

    get_override_store().set("qwen3.8-27b-iq3s-64k", num_ctx=200_000)

    assert resolve_profile("qwen3.8-27b-iq3s-64k", None).context == 65536


def test_des_extra_args_poses_remplacent_ceux_du_catalogue():
    """L'échappatoire pour MTP et tout flag futur : le catalogue n'en
    déclare aucun pour ce tag, l'override en pose un."""
    from backend.runtime.llamacpp_catalog import resolve_profile
    from backend.runtime.llamacpp_overrides import get_override_store

    get_override_store().set(
        "qwen3.8-27b-iq3s-64k", extra_args=("--spec-type", "draft-mtp"))

    assert resolve_profile("qwen3.8-27b-iq3s-64k", None).extra_args == (
        "--spec-type", "draft-mtp")


# ═══ Les routes HTTP ════════════════════════════════════════════════

@pytest.fixture
def client():
    from backend.api.routes import system as system_routes

    app = FastAPI()
    app.include_router(system_routes.router)
    return TestClient(app)


class _ManagerSansResident:
    current_profile = None


def test_capabilities_404_pour_un_tag_non_catalogue(client, monkeypatch):
    monkeypatch.setattr(
        "backend.runtime.llamacpp_server.get_llamacpp_server_manager",
        lambda: _ManagerSansResident())

    reponse = client.get("/system/model-runtime/kv-capabilities/inconnu")

    assert reponse.status_code == 404


def test_capabilities_rend_les_options_et_l_applique(client, monkeypatch):
    monkeypatch.setattr(
        "backend.runtime.llamacpp_server.get_llamacpp_server_manager",
        lambda: _ManagerSansResident())

    corps = client.get(
        "/system/model-runtime/kv-capabilities/qwen3.8-27b-iq3s-64k").json()

    assert corps["ctk_options"] == list(KV_CACHE_TYPES)
    assert corps["ctv_options"] == list(KV_CACHE_TYPES)
    assert corps["ctk_applied"] == "f16"
    assert corps["resident"] is False


def test_override_rejete_hors_kv_cache_types(client, monkeypatch):
    monkeypatch.setattr(
        "backend.runtime.llamacpp_server.get_llamacpp_server_manager",
        lambda: _ManagerSansResident())

    reponse = client.post(
        "/system/model-runtime/kv-override/qwen3.8-27b-iq3s-64k",
        json={"ctk": "fp8_invente"})

    assert reponse.status_code == 422


def test_override_sans_ctk_ni_ctv_est_refuse(client, monkeypatch):
    monkeypatch.setattr(
        "backend.runtime.llamacpp_server.get_llamacpp_server_manager",
        lambda: _ManagerSansResident())

    reponse = client.post(
        "/system/model-runtime/kv-override/qwen3.8-27b-iq3s-64k", json={})

    assert reponse.status_code == 400


def test_override_sur_un_tag_non_resident_n_declenche_aucun_reload(client, monkeypatch):
    monkeypatch.setattr(
        "backend.runtime.llamacpp_server.get_llamacpp_server_manager",
        lambda: _ManagerSansResident())

    corps = client.post(
        "/system/model-runtime/kv-override/qwen3.8-27b-iq3s-64k",
        json={"ctk": "q4_0"}).json()

    assert corps["reload_triggered"] is False
    assert corps["status"] == "en_attente"
    assert corps["ctk_applied"] == "q4_0"


def test_override_sur_le_tag_resident_declenche_un_vrai_reload(client, monkeypatch):
    from backend.runtime.llamacpp_catalog import LlamaCppProfile

    profil_resident = LlamaCppProfile(
        tag="qwen3.8-27b-iq3s-64k", model_path="/fake.gguf", ctk="f16", ctv="f16",
        context=65536)

    class _ManagerResident:
        current_profile = profil_resident
        ensure_calls: list = []

        async def ensure(self, profile):
            self.ensure_calls.append(profile)
            return True

    manager = _ManagerResident()
    monkeypatch.setattr(
        "backend.runtime.llamacpp_server.get_llamacpp_server_manager",
        lambda: manager)

    corps = client.post(
        "/system/model-runtime/kv-override/qwen3.8-27b-iq3s-64k",
        json={"ctk": "q4_0"}).json()

    assert corps["reload_triggered"] is True
    assert corps["reloaded"] is True
    assert corps["status"] == "applique"
    assert manager.ensure_calls and manager.ensure_calls[0].ctk == "q4_0"


def test_override_reporte_un_echec_de_reload_honnetement(client, monkeypatch):
    from backend.runtime.llamacpp_catalog import LlamaCppProfile
    from backend.runtime.llamacpp_server import LlamaServerStartError

    profil_resident = LlamaCppProfile(
        tag="qwen3.8-27b-iq3s-64k", model_path="/fake.gguf", ctk="f16", ctv="f16",
        context=65536)

    class _ManagerQuiEchoue:
        current_profile = profil_resident

        async def ensure(self, profile):
            raise LlamaServerStartError("llama-server n'a jamais répondu")

    monkeypatch.setattr(
        "backend.runtime.llamacpp_server.get_llamacpp_server_manager",
        lambda: _ManagerQuiEchoue())

    reponse = client.post(
        "/system/model-runtime/kv-override/qwen3.8-27b-iq3s-64k",
        json={"ctk": "q4_0"})

    assert reponse.status_code == 502


# ═══ Les routes HTTP — contexte, arguments, alias ═══════════════════════

def test_context_override_404_pour_un_tag_non_catalogue(client, monkeypatch):
    monkeypatch.setattr(
        "backend.runtime.llamacpp_server.get_llamacpp_server_manager",
        lambda: _ManagerSansResident())

    reponse = client.post(
        "/system/model-runtime/context-override/inconnu", json={"num_ctx": 32768})

    assert reponse.status_code == 404


def test_context_override_sans_num_ctx_ni_clear_est_refuse(client, monkeypatch):
    monkeypatch.setattr(
        "backend.runtime.llamacpp_server.get_llamacpp_server_manager",
        lambda: _ManagerSansResident())

    reponse = client.post(
        "/system/model-runtime/context-override/qwen3.8-27b-iq3s-64k", json={})

    assert reponse.status_code == 400


def test_context_override_au_dela_du_plafond_est_refuse(client, monkeypatch):
    monkeypatch.setattr(
        "backend.runtime.llamacpp_server.get_llamacpp_server_manager",
        lambda: _ManagerSansResident())

    reponse = client.post(
        "/system/model-runtime/context-override/qwen3.8-27b-iq3s-64k",
        json={"num_ctx": 200_000})

    assert reponse.status_code == 422


def test_context_override_sur_un_tag_non_resident_n_declenche_aucun_reload(client, monkeypatch):
    monkeypatch.setattr(
        "backend.runtime.llamacpp_server.get_llamacpp_server_manager",
        lambda: _ManagerSansResident())

    corps = client.post(
        "/system/model-runtime/context-override/qwen3.8-27b-iq3s-64k",
        json={"num_ctx": 32768}).json()

    assert corps["status"] == "en_attente"
    assert corps["context_applied"] == 32768


def test_context_override_clear_rend_le_catalogue(client, monkeypatch):
    from backend.runtime.llamacpp_overrides import get_override_store

    monkeypatch.setattr(
        "backend.runtime.llamacpp_server.get_llamacpp_server_manager",
        lambda: _ManagerSansResident())
    get_override_store().set("qwen3.8-27b-iq3s-64k", num_ctx=32768)

    corps = client.post(
        "/system/model-runtime/context-override/qwen3.8-27b-iq3s-64k",
        json={"clear": True}).json()

    assert corps["context_applied"] == 65536


def test_args_override_404_pour_un_tag_non_catalogue(client, monkeypatch):
    monkeypatch.setattr(
        "backend.runtime.llamacpp_server.get_llamacpp_server_manager",
        lambda: _ManagerSansResident())

    reponse = client.post(
        "/system/model-runtime/args-override/inconnu", json={"extra_args": ["--foo"]})

    assert reponse.status_code == 404


def test_args_override_pose_et_se_reflete_dans_l_applique(client, monkeypatch):
    monkeypatch.setattr(
        "backend.runtime.llamacpp_server.get_llamacpp_server_manager",
        lambda: _ManagerSansResident())

    corps = client.post(
        "/system/model-runtime/args-override/qwen3.8-27b-iq3s-64k",
        json={"extra_args": ["--spec-type", "draft-mtp"]}).json()

    assert corps["extra_args_applied"] == ["--spec-type", "draft-mtp"]
    assert corps["status"] == "en_attente"


def test_args_override_echec_de_reload_est_rapporte_502(client, monkeypatch):
    from backend.runtime.llamacpp_catalog import LlamaCppProfile
    from backend.runtime.llamacpp_server import LlamaServerStartError

    profil_resident = LlamaCppProfile(
        tag="qwen3.8-27b-iq3s-64k", model_path="/fake.gguf", ctk="f16", ctv="f16",
        context=65536)

    class _ManagerQuiEchoue:
        current_profile = profil_resident

        async def ensure(self, profile):
            raise LlamaServerStartError("--spec-type inconnu de ce GGUF")

    monkeypatch.setattr(
        "backend.runtime.llamacpp_server.get_llamacpp_server_manager",
        lambda: _ManagerQuiEchoue())

    reponse = client.post(
        "/system/model-runtime/args-override/qwen3.8-27b-iq3s-64k",
        json={"extra_args": ["--spec-type", "draft-mtp"]})

    assert reponse.status_code == 502


def test_label_404_pour_un_tag_non_catalogue(client, monkeypatch):
    monkeypatch.setattr(
        "backend.runtime.llamacpp_server.get_llamacpp_server_manager",
        lambda: _ManagerSansResident())

    reponse = client.post(
        "/system/model-runtime/label/inconnu", json={"label": "Mon alias"})

    assert reponse.status_code == 404


def test_label_pose_puis_efface(client, monkeypatch):
    monkeypatch.setattr(
        "backend.runtime.llamacpp_server.get_llamacpp_server_manager",
        lambda: _ManagerSansResident())

    pose = client.post(
        "/system/model-runtime/label/qwen3.8-27b-iq3s-64k",
        json={"label": "Mon alias"}).json()
    assert pose == {"tag": "qwen3.8-27b-iq3s-64k", "label": "Mon alias"}

    efface = client.post(
        "/system/model-runtime/label/qwen3.8-27b-iq3s-64k", json={}).json()
    assert efface == {"tag": "qwen3.8-27b-iq3s-64k", "label": None}


def test_label_ne_declenche_jamais_de_reload(client, monkeypatch):
    """Cosmétique seulement : rien de ce que llama-server sert ne change."""
    appele = []
    monkeypatch.setattr(
        "backend.runtime.llamacpp_server.get_llamacpp_server_manager",
        lambda: appele.append(1) or _ManagerSansResident())

    client.post(
        "/system/model-runtime/label/qwen3.8-27b-iq3s-64k", json={"label": "x"})

    assert appele == []
