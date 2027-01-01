"""La consigne de `/securite` porte la liste des fichiers : la chercher coûtait quatre appels et menait à une boucle (2026-12-28)."""
from backend.conversation import mentions
from backend.conversation.contexte_du_tour import FICHIERS_DE_L_AUDIT, consigne_audit


def test_les_fichiers_d_un_petit_projet_sont_donnes_sans_les_dependances(tmp_path):
    mentions._memoire.clear()
    (tmp_path / "app.py").write_text("x = 1\n")
    (tmp_path / "vues").mkdir()
    (tmp_path / "vues" / "liste.html").write_text("<p>")
    (tmp_path / "node_modules").mkdir()
    (tmp_path / "node_modules" / "a.js").write_text("")
    consigne = consigne_audit(str(tmp_path))
    assert "`/workspace/app.py`" in consigne and "`/workspace/vues/liste.html`" in consigne
    assert "node_modules" not in consigne and "{fichiers}" not in consigne and "Liste ses fichiers une seule fois" not in consigne


def test_un_grand_projet_ou_un_dossier_vide_se_liste_par_l_agent(tmp_path):
    mentions._memoire.clear()
    assert "Liste ses fichiers une seule fois" in consigne_audit(str(tmp_path))
    mentions._memoire.clear()
    for n in range(FICHIERS_DE_L_AUDIT + 1):
        (tmp_path / f"f{n}.py").write_text("")
    consigne = consigne_audit(str(tmp_path))
    assert "Liste ses fichiers une seule fois" in consigne and "f0.py" not in consigne
