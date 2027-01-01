

def test_le_depot_ne_livre_aucune_derogation():
    """Suivi par git jusqu'au 2026-12-23, le réglage de l'opérateur faisait démarrer toute installation neuve en `full`."""
    import subprocess
    from pathlib import Path

    racine = Path(__file__).resolve().parents[2]
    suivis = subprocess.run(["git", "ls-files", "data"], cwd=racine, capture_output=True, text=True, check=True).stdout
    assert "autonomy_override" not in suivis
