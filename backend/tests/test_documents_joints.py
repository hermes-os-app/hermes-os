"""PDF et Word dans le chat : refusés jusqu'au 2026-12-23, alors que leur lecteur existait sans ses bibliothèques."""
from __future__ import annotations

import asyncio
import base64
import io
import shutil
import zipfile

import pytest

from backend.conversation import documents_joints as dj
from backend.runs.pieces_jointes import PieceRefusee

pytest.importorskip("pypdf")
docx = pytest.importorskip("docx")


def _b64(brut: bytes) -> str:
    return base64.b64encode(brut).decode()


def _word(*paragraphes: str) -> str:
    document, tampon = docx.Document(), io.BytesIO()
    for p in paragraphes:
        document.add_paragraph(p)
    document.save(tampon)
    return _b64(tampon.getvalue())


def _pdf(texte: str = "", mot_de_passe: str = "") -> str:
    from pypdf import PdfWriter
    from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

    w, tampon = PdfWriter(), io.BytesIO()
    page = w.add_blank_page(300, 300)
    if texte:
        flux = DecodedStreamObject()
        flux.set_data(f"BT /F1 12 Tf 20 200 Td ({texte}) Tj ET".encode())
        page[NameObject("/Contents")] = w._add_object(flux)
        page[NameObject("/Resources")] = DictionaryObject({NameObject("/Font"): DictionaryObject({
            NameObject("/F1"): DictionaryObject({NameObject("/Type"): NameObject("/Font"),
                                                 NameObject("/Subtype"): NameObject("/Type1"),
                                                 NameObject("/BaseFont"): NameObject("/Helvetica")})})})
    if mot_de_passe:
        w.encrypt(mot_de_passe, algorithm="RC4-128")
    w.write(tampon)
    return _b64(tampon.getvalue())


def _lire(nom, donnees, racine, **k):
    return asyncio.run(dj.lire(nom, donnees, racine, **k))


def test_un_document_word_part_en_entier(tmp_path):
    r = _lire("Devis chantier.docx", _word("Toiture : 12 400 euros", "Délai : mars"), tmp_path)
    assert "12 400 euros" in r["contenu"] and "mars" in r["contenu"]
    assert r["chemin"] is None and not (tmp_path / "assets").exists()


def test_le_texte_d_un_pdf_est_lu(tmp_path):
    r = _lire("notice.pdf", _pdf("Couple de serrage 24 Nm"), tmp_path)
    assert "24 Nm" in r["contenu"] and not r["scan"] and r["unites"] == 1


def test_un_long_document_est_depose_et_le_message_dit_ou(tmp_path):
    donnees = _word(*[f"ligne {i} " + "x" * 200 for i in range(400)])
    r = _lire("Rapport annuel.docx", donnees, tmp_path)
    assert len(r["contenu"]) < dj.MAX_DANS_LE_MESSAGE + 300 and r["chemin"] in r["contenu"]
    assert "ligne 399" in (tmp_path / r["chemin"]).read_text() and "ligne 399" not in r["contenu"]
    assert _lire("Rapport annuel.docx", donnees, tmp_path)["chemin"] == r["chemin"], "rejoint deux fois, un seul fichier"


@pytest.mark.skipif(shutil.which("pdftoppm") is None, reason="poppler absent")
def test_un_pdf_scanne_passe_par_le_modele_de_lecture(tmp_path):
    vues = []

    async def lire_page(image: str) -> str:
        vues.append(base64.b64decode(image)[:8])
        return "Facture 118"

    r = _lire("scan.pdf", _pdf(), tmp_path, lire_page=lire_page)
    assert r["scan"] and "Facture 118" in r["contenu"] and vues == [b"\x89PNG\r\n\x1a\n"]


@pytest.mark.skipif(shutil.which("pdftoppm") is None, reason="poppler absent")
def test_un_scan_illisible_est_refuse_au_lieu_de_partir_vide(tmp_path):
    async def lire_page(image: str) -> str:
        raise RuntimeError("carte occupée")

    with pytest.raises(PieceRefusee, match="aucune page"):
        _lire("scan.pdf", _pdf(), tmp_path, lire_page=lire_page)


def test_les_refus_disent_pourquoi(tmp_path):
    with pytest.raises(PieceRefusee, match="mot de passe"):
        _lire("secret.pdf", _pdf("x", mot_de_passe="abc"), tmp_path)
    with pytest.raises(PieceRefusee, match="illisible"):
        _lire("abime.pdf", _b64(b"pas un pdf"), tmp_path)
    with pytest.raises(PieceRefusee, match="Word"):
        _lire("abime.docx", _b64(b"pas une archive"), tmp_path)
    with pytest.raises(PieceRefusee, match="seuls les PDF"):
        _lire("classeur.xlsx", _b64(b"x"), tmp_path)


def test_une_archive_demesuree_n_est_jamais_ouverte(tmp_path, monkeypatch):
    monkeypatch.setattr(dj, "MAX_OCTETS_DECOMPRESSES", 1000)
    tampon = io.BytesIO()
    with zipfile.ZipFile(tampon, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("word/document.xml", "0" * 5000)
    with pytest.raises(PieceRefusee, match="trop"):
        _lire("bombe.docx", _b64(tampon.getvalue()), tmp_path)


def test_un_nom_de_fichier_ne_sort_pas_du_projet(tmp_path):
    r = _lire("../../etc/passwd.docx", _word(*["y" * 500] * 100), tmp_path)
    assert (tmp_path / r["chemin"]).resolve().is_relative_to(tmp_path / "assets" / "documents")
