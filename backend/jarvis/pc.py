"""Ce que Jarvis fait sur le bureau : une liste fermée de gestes, sous Aegis (`desktop_preference`), jamais une commande libre.

Une page ouverte sur le PC vit dans sa propre unité systemd : c'est ce qui permet à « ferme la page » de ne toucher qu'à ce
que Jarvis a ouvert (D18). `hyprctl dispatch` a changé de syntaxe (Lua) : ne pas en dépendre pour si peu.
"""
from __future__ import annotations

import asyncio
import os
import shutil
import subprocess

from backend.jarvis import cartes

UNITE = "hermes-jarvis-page"


class GesteRefuse(RuntimeError):
    pass


def _autorise() -> bool:
    from backend.core.config import get_settings, load_security_config
    from backend.security.aegis_engine import ActionRequest, AegisEngine, Verdict
    from backend.security.permission_matrix import PermissionMatrix

    moteur = AegisEngine(PermissionMatrix(load_security_config()), get_settings().allowed_paths_list)
    return moteur.evaluate(ActionRequest(action_type="desktop_preference", description="Geste de Hermes sur le bureau",
                                         requesting_agent="jarvis")).verdict == Verdict.ALLOW


def _active() -> bool:
    if os.name == "nt":
        return False  # la page s'est ouverte dans le navigateur de l'opérateur : c'est lui qui la ferme
    return subprocess.run(["systemctl", "--user", "is-active", "--quiet", f"{UNITE}.service"], check=False).returncode == 0


async def _lancer(*commande: str) -> None:
    if not await asyncio.to_thread(_autorise):
        raise GesteRefuse("Aegis")
    if os.name == "nt":
        from backend.core import bureau_windows

        try:
            return await asyncio.to_thread(bureau_windows.geste, commande)
        except (OSError, subprocess.SubprocessError) as exc:
            raise GesteRefuse(str(exc)[:200]) from exc
    p = await asyncio.create_subprocess_exec(*commande, stdout=asyncio.subprocess.DEVNULL,
                                             stderr=asyncio.subprocess.PIPE)
    _, erreur = await asyncio.wait_for(p.communicate(), 10.0)
    if p.returncode:
        raise GesteRefuse(erreur.decode(errors="replace")[:200])


async def ouvrir_page(url: str) -> None:
    if not url.startswith(("http://", "https://")) or not cartes.adresse_sure(url):
        raise GesteRefuse("adresse non web")
    from backend.core import etat

    await fermer_page()
    if os.name != "nt" and not shutil.which("chromium"):
        # Un Ubuntu neuf n'a que Firefox (2027-01-01) : un onglet du navigateur par défaut, que Hermes ne pourra pas refermer.
        await _lancer("xdg-open", url)
        return
    # Une unité à elle : elle survit à un redémarrage du service, et la fermer ne touche à aucune autre fenêtre.
    await _lancer("systemd-run", "--user", f"--unit={UNITE}", "--collect", "-E", "WAYLAND_DISPLAY", "-E", "DISPLAY",
                  "-E", "XDG_RUNTIME_DIR", "chromium", f"--user-data-dir={etat.chemin('jarvis', 'navigateur-pc')}",
                  "--ozone-platform-hint=auto", f"--app={url}")


async def fermer_page() -> None:
    if await asyncio.to_thread(_active):
        await _lancer("systemctl", "--user", "stop", f"{UNITE}.service")


async def verrouiller() -> None:
    await _lancer("loginctl", "lock-session")


async def regler_volume(pourcentage: int) -> None:
    await _lancer("wpctl", "set-volume", "@DEFAULT_AUDIO_SINK@", f"{max(0, min(pourcentage, 100))}%")


async def couper_son(couper: bool) -> None:
    await _lancer("wpctl", "set-mute", "@DEFAULT_AUDIO_SINK@", "1" if couper else "0")
