"""Images jointes à une exécution (`backend/runs/pieces_jointes.py`).

Incidents nommés :

* le 2026-10-07, la première mission « site vitrine » partait avec six
  images dont le logo **sans description** : une routine de l'agent avait
  pris llama-server, et le bail de Hermes Eyes n'attendait que 10 s ;
* une image jointe sans projet n'aurait nulle part où être lue — la
  description seule ferait croire à l'agent qu'il l'a.
"""
from __future__ import annotations

import asyncio
import base64
import io
from pathlib import Path

import pytest
from PIL import Image

from backend.runs import pieces_jointes as pj


def _png(largeur: int = 32, hauteur: int = 16, data_uri: bool = False) -> str:
    tampon = io.BytesIO()
    Image.new("RGB", (largeur, hauteur), (80, 148, 117)).save(tampon, "PNG")
    b64 = base64.b64encode(tampon.getvalue()).decode()
    return f"data:image/png;base64,{b64}" if data_uri else b64


def test_depose_sous_assets_images_avec_un_nom_sur(tmp_path: Path) -> None:
    deposees = pj.deposer([pj.ImageJointe(nom="../../Capture d'écran Été.PNG", donnees_b64=_png(data_uri=True))],
                          tmp_path)
    assert [d.chemin_relatif for d in deposees] == ["assets/images/capture-d-ecran-ete.png"]
    assert (tmp_path / "assets/images/capture-d-ecran-ete.png").is_file()
    assert (deposees[0].largeur, deposees[0].hauteur, deposees[0].format) == (32, 16, "PNG")


def test_ne_reecrase_jamais_une_image_existante(tmp_path: Path) -> None:
    a = pj.deposer([pj.ImageJointe(nom="logo.png", donnees_b64=_png())], tmp_path)
    b = pj.deposer([pj.ImageJointe(nom="logo.png", donnees_b64=_png(8, 8))], tmp_path)
    assert a[0].chemin_relatif == "assets/images/logo.png"
    assert b[0].chemin_relatif == "assets/images/logo-2.png"


def test_extension_suit_le_contenu_pas_le_nom(tmp_path: Path) -> None:
    tampon = io.BytesIO()
    Image.new("RGB", (4, 4)).save(tampon, "JPEG")
    d = pj.deposer([pj.ImageJointe(nom="photo.png", donnees_b64=base64.b64encode(tampon.getvalue()).decode())],
                   tmp_path)
    assert d[0].chemin_relatif.endswith(".jpg")


def test_tout_ou_rien_une_image_illisible_n_ecrit_rien(tmp_path: Path) -> None:
    with pytest.raises(pj.PieceRefusee, match="pas une image"):
        pj.deposer([pj.ImageJointe(nom="ok.png", donnees_b64=_png()),
                    pj.ImageJointe(nom="faux.png", donnees_b64=base64.b64encode(b"pas une image").decode())],
                   tmp_path)
    assert not (tmp_path / "assets").exists()


def test_refuse_base64_invalide_et_exces(tmp_path: Path) -> None:
    with pytest.raises(pj.PieceRefusee, match="base64"):
        pj.deposer([pj.ImageJointe(nom="x.png", donnees_b64="@@@")], tmp_path)
    with pytest.raises(pj.PieceRefusee, match="au plus"):
        pj.deposer([pj.ImageJointe(nom=f"{i}.png", donnees_b64=_png()) for i in range(pj.MAX_IMAGES + 1)],
                   tmp_path)


def test_annexe_dit_l_absence_de_description_au_lieu_de_l_inventer(tmp_path: Path) -> None:
    d = pj.deposer([pj.ImageJointe(nom="a.png", donnees_b64=_png()),
                    pj.ImageJointe(nom="b.png", donnees_b64=_png())], tmp_path)
    d[0].description, d[0].modele = "Un carré jade.", "vision-test"
    d[1].raison = "Hermes Eyes indisponible"
    texte = pj.annexe(d)
    assert "`assets/images/a.png`" in texte and "Un carré jade." in texte
    assert "Pas de description : Hermes Eyes indisponible." in texte


def test_annexe_dissuade_de_lire_les_images_en_binaire(tmp_path: Path) -> None:
    # Run 6 du 2026-10-07 : `cat /tmp/logo.b64` a versé ~30 000 caractères
    # dans la fenêtre de l'agent, qui ne voit pas les images.
    d = pj.deposer([pj.ImageJointe(nom="a.png", donnees_b64=_png())], tmp_path)
    assert "base64" not in pj.annexe(d)  # sans description, rien ne tient lieu de vue
    d[0].description, d[0].modele = "Un carré jade.", "vision-test"
    assert "tiennent lieu de vue" in pj.annexe(d) and "base64" in pj.annexe(d)


class _EyesFactice:
    """Refuse le bail `refus` fois, puis décrit."""

    def __init__(self, refus: int) -> None:
        self.refus, self.appels = refus, 0

    async def analyze(self, images, *, prompt, context):
        from backend.runtime.execution_lease import BailRefuse

        self.appels += 1
        decision = type("D", (), {"model": "vision-test"})()

        async def flux():
            if self.appels <= self.refus:
                raise BailRefuse("llama-server sert un autre modèle")
            yield "Une description."
        return decision, flux()


def _registre(monkeypatch: pytest.MonkeyPatch, eyes: _EyesFactice) -> None:
    import backend.core.agent_registry as registre

    monkeypatch.setattr(registre, "get_agent_registry", lambda: type("R", (), {"get": lambda self, n: eyes})())


def test_un_bail_refuse_se_reessaie_au_lieu_de_partir_sans_description(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    eyes = _EyesFactice(refus=2)
    _registre(monkeypatch, eyes)
    dormir = asyncio.sleep
    monkeypatch.setattr(pj.asyncio, "sleep", lambda s: dormir(0))
    d = pj.deposer([pj.ImageJointe(nom="logo.png", donnees_b64=_png())], tmp_path)
    asyncio.run(pj.decrire(d, "demande"))
    assert eyes.appels == 3
    assert d[0].description == "Une description." and d[0].raison == ""


def test_un_bail_toujours_refuse_finit_dit_dans_l_annexe(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _registre(monkeypatch, _EyesFactice(refus=10**6))
    monkeypatch.setattr(pj, "DELAI_ATTENTE_BAIL_S", 0.0)
    d = pj.deposer([pj.ImageJointe(nom="logo.png", donnees_b64=_png())], tmp_path)
    asyncio.run(pj.decrire(d, "demande"))
    assert d[0].description is None and "BailRefuse" in d[0].raison


def test_joindre_ecrit_l_inventaire_et_augmente_la_demande(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _registre(monkeypatch, _EyesFactice(refus=0))
    texte, d = asyncio.run(pj.joindre([pj.ImageJointe(nom="hero.webp", donnees_b64=_png())], tmp_path,
                                      "Crée un site."))
    assert texte.startswith("Crée un site.\n\n## Images fournies")
    assert "`assets/images/hero.png`" in texte
    assert (tmp_path / "assets/images/IMAGES.md").read_text(encoding="utf-8").strip() == pj.annexe(d)


def test_la_route_refuse_des_images_sans_projet() -> None:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from backend.runs.routes_executions import router

    app = FastAPI()
    app.include_router(router)
    r = TestClient(app).post("/executions", json={
        "mode": "mission", "texte": "Crée un site.",
        "images": [{"nom": "a.png", "donnees_b64": _png()}]})
    assert r.status_code == 422
    assert "exigent un projet" in r.json()["detail"]
