"""Le téléphone n'a que deux écrans : la voix, et le vrai Hermes OS.

Le 2026-12-31, le bouclier de l'écran de voix ouvrait encore une console par onglets, plus ancienne que Hermes OS et jamais
remise à jour avec lui. Elle est retirée ; l'ancien test de ce fichier vérifiait les appels de son onglet « Atelier ».
"""
import re
from pathlib import Path

from backend.mobile import matrice
from backend.tests.test_ecrans import RACINE

JS = Path(RACINE) / "mobile" / "js"
VUES = (Path(RACINE) / "frontend/src/components/vues.tsx").read_text(encoding="utf-8")


def _vues_du_cockpit() -> set[str]:
    bloc = VUES.split("export const VUES = {", 1)[1].split("} satisfies", 1)[0]
    return set(re.findall(r"^\s+(\w+):", bloc, re.M))


def test_aucune_console_a_cote_de_hermes_os():
    source = "".join(f.read_text(encoding="utf-8") for f in JS.glob("*.js"))
    for reste in ("ouvrirConsole", "VUES_RENDU", "ONGLETS", "/factory/travaux", "/autonomous/"):
        assert reste not in source, reste
    assert not (JS / "vue-studio.js").exists()


def test_chaque_ecran_ouvert_depuis_le_telephone_existe_dans_hermes_os():
    app, voix = (JS / "app.js").read_text(encoding="utf-8"), (JS / "vue-jarvis.js").read_text(encoding="utf-8")
    table = app.split("const ECRANS = ", 1)[1].split("});", 1)[0]
    ouverts = set(re.findall(r'\w+: "(\w+)"', table)) | set(re.findall(r'ouvrirCockpit\("(\w+)"', voix + app))
    assert "governance" in ouverts and ouverts <= _vues_du_cockpit()


def test_les_fichiers_gardes_hors_ligne_existent_tous():
    """Un seul fichier absent fait échouer l'installation entière du service worker."""
    sw = (JS.parent / "sw.js").read_text(encoding="utf-8")
    for chemin in re.findall(r'"/mobile/(js/[\w-]+\.js)"', sw):
        assert (JS.parent / chemin).is_file(), chemin
    importes = {m for f in JS.glob("*.js") for m in re.findall(r'from "\./([\w-]+\.js)"', f.read_text(encoding="utf-8"))}
    assert {f"js/{i}" for i in importes} <= set(re.findall(r'"/mobile/(js/[\w-]+\.js)"', sw))


def test_sans_la_portee_autonomous_la_factory_reste_fermee_au_telephone():
    assert not matrice.autorise("POST", "/api/v1/factory/travaux", ("chat",))
