"""Le 1er novembre, le site s'annonçait construit et n'était pas compilable : ce qu'un
tour a fait se lit sur le disque, et s'annule."""
import subprocess

from backend.conversation import points_de_retour as pr


def test_l_ecart_d_un_tour_se_lit_sur_le_disque(tmp_path, monkeypatch):
    monkeypatch.setattr("backend.core.etat.chemin", lambda *p: tmp_path.joinpath("etat", *p))
    d = tmp_path / "p"; d.mkdir()
    (d / "a.txt").write_text("1"); (d / "b.txt").write_text("1")
    point = pr.poser(str(d))
    (d / "a.txt").write_text("2"); (d / "c.txt").write_text("3"); (d / "b.txt").unlink()
    e = pr.ecart(str(d), point)
    assert (e["crees"], e["modifies"], e["supprimes"]) == (["c.txt"], ["a.txt"], ["b.txt"])


def test_ranger_un_fichier_n_est_pas_le_supprimer(tmp_path, monkeypatch):
    """Douze factures rangées par mois s'affichaient « 12 fichiers supprimés » (2027-01-01)."""
    monkeypatch.setattr("backend.core.etat.chemin", lambda *p: tmp_path.joinpath("etat", *p))
    d = tmp_path / "p"; d.mkdir()
    (d / "facture 1.txt").write_text("loyer 400\n"); (d / "brouillon.txt").write_text("une ligne\nune autre\n")
    point = pr.poser(str(d))
    (d / "2026-09").mkdir(); (d / "facture 1.txt").rename(d / "2026-09" / "facture é.txt")
    (d / "brouillon.txt").unlink(); (d / "propre.txt").write_text("une ligne\nune autre, corrigée\n")
    e = pr.ecart(str(d), point)
    assert e["deplaces"] == [["facture 1.txt", "2026-09/facture é.txt"]], "un contenu changé reste une suppression"
    assert sorted(e["crees"]) == ["2026-09/facture é.txt", "propre.txt"]
    assert sorted(e["supprimes"]) == ["brouillon.txt", "facture 1.txt"]
    pr.revenir(str(d), point)
    assert sorted(f.name for f in d.iterdir() if f.is_file()) == ["brouillon.txt", "facture 1.txt"]


def test_revenir_retire_les_ajouts_et_rend_le_reste_sans_toucher_au_depot_du_projet(tmp_path, monkeypatch):
    monkeypatch.setattr("backend.core.etat.chemin", lambda *p: tmp_path.joinpath("etat", *p))
    d = tmp_path / "p"; d.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=d, check=True)
    (d / "a.txt").write_text("1")
    point = pr.poser(str(d))
    (d / "a.txt").write_text("2"); (d / "neuf.txt").write_text("x")
    r = pr.revenir(str(d), point)
    assert (d / "a.txt").read_text() == "1" and not (d / "neuf.txt").exists() and r["retires"] == 1
    assert subprocess.run(["git", "log", "--oneline"], cwd=d, capture_output=True).returncode != 0, "aucun commit dans le projet"
    pr.revenir(str(d), r["secours"])
    assert (d / "a.txt").read_text() == "2" and (d / "neuf.txt").read_text() == "x"


def test_un_dossier_de_dependances_n_entre_pas_dans_le_point(tmp_path, monkeypatch):
    monkeypatch.setattr("backend.core.etat.chemin", lambda *p: tmp_path.joinpath("etat", *p))
    d = tmp_path / "p"; (d / "node_modules").mkdir(parents=True)
    point = pr.poser(str(d))
    (d / "node_modules" / "x.js").write_text("1")
    assert pr.ecart(str(d), point)["crees"] == []


def test_un_point_ne_bloque_jamais_un_tour():
    assert pr.poser("/dossier/absent") == ""
