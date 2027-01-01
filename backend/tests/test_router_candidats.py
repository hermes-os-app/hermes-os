"""« Pourquoi ce modèle ? » (2026-09-27) : les candidats du routeur relisent
les mêmes critères que la décision, sans rien décider."""
from backend.core.router import ModelRouter

CONFIG = {
    "roles": {
        "standard": {"model": "a", "tier": "quality", "vram_gb": 14.0},
        "swift": {"model": "b", "tier": "turbo", "vram_gb": 11.0},
    },
    "routing": {"conversation": ["standard", "swift"]},
    "bascule_s": {"a": 9.0},
}


def test_le_candidat_ecarte_dit_pourquoi():
    r = ModelRouter(CONFIG)
    d = r.select_model("conversation", loaded_models=["b"])
    c = {x["role"]: x for x in r.candidats("conversation", d.role, loaded_models=["b"])}
    assert c[d.role]["retenu"] is True
    autre = next(x for x in c.values() if not x["retenu"])
    assert autre["raison"] and autre["raison"] != "retenu"


def test_la_vram_disponible_exclut_avec_le_chiffre():
    r = ModelRouter(CONFIG)
    c = r.candidats("conversation", "swift", available_vram_gb=12.0)
    standard = next(x for x in c if x["role"] == "standard")
    assert standard["tient"] is False and "14.0" in standard["raison"]
    assert standard["bascule_s"] == 9.0
