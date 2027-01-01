"""« Mettre en ligne » (audit E9). Ce qui part est visible d'autres que l'opérateur : ces tests gardent ce qui ne doit pas partir,
l'accord qui porte sur un contenu précis, et l'ancienne version qui reste en ligne quand la nouvelle ne s'ouvre pas."""
from __future__ import annotations

import json
import os

import pytest
import yaml

from backend.sites import mise_en_ligne as m

HOTE = json.dumps({"Self": {"DNSName": "pc.exemple.ts.net."}})


@pytest.fixture()
def bac(tmp_path, monkeypatch):
    monkeypatch.setenv("HERMES_SITES_RACINE", str(tmp_path / "sites"))
    travail = tmp_path / "travail"
    travail.mkdir()
    (travail / "index.html").write_text("<h1>v1</h1>", encoding="utf-8")
    appels: list[list[str]] = []

    def executer(argv):
        appels.append(argv)
        if argv[:2] == ["tailscale", "status"]:
            return 0, HOTE
        return (0, "true") if argv[:2] == ["docker", "inspect"] else (0, "")

    def publier(portee="appareils", *, accord=lambda *a: None, repond=lambda s: True, nom="Vitrine d'Été"):
        return m.publier(str(travail), nom, portee, executer=executer, accord=accord, repond=repond)

    return travail, appels, publier, tmp_path / "sites"


def _servi(racine, site="vitrine-d-ete"):
    return (racine / "www" / site / "index.html").read_text(encoding="utf-8")


def test_mettre_en_ligne_puis_revenir_a_la_version_precedente(bac, monkeypatch):
    travail, appels, publier, racine = bac
    r = publier()
    assert r == {"statut": "en_ligne", "site": "vitrine-d-ete", "adresse": "https://pc.exemple.ts.net:8445/sites/vitrine-d-ete/"}
    premiere = m._servie("vitrine-d-ete")
    (travail / "index.html").write_text("<h1>v2</h1>", encoding="utf-8")
    os.rename(racine / "versions/vitrine-d-ete" / premiere, racine / "versions/vitrine-d-ete/2020-01-01_00h0000")
    m._pointer("vitrine-d-ete", "2020-01-01_00h0000")
    publier()
    assert _servi(racine) == "<h1>v2</h1>"
    m.revenir("vitrine-d-ete", "2020-01-01_00h0000")
    assert _servi(racine) == "<h1>v1</h1>"
    # Le lien doit rester lisible dans le conteneur, où la racine s'appelle autrement.
    assert not os.path.isabs(os.readlink(racine / "www/vitrine-d-ete"))


def test_rien_ne_part_sans_accord_et_l_accord_porte_sur_ce_contenu_la(bac):
    travail, appels, publier, racine = bac
    demandes = []
    attente = lambda *a: demandes.append(a) or {"statut": "accord", "raison": "à valider"}  # noqa: E731
    assert publier("internet", accord=attente)["statut"] == "accord"
    assert not appels and not list((racine / "www").glob("*"))
    (travail / "index.html").write_text("<h1>autre</h1>", encoding="utf-8")
    publier("internet", accord=attente)
    publier("appareils", accord=attente)
    assert len({(d[1], d[2]) for d in demandes}) == 3, "contenu changé ou portée changée : une autre demande"
    assert "TOUT INTERNET" in demandes[0][3]


def test_le_vrai_aegis_demande_toujours_un_humain():
    from backend.security.aegis_engine import ActionRequest, AegisEngine, Verdict
    from backend.security.permission_matrix import PermissionMatrix

    with open("config/security.yaml", encoding="utf-8") as f:
        matrice = PermissionMatrix(yaml.safe_load(f))
    matrice.autonomy_level = "full"
    assert AegisEngine(matrice, []).evaluate(ActionRequest(m.ACTION, "x")).verdict is Verdict.REQUIRE_HUMAN_VALIDATION


def test_ni_secret_ni_dossier_cache_ni_lien_sortant(bac, tmp_path):
    travail, _, publier, racine = bac
    (travail / ".env").write_text("CLE=1", encoding="utf-8")
    (travail / ".git").mkdir()
    (travail / ".git/config").write_text("x", encoding="utf-8")
    (travail / "node_modules").mkdir()
    (travail / "node_modules/a.js").write_text("x", encoding="utf-8")
    for nom in ("NOTES.md", "server.py", "package.json", "data.sqlite"):
        (travail / nom).write_text("interne", encoding="utf-8")
    (tmp_path / "prive.txt").write_text("privé", encoding="utf-8")
    (travail / "lien.txt").symlink_to(tmp_path / "prive.txt")
    publier()
    assert [p.name for p in (racine / "www/vitrine-d-ete").iterdir()] == ["index.html"]
    (travail / "app.js").write_text("const cle = 'sk-or-v1-" + "a1b2" * 16 + "'", encoding="utf-8")
    with pytest.raises(m.MiseEnLigneRefusee, match="clé d'accès"):
        publier()


def test_un_script_qui_manie_un_jeton_n_est_pas_un_secret(bac):
    travail, _, publier, _ = bac
    (travail / "app.js").write_text("const h = {token: lireLeJeton(), password: champ.value}", encoding="utf-8")
    assert publier()["statut"] == "en_ligne"


def test_une_version_qui_ne_s_ouvre_pas_laisse_l_ancienne_en_ligne(bac):
    travail, _, publier, racine = bac
    publier()
    (travail / "index.html").write_text("<h1>cassé</h1>", encoding="utf-8")
    avant = m._servie("vitrine-d-ete")
    os.rename(racine / "versions/vitrine-d-ete" / avant, racine / "versions/vitrine-d-ete/2020-01-01_00h0000")
    m._pointer("vitrine-d-ete", "2020-01-01_00h0000")
    with pytest.raises(m.MiseEnLigneRefusee, match="l'ancienne version reste"):
        publier(repond=lambda s: False)
    assert _servi(racine) == "<h1>v1</h1>"


def test_passer_en_public_ferme_l_ancienne_adresse_et_jamais_le_port_d_hermes(bac):
    _, appels, publier, racine = bac
    publier()
    publier("internet")
    routes = [a for a in appels if a[1] in ("serve", "funnel")]
    assert routes[-2][1] == "funnel" and routes[-1][-1] == "off" and "--https=8445" in routes[-1]
    assert not any(p in x for a in routes for x in a for p in ("--https=443", "--https=8443")), "le jeton du téléphone y est rangé"
    m.retirer("vitrine-d-ete", executer=lambda a: appels.append(a) or (0, ""))
    assert appels[-2][-1] == "off" and appels[-1][:3] == ["docker", "rm", "-f"]
    assert not (racine / "www/vitrine-d-ete").is_symlink() and m._versions("vitrine-d-ete"), "hors ligne, mais les copies restent"


def test_un_site_construit_part_de_son_dossier_de_sortie(bac):
    travail, _, _, _ = bac
    (travail / "dist").mkdir()
    (travail / "dist/index.html").write_text('<script src="/assets/a.js"></script>', encoding="utf-8")
    e = m.examiner(str(travail))
    assert e["dossier"].endswith("/dist") and "chemins relatifs" in e["alertes"][0]
    with pytest.raises(m.MiseEnLigneRefusee, match="page d'accueil"):
        m.examiner(str(travail.parent / "sites"))
