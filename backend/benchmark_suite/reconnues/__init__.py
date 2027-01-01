"""Jeux de tests d'agent reconnus, hors batterie S1-S8 (§9.3 A-4).

Chaque suite est une coroutine `(client, model, *, num_ctx, max_tokens,
annule, progression) -> dict` qui rend son score **dans l'unité de sa
référence publiée**, pour rester comparable aux chiffres d'origine.
"""
from __future__ import annotations

from backend.benchmark_suite.reconnues import doc_qa, tau2, terminal_bench, toolcall15

SUITES = {
    "toolcall15": toolcall15.executer,
    "doc_qa": doc_qa.executer,
    "tau2_airline": tau2.executer,
    "terminal_bench": terminal_bench.executer,
}
