"""2026-12-21 : l'opérateur donne le chemin de Hermes OS, l'agent répond « le projet n'existe physiquement pas sur
cette machine ». Son terminal ne montait que le projet lié, sans le dire à personne."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from backend.security import dossiers_lecture as dl
from config.hooks import terminal_isole as isole


@pytest.fixture
def maison(tmp_path, monkeypatch):
    chez = tmp_path / "maison"
    for d in ("Documents/Obsidian Vault/.obsidian", "Projects/film", ".ssh", "code/.git", "code/src"):
        (chez / d).mkdir(parents=True)
    (chez / "code/.env").write_text("CLE=secret")
    (chez / "code/src/cle.pem").write_text("secret")
    (chez / "code/src/app.py").write_text("print(1)")
    monkeypatch.setattr(Path, "home", lambda: chez)
    monkeypatch.setenv("HOME", str(chez))
    monkeypatch.setenv("HERMES_OS_CODE", str(chez / "code"))
    monkeypatch.setenv("HERMES_DATA_DIR", str(tmp_path / "etat"))
    return chez


def test_le_coffre_et_le_code_sont_ouverts_par_defaut(maison):
    assert [d["nom"] for d in dl.lister()] == ["Coffre Obsidian", "Code de Hermes OS"]


def test_les_cles_et_les_dossiers_caches_sont_masques(maison):
    v = dl.volumes()
    code = maison / "code"
    assert f"{code}:{code}:ro" in v
    assert f"/dev/null:{code / '.env'}:ro" in v
    assert f"/dev/null:{code / 'src/cle.pem'}:ro" in v
    assert any(x.endswith(f":{code / '.git'}:ro") and "/dossier-vide:" in x for x in v)
    assert all(x.endswith(":ro") for x in v)


@pytest.mark.parametrize("chemin", ["~", "~/.ssh", "/", "/etc", "/etc/ssh", "relatif/ici", "~/absent"])
def test_un_dossier_qui_porte_des_identifiants_est_refuse(maison, chemin):
    with pytest.raises(dl.DossierRefuse):
        dl.verifier(chemin)


def test_un_chemin_cite_non_ouvert_est_propose_pas_un_ouvert(maison):
    film = maison / "Projects/film"
    cites = dl.a_proposer(f"Regarde {film}, et \"{maison}/Documents/Obsidian Vault\". Et /inexistant/ici aussi.")
    assert [c["chemin"] for c in cites] == [str(film)]
    dl.ajouter(str(film))
    assert dl.a_proposer(f"Regarde {film}.") == []
    dl.retirer(str(film))
    assert len(dl.lister()) == 2


def test_un_chemin_interdit_dit_pourquoi_au_lieu_de_se_taire(maison):
    (maison / ".ssh/config").write_text("x")
    cites = dl.a_proposer("lis ~/.ssh/config s'il te plaît")
    assert cites and "clés" in cites[0]["refus"]


# ── Le socle isolé ne s'ouvre qu'à la lettre ─────────────────────────────


def _env(volumes: list[str], **plus: str) -> dict[str, str]:
    profil = {**{c: v for c, v in isole.EXIGENCES.items() if v is not None}, "docker_volumes": volumes}
    return {**isole.environnement(profil), **plus}


def test_un_volume_de_lecture_annonce_garde_le_terminal_isole():
    v = ["/data/coffre:/data/coffre:ro", "/dev/null:/data/coffre/.env:ro"]
    assert isole.ecart_de_l_environnement(_env(v, **{isole.VARIABLE_DOSSIERS_LECTURE: json.dumps(v)})) == ""
    # Le même volume sans l'annonce du parent referme le terminal, comme avant.
    assert isole.ecart_de_l_environnement(_env(v)) != ""


@pytest.mark.parametrize("volume", [
    "/data:/data", "/data:/ailleurs:rw", "/dev/null:/data/cle:rw", "/data:/data:rwx", "/data:/ailleurs:ro", "/data:/workspace:ro", "/data:/workspace/x:ro",
    "/:/:ro", "relatif:/data:ro", "/data/../etc:/data/../etc:ro", 3,
])
def test_toute_autre_forme_de_volume_referme_le_terminal(volume):
    v = [volume]
    env = _env([str(volume)], **{isole.VARIABLE_DOSSIERS_LECTURE: json.dumps(v)})
    assert isole.ecart_de_l_environnement(env) != ""


def test_un_modele_en_ligne_ne_recoit_pas_les_dossiers(maison):
    from backend.conversation.contexte_du_tour import _amorce_du_chat

    local, ligne = _amorce_du_chat(""), _amorce_du_chat("", en_ligne=True)
    assert "Obsidian Vault" in local
    assert "Obsidian Vault" not in ligne and "je n'y ai pas accès" in ligne


def test_un_dossier_ouvert_en_ecriture_se_monte_en_ecriture_et_lui_seul(tmp_path, monkeypatch):
    """2026-12-24 : l'opérateur veut pouvoir faire modifier n'importe quel dossier qu'il choisit, sans mode « machine »."""
    monkeypatch.setattr(dl, "_fichier", lambda: tmp_path / "d.json")
    monkeypatch.setattr(dl, "_defauts", lambda: [])
    (tmp_path / "notes" / "brouillons").mkdir(parents=True)
    dl.ajouter(str(tmp_path / "notes"))
    dl.ajouter(str(tmp_path / "notes" / "brouillons"), ecriture=True)
    notes, brouillons = tmp_path / "notes", tmp_path / "notes" / "brouillons"
    assert dl.volumes() == [f"{notes}:{notes}:ro", f"{brouillons}:{brouillons}:rw"]
    assert dl.peut_ecrire(brouillons / "a.md") and not dl.peut_ecrire(notes / "a.md")
    assert not dl.peut_ecrire(brouillons / ".git" / "config")
    env = _env(dl.volumes(), **{isole.VARIABLE_DOSSIERS_LECTURE: json.dumps(dl.volumes())})
    assert isole.ecart_de_l_environnement(env) == ""


