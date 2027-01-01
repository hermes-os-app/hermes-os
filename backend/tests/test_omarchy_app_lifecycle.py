"""Guards for the Omarchy app-lifecycle packaging (Hermes OS as a real app).

Two distinct incidents these guard against:

1. Every wrapper script under ``packaging/omarchy/`` (``hermes-os-backend``,
   ``hermes-os-frontend``, ``hermes-os-comfyui``, ``hermes-agent-dashboard``,
   ``install.sh``) was committed as mode 100644 — not executable. systemd's
   ``ExecStart=%h/.local/bin/hermes-os-backend`` would fail with "Permission
   denied" on a fresh checkout. This packaging had evidently never actually
   been run: nothing caught it before this file did.
2. A launcher that owns process lifecycle must only ever stop what it
   itself started this session, and must never reach for pkill/killall/
   kill-by-name — those blind-kill an external service (Ollama, anything
   already occupying a port) or another session's processes. These guards
   read the actual shipped script text so a future edit that reintroduces
   either pattern fails a test instead of shipping quietly.
"""
from __future__ import annotations

import os
import stat
import subprocess
from pathlib import Path

PACKAGING_DIR = Path(__file__).resolve().parents[2] / "packaging" / "omarchy"

EXECUTABLE_SCRIPTS = (
    "hermes-os-backend",
    "hermes-os-frontend",
    "hermes-os-comfyui",
    "hermes-agent-dashboard",
    "hermes-os-session",
    "install.sh",
    "uninstall.sh",
)


def _is_executable(path: Path) -> bool:
    mode = path.stat().st_mode
    return bool(mode & stat.S_IXUSR)


def test_all_packaging_scripts_are_executable_on_disk() -> None:
    missing = [name for name in EXECUTABLE_SCRIPTS if not (PACKAGING_DIR / name).exists()]
    assert not missing, f"expected packaging scripts missing: {missing}"

    not_executable = [
        name for name in EXECUTABLE_SCRIPTS if not _is_executable(PACKAGING_DIR / name)
    ]
    assert not not_executable, (
        "packaging/omarchy scripts must be executable (git mode 100755); "
        f"non-executable: {not_executable}"
    )


def test_all_packaging_scripts_are_executable_in_git_index() -> None:
    """The filesystem bit alone isn't enough — git stores mode per blob."""
    import subprocess

    repo_root = PACKAGING_DIR.parents[1]
    output = subprocess.check_output(
        ["git", "ls-files", "-s", "packaging/omarchy"],
        cwd=repo_root,
        text=True,
    )
    modes_by_name: dict[str, str] = {}
    for line in output.splitlines():
        mode, _blob, _stage_and_path = line.split(" ", 2)
        _, path = _stage_and_path.split("\t", 1)
        modes_by_name[Path(path).name] = mode

    not_executable_in_git = [
        name
        for name in EXECUTABLE_SCRIPTS
        if modes_by_name.get(name) not in {"100755"}
    ]
    assert not not_executable_in_git, (
        "packaging/omarchy scripts tracked without the executable bit in git "
        f"(would break on fresh checkout regardless of local chmod): {not_executable_in_git}"
    )


def _code_only(text: str) -> str:
    """Drop full-line comments so guards check what actually runs, not prose."""
    return "\n".join(
        line for line in text.splitlines() if not line.strip().startswith("#")
    )


def _session_script_text() -> str:
    return (PACKAGING_DIR / "hermes-os-session").read_text()


def test_session_script_never_blind_kills() -> None:
    code = _code_only(_session_script_text())
    for forbidden in ("pkill", "killall", "kill -9", "kill %", "pgrep"):
        assert forbidden not in code, (
            f"hermes-os-session must never execute {forbidden!r} — process ownership is "
            "decided by systemd --user unit state, never by name/PID matching"
        )


