"""La répartition des rôles validée par l'opérateur le 2026-12-29, Swift-Heretic à la place d'Heretic et d'Agent-Venus le 2026-12-30."""
from types import SimpleNamespace

import pytest

from backend.core.config import load_models_config

RETIRES = ("qwen3.8-flash-gyro", "inkling-2-mini", "qwen4-35b-a3b-compact-1m", "qwen4-35b-heretic", "agent-venus")


def test_aucun_role_ne_nomme_un_modele_retire():
    """Trois fois déjà (Spark, Ornith, le 27B), un fichier est parti du disque et le rôle par défaut l'a nommé des semaines."""
    for role, r in load_models_config()["roles"].items():
        assert not str(r["model"]).startswith(RETIRES), role


def test_la_seconde_passe_n_est_pas_celui_qui_a_execute():
    roles = load_models_config()["roles"]
    assert roles["double_check"]["model"] != roles["code"]["model"]
    assert roles["reasoning_escalation"]["model"] != roles["reasoning"]["model"]


def _regime(tmp_path, fenetre: int, libre_mio: int) -> str:
    """Les arguments que le lanceur donne au moteur, avec un `/proc/meminfo` et un lanceur commun de théâtre."""
    import subprocess
    from pathlib import Path

    source = Path("packaging/omarchy/strata-swift-heretic.sh").read_text(encoding="utf-8")
    memoire = tmp_path / "meminfo"
    memoire.write_text(f"MemTotal: 32602112 kB\nMemAvailable: {libre_mio * 1024} kB\n")
    (tmp_path / "strata-swift-heretic.sh").write_text(source.replace("/proc/meminfo", str(memoire)))
    (tmp_path / "strata-qwen4-heretic.sh").write_text('#!/bin/sh\necho "$STRATA_HERETIC_ARGS"\n')
    (tmp_path / "strata-qwen4-heretic.sh").chmod(0o755)
    env = {"PATH": "/usr/bin:/bin", "HOME": str(tmp_path)}
    return subprocess.run(["bash", str(tmp_path / "strata-swift-heretic.sh"), "8199", str(fenetre)],
                          capture_output=True, text=True, check=True, env=env).stdout


@pytest.mark.parametrize("fenetre,libre_mio,leger", [(524288, 23000, False), (524288, 12000, True), (262144, 23000, True)])
def test_swift_heretic_passe_en_leger_quand_la_ram_manque(tmp_path, fenetre, libre_mio, leger):
    """Le chat charge un modèle sans regarder la RAM : la nuit du 2026-12-30, 17 Gio demandés sur une machine déjà occupée, et le
    noyau a tué le moteur. Un secours déclaré au catalogue n'aurait servi à rien : personne ne l'aurait choisi à ce moment-là."""
    args = _regime(tmp_path, fenetre, libre_mio)
    assert ("--mmap-experts" in args, "--resident-experts" in args) == (leger, not leger)
    assert "--vram-reserve-mib 1024" in args, "le bureau garde son Gio de carte dans les deux régimes"


def test_le_studio_et_les_images_prennent_la_version_legere():
    """ComfyUI tient déjà l'essentiel de la RAM : 17 Gio d'experts à côté la videraient."""
    from backend.studio.consigne import REECRIVAIN

    cfg = load_models_config()
    assert cfg["roles"]["vision"]["model"] == REECRIVAIN and cfg["llamacpp"][REECRIVAIN]["ram_gb"] <= 7


@pytest.mark.parametrize("libre,charge,attendu", [(30.0, None, "vision"), (6.0, None, "repli"), (6.0, "vision", "vision"), (None, None, "vision")])
def test_une_image_se_lit_sans_vider_la_ram(monkeypatch, libre, charge, attendu):
    """ComfyUI tient la RAM pendant un rendu : le relecteur du Studio passe alors au modèle qui tient sur la carte."""
    from backend.runtime import llamacpp_server
    from backend.studio import relecteur

    cfg = load_models_config()
    vision = cfg["roles"]["vision"]["model"]
    profil = SimpleNamespace(tag=vision) if charge else None
    monkeypatch.setattr(llamacpp_server, "_ram_disponible_gio", lambda: libre)
    monkeypatch.setattr(llamacpp_server, "get_llamacpp_server_manager", lambda: SimpleNamespace(current_profile=profil))
    monkeypatch.setattr("backend.core.router.ModelRouter.decision_for_role", lambda self, *a, **k: SimpleNamespace(model=vision, num_ctx=1))
    assert relecteur.modele_du_role()[0] == (vision if attendu == "vision" else cfg["llamacpp"][vision]["repli_ram"])


def test_une_image_jugee_ne_reste_pas_en_ram(tmp_path):
    from backend.studio import relecteur

    dossier = tmp_path / "hermes_relecture_abc"
    dossier.mkdir()
    images = [dossier / "a.png", dossier / "b.png"]
    a_l_operateur = tmp_path / "photo.png"
    for i in (*images, a_l_operateur):
        i.write_bytes(b"x")
    relecteur._oublier(str(images[0]))
    assert images[1].exists()
    relecteur._oublier(str(images[1]))
    relecteur._oublier(str(a_l_operateur))
    assert not dossier.exists() and a_l_operateur.exists()
