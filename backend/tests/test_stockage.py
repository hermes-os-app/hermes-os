"""Audit C8 (2026-12-23) : 322 Go de modèles, et rien ne disait lequel ne servait plus. L'assistant propose de les
déplacer ou de les jeter : ces tests gardent les trois fautes qui coûteraient un modèle ou une heure de téléchargement."""
from __future__ import annotations

import json
import os
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from backend.stockage import disques, gestes, inventaire as inv


@pytest.fixture
def disque(tmp_path, monkeypatch):
    """Un « ~/AI » d'essai, des seuils à l'échelle, et un second disque qui est un dossier."""
    ia, hdd, etat_, strata = tmp_path / "AI", tmp_path / "hdd", tmp_path / "etat", tmp_path / "strata"
    for d in (ia / "Models" / "GGUF", hdd, etat_, strata / "packs"):
        d.mkdir(parents=True)
    monkeypatch.setattr(inv, "MODELE_MIN", 1000)
    monkeypatch.setattr(inv, "DOSSIER_MIN", 1000)
    monkeypatch.setattr(inv, "racines_des_modeles", lambda: [ia])
    monkeypatch.setattr(inv, "_strata", lambda: strata)
    monkeypatch.setattr(inv, "_cache", lambda: tmp_path / "releve.json")
    monkeypatch.setattr(inv.etat, "racine", lambda: etat_)
    monkeypatch.setattr(inv, "_dates_par_etiquette", lambda: {})
    monkeypatch.setattr(inv, "_studio", lambda: ({}, {}))
    monkeypatch.setattr(inv, "_textes_du_projet", lambda: {})
    monkeypatch.setattr(inv, "_fichiers_par_etiquette", lambda: {})
    monkeypatch.setattr(inv, "_roles_par_etiquette", lambda: {})
    monkeypatch.setattr(gestes, "autres_disques", lambda _r: [{"point": str(hdd), "libre": 10 ** 12, "total": 10 ** 12}])
    monkeypatch.setattr(gestes, "_studio_actif", lambda: False)
    gestes._derniers.clear()
    return SimpleNamespace(ia=ia, gguf=ia / "Models" / "GGUF", hdd=hdd, etat=etat_, strata=strata)


def _modele(dossier: Path, nom: str, taille: int = 5000) -> Path:
    f = dossier / nom
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_bytes(os.urandom(taille))
    return f


def _elements():
    return {e["nom"]: e for e in inv.detailler(inv.relever()["elements"])}


def _attendre_la_fin():
    fin = time.monotonic() + 5
    while (gestes._courant is not None or inv.releve_en_cours()) and time.monotonic() < fin:
        time.sleep(0.02)


# ── Le relevé ──────────────────────────────────────────────────────────

def test_les_fragments_font_un_modele_et_un_gros_dossier_se_nomme_une_fois(disque):
    _modele(disque.gguf, "gros-00001-of-00002.gguf")
    _modele(disque.gguf, "gros-00002-of-00002.gguf", 3000)
    _modele(disque.ia / "depthflow" / ".venv" / "lib", "torch.so")
    (disque.ia / "depthflow" / ".venv" / "pyvenv.cfg").write_text("")
    e = _elements()
    assert e["gros.gguf"]["octets"] == 8000 and len(e["gros.gguf"]["fichiers"]) == 2
    assert e["depthflow/.venv"]["genre"] == "dossier"
    assert not [n for n in e if n.endswith(("lib", "depthflow"))]


def test_l_ecran_ne_parcourt_jamais_le_disque(disque, monkeypatch):
    """300 Go relus à chaque ouverture de l'Arsenal : la requête lit le cache et lance le relevé à part."""
    monkeypatch.setattr(inv, "relever", lambda: pytest.fail("relevé fait pendant la requête"))
    lances = []
    monkeypatch.setattr(inv, "relever_en_fond", lambda: lances.append(1))
    assert gestes.vue()["elements"] == [] and lances == [1]


def test_un_disque_noatime_ne_fait_pas_passer_un_modele_pour_oublie(disque, monkeypatch):
    f = _modele(disque.gguf, "a.gguf")
    os.utime(f, (1_700_000_000, 1_700_000_000))
    monte = lambda options: [SimpleNamespace(device="/dev/x", mountpoint="/", opts=options)]  # noqa: E731
    monkeypatch.setattr("psutil.disk_partitions", lambda all=False: monte("rw,noatime"))
    assert _elements()["a.gguf"]["utilise_le"] is None
    monkeypatch.setattr("psutil.disk_partitions", lambda all=False: monte("rw,relatime"))
    assert _elements()["a.gguf"]["utilise_source"] == "acces"


