"""Le lanceur Qwen4 pose ses réglages après la conversion de Strata (2026-12-24).

Depuis la 0.2.35, `setup.py --move-to-main` réécrit les arguments du moteur. Ceux que le lanceur ajoutait avant
disparaissaient sans un mot : la place laissée au bureau n'arrivait jamais au moteur, qui montait la carte à 15,9 Gio sur
15,98 et tombait à 23 tok/s dès qu'une page animée s'ouvrait ; un essai l'a même jugée « sans effet ».

On lance une copie du script sur une fausse installation dont la conversion efface les arguments, comme la vraie. Moteur,
modèle et serveur y sont des fichiers vides ou des doublures : rien ne peut charger la carte, ce que la garde de
`conftest.py` admet pour un script du dossier temporaire.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

LANCEUR = Path(__file__).resolve().parents[2] / "packaging" / "omarchy" / "strata-qwen4.sh"
pytestmark = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="lanceur bash de l'installation Linux")

_CONVERSION = """import json, sys
# --move-to-main
f = sys.argv[-1]; c = json.load(open(f))
c["exe"] = "component:strata-q4exp"; c["args"] = ["--serve", "--pack", "converti", "--max-context", "1048576"]
json.dump(c, open(f, "w"), indent=1)
"""
_SERVEUR = """import json, os, sys
f = sys.argv[sys.argv.index("--config") + 1]
print(json.dumps({"config": json.load(open(f)), "table": os.environ.get("STRATA_ROCBLAS_TUNING"),
                  "copie": os.environ.get("STRATA_Q8_PACKED")}))
"""


def _lancer(racine: Path, *, conversion: bool = True, **env: str) -> dict:
    moteur, pack = racine / "actif", racine / "packs" / "qwen4-35b-a3b"
    for f, texte in {
        moteur / "terminal" / "setup.py": _CONVERSION if conversion else "",
        moteur / "terminal" / "serve" / "server.py": _SERVEUR,
        moteur / "bin" / "strata-q4-lite": "", moteur / "bin" / "strata-q4exp": "",
        pack / "Qwen4-35B-A3B-Compact.strata": "", pack / "Qwen4-35B-A3B-PLE-Q4.gguf": "",
        pack / "tokenizer" / "vocab.json": "{}",
    }.items():
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(texte, encoding="utf-8")
        f.chmod(0o755)
    (moteur / "venv" / "bin").mkdir(parents=True, exist_ok=True)
    python = moteur / "venv" / "bin" / "python"
    if not python.exists():
        python.symlink_to(sys.executable)
    copie = racine / LANCEUR.name
    copie.write_text(LANCEUR.read_text(encoding="utf-8"), encoding="utf-8")
    propre = {k: v for k, v in os.environ.items() if not k.startswith("STRATA_")}
    r = subprocess.run(["bash", str(copie), "8199", "1048576"], capture_output=True, text=True, timeout=60,
                       env=propre | {"HERMES_OS_STRATA": str(racine), "XDG_RUNTIME_DIR": str(racine / "run"),
                                     "HERMES_STRATA_SANS_SCOPE": "1"} | env)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout.strip().splitlines()[-1])


def _valeur(args: list[str], cle: str) -> str:
    assert args.count(cle) == 1, args
    return args[args.index(cle) + 1]


@pytest.mark.parametrize("version, reserve", [("v0.2.35", "1700"), ("v0.2.41", "1450"), ("v0.3.0", "1450")])
def test_la_place_du_bureau_survit_a_la_conversion(tmp_path: Path, version: str, reserve: str) -> None:
    """La 0.2.41 ajoute d'elle-même 256 Mio à la réserve : la même place au bureau s'y demande avec 1450. Un retour à
    l'ancien moteur, en un clic, doit retrouver 1700, sinon la carte monte à 15 Gio."""
    (tmp_path / "actif").mkdir()
    (tmp_path / "actif" / "VERSION").write_text(f"Strata {version}, HIP gfx1030, compilé ici\n")
    args = _lancer(tmp_path)["config"]["args"]
    assert "--pack" in args, "la conversion n'a pas eu lieu : l'essai ne prouverait rien"
    assert _valeur(args, "--vram-reserve-mib") == reserve