def test_session_script_only_stops_units_it_started() -> None:
    text = _session_script_text()
    assert "flock" in text, "session must serialize on a lock to know it is the sole owner"
    assert "OWNED" in text
    # The stop calls for backend/frontend must be guarded by the ownership
    # flag recorded when this invocation actually started them.
    assert 'OWNED[backend]:-0}" == "1"' in text
    assert 'OWNED[frontend]:-0}" == "1"' in text
    # Services this app never starts must also never appear in a stop call.
    assert "hermes-os-comfyui.service" not in text
    assert "hermes-agent-dashboard.service" not in text


def test_install_enables_the_app_with_the_login_session() -> None:
    """Contrat remplacé le 2026-12-23 (audit, point A6).

    L'ancien test, `test_install_does_not_auto_enable_app_owned_services`,
    exigeait l'inverse : backend et frontend jamais activés à l'installation,
    la fenêtre seule décidait de leur vie. Après un redémarrage du PC, rien ne
    relançait donc Hermes OS, et le briefing de 5 h ne partait pas.

    Ce qui en reste : l'installation ne *démarre* rien (`enable`, jamais
    `enable --now`), et l'opérateur peut refuser.
    """
    code = _code_only((PACKAGING_DIR / "install.sh").read_text())
    assert "--now" not in code
    assert "--sans-demarrage" in code
    assert "daemon-reload" in code
    targets = _code_only((PACKAGING_DIR / "targets.sh").read_text())
    assert "SESSION_UNITS=(hermes-os-backend.service hermes-os-frontend.service)" in targets


def test_uninstall_disables_before_deleting() -> None:
    code = _code_only((PACKAGING_DIR / "uninstall.sh").read_text())
    assert "disable --now" in code
    for forbidden in ("pkill", "killall", "rm -rf \"$HOME\"", "rm -rf /"):
        assert forbidden not in code


def test_desktop_entry_has_no_terminal_and_uses_session_launcher() -> None:
    text = (PACKAGING_DIR / "Hermes-OS.desktop").read_text()
    assert "Terminal=false" in text
    assert "Exec=hermes-os-session" in text


def test_service_units_bound_stop_timeout() -> None:
    for unit_name in ("hermes-os-backend.service", "hermes-os-frontend.service"):
        text = (PACKAGING_DIR / unit_name).read_text()
        assert "TimeoutStopSec=" in text, (
            f"{unit_name}: closing the app blocks on stopping this unit — an "
            "unbounded stop timeout makes closing the app hang"
        )


def test_le_serveur_ferme_proprement_au_lieu_d_etre_tue() -> None:
    """26 arrêts sur 66 finissaient en SIGKILL (semaine du 2026-12-28) : uvicorn attendait sans limite les liaisons ouvertes du
    cockpit et du MCP. Le délai doit laisser à la fermeture (un modèle à arrêter, son contexte à sauver) le temps d'avoir lieu."""
    import re

    from installer import windows

    lanceur = (PACKAGING_DIR / "hermes-os-backend").read_text()
    delai = re.search(r"--timeout-graceful-shutdown (\d+)", lanceur)
    limite = re.search(r"TimeoutStopSec=(\d+)", (PACKAGING_DIR / "hermes-os-backend.service").read_text())
    assert delai and limite and int(delai[1]) + 10 <= int(limite[1])
    assert "--timeout-graceful-shutdown" in windows.commande_service("backend", Path("/d"), {})


def test_un_modele_strata_oublie_est_arrete_avant_le_backend(tmp_path: Path) -> None:
    """2026-12-28 : un « restart » laissait Qwen4 sur la carte, inconnu du nouveau backend, qui se refusait alors la place."""
    stubs, trace = tmp_path / "stubs", tmp_path / "trace"
    stubs.mkdir()
    for nom in ("systemctl", "python"):
        f = stubs / nom
        f.write_text(f'#!/bin/sh\necho "{nom} $*" >> "{trace}"\n')
        f.chmod(0o755)
    env = {**os.environ, "PATH": f"{stubs}:{os.environ['PATH']}", "HERMES_PYTHON": str(stubs / "python"),
           "HERMES_OS_ROOT": str(tmp_path), "HERMES_DATA_DIR": str(tmp_path)}
    subprocess.run([str(PACKAGING_DIR / "hermes-os-backend")], env=env, check=True, timeout=20)
    appels = trace.read_text().splitlines()
    assert appels[0] == "systemctl --user stop hermes-os-strata-*.scope"
    assert "backend.main:app" in appels[1]
    # Le motif attrape bien le nom que chaque lanceur donne à son moteur.
    for script in PACKAGING_DIR.glob("strata-*.sh"):
        # Agent-Venus passe par le lanceur du Heretic.
        assert '--unit="hermes-os-strata-' in (t := script.read_text()) or "strata-qwen4-heretic.sh" in t, script.name


