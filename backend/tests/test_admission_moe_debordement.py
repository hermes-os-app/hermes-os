"""Règle d'admission des MoE à experts en RAM (2026-10-31, demande de l'opérateur).

Un modèle peut remplir la carte jusqu'au bord (2026-12-27, décision de l'opérateur) : seul le débordement sur la RAM est
refusé. La RAM qu'un MoE déclare, elle, ne doit jamais manger la marge du PC.
"""
from __future__ import annotations

import pytest

from backend.core.config import load_models_config
from backend.runtime.resources.allocation_policy import DefaultAllocationPolicy
from backend.runtime.resources.resource_models import GPUInfo, ResourceSnapshot, ResourceType

GIO = 1024 ** 3


def _carte(utilise_gio: float) -> GPUInfo:
    total = int(15.98 * GIO)
    return GPUInfo(available=True, name="RX 6800", vram_total_bytes=total, vram_used_bytes=int(utilise_gio * GIO),
                   vram_free_bytes=total - int(utilise_gio * GIO), occupation_mesuree=True)


def _snap() -> ResourceSnapshot:
    return ResourceSnapshot(resource_type=ResourceType.VRAM, total_bytes=int(15.98 * GIO), used_bytes=0, free_bytes=0)


def test_un_modele_qui_tient_au_bord_de_la_carte_est_admis():
    """2026-12-27 : Qwen4 (14,72 Gio) était refusé avec 0,80 Gio de bureau, alors que 15,52 tiennent sur 15,98."""
    politique = DefaultAllocationPolicy()
    assert politique.can_allocate(_snap(), _carte(0.80), int(14.72 * GIO), "r", model_name="qwen4-35b-a3b-compact-1m").success
    assert politique.can_allocate(_snap(), _carte(0.91), int(14.80 * GIO), "r", model_name="tiel-coder-35b-a3b-mtp").success


def test_un_modele_qui_deborderait_sur_la_ram_est_refuse():
    """Le débordement ne lève aucune erreur : le modèle répond, dix fois plus lentement. C'est le seul refus qui reste."""
    refus = DefaultAllocationPolicy().can_allocate(_snap(), _carte(1.50), int(14.72 * GIO), "r", model_name="qwen4-35b-a3b-compact-1m")
    assert not refus.success
    assert "déborderait sur la mémoire vive" in refus.reason and "14.72 Gio demandés, 14.48 libres" in refus.reason


def test_seul_un_modele_qui_se_partage_avec_la_ram_en_declare():
    for tag, e in load_models_config()["llamacpp"].items():
        assert "vram_tolerance_pct" not in e, f"{tag} : la tolérance par modèle n'existe plus, la limite est la carte entière"
        if "ram_gb" in e:
            args = " ".join(str(a) for a in e.get("extra_args") or [])
            # 2026-11-12 : Gyro garde ses experts en RAM par son moteur (Strata), pas par un drapeau de llama-server.
            # 2026-12-31 : `placement: auto` laisse au processeur les couches qui ne tiennent pas sur une carte de 8 Go.
            assert "--n-cpu-moe" in args or "--cpu-moe" in args or e.get("lanceur") or e.get("placement") == "auto", (
                f"{tag} déclare de la RAM sans rien y mettre")
        # L'inverse compte autant : un modèle partagé qui tairait sa RAM serait admis sur un PC qui n'en a pas.
        assert e.get("placement") != "auto" or e.get("ram_gb"), f"{tag} se partage avec la RAM sans dire combien"


def _reserve(monkeypatch, gio: float) -> None:
    from backend.core import config

    monkeypatch.setattr(config, "get_settings", lambda: config.Settings(reserve_ram_gio=gio))