def test_le_code_de_hermes_os_ne_s_ouvre_pas_en_ecriture(tmp_path, monkeypatch):
    monkeypatch.setattr(dl, "_fichier", lambda: tmp_path / "d.json")
    monkeypatch.setattr(dl, "_code", lambda: tmp_path / "hermes")
    (tmp_path / "hermes" / "backend").mkdir(parents=True)
    for dossier in (tmp_path / "hermes", tmp_path / "hermes" / "backend", tmp_path):
        with pytest.raises(dl.DossierRefuse):
            dl.ajouter(str(dossier), ecriture=True)


def test_une_sortie_rangee_par_l_agent_se_relit_au_chemin_qu_il_annonce(tmp_path, monkeypatch):
    """2026-12-25 : « Full output saved to ~/.hermes/cache/spillover/… », un chemin absent du conteneur."""
    from types import SimpleNamespace

    from backend.ral.adapters import hermes_agent_acp as acp

    monkeypatch.setenv("HERMES_HOME", str(tmp_path / "agent"))
    monkeypatch.setattr(dl, "volumes", lambda: [])
    # Les fiches de révision et les repères d'une veille s'écrivaient dans le conteneur, jeté avec la conversation (2026-12-27).
    garde = tmp_path / "garde"
    garde.mkdir()
    monkeypatch.setattr(dl, "donnees_des_competences", lambda: garde)
    classe = next(c for c in vars(acp).values() if isinstance(c, type) and "_dossiers_a_monter" in vars(c))
    sorties = tmp_path / "agent" / "cache" / "spillover"
    v = classe._dossiers_a_monter(SimpleNamespace(lecture_operateur=True))
    assert v == [f"{garde}:{garde}:rw", f"{sorties}:{sorties}:ro"] and sorties.is_dir()
    assert isole.ecart_de_l_environnement(_env(v, **{isole.VARIABLE_DOSSIERS_LECTURE: json.dumps(v)})) == ""
    assert classe._dossiers_a_monter(SimpleNamespace(lecture_operateur=False)) == [], "une mission n'y gagne rien"