# ── La fenêtre et les services activés ──────────────────────────────


def _lancer_la_session(tmp_path: Path, *, active: bool, enabled: bool, navigateur: str = "brave-browser") -> list[str]:
    """Le vrai script, une ouverture puis une fermeture de fenêtre, avec un
    `systemctl` factice : ni service, ni navigateur, ni bureau réels."""
    stubs = tmp_path / "stubs"
    stubs.mkdir()
    trace = tmp_path / "trace"
    scripts = {
        "systemctl": f"""#!/usr/bin/env bash
echo "$*" >> "{trace}"
case "$2" in
  is-active) exit {0 if active else 3} ;;
  is-enabled) exit {0 if enabled else 1} ;;
esac
""",
        "curl": "#!/usr/bin/env bash\nexit 0\n",
        "systemd-run": "#!/usr/bin/env bash\nexit 0\n",  # la fenêtre se ferme aussitôt
        "xdg-settings": f"#!/usr/bin/env bash\necho {navigateur}.desktop\n",
        "xdg-open": f"""#!/usr/bin/env bash\necho "xdg-open $*" >> "{trace}"\n""",
        "notify-send": "#!/usr/bin/env bash\nexit 0\n",
    }
    for nom, texte in scripts.items():
        (stubs / nom).write_text(texte)
        (stubs / nom).chmod(0o755)
    home = tmp_path / "home"
    apps = home / ".local/share/applications"
    apps.mkdir(parents=True)
    (apps / f"{navigateur}.desktop").write_text("Exec=/usr/bin/true %U\n")
    script = (PACKAGING_DIR / "hermes-os-session").read_text().replace("/usr/share/applications/", f"{tmp_path}/vide/")  # pas le Chromium de ce PC
    (tmp_path / "session").write_text(script)
    env = {**os.environ, "HOME": str(home), "PATH": f"{stubs}:{os.environ['PATH']}"}
    r = subprocess.run(["bash", str(tmp_path / "session")], env=env,
                       capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    return trace.read_text().splitlines()


def test_closing_the_window_leaves_an_enabled_service_running(tmp_path) -> None:
    """Juste après une installation, les unités sont activées mais arrêtées :
    la première fenêtre les démarrait, donc les « possédait », donc les
    arrêtait en se fermant — et le briefing de 5 h disparaissait avec elle."""
    appels = _lancer_la_session(tmp_path, active=False, enabled=True)
    assert "--user start hermes-os-backend.service" in appels
    assert not [a for a in appels if " stop " in a]


def test_closing_the_window_still_stops_what_it_started_when_start_was_refused(tmp_path) -> None:
    appels = _lancer_la_session(tmp_path, active=False, enabled=False)
    assert "--user stop hermes-os-backend.service" in appels
    assert "--user stop hermes-os-frontend.service" in appels


def test_sans_chromium_le_cockpit_s_ouvre_dans_le_navigateur_par_defaut(tmp_path) -> None:
    """Un Ubuntu neuf n'a que Firefox : le clic sur « Hermes OS » n'ouvrait rien (machine virtuelle, 2027-01-01). Un onglet ne dit pas quand il se
    ferme : les services démarrés pour lui restent."""
    appels = _lancer_la_session(tmp_path, active=False, enabled=False, navigateur="firefox_firefox")
    assert "xdg-open http://127.0.0.1:3000" in appels
    assert not [a for a in appels if " stop " in a]