def test_la_marge_de_ram_se_regle_par_pc(monkeypatch, tmp_path):
    """2026-12-29 : Swift-Heretic, servi sans peine par le chat, était refusé aux missions par une marge de 6 Gio écrite en
    dur. L'opérateur, qui ne lance rien à côté, l'a ramenée à 2 chez lui ; les autres PC gardent 6."""
    from backend.execution import task_executor as te
    from backend.execution.task_executor import RealTaskExecutor

    ex = RealTaskExecutor.__new__(RealTaskExecutor)
    _charge(monkeypatch, None)
    _meminfo(monkeypatch, tmp_path, 19.8)  # ce qui restait sur la machine de référence, services chargés
    # 2026-12-30 : Swift-Heretic sait s'alléger, le contrat se vérifie sur Mistral, dont les experts restent en RAM.
    mistral = "mistral-5-nano-compact-262k"
    _reserve(monkeypatch, 2.0)
    ex._check_ram_admission(mistral)
    _reserve(monkeypatch, 6.0)
    with pytest.raises(te.RuntimeUnavailableError, match="6 de marge"):
        ex._check_ram_admission(mistral)
    ex._check_ram_admission("swift-heretic-35b-512k")
    _meminfo(monkeypatch, tmp_path, 12.0)
    with pytest.raises(te.RuntimeUnavailableError, match="6.5 Gio"):
        ex._check_ram_admission("swift-heretic-35b-512k")


def test_la_ram_d_un_moe_garde_la_marge_du_pc(monkeypatch, tmp_path):
    from backend.execution import task_executor as te
    from backend.execution.task_executor import RealTaskExecutor

    _reserve(monkeypatch, 6.0)
    ex = RealTaskExecutor.__new__(RealTaskExecutor)

    def meminfo(dispo_gio: float):
        f = tmp_path / "meminfo"
        f.write_text(f"MemTotal: 32000000 kB\nMemAvailable: {int(dispo_gio * 1024 ** 2)} kB\n")
        import builtins
        vrai = builtins.open
        monkeypatch.setattr(builtins, "open", lambda p, *a, **k: vrai(f if p == "/proc/meminfo" else p, *a, **k))

    meminfo(19.0)  # 19 − 12,4 = 6,6 ≥ 6 : admis (12,38 Gio relevés le 2026-12-23, estimés 9,3 jusque-là)
    ex._check_ram_admission("tiel-coder-35b-a3b-mtp")
    meminfo(17.0)  # 17 − 12,4 = 4,6 < 6 : refusé, et dit
    with pytest.raises(te.RuntimeUnavailableError, match="RAM insuffisante"):
        ex._check_ram_admission("tiel-coder-35b-a3b-mtp")
    ex._check_ram_admission("qwen3.8-27b-iq3s-mtp-64k")  # un dense ne déclare pas de RAM : jamais refusé


def test_un_moe_deja_charge_ne_compte_pas_deux_fois_ses_experts(monkeypatch):
    """Ses experts sont déjà hors de `MemAvailable` : les redemander refuserait le modèle qui tourne (défaut trouvé en lisant le refus de m6, qui n'en venait pas : Q2 chargé)."""
    from types import SimpleNamespace

    from backend.execution.task_executor import RealTaskExecutor
    from backend.runtime import llamacpp_server

    ex = RealTaskExecutor.__new__(RealTaskExecutor)
    monkeypatch.setattr(llamacpp_server, "get_llamacpp_server_manager",
                        lambda: SimpleNamespace(current_profile=SimpleNamespace(tag="tiel-coder-35b-a3b-mtp")))
    ex._check_ram_admission("tiel-coder-35b-a3b-mtp")  # lèverait sur toute machine à moins de 15,3 Gio libres


def _meminfo(monkeypatch, tmp_path, dispo_gio: float) -> None:
    import builtins

    f = tmp_path / "meminfo"
    f.write_text(f"MemTotal: 32000000 kB\nMemAvailable: {int(dispo_gio * 1024 ** 2)} kB\n")
    vrai = builtins.open
    monkeypatch.setattr(builtins, "open", lambda p, *a, **k: vrai(f if p == "/proc/meminfo" else p, *a, **k))


