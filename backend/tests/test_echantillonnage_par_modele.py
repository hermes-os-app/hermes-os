"""Les consignes de température de l'éditeur arrivent jusqu'au serveur (2026-10-28).

Besoin : « pour certains modèles des consignes de température sont mentionnées, je veux que tu les mettes en place ».
Hermes Agent envoie ses requêtes `/v1` sans `temperature` : le seul endroit où elles prennent effet est la ligne de
commande de `llama-server` (défauts du serveur). Une requête qui porte sa propre valeur — un banc à 0 — l'emporte.
"""
from __future__ import annotations

import yaml

from backend.core.config import load_models_config
from backend.runtime import llamacpp_catalog as cat
from backend.runtime.llamacpp_catalog import drapeaux_echantillonnage


def test_les_valeurs_de_l_editeur_deviennent_des_drapeaux_du_serveur():
    assert drapeaux_echantillonnage({"temperature": 1.0, "top_p": 0.95, "top_k": 20, "min_p": 0.0,
                                     "presence_penalty": 1.5}) == (
        "--temp", "1.0", "--top-p", "0.95", "--top-k", "20", "--min-p", "0.0", "--presence-penalty", "1.5")


def test_une_valeur_nulle_zero_est_envoyee_mais_une_absente_non():
    # top_k 0 (gpt-oss : « désactivé ») et min_p 0.0 sont des consignes, pas des absences.
    assert drapeaux_echantillonnage({"top_k": 0}) == ("--top-k", "0")
    assert drapeaux_echantillonnage({"temperature": None}) == ()
    assert drapeaux_echantillonnage(None) == ()


def test_un_drapeau_explicite_de_l_operateur_n_est_pas_double():
    assert drapeaux_echantillonnage({"temperature": 1.0, "top_k": 20}, ("--temp", "0.3")) == ("--top-k", "20")


def test_le_profil_servi_porte_les_valeurs_du_catalogue(monkeypatch, tmp_path):
    (tmp_path / "m.gguf").write_bytes(b"x")
    monkeypatch.setattr(cat, "_catalog", lambda: {"t": {
        "gguf": "m.gguf", "gguf_dir": str(tmp_path), "context": 4096, "extra_args": ["-np", "1"],
        "sampling": {"temperature": 0.2, "top_k": 80, "repeat_penalty": 1.05}}})
    profil = cat.resolve_profile("t", None)
    assert profil.extra_args == ("-np", "1", "--temp", "0.2", "--top-k", "80", "--repeat-penalty", "1.05")


def test_chaque_valeur_du_catalogue_est_une_sampling_connue_et_numerique():
    catalogue = (load_models_config() or {}).get("llamacpp", {})
    avec = {t: e["sampling"] for t, e in catalogue.items() if e.get("sampling")}
    assert avec, "aucun modèle ne porte de consigne d'éditeur"
    for tag, sampling in avec.items():
        assert set(sampling) <= set(cat._DRAPEAUX_ECHANTILLONNAGE), tag
        assert all(isinstance(v, (int, float)) for v in sampling.values()), tag


def test_les_consignes_retrouvees_sont_celles_de_leurs_sources():
    """Quelques valeurs relevées le 2026-10-28 : si elles changent, la source citée dans models.yaml change aussi."""
    c = (load_models_config() or {})["llamacpp"]
    assert c["lfm2.5-24b-a2b-64k"]["sampling"] == {"temperature": 0.1, "top_k": 50, "repeat_penalty": 1.05}
    assert c["gpt-oss-20b-128k"]["sampling"] == {"temperature": 1.0, "top_p": 1.0, "top_k": 0}
    assert c["qwen3.8-27b-iq3s-mtp-64k"]["sampling"]["temperature"] == 1.0
    assert c["spark-x2.6-4b"]["sampling"]["top_p"] == 0.95


def test_le_yaml_reste_lisible():
    yaml.safe_load(open(cat.__file__.replace("backend/runtime/llamacpp_catalog.py", "config/models.yaml"), encoding="utf-8"))
