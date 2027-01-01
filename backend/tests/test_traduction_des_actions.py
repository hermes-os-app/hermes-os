"""Une action ajoutée au chat sans sa traduction restait en français dans la Garde en anglais (94 trouvées le 2026-12-28)."""
import json
from pathlib import Path

from backend.mcp_server.cockpit import CATALOGUE
from backend.security import choix_outils

ANGLAIS = json.loads((Path(__file__).resolve().parents[2] / "frontend/src/langues/en.json").read_text(encoding="utf-8"))


def test_chaque_action_du_chat_a_son_nom_en_anglais() -> None:
    manquantes = [a.nom for a in CATALOGUE if a.aide.split(". ")[0] not in ANGLAIS]
    assert not manquantes, f"à traduire dans frontend/src/langues/en.json : {manquantes}"


def test_la_garde_montre_un_nom_court() -> None:
    longues = [a["action"] for a in choix_outils.vue()["actions"] if len(a["nom"]) > 200]
    assert not longues, f"la première phrase doit suffire à nommer l'action : {longues}"
