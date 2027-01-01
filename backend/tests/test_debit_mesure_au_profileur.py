"""Le profileur n'apprend une vitesse que de jetons générés et mesurés.

Incident : run 10 du 2026-10-07. `tokens_per_second`, que le routeur lit,
était nourri de (entrée + sortie) / durée, entrée et sortie souvent
estimées — 448 241 + 17 394 jetons sur un tour d'agent : des centaines de
« jetons/s » pour un 27B qui en décodait 15.
"""
from __future__ import annotations

from backend.execution.task_executor import RealTaskExecutor
from backend.ral.capabilities import ChatResponse


class _Task:
    task_id, node_id, title = "t", "n", "Écrire index.html"
    assigned_agent, assigned_runtime = "coder", "ollama"
    assigned_skills: list = []
    assigned_tools: list = []


def _jetons_rapportes(reponse) -> int:
    async def chat(**_):
        return reponse

    vus = []
    executeur = RealTaskExecutor(
        chat=chat, on_execution=lambda t, m, d, jetons, ok: vus.append(jetons))
    try:
        executeur.execute(_Task(), None)
    finally:
        executeur.close()
    return vus[0]


def test_des_jetons_estimes_n_apprennent_aucune_vitesse():
    assert _jetons_rapportes("une réponse dont personne n'a compté les jetons") == 0


def test_seuls_les_jetons_generes_mesures_comptent():
    reponse = ChatResponse(content="fait", metadata={
        "prompt_tokens": 448_241, "completion_tokens": 17_394})
    assert _jetons_rapportes(reponse) == 17_394