def test_le_registre_prime_sur_la_date_d_acces(disque, monkeypatch):
    f = _modele(disque.gguf, "a.gguf")
    monkeypatch.setattr(inv, "_fichiers_par_etiquette", lambda: {"tag-a": [str(f)]})
    monkeypatch.setattr(inv, "_dates_par_etiquette", lambda: {"tag-a": (1_790_000_000.0, "chat")})
    e = _elements()["a.gguf"]
    assert (e["utilise_le"], e["utilise_source"], e["etiquettes"]) == (1_790_000_000.0, "chat", ["tag-a"])


def test_les_vraies_sources_de_roles_et_de_citations_se_lisent():
    """Une source renommée rendrait tous les modèles « sans rôle », donc jetables."""
    roles = inv._roles_par_etiquette()
    assert any("jarvis" in r for r in roles.values()) and any("code" in r for r in roles.values())
    assert "config/models.yaml" in inv._textes_du_projet()
    assert inv._studio()[0]


def test_un_sous_volume_du_meme_disque_n_est_pas_un_second_disque(monkeypatch, tmp_path):
    parts = [SimpleNamespace(device="/dev/a", mountpoint=m, opts="rw") for m in ("/", "/home")]
    monkeypatch.setattr("psutil.disk_partitions", lambda all=False: parts)
    assert disques.autres_disques(Path("/")) == []


# ── Ce qui ne se touche pas ────────────────────────────────────────────

def _refus(e, geste="jeter", ouverts=frozenset(), studio=False):
    return gestes.refus(e, geste, set(ouverts), studio)


def test_un_modele_qui_sert_ne_se_touche_pas(disque):
    f = _modele(disque.gguf, "a.gguf")
    e = _elements()["a.gguf"]
    assert _refus(e) == "" and _refus(e, "deplacer") == ""
    assert "rôle" in _refus({**e, "roles": ["code"]})
    assert "s'en sert en ce moment" in _refus(e, ouverts={str(f)})
    assert "file du Studio" in _refus({**e, "traitements": ["Brouillon H3"]}, studio=True)


def test_un_fichier_vraiment_ouvert_est_vu(disque):
    f = _modele(disque.gguf, "a.gguf")
    with open(f, "rb"):
        assert str(f) in inv.fichiers_ouverts()
    assert str(f) not in inv.fichiers_ouverts()


def test_l_etat_de_hermes_os_se_mesure_sans_geste(disque):
    _modele(disque.etat / "db", "hermes.db")
    e = _elements()["etat/db"]
    assert "appartient à Hermes OS" in _refus(e) and "appartient à Hermes OS" in _refus(e, "deplacer")


def test_un_chemin_hors_du_releve_ou_un_nom_mal_recopie_est_refuse(disque):
    f = _modele(disque.gguf, "a.gguf")
    inv.relever()
    with pytest.raises(gestes.GesteRefuse, match="relevé"):
        gestes.demander("/etc/passwd", "jeter", "passwd")
    with pytest.raises(gestes.GesteRefuse, match="nom exact"):
        gestes.demander(str(f), "jeter", "b.gguf")
    with pytest.raises(gestes.GesteRefuse, match="pas branché"):
        gestes.demander(str(f), "deplacer", "a.gguf", "/etc")


# ── Déplacer ───────────────────────────────────────────────────────────

def test_deplacer_laisse_un_lien_qui_rend_le_meme_contenu(disque):
    f = _modele(disque.gguf, "a.gguf")
    contenu = f.read_bytes()
    gestes.deplacer(f, disque.hdd / "x" / "a.gguf")
    assert f.is_symlink() and f.read_bytes() == contenu
    assert not list(disque.hdd.rglob("*.partiel")) and not list(disque.gguf.glob(".*.lien"))
    assert "déjà sur un autre disque" in _refus(_elements()["a.gguf"], "deplacer")


def test_une_copie_abimee_ne_remplace_jamais_l_original(disque, monkeypatch):
    f = _modele(disque.gguf, "a.gguf")
    monkeypatch.setattr(gestes, "_somme", lambda p: "autre")
    with pytest.raises(gestes.GesteRefuse, match="ne correspond pas"):
        gestes.deplacer(f, disque.hdd / "a.gguf")
    assert f.is_file() and not f.is_symlink() and not list(disque.hdd.iterdir())


