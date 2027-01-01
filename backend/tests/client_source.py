"""Le code du client du cockpit, lu comme un seul texte.

`frontend/src/services/client.ts` est un barrel depuis le 2026-10-29 : les appels vivent dans `services/api/*.ts`
(un fichier par domaine). Les tests qui confrontent le client aux routes servies lisent donc le barrel **et** ses
domaines — lire le seul barrel relevait 0 appel et faisait passer ou échouer ces tests pour de mauvaises raisons.
"""
from pathlib import Path


def lire_client(racine: Path) -> str:
    services = Path(racine) / "frontend" / "src" / "services"
    fichiers = [services / "client.ts", *sorted((services / "api").glob("*.ts"))]
    return "\n".join(f.read_text(encoding="utf-8") for f in fichiers)
