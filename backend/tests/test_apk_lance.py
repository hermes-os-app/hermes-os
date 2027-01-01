"""Un APK livré s'ouvre sur un émulateur avant d'être déclaré réussi.

Mission Pong (2026-10-08) : `pong.apk` compilait, s'installait, et se
fermait à l'ouverture sur le téléphone de l'opérateur — la vue du jeu
construite avant que l'activité n'ait son contexte.
"""
import json
import subprocess
from pathlib import Path
from types import SimpleNamespace

from backend.mission import apk_lance


def _monter(tmp_path, monkeypatch, mesure):
    (tmp_path / "pong.apk").write_bytes(b"PK")
    monkeypatch.setattr(apk_lance, "_indisponible", lambda: None)

    def faux_docker(commande, **_):
        sortie = commande[commande.index("-v", commande.index("-v") + 1) + 1].split(":")[0]
        (Path(sortie) / "ecran.png").write_bytes(b"png")
        return SimpleNamespace(returncode=0, stdout="journal\n" + json.dumps(mesure), stderr="")

    monkeypatch.setattr(apk_lance, "executer_groupe", faux_docker)


_PLANTAGE = ("FATAL EXCEPTION: main\nProcess: os.hermes.pong\n"
             "java.lang.NullPointerException ... at os.hermes.pong.MainActivity.<init>")


def test_l_apk_de_pong_qui_se_ferme_a_l_ouverture_contredit_le_succes(tmp_path, monkeypatch):
    _monter(tmp_path, monkeypatch, {"etape": "lancee", "paquet": "os.hermes.pong",
                                    "vivant": False, "observation_s": 8,
                                    "plantage": _PLANTAGE})
    r = apk_lance.verdict(str(tmp_path), touches=["pong.apk"])
    assert r["ran"] and apk_lance.contredit(r)
    assert {d["genre"] for d in r["defauts"]} == {"plantage", "ferme_au_lancement"}
    assert "MainActivity.<init>" in r["defauts"][0]["detail"]
    # La capture reste au workspace, hors du diff (`.hermes` est ignoré).
    assert (tmp_path / ".hermes" / "verification" / "pong-ecran.png").is_file()


def test_un_apk_vivant_apres_l_ouverture_ne_contredit_rien(tmp_path, monkeypatch):
    _monter(tmp_path, monkeypatch, {"etape": "lancee", "paquet": "p", "vivant": True,
                                    "observation_s": 8, "plantage": ""})
    r = apk_lance.verdict(str(tmp_path), touches=["pong.apk"])
    assert r["ran"] and not apk_lance.contredit(r)


def test_un_emulateur_qui_ne_demarre_pas_n_est_pas_un_apk_casse(tmp_path, monkeypatch):
    _monter(tmp_path, monkeypatch, {"etape": "demarrage_trop_long", "detail": "..."})
    r = apk_lance.verdict(str(tmp_path), touches=["pong.apk"])
    assert r["ran"] is False and not apk_lance.contredit(r)


def test_un_conteneur_tue_au_dela_du_delai_ne_conclut_rien(tmp_path, monkeypatch):
    (tmp_path / "pong.apk").write_bytes(b"PK")
    monkeypatch.setattr(apk_lance, "_indisponible", lambda: None)

    def trop_long(commande, **_):
        raise subprocess.TimeoutExpired(commande, 1)

    monkeypatch.setattr(apk_lance, "executer_groupe", trop_long)
    monkeypatch.setattr(apk_lance.subprocess, "run", lambda *a, **k: None)
    r = apk_lance.verdict(str(tmp_path), touches=["pong.apk"])
    assert r["ran"] is False and not apk_lance.contredit(r)


def test_sans_kvm_ni_image_on_ne_mesure_pas(tmp_path, monkeypatch):
    (tmp_path / "pong.apk").write_bytes(b"PK")
    monkeypatch.setattr(apk_lance, "_indisponible", lambda: "image absente")
    assert apk_lance.verdict(str(tmp_path), touches=["pong.apk"]) == {
        "ran": False, "reason": "image absente"}


def test_seuls_les_apk_touches_hors_build_sont_ouverts(tmp_path):
    (tmp_path / "app" / "build").mkdir(parents=True)
    (tmp_path / "app" / "build" / "app-debug.apk").write_bytes(b"PK")
    (tmp_path / "MainActivity.kt").write_text("x")
    assert apk_lance.verdict(str(tmp_path),
                             touches=["MainActivity.kt", "app/build/app-debug.apk"]) is None


def test_la_verification_de_mission_porte_le_lancement(tmp_path, monkeypatch):
    from backend.mission import verification

    (tmp_path / "pong.apk").write_bytes(b"ancien")
    avant = verification.snapshot(str(tmp_path))
    (tmp_path / "pong.apk").write_bytes(b"nouveau")
    monkeypatch.setattr(apk_lance, "verdict", lambda racine, touches=None: {
        "ran": True, "defauts": [{"apk": "pong.apk", "genre": "plantage"}]})
    r = verification.verify("m", True, str(tmp_path), avant,
                            verification.snapshot(str(tmp_path)))
    assert r.apk_ne_se_lance_pas and r.contradicted
    assert r.as_dict()["apk"]["defauts"][0]["genre"] == "plantage"


def test_le_journal_dit_que_l_apk_se_ferme():
    from backend.mission.journal import _ligne_apk

    assert "plantage" in _ligne_apk({"ran": True, "defauts": [
        {"apk": "pong.apk", "genre": "plantage"}]})
    assert "non lancé" in _ligne_apk({"ran": False, "reason": "image absente"})
