"""Un flux WebSocket déclaré dans le code est servi par l'application.

Incident (clos le 2026-10-02) : `MissionControlRouter` déclarait
`/ws/events`, avec son masquage des secrets (Lot C, item 17) et ses
filtres par source, mais rien ne montait ce routeur. La route existait
dans le code, dans `ARCHITECTURE.md` et dans trois documents
d'architecture — jamais sur le serveur. Un lecteur qui cherchait le
flux d'événements y lisait un contrat que rien ne tenait, et le
masquage posé là protégeait une porte qui n'existait pas.

Le test relève chaque `.websocket("…")` écrit sous `backend/` et exige
qu'une route WebSocket de l'application réelle se termine par ce
chemin (les routeurs sont montés sous un préfixe). Une déclaration
orpheline le fait échouer avec son fichier : la réparation consiste à
la monter ou à la retirer, jamais à l'exempter ici.
"""

from __future__ import annotations

import os
import re

RACINE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DECLARATION = re.compile(r"""\.websocket\(\s*["']([^"']+)["']""")


def _declarations() -> list[tuple[str, str]]:
    trouvees = []
    base = os.path.join(RACINE, "backend")
    for dossier, _, fichiers in os.walk(base):
        if os.sep + "tests" in dossier:
            continue
        for nom in fichiers:
            if not nom.endswith(".py"):
                continue
            chemin = os.path.join(dossier, nom)
            with open(chemin, encoding="utf-8") as f:
                for m in DECLARATION.finditer(f.read()):
                    trouvees.append((os.path.relpath(chemin, RACINE), m.group(1)))
    return trouvees


def _servies() -> list[str]:
    from fastapi.routing import APIWebSocketRoute
    from starlette.routing import WebSocketRoute

    from backend.main import app

    return [r.path for r in app.routes
            if isinstance(r, (WebSocketRoute, APIWebSocketRoute))]


def test_chaque_websocket_declaree_est_servie():
    declarees = _declarations()
    # Trois connues au 2026-10-02 (`/ws` deux fois, `/ecoute`) : si le
    # relevé tombe à zéro, c'est la forme des déclarations qui a changé
    # et le test ne vérifierait plus rien.
    assert len(declarees) >= 3, declarees

    servies = _servies()
    orphelines = [(f, c) for f, c in declarees
                  if not any(s.endswith(c) for s in servies)]
    assert not orphelines, (
        "WebSocket déclarée(s) mais servie(s) par aucune route de "
        f"l'application : {orphelines} ; servies : {servies}"
    )


def test_ws_events_reste_retire():
    """`/ws/events` n'a pas de consommateur : le Cockpit ouvre `/api/v1/ws`
    et `/api/v1/runtime/events/ws`. Le retour de la déclaration, montée
    ou non, doit être une décision, pas un copier-coller d'un ancien
    module."""
    assert not any(c == "/ws/events" for _, c in _declarations())