def test_un_fichier_ouvert_pendant_la_copie_reste_en_place(disque, monkeypatch):
    f = _modele(disque.gguf, "a.gguf")
    monkeypatch.setattr(inv, "fichiers_ouverts", lambda: {str(f)})
    with pytest.raises(gestes.GesteRefuse, match="vient d'ouvrir"):
        gestes.deplacer(f, disque.hdd / "a.gguf")
    assert not f.is_symlink()


# ── Aegis ──────────────────────────────────────────────────────────────

@pytest.fixture
def aegis(monkeypatch, fake_ollama_client, models_config):
    from backend.agents.aegis import AegisAgent
    from backend.core.message_bus import get_message_bus
    from backend.core.router import ModelRouter

    get_message_bus.cache_clear()
    a = AegisAgent(fake_ollama_client, ModelRouter(models_config), models_config)
    monkeypatch.setattr(gestes, "_aegis", lambda: a)
    yield a
    get_message_bus.cache_clear()


def test_rien_ne_bouge_avant_l_accord_puis_le_geste_part_seul(disque, aegis):
    from backend.runs.suite_des_accords import apres_decision

    f = _modele(disque.gguf, "a.gguf")
    inv.relever()
    r = gestes.demander(str(f), "deplacer", "a.gguf", str(disque.hdd))
    assert r["statut"] == "approbation_requise" and not f.is_symlink()
    [demande] = aegis.list_approvals(status="pending")
    assert demande["action_type"] == "file_move" and "a.gguf" in demande["description"]
    assert apres_decision(aegis.decide_approval(demande["id"], approved=True))["suite"] == "stockage"
    fin = time.monotonic() + 5
    while not gestes._derniers and time.monotonic() < fin:
        time.sleep(0.02)
    _attendre_la_fin()
    assert gestes._derniers[0]["fait"] and f.is_symlink()


def test_un_role_donne_entre_la_demande_et_l_accord_arrete_le_geste(disque, aegis, monkeypatch):
    f = _modele(disque.gguf, "a.gguf")
    inv.relever()
    gestes.demander(str(f), "jeter", "a.gguf")
    [demande] = aegis.list_approvals(status="pending")
    accord = aegis.decide_approval(demande["id"], approved=True)
    monkeypatch.setattr(inv, "_fichiers_par_etiquette", lambda: {"t": [str(f)]})
    monkeypatch.setattr(inv, "_roles_par_etiquette", lambda: {"t": ["code"]})
    gestes._reprendre(accord)
    assert f.exists() and "rôle" in gestes._derniers[0]["detail"]


def test_seul_l_assistant_peut_demander_hors_de_la_liste_blanche(disque, aegis):
    """L'élargissement ne doit pas donner à l'agent le droit de demander la suppression d'un modèle."""
    from backend.security.aegis_engine import ActionRequest, Verdict

    f = str(_modele(disque.gguf, "a.gguf"))
    verdict = lambda qui, quoi: aegis.evaluate(ActionRequest(  # noqa: E731
        action_type=quoi, description="x", target_path=f, requesting_agent=qui)).verdict
    assert verdict("atlas", "file_delete") is Verdict.DENY
    assert verdict(gestes.DEMANDEUR, "file_write") is Verdict.DENY
    assert verdict(gestes.DEMANDEUR, "file_delete") is Verdict.REQUIRE_HUMAN_VALIDATION


def test_la_corbeille_du_systeme_est_appelee_et_verifiee(disque, monkeypatch):
    f = _modele(disque.gguf, "a.gguf")
    appels = []
    monkeypatch.setattr(gestes.shutil, "which", lambda n: "/usr/bin/gio")
    monkeypatch.setattr(gestes.subprocess, "run", lambda cmd, **k: appels.append(cmd) or SimpleNamespace(returncode=0, stderr=""))
    with pytest.raises(gestes.GesteRefuse, match="refusé"):  # code 0, fichier toujours là : ce n'est pas un succès
        gestes.jeter(f)
    assert appels == [["/usr/bin/gio", "trash", "--", str(f)]]


def test_la_route_rend_le_refus_en_clair(disque):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from backend.stockage.routes import router

    f = _modele(disque.gguf, "a.gguf")
    inv.relever()
    app = FastAPI()
    app.include_router(router)
    client = TestClient(app)
    d = client.get("/stockage").json()
    assert d["elements"][0]["nom"] == "a.gguf" and d["elements"][0]["refus"] == {"deplacer": "", "jeter": ""}
    r = client.post("/stockage/gestes", json={"chemin": str(f), "geste": "jeter", "confirmation": "non"})
    assert r.status_code == 409 and "nom exact" in r.json()["detail"]
    json.dumps(d)
