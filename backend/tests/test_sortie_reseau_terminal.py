"""Décision du 2026-10-21 : le terminal isolé sort par un proxy à liste blanche
au lieu de n'avoir aucun réseau. Chaque écart reste une fermeture du terminal."""
import asyncio
import importlib.util
import json
from pathlib import Path

import pytest

from config.hooks import terminal_isole as ti
from backend.runtime import proxy_sortie

RACINE = Path(__file__).resolve().parents[2]


def _profil_filtre(**surcharge):
    base = {**ti.EXIGENCES, "docker_network": True, "docker_volumes": list(ti.CACHES_PAQUETS),
            "docker_extra_args": list(ti.EXTRA_ARGS_FILTRE), "docker_env": dict(ti.ENV_FILTRE)}
    return {**{k: ([] if v is None else v) for k, v in base.items()}, **surcharge}


# ── le profil : deux formes isolées, rien d'autre ──────────────────────

def test_le_profil_filtre_exact_isole():
    assert ti.ecart_du_profil(_profil_filtre()) == ""


@pytest.mark.parametrize("surcharge", [
    {"docker_extra_args": []},                                    # réseau true sans le réseau interne
    {"docker_extra_args": ["--network", "bridge"]},               # Internet complet
    {"docker_extra_args": ["--network", "host"]},
    {"docker_extra_args": ["--network", ti.RESEAU_FILTRE, "--privileged"]},
    {"docker_env": {}},                                           # pas de proxy posé
    {"docker_env": {**ti.ENV_FILTRE, "AWS_SECRET": "x"}},         # variable en plus
    {"docker_env": {**ti.ENV_FILTRE, "HTTPS_PROXY": "http://autre:3128"}},
    {"docker_volumes": ["/home:/h"]},
    {"docker_volumes": []},                                       # caches exigés à la lettre
])
def test_chaque_ecart_du_profil_filtre_referme_le_terminal(surcharge):
    assert ti.ecart_du_profil(_profil_filtre(**surcharge)) != ""


def test_docker_network_true_seul_reste_un_relachement():
    sans = {**{k: ([] if v is None else v) for k, v in ti.EXIGENCES.items()}, "docker_network": True}
    assert "docker_network true exige" in ti.ecart_du_profil(sans)


def test_l_environnement_du_profil_filtre_est_accepte_et_se_verifie():
    env = ti.environnement(_profil_filtre())
    assert ti.ecart_de_l_environnement(env) == ""
    env["TERMINAL_DOCKER_ENV"] = json.dumps({"HTTPS_PROXY": "http://x:1"})
    assert ti.ecart_de_l_environnement(env) != ""


def test_le_mode_sans_reseau_reste_isole():
    ferme = {k: ([] if v is None else v) for k, v in ti.EXIGENCES.items()}
    assert ti.ecart_du_profil(ferme) == ""


# ── le proxy : liste blanche, jamais une fin de chaîne ─────────────────

