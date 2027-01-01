"""La réflexion d'un modèle, réglée une fois pour toutes depuis l'interface
(2026-10-01). L'opérateur : « activer ou désactiver le raisonnement d'un
modèle facilement, sans passer par le code ». Avant, il fallait éditer
`config/models.yaml` ou `~/.hermes/config.yaml` — ce qui a été fait à la
main pour Ornith le même jour.
"""
from __future__ import annotations

import asyncio
import json

import pytest

from backend.core.router import ModelRouter
from backend.runtime import reflexion_par_modele as rpm
from backend.runtime import relais_agent


def _routeur() -> ModelRouter:
    return ModelRouter({
        "roles": {"standard": {"model": "interrupteur", "tier": "fast", "num_ctx": 65536},
                  "raisonnement": {"model": "interrupteur", "tier": "quality", "num_ctx": 65536}},
        "routing": {"conversation": ["standard"], "reasoning": ["raisonnement"]},
        "thinking": {"default": False, "by_task_type": {"reasoning": True}},
        "llamacpp": {"interrupteur": {"thinking_control": "switch"}},
    })


@pytest.fixture
def catalogue(monkeypatch):
    monkeypatch.setattr(rpm, "controle_de",
                        lambda tag: {"interrupteur": "switch", "autonome": "model"}.get(tag, "none"))


def test_le_reglage_du_modele_l_emporte_sur_la_politique_de_tache(catalogue):
    routeur = _routeur()
    assert routeur.select_model("reasoning").thinking is True
    rpm.get_reflexion_par_modele().poser("interrupteur", False)
    d = routeur.select_model("reasoning")
    assert d.thinking is False
    assert "réflexion coupée pour ce modèle" in d.reason


def test_il_vaut_aussi_pour_un_modele_choisi_a_la_main(catalogue):
    rpm.get_reflexion_par_modele().poser("interrupteur", True)
    assert _routeur().decision_for_role("standard", "conversation").thinking is True


def test_le_bouton_du_tour_l_emporte_sur_le_reglage_du_modele(catalogue):
    rpm.get_reflexion_par_modele().poser("interrupteur", False)
    assert _routeur().decision_for_role("standard", "conversation", thinking=True).thinking is True


def test_rendre_la_main_a_la_tache(catalogue):
    magasin = rpm.get_reflexion_par_modele()
    magasin.poser("interrupteur", False)
    magasin.poser("interrupteur", None)
    assert _routeur().select_model("reasoning").thinking is True


def test_un_modele_sans_interrupteur_refuse_le_reglage(catalogue):
    with pytest.raises(rpm.ReglageInvalideError):
        rpm.get_reflexion_par_modele().poser("autonome", False)


def test_le_reglage_survit_au_redemarrage(tmp_path, catalogue):
    fichier = tmp_path / "r.json"
    rpm.ReflexionParModele(fichier).poser("interrupteur", False)
    assert rpm.ReflexionParModele(fichier).get("interrupteur") is False
    assert json.loads(fichier.read_text()) == {"interrupteur": False}


def test_les_requetes_de_mission_de_l_agent_le_recoivent(catalogue, monkeypatch):
    """Missions : aucun réglage de tour, le relais applique celui du modèle
    au lieu de laisser la configuration propre de l'agent décider."""
    import httpx

    rpm.get_reflexion_par_modele().poser("interrupteur", False)
    recues = []

    def _gerer(requete):
        recues.append(json.loads(requete.content))
        return httpx.Response(200, stream=httpx.ByteStream(b"data: [DONE]\n\n"))

    vrai = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient",
                        lambda *a, **kw: vrai(*a, **{**kw, "transport": httpx.MockTransport(_gerer)}))
    relais_agent.reset_pour_tests()
    url = relais_agent.point_d_acces("projet:p")
    jeton = url.split(relais_agent.PREFIXE)[1].split("/")[0]

    async def _tour():
        with relais_agent.pendant_le_tour("projet:p", "bail-de-mission"):
            r = await relais_agent.relayer(
                jeton, "v1/chat/completions", "POST", {},
                json.dumps({"model": "interrupteur", "messages": [],
                            "reasoning_effort": "high"}).encode(), "127.0.0.1")
            async for _ in r.body_iterator:
                pass

    asyncio.run(_tour())
    relais_agent.reset_pour_tests()
    assert recues[0]["chat_template_kwargs"]["enable_thinking"] is False
    assert "reasoning_effort" not in recues[0]


def test_la_route_pose_et_refuse(client, monkeypatch, catalogue):
    import backend.runtime.llamacpp_catalog as cat

    monkeypatch.setattr(cat, "list_catalog_tags", lambda: ["interrupteur", "autonome"])
    r = client.post("/api/v1/system/models/interrupteur/reflexion", json={"active": False})
    assert r.status_code == 200 and r.json() == {"tag": "interrupteur", "reflexion": False}
    assert rpm.reflexion_de("interrupteur") is False
    assert client.post("/api/v1/system/models/autonome/reflexion",
                       json={"active": True}).status_code == 422
    assert client.post("/api/v1/system/models/inconnu/reflexion",
                       json={"active": True}).status_code == 404
