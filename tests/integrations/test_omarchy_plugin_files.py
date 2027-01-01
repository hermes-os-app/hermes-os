"""Fichiers à l'intérieur d'un plugin Omarchy (2026-09-19).

L'opérateur avait modifié un fichier `.qml` de son plugin de notifications
pour ajouter un bouton de fermeture (×), puis demandé au chat de corriger
quelque chose dedans — refusé, parce qu'`omarchy_config_write` ne couvre
que les neuf fichiers de `CONFIG_PATHS`, jamais l'intérieur d'un plugin.
Ces tests couvrent la nouvelle frontière : PLUGINS_RELATIVE comme racine,
au lieu d'une liste fermée de chemins.
"""
from __future__ import annotations

from pathlib import Path
from unittest.mock import Mock

from backend.integrations.omarchy.config import (
    plugin_file_list,
    plugin_file_read,
    plugin_file_write,
)
from backend.security.aegis_engine import Verdict


def _pose_plugin(home: Path, plugin_id: str, fichiers: dict[str, str]) -> None:
    racine = home / ".config" / "omarchy" / "plugins" / plugin_id
    for relatif, contenu in fichiers.items():
        chemin = racine / relatif
        chemin.parent.mkdir(parents=True, exist_ok=True)
        chemin.write_text(contenu, encoding="utf-8")


def _aegis_qui_autorise():
    aegis = Mock()
    aegis.evaluate.return_value = Mock(verdict=Verdict.ALLOW, reason="")
    return aegis


def _aegis_qui_refuse(motif: str = "non autorisé"):
    aegis = Mock()
    aegis.evaluate.return_value = Mock(verdict=Verdict.REQUIRE_HUMAN_VALIDATION, reason=motif)
    return aegis


class TestResolutionDuChemin:
    def test_liste_les_fichiers_d_un_plugin_existant(self, tmp_path, monkeypatch):
        monkeypatch.setattr(Path, "home", lambda: tmp_path)
        _pose_plugin(tmp_path, "exemple.notifications", {
            "manifest.json": "{}",
            "components/NotificationCard.qml": "// x",
        })

        result = plugin_file_list("exemple.notifications")

        assert result["available"] is True
        chemins = {f["path"] for f in result["files"]}
        assert chemins == {
            "exemple.notifications/components/NotificationCard.qml",
            "exemple.notifications/manifest.json",
        }

    def test_plugin_inexistant_n_est_pas_disponible(self, tmp_path, monkeypatch):
        monkeypatch.setattr(Path, "home", lambda: tmp_path)
        (tmp_path / ".config" / "omarchy" / "plugins").mkdir(parents=True)

        result = plugin_file_list("n-existe-pas")

        assert result["available"] is False

    def test_une_tentative_d_evasion_est_refusee(self, tmp_path, monkeypatch):
        monkeypatch.setattr(Path, "home", lambda: tmp_path)
        _pose_plugin(tmp_path, "un-plugin", {"manifest.json": "{}"})

        result = plugin_file_read("../../../etc/passwd")

        assert result["readable"] is False
        assert result["exists"] is False


class TestLecture:
    def test_lit_le_contenu_reel(self, tmp_path, monkeypatch):
        monkeypatch.setattr(Path, "home", lambda: tmp_path)
        _pose_plugin(tmp_path, "exemple.notifications",
                     {"components/NotificationCard.qml": "// close button"})

        result = plugin_file_read(
            "exemple.notifications/components/NotificationCard.qml")

        assert result["readable"] is True
        assert result["content"] == "// close button"


class TestEcriture:
    def test_refuse_un_plugin_qui_n_existe_pas(self, tmp_path, monkeypatch):
        monkeypatch.setattr(Path, "home", lambda: tmp_path)
        (tmp_path / ".config" / "omarchy" / "plugins").mkdir(parents=True)

        result = plugin_file_write(
            "plugin-fantome/fichier.qml", "contenu", _aegis_qui_autorise())

        assert result["executed"] is False
        assert result["verdict"] == Verdict.DENY.value
        assert "install" in result["reason"].lower()

    def test_refuse_par_aegis_n_ecrit_rien(self, tmp_path, monkeypatch):
        monkeypatch.setattr(Path, "home", lambda: tmp_path)
        _pose_plugin(tmp_path, "exemple.notifications",
                     {"components/NotificationCard.qml": "ancien"})

        result = plugin_file_write(
            "exemple.notifications/components/NotificationCard.qml", "nouveau",
            _aegis_qui_refuse())

        assert result["executed"] is False
        chemin = (tmp_path / ".config/omarchy/plugins/exemple.notifications"
                  "/components/NotificationCard.qml")
        assert chemin.read_text(encoding="utf-8") == "ancien"

    def test_ecrit_sauvegarde_et_verifie_par_lecture(self, tmp_path, monkeypatch):
        monkeypatch.setattr(Path, "home", lambda: tmp_path)
        _pose_plugin(tmp_path, "exemple.notifications",
                     {"components/NotificationCard.qml": "ancien contenu"})

        result = plugin_file_write(
            "exemple.notifications/components/NotificationCard.qml",
            "nouveau contenu avec le bouton ×", _aegis_qui_autorise())

        assert result["executed"] is True
        assert result["verified"] is True
        chemin = (tmp_path / ".config/omarchy/plugins/exemple.notifications"
                  "/components/NotificationCard.qml")
        assert chemin.read_text(encoding="utf-8") == "nouveau contenu avec le bouton ×"
        assert Path(result["backup_path"]).read_text(encoding="utf-8") == "ancien contenu"

    def test_une_tentative_d_evasion_est_refusee_a_l_ecriture(self, tmp_path, monkeypatch):
        monkeypatch.setattr(Path, "home", lambda: tmp_path)
        _pose_plugin(tmp_path, "exemple.notifications", {"manifest.json": "{}"})

        result = plugin_file_write(
            "../../../etc/cron.d/x", "malveillant", _aegis_qui_autorise())

        assert result["executed"] is False
        assert result["verdict"] == Verdict.DENY.value
