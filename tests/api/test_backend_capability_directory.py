from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from backend.api.routes.bridge import repertoire_capacites


class _Route:
    def __init__(
        self,
        path: str,
        methods: set[str],
        name: str,
        summary: str,
        tags: list[str],
    ) -> None:
        self.path = path
        self.methods = methods
        self.endpoint = SimpleNamespace(__name__=name)
        self.summary = summary
        self.tags = tags


@pytest.mark.asyncio
async def test_repertoire_capacites_reflete_les_routes_montees() -> None:
    request = SimpleNamespace(
        app=SimpleNamespace(
            routes=[
                _Route(
                    "/api/v1/missions",
                    {"GET", "POST"},
                    "missions",
                    "Missions",
                    ["missions"],
                ),
                _Route(
                    "/api/v1/health",
                    {"GET"},
                    "health",
                    "Health",
                    ["system"],
                ),
                _Route("/docs", {"GET"}, "docs", "Docs", ["docs"]),
            ]
        )
    )

    response = await repertoire_capacites(request)
    payload = json.loads(response.body)

    assert payload["total"] == 2
    assert payload["capabilities"] == [
        {
            "path": "/api/v1/health",
            "methods": ["GET"],
            "name": "health",
            "summary": "Health",
            "tags": ["system"],
        },
        {
            "path": "/api/v1/missions",
            "methods": ["GET", "POST"],
            "name": "missions",
            "summary": "Missions",
            "tags": ["missions"],
        },
    ]
