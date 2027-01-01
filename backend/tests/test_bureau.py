"""« Fais-moi un tableau Excel » rend un vrai fichier (2026-12-26), relu par une autre lecture que celle qui l'a écrit."""
import shutil
import subprocess
import zipfile
from xml.etree import ElementTree as ET

import pytest

from backend.applications import bureau, service

MD = """# Bilan & <prévisions>

Un **point** important, en *bref*.

## Ventes

| Mois | Montant | Part |
|---|---|---|
| Janvier | 1 200,50 € | 12,5 % |
| Réf | 007 | |
| Total | =SUM(B2:B2) | |

## Suite

1. Relancer
2. Vérifier
   - le `devis`
"""


@pytest.fixture(autouse=True)
def sorties(tmp_path, monkeypatch):
    monkeypatch.setattr(service, "_sorties", lambda: tmp_path)


def _creer(fmt, contenu=MD):
    r = service.creer_document(contenu, fmt)
    assert r["etat"] == "termine", r
    return r["fichiers"][0]


def test_excel_garde_nombres_formules_et_references():
    f = _creer("xlsx")
    with zipfile.ZipFile(f) as z:
        s = z.read("xl/worksheets/sheet1.xml").decode()
        assert 'name="Ventes"' in z.read("xl/workbook.xml").decode()
    assert "<v>1200.5</v>" in s and "<v>0.125</v>" in s and "<f>SUM(B2:B2)</f>" in s and ">007<" in s


@pytest.mark.parametrize("fmt", ["docx", "xlsx", "pptx"])
def test_chaque_partie_est_du_xml_valide_et_declaree(fmt):
    with zipfile.ZipFile(_creer(fmt)) as z:
        for n in z.namelist():
            if n.endswith((".xml", ".rels")):
                ET.fromstring(z.read(n))
        types = z.read("[Content_Types].xml").decode()
    if fmt == "pptx":
        assert types.count("presentationml.slide+xml") == 3


def test_word_relu_par_l_extracteur_du_chat():
    from pathlib import Path

    from backend.documents.extractor import extract_text

    lu = extract_text(Path(_creer("docx"))).text
    assert "Bilan & <prévisions>" in lu and "Janvier" in lu and "devis" in lu


def test_une_page_trop_pleine_se_poursuit():
    p = bureau.pages(bureau.lire("## A\n" + "\n".join(f"- point {i}" for i in range(12))))
    assert [x.titre for x in p] == ["A", "A (suite)"] and sum(len(x.blocs) for x in p) == 12


def test_excel_sans_tableau_dit_quoi_faire(tmp_path):
    with pytest.raises(bureau.ContenuInvalide, match="tableau"):
        service.creer_document("juste du texte", "xlsx")
    assert not list(tmp_path.iterdir())


def test_le_nom_ne_sort_pas_du_dossier():
    assert "/" not in bureau.nom_de_fichier("../../etc/passwd", [])


@pytest.mark.skipif(not shutil.which("soffice"), reason="LibreOffice absent")
@pytest.mark.parametrize("fmt", ["xlsx", "pptx"])
def test_libreoffice_les_ouvre(fmt, tmp_path):
    f = _creer(fmt)
    sortie = tmp_path / "lu"
    subprocess.run(["soffice", "--headless", f"-env:UserInstallation=file://{tmp_path}/lo", "--convert-to", "pdf", "--outdir", str(sortie), f],
                   capture_output=True, timeout=90, check=True)
    from pypdf import PdfReader

    texte = "".join(p.extract_text() for p in PdfReader(str(next(sortie.glob("*.pdf")))).pages)
    assert "Janvier" in texte and "Total" in texte
