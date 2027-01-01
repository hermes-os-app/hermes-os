"""L'icône près de l'horloge (proposition 54). Incident empêché : « prêt » affiché pendant un démarrage, ou un arrêt en un clic."""
import importlib.util
from pathlib import Path

RACINE = Path(__file__).resolve().parents[2]
_s = importlib.util.spec_from_file_location("icone_de_bureau", RACINE / "packaging" / "icone.py")
icone = importlib.util.module_from_spec(_s)
_s.loader.exec_module(icone)


def test_un_service_qui_ne_repond_pas_encore_demarre():
    assert icone.etat(True, None, None)[0] == "demarrage"
    assert icone.etat(False, None, None)[0] == "arret"
    assert icone.etat(True, {}, {"compte": 0})[0] == "marche"
    assert icone.etat(True, {}, {"compte": 2}) == ("attente", "2 choses t'attendent")
    for genre in ("marche", "arret", "demarrage", "attente"):
        assert (icone.ICONE / f"{genre}.svg").is_file()


def test_l_arret_se_confirme_sur_les_deux_systemes():
    assert "Oui, arrêter" in (RACINE / "packaging" / "icone.py").read_text(encoding="utf-8")
    windows = (RACINE / "packaging" / "windows" / "icone.ps1").read_bytes()
    assert windows.startswith(b"\xef\xbb\xbf"), "PowerShell 5.1 lirait les accents de travers"
    assert "Oui, arrêter".encode() in windows