def _charger_proxy():
    spec = importlib.util.spec_from_file_location("proxy_sortie_script", RACINE / "config/docker/proxy/proxy.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


@pytest.fixture(scope="module")
def px():
    return _charger_proxy()


def test_hote_autorise_exact_et_sous_domaines_seulement(px):
    d = ["github.com", "*.pythonhosted.org"]
    assert px.hote_autorise("github.com", d)
    assert px.hote_autorise("files.pythonhosted.org", d)
    assert not px.hote_autorise("evilgithub.com", d)         # pas une fin de chaîne
    assert not px.hote_autorise("github.com.evil.io", d)
    assert not px.hote_autorise("pythonhosted.org", d)       # le joker ne couvre pas la racine
    assert px.hote_autorise("GitHub.com.", d)                # casse et point final


@pytest.mark.parametrize("ip", ["127.0.0.1", "10.0.0.5", "172.17.0.1", "192.168.1.1",
                                "169.254.169.254", "::1", "0.0.0.0"])
def test_une_adresse_non_publique_est_interdite(px, ip):
    assert px.adresse_interdite(ip)


def test_une_adresse_publique_passe(px):
    assert not px.adresse_interdite("140.82.121.3")


def test_liste_illisible_refuse_tout(px, tmp_path):
    px._cache["mtime"] = None
    assert px.charger_liste(str(tmp_path / "absente.json"))["domaines"] == []


async def _requete(px, requete: bytes, resoudre):
    serveur = await asyncio.start_server(lambda r, w: px.traiter(r, w, resoudre), "127.0.0.1", 0)
    port = serveur.sockets[0].getsockname()[1]
    async with serveur:
        r, w = await asyncio.open_connection("127.0.0.1", port)
        w.write(requete)
        await w.drain()
        reponse = await asyncio.wait_for(r.read(2000), 5)
        w.close()
    return reponse.decode()


def test_domaine_refuse_avec_un_message_qui_dit_que_ce_n_est_pas_le_code(px, tmp_path, monkeypatch):
    liste = tmp_path / "l.json"
    liste.write_text(json.dumps({"domaines": ["pypi.org"], "ports": [443]}))
    monkeypatch.setattr(px, "LISTE", str(liste))
    monkeypatch.setattr(px, "JOURNAL", str(tmp_path / "j.jsonl"))
    px._cache["mtime"] = None
    monkeypatch.setattr(px, "charger_liste", lambda chemin=str(liste): px.__dict__["_orig"](chemin))
    monkeypatch.setitem(px.__dict__, "_orig", _charger_proxy().charger_liste)
    rep = asyncio.run(_requete(px, b"CONNECT example.com:443 HTTP/1.1\r\n\r\n", lambda h, p: []))
    assert rep.startswith("HTTP/1.1 403")
    assert "pas une erreur de code" in rep


def test_hote_autorise_mais_resolu_en_prive_est_refuse(px, tmp_path, monkeypatch):
    liste = tmp_path / "l.json"
    liste.write_text(json.dumps({"domaines": ["pypi.org"], "ports": [443]}))
    monkeypatch.setattr(px, "charger_liste", lambda chemin=None: {"domaines": ["pypi.org"], "ports": [443]})
    monkeypatch.setattr(px, "JOURNAL", str(tmp_path / "j.jsonl"))
    rep = asyncio.run(_requete(px, b"CONNECT pypi.org:443 HTTP/1.1\r\n\r\n",
                               lambda h, p: [(0, 0, 0, "", ("10.0.0.7", 443))]))
    assert rep.startswith("HTTP/1.1 403") and "privee" in rep


def test_seul_connect_passe(px, tmp_path, monkeypatch):
    monkeypatch.setattr(px, "JOURNAL", str(tmp_path / "j.jsonl"))
    rep = asyncio.run(_requete(px, b"GET http://pypi.org/ HTTP/1.1\r\n\r\n", lambda h, p: []))
    assert rep.startswith("HTTP/1.1 405")


# ── la liste de l'opérateur ────────────────────────────────────────────

@pytest.fixture
def etat_isole(tmp_path, monkeypatch):
    monkeypatch.setattr(proxy_sortie, "dossier", lambda: tmp_path)
    return tmp_path


def test_ajouter_puis_retirer_un_domaine(etat_isole):
    assert proxy_sortie.ajouter("Docs.Rust-Lang.org") == "docs.rust-lang.org"
    assert "docs.rust-lang.org" in proxy_sortie.liste_effective()["domaines"]
    assert "docs.rust-lang.org" in json.loads((etat_isole / "liste.json").read_text())["domaines"]
    assert proxy_sortie.retirer("docs.rust-lang.org") is True
    assert "docs.rust-lang.org" not in proxy_sortie.liste_effective()["domaines"]


@pytest.mark.parametrize("mauvais", ["*", "*.com", "*.github.io", "10.0.0.1", "localhost",
                                     "a b.com", "http://x.com", "x..com", ""])
def test_un_domaine_trop_large_ou_invalide_est_refuse(etat_isole, mauvais):
    with pytest.raises(proxy_sortie.DomaineInvalide):
        proxy_sortie.ajouter(mauvais)


def test_la_liste_livree_est_valide_et_courte():
    d = proxy_sortie.liste_livree()
    assert 10 < len(d["domaines"]) < 60 and d["ports"] == [443]


# ── le lanceur : le socle reste fermé tant que le proxy ne tourne pas ──

def test_le_lanceur_ouvre_la_sortie_filtree_seulement_si_le_proxy_tourne(monkeypatch):
    from backend.ral.adapters import lanceur_agent

    monkeypatch.setattr(ti, "reseau_filtre_pret", lambda *a, **k: True)
    env = lanceur_agent.environnement_terminal()
    assert env["TERMINAL_DOCKER_NETWORK"] == "true"
    assert json.loads(env["TERMINAL_DOCKER_EXTRA_ARGS"]) == ["--network", ti.RESEAU_FILTRE]
    assert ti.ecart_de_l_environnement(env) == ""


def test_sans_proxy_le_terminal_retombe_sans_reseau_jamais_sur_un_reseau_ouvert(monkeypatch):
    from backend.ral.adapters import lanceur_agent

    monkeypatch.setattr(ti, "reseau_filtre_pret", lambda *a, **k: False)
    env = lanceur_agent.environnement_terminal()
    assert env["TERMINAL_DOCKER_NETWORK"] == "false"
    assert json.loads(env["TERMINAL_DOCKER_EXTRA_ARGS"]) == []
    assert ti.ecart_de_l_environnement(env) == ""


def test_le_profil_du_depot_demande_la_sortie_filtree():
    import yaml

    profil = yaml.safe_load((RACINE / "config/hermes-agent-managed/config.yaml").read_text(encoding="utf-8"))
    assert profil["sortie_reseau"] == "filtree"
    assert profil["terminal"]["docker_network"] is False   # le socle reste fermé


# ── les caches : une liste fermée de volumes nommés ───────────────────

def test_le_profil_filtre_monte_exactement_les_caches_et_rien_d_autre():
    assert ti.ecart_du_profil(_profil_filtre(docker_volumes=list(ti.CACHES_PAQUETS))) == ""
    for mauvais in (["/home/alice:/h"], ti.CACHES_PAQUETS + ["/etc:/e:ro"], ["hermes-os-cache-pip:/etc"], []):
        assert ti.ecart_du_profil(_profil_filtre(docker_volumes=mauvais)) != "", mauvais


def test_aucun_volume_n_est_un_chemin_de_l_hote():
    assert all(not c.startswith("/") for c in ti.CACHES_PAQUETS)