def _charge(monkeypatch, tag):
    from types import SimpleNamespace

    from backend.runtime import llamacpp_server

    monkeypatch.setattr(llamacpp_server, "get_llamacpp_server_manager",
                        lambda: SimpleNamespace(current_profile=SimpleNamespace(tag=tag) if tag else None))


def test_gyro_sans_cache_pour_ses_experts_est_refuse_meme_deja_charge(monkeypatch, tmp_path):
    """2026-11-12 : Gyro, chargé, tombe de 33 à 7 tok/s quand le zram prend la RAM de son cache d'experts, sans une erreur.
    L'admission ne regardait la RAM qu'au premier chargement : un modèle déjà servi passait toujours."""
    from backend.execution import task_executor as te
    from backend.execution.task_executor import RealTaskExecutor

    ex = RealTaskExecutor.__new__(RealTaskExecutor)
    gyro = "qwen3.8-flash-gyro-s-262k"
    _charge(monkeypatch, gyro)
    _meminfo(monkeypatch, tmp_path, 18.0)  # chargé : son cache est dans MemAvailable, 18 ≥ 15,5
    ex._check_ram_admission(gyro)
    _meminfo(monkeypatch, tmp_path, 9.0)
    with pytest.raises(te.RuntimeUnavailableError, match="cache d'experts"):
        ex._check_ram_admission(gyro)

    _charge(monkeypatch, None)  # à charger : il lui faut aussi sa RAM propre (7,7 Gio, cache de conversations compris)
    _meminfo(monkeypatch, tmp_path, 20.0)
    with pytest.raises(te.RuntimeUnavailableError, match="cache d'experts"):
        ex._check_ram_admission(gyro)
    _meminfo(monkeypatch, tmp_path, 23.5)  # 7,7 + 15,5 = 23,2 Gio (catalogue du 2026-11-15)
    ex._check_ram_admission(gyro)


def test_un_modele_refuse_faute_de_ram_se_replie_sur_muse_puis_bonsai():
    """Décision Q10 du 2026-11-12 : sans RAM suffisante, un repli visible, Arsenal inchangé. C'était Tiel, puis Qwen4 le
    2026-12-24. Réécrit le 2026-12-29 (répartition validée par l'opérateur) : Mistral sert les rôles, Gyro et Qwen4 partent ;
    Muse puis Bonsai tiennent tout sur la carte, donc aucun des deux ne peut être refusé pour la même raison."""
    from backend.factory import modeles

    cat = load_models_config()["llamacpp"]
    mistral = "mistral-5-nano-compact-262k"
    assert modeles.repli_ressource(mistral) == "muse-glimmer-1.5-30b-262k"
    assert modeles.repli_ressource("muse-glimmer-1.5-30b-262k", (mistral,)) == "bonsai2.5-27b-mtp-196k"
    assert all(not cat[t].get("ram_gb") and not cat[t].get("cache_gb") for t in modeles.REPLIS_SANS_RAM)


def test_le_repli_d_un_modele_qui_voit_voit_aussi():
    """La relecture d'interface passe à Heretic le 2026-12-29 : replié sur Muse, qui ne lit pas d'image, le relecteur aurait
    jugé une page sans la voir."""
    from backend.factory import modeles

    cat = load_models_config()["llamacpp"]
    vision = load_models_config()["roles"]["vision"]["model"]
    repli = modeles.repli_ressource(vision)
    assert repli == cat[vision]["repli_ram"] and cat[repli].get("mmproj")


def test_les_experts_en_ram_ont_leur_propre_memoire():
    """2026-12-23 : lus par `mmap`, ils vivaient dans le cache de fichiers. Chassés par une autre lecture, Tiel tombait de 59
    à 5 tok/s sans une erreur ; le chat mettait 42 s à lire ses consignes."""
    from backend.core.config import load_models_config

    for tag, e in load_models_config()["llamacpp"].items():
        args = [str(a) for a in e.get("extra_args") or []]
        if "--n-cpu-moe" in args:
            assert args[args.index("--load-mode") + 1] == "none", tag
