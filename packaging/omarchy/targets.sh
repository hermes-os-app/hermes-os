# Sourced by install.sh and uninstall.sh — never executed on its own.
#
# The one list of what the Omarchy integration writes into $HOME
# (PR #9, 2026-09-27). install.sh and uninstall.sh used to carry two
# separate lists; hermes-os-embedding was added to the first and never to
# the second, so uninstall left its unit and launcher behind and never
# stopped it. A single list is the only way the two cannot drift again.

BIN_DIR="${HOME}/.local/bin"
UNIT_DIR="${HOME}/.config/systemd/user"
APP_DIR="${HOME}/.local/share/applications"
ENV_DIR="${HOME}/.config/hermes-os"
# Where install.sh keeps what it replaced, so --rollback can put it back.
BACKUP_ROOT="${XDG_STATE_HOME:-${HOME}/.local/state}/hermes-os/integration"

LAUNCHERS=(
  hermes-os-backend
  hermes-os-frontend
  hermes-os-comfyui
  hermes-os-laya
  hermes-os-decide
  hermes-os-embedding
  hermes-os-resume
  hermes-agent-dashboard
  hermes-os-session
  hermes-os-rapide
  hermes-os-icone
  hermes-os-sauvegarde
  hermes-os-essais-lents
)

UNITS=(
  hermes-os-backend.service
  hermes-os-frontend.service
  hermes-os-comfyui.service
  hermes-os-laya.service
  hermes-os-decide.service
  hermes-os-decide.socket
  hermes-os-decide-relais.service
  hermes-os-embedding.service
  hermes-os-embedding.socket
  hermes-os-embedding-relais.service
  hermes-os-resume.service
  hermes-os-resume.socket
  hermes-os-resume-relais.service
  hermes-agent-dashboard.service
  hermes-agent-desktop.service
  hermes-os-sauvegarde.service
  hermes-os-sauvegarde.timer
  hermes-os-essais-lents.service
  hermes-os-essais-lents.timer
  hermes-os-icone.service
)

# Celles qui démarrent avec la session, sauf refus (install.sh --sans-demarrage).
SESSION_UNITS=(hermes-os-backend.service hermes-os-frontend.service)

DESKTOP_ENTRY="Hermes-OS.desktop"
# « Ouvrir avec » d'un gestionnaire de fichiers : le même lanceur, avec les fichiers.
ENVOYER_ENTRY="Hermes-OS-envoyer.desktop"

# Every path the integration owns, absolute.
integration_paths() {
  local name
  for name in "${LAUNCHERS[@]}"; do printf '%s\n' "$BIN_DIR/$name"; done
  for name in "${UNITS[@]}"; do printf '%s\n' "$UNIT_DIR/$name"; done
  printf '%s\n' "$APP_DIR/$DESKTOP_ENTRY"
  printf '%s\n' "$APP_DIR/$ENVOYER_ENTRY"
  printf '%s\n' "$ENV_DIR/environment"
}

# `systemctl --user` talks to the real user manager whatever $HOME says.
# Tests run the scripts against a throwaway $HOME and must not reload or
# stop the operator's real services.
user_systemctl() {
  if [[ "${HERMES_OS_SKIP_SYSTEMCTL:-0}" == "1" ]]; then
    # Ce qui aurait été demandé, pour qu'un test puisse le vérifier
    # (préréglages, §9.3 Lot E item 30) sans toucher au vrai gestionnaire.
    if [[ -n "${HERMES_OS_SYSTEMCTL_TRACE:-}" ]]; then
      printf '%s\n' "$*" >> "$HERMES_OS_SYSTEMCTL_TRACE"
    fi
    return 0
  fi
  systemctl --user "$@"
}