def test_la_seconde_copie_des_matrices_ne_chasse_plus_les_experts(tmp_path: Path) -> None:
    """La 0.2.41 la garde d'office : 1 275 Mio, les deux tiers des experts hors de la carte, 50 tok/s au lieu de 75, sans
    un message d'erreur (2026-12-24). L'essai de la mise à jour, qui ne juge le débit que d'Inkling, l'aurait laissée passer."""
    assert _lancer(tmp_path)["copie"] == "0"


def test_un_reglage_de_banc_arrive_au_moteur_et_remplace_celui_du_lanceur(tmp_path: Path) -> None:
    args = _lancer(tmp_path, STRATA_QWEN4_ARGS="--prefill 8192 --vram-reserve-mib 900 --kv-grow")["config"]["args"]
    assert _valeur(args, "--prefill") == "8192"
    assert _valeur(args, "--vram-reserve-mib") == "900"
    assert "--kv-grow" in args


def test_sans_conversion_l_ancien_moteur_ne_recoit_pas_une_option_qu_il_ignore(tmp_path: Path) -> None:
    assert "--vram-reserve-mib" not in _lancer(tmp_path, conversion=False)["config"]["args"]


def test_la_table_mesuree_ici_n_est_donnee_que_si_elle_existe(tmp_path: Path) -> None:
    assert _lancer(tmp_path)["table"] is None
    (tmp_path / "tables-rocblas").mkdir()
    assert _lancer(tmp_path)["table"] == str(tmp_path / "tables-rocblas")


@pytest.mark.parametrize("version_recente", [True, False])
def test_mistral_coupe_le_cache_en_ram_des_versions_qui_l_ont(tmp_path: Path, version_recente: bool) -> None:
    """2026-12-29 : sous la 0.2.45, ce cache activé d'office faisait tomber Mistral au premier texte long. Une version qui ne
    connaît pas l'option refuserait de démarrer."""
    moteur, pack = tmp_path / "actif", tmp_path / "packs" / "mistral-5-nano"
    for f, texte in {
        moteur / "terminal" / "serve" / "server.py": _SERVEUR,
        moteur / "terminal" / "serve" / "nemochonk_kind.py": 'if "--kv-resident" not in args: ...' if version_recente else "",
        moteur / "bin" / "strata-nemochonk": "", pack / "NemoChonk-Nano-95B-A7B-Compact.strata": "",
        pack / "NemoChonk-Nano-95B-A7B-Vision.strata": "", pack / "tokenizer" / "tokenizer.json": "{}",
    }.items():
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(texte, encoding="utf-8")
        f.chmod(0o755)
    (moteur / "venv" / "bin").mkdir(parents=True)
    (moteur / "venv" / "bin" / "python").symlink_to(sys.executable)
    copie = tmp_path / "strata-mistral.sh"
    copie.write_text(LANCEUR.with_name("strata-mistral.sh").read_text(encoding="utf-8"), encoding="utf-8")
    propre = {k: v for k, v in os.environ.items() if not k.startswith("STRATA_")}
    r = subprocess.run(["bash", str(copie), "8199", "262144"], capture_output=True, text=True, timeout=60,
                       env=propre | {"HERMES_OS_STRATA": str(tmp_path), "XDG_RUNTIME_DIR": str(tmp_path / "run"),
                                     "HERMES_STRATA_SANS_SCOPE": "1"})
    assert r.returncode == 0, r.stderr
    args = json.loads(r.stdout.strip().splitlines()[-1])["config"]["args"]
    assert (args[-4:] == ["--kv-resident", "0", "--spec", "0"]) is version_recente and "--kv" in args
