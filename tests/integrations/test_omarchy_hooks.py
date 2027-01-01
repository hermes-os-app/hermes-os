"""Hooks Omarchy — lecture + écriture gouvernée (2026-09-19).

Décision explicite de l'opérateur : contrairement aux fichiers de plugin,
ce n'est pas un dossier ouvert où n'importe quel nom de catégorie serait
accepté — Omarchy définit ses propres catégories d'événements
(post-boot.d, theme-set.d, ...), et ce module en ajoute ou en modifie un
script à l'intérieur, jamais une catégorie nouvelle.
"""
from __future__ import annotations

from pathlib import Path
from unittest.mock import Mock

from backend.integrations.omarchy.config import (
    hook_file_list,
    hook_file_read,
    hook_file_write,
)
from backend.security.aegis_engine import Verdict


def _pose_hooks(home: Path, fichiers: dict[str, str]) -> None:
    racine = home / ".config" / "omarchy" / "hooks"
    for relatif, contenu in fichiers.items():
        chemin = racine / relatif
        chemin.parent.mkdir(parents=True, exist_ok=True)
        chemin.write_text(contenu, encoding="utf-8")


def _aegis_qui_autorise():
    aegis = Mock()
    aegis.evaluate.return_value = Mock(verdict=Verdict.ALLOW, reason="")
    return aegis


class TestListe:
    def test_liste_une_seule_categorie(self, tmp_path, monkeypatch):
        monkeypatch.setattr(Path, "home", lambda: tmp_path)
        _pose_hooks(tmp_path, {
            "post-boot.d/weather.sample": "#!/bin/sh",
            "theme-set.d/notify.sample": "#!/bin/sh",
        })

        result = hook_file_list("post-boot.d")

        chemins = {f["path"] for f in result["files"]}
        assert chemins == {"post-boot.d/weather.sample"}

    def test_liste_tout_sans_argument(self, tmp_path, monkeypatch):
        monkeypatch.setattr(Path, "home", lambda: tmp_path)
        _pose_hooks(tmp_path, {
            "post-boot.d/weather.sample": "#!/bin/sh",
            "theme-set.d/notify.sample": "#!/bin/sh",
        })

        result = hook_file_list("")

        chemins = {f["path"] for f in result["files"]}
        assert chemins == {"post-boot.d/weather.sample", "theme-set.d/notify.sample"}


class TestEcriture:
    def test_refuse_une_categorie_qui_n_existe_pas(self, tmp_path, monkeypatch):
        monkeypatch.setattr(Path, "home", lambda: tmp_path)
        (tmp_path / ".config" / "omarchy" / "hooks").mkdir(parents=True)

        result = hook_file_write(
            "categorie-inventee.d/script.sh", "#!/bin/sh", _aegis_qui_autorise())

        assert result["executed"] is False
        assert result["verdict"] == Verdict.DENY.value

    def test_ajoute_un_script_dans_une_categorie_existante(self, tmp_path, monkeypatch):
        monkeypatch.setattr(Path, "home", lambda: tmp_path)
        _pose_hooks(tmp_path, {"post-boot.d/.gardekeep": ""})

        result = hook_file_write(
            "post-boot.d/mon-script.sh", "#!/bin/sh\necho hi\n", _aegis_qui_autorise())

        assert result["executed"] is True
        assert result["verified"] is True
        chemin = tmp_path / ".config/omarchy/hooks/post-boot.d/mon-script.sh"
        assert chemin.read_text(encoding="utf-8") == "#!/bin/sh\necho hi\n"

    def test_une_tentative_d_evasion_est_refusee(self, tmp_path, monkeypatch):
        monkeypatch.setattr(Path, "home", lambda: tmp_path)
        _pose_hooks(tmp_path, {"post-boot.d/.gardekeep": ""})

        result = hook_file_write("../../../etc/cron.d/x", "malveillant", _aegis_qui_autorise())

        assert result["executed"] is False
        assert result["verdict"] == Verdict.DENY.value


class TestLecture:
    def test_lit_le_contenu_reel(self, tmp_path, monkeypatch):
        monkeypatch.setattr(Path, "home", lambda: tmp_path)
        _pose_hooks(tmp_path, {"post-boot.d/weather.sample": "#!/bin/sh\ncurl wttr.in\n"})

        result = hook_file_read("post-boot.d/weather.sample")

        assert result["content"] == "#!/bin/sh\ncurl wttr.in\n"
