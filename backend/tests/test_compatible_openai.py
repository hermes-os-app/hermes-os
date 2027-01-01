"""La surface compatible OpenAI : conversation simple, routée comme
l'Assistant, jamais une mission (§9.3 Lot E, item 29).

Les incidents :

* **une seconde boucle agentique par la porte d'à côté** — un client
  OpenAI qui enverrait `tools` mènerait sa propre boucle d'outils sur les
  modèles locaux, hors de Hermes Agent, sans Aegis ni workspace ;
* **un second routage** qui divergerait de l'Assistant : la route doit
  passer par la résolution (règles puis Laya) et `respond_events`, le
  chemin direct — pas choisir un modèle elle-même ;
* **une clé recopiée par le modèle** coupée entre deux morceaux, qui
  passait le masquage morceau par morceau (item 17).
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.api.routes import compatible_openai
from backend.connectors.ollama_client import StreamChunk

CLE = "sk-or-v1-" + "3fa9" * 16


class _Agent:
    def __init__(self, morceaux):
        self.morceaux = morceaux
        self.appels: list[dict] = []
        self.bail_rendu = False

    async def respond_events(self, messages, *, task_type=None, forced_role=None, **_):
        self.appels.append({"messages": messages, "task_type": task_type,
                            "forced_role": forced_role})

        async def flux():
            try:
                for m in self.morceaux:
                    yield m
            finally:
                self.bail_rendu = True

        return SimpleNamespace(model="ornith-1.5-9b-mtp-192k", role=forced_role or "standard"), flux()


@pytest.fixture
def client(monkeypatch):
    agent = _Agent([StreamChunk("thinking", "je réfléchis"),
                    StreamChunk("content", "La clé est " + CLE[:12]),
                    StreamChunk("content", CLE[12:] + ", voilà."),
                    StreamChunk("usage", "", data={"prompt_tokens": 7, "completion_tokens": 5})])
    monkeypatch.setattr("backend.core.agent_registry.get_agent_registry",
                        lambda: SimpleNamespace(get=lambda nom: agent))
    vus: list[str] = []

    def resoudre(message, laya=None):
        vus.append(message)
        return SimpleNamespace(task_type="code_analysis", source="laya")

    monkeypatch.setattr("backend.core.task_type_resolver.resolve_task_type", resoudre)
    monkeypatch.setattr(compatible_openai, "_roles", lambda: ["code", "standard"])
    app = FastAPI()
    app.include_router(compatible_openai.router)
    return SimpleNamespace(http=TestClient(app), agent=agent, vus=vus)


def _demande(**champs):
    return {"messages": [{"role": "system", "content": "sois bref"},
                         {"role": "user", "content": "explique ce code"}], **champs}


def test_des_outils_sont_refuses_avant_tout_modele(client):
    r = client.http.post("/openai/chat/completions", json=_demande(
        tools=[{"type": "function", "function": {"name": "shell"}}]))

    assert r.status_code == 400 and "/missions" in r.json()["error"]["message"]
    assert client.agent.appels == []


def test_la_route_suit_le_routage_de_l_assistant(client):
    r = client.http.post("/openai/chat/completions", json=_demande())

    assert r.status_code == 200
    assert client.vus == ["explique ce code"]
    assert client.agent.appels[0]["task_type"] == "code_analysis"
    assert client.agent.appels[0]["forced_role"] is None
    assert r.headers["X-Hermes-Routing-Source"] == "laya"
    assert r.json()["model"] == "ornith-1.5-9b-mtp-192k"
    assert client.agent.bail_rendu


def test_un_role_nomme_est_impose_au_routeur_et_un_inconnu_refuse(client):
    client.http.post("/openai/chat/completions", json=_demande(model="code"))
    assert client.agent.appels[0]["forced_role"] == "code"
    r = client.http.post("/openai/chat/completions", json=_demande(model="gpt-4o"))
    assert r.status_code == 404 and len(client.agent.appels) == 1


def test_une_cle_coupee_entre_deux_morceaux_est_masquee(client):
    r = client.http.post("/openai/chat/completions", json=_demande())
    message = r.json()["choices"][0]["message"]

    assert CLE not in message["content"] and CLE[12:] not in message["content"]
    assert message["content"].endswith(", voilà.")
    assert message["reasoning_content"] == "je réfléchis"
    assert r.json()["usage"]["total_tokens"] == 12


def test_le_flux_est_au_format_openai_et_masque_aussi(client):
    with client.http.stream("POST", "/openai/chat/completions",
                            json=_demande(stream=True)) as r:
        lignes = [l for l in r.iter_lines() if l.startswith("data: ")]
    assert lignes[-1] == "data: [DONE]"
    import json

    morceaux = [json.loads(l[6:]) for l in lignes[:-1]]
    texte = "".join(m["choices"][0]["delta"].get("content", "") for m in morceaux)
    assert CLE not in texte and texte.endswith(", voilà.")
    assert morceaux[-1]["choices"][0]["finish_reason"] == "stop"
    assert client.agent.bail_rendu


def test_les_modeles_listent_auto_puis_les_roles(client):
    ids = [m["id"] for m in client.http.get("/openai/models").json()["data"]]
    assert ids == ["auto", "code", "standard"]
