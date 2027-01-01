#!/usr/bin/env bash
# Installs (or updates) the Omarchy integration for the current user.
#
#   install.sh             install/update; what it replaces is backed up first
#   install.sh --rollback  put back the integration as it was before the last
#                          install.sh (PR #9, 2026-09-27)
#
# Until PR #9 this overwrote launchers, units and the desktop entry with no
# copy of what was there: a broken update of the integration had no way
# back but a manual reconstruction.
set -euo pipefail

# Le français si la machine est en français, l'anglais sinon : la règle de `installer/langue.py`.
dire() { # français, anglais
  local lue="${HERMES_LANGUE:-${LC_ALL:-${LC_MESSAGES:-${LANG:-}}}}"
  case "$lue" in fr*) printf '%s\n' "$1" ;; *) printf '%s\n' "$2" ;; esac
}

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
# shellcheck source=targets.sh
source "$ROOT/packaging/omarchy/targets.sh"

#: How many previous integrations are kept. Enough to step back past one
#: bad update, bounded so repeated installs never grow without limit.
KEEP_BACKUPS=5

# Backups of this $HOME only, oldest first. BACKUP_ROOT follows
# XDG_STATE_HOME, which an install with a different HOME (a test, a trial
# in a scratch HOME) inherits unchanged: measured on 2026-09-27, five
# backups of scratch HOMEs landed in the real state directory. Their
# manifests say "absent" for every path, so --rollback would have deleted
# the real launchers, and pruning would have evicted the real backups.
own_backups() {
  local d
  for d in "$BACKUP_ROOT"/*/; do
    [[ -f "$d/home" && "$(cat "$d/home")" == "$HOME" ]] && printf '%s\n' "${d%/}"
  done | sort
}

backup_integration() {
  local stamp dir path rel unit
  stamp="$(date +%Y%m%dT%H%M%S%N)"
  dir="$BACKUP_ROOT/$stamp"
  mkdir -p "$dir/files"
  printf '%s\n' "$HOME" > "$dir/home"
  : > "$dir/manifest"
  # Quels services démarraient avec la session : le lien que pose `systemctl --user enable`, lu sur le disque.
  : > "$dir/demarres"
  for unit in "${SESSION_UNITS[@]}"; do
    [[ -L "$UNIT_DIR/default.target.wants/$unit" ]] && printf '%s\n' "$unit" >> "$dir/demarres"
  done
  while IFS= read -r path; do
    rel="${path#"$HOME"/}"
    if [[ -e "$path" || -L "$path" ]]; then
      mkdir -p "$dir/files/$(dirname "$rel")"
      cp -P "$path" "$dir/files/$rel"
      printf 'present\t%s\n' "$rel" >> "$dir/manifest"
    else
      # Absent before: rolling back means removing what install.sh added.
      printf 'absent\t%s\n' "$rel" >> "$dir/manifest"
    fi
  done < <(integration_paths)
  # Keep the newest KEEP_BACKUPS of this HOME; never touch another HOME's.
  { own_backups || true; } | head -n -"$KEEP_BACKUPS" | xargs -r rm -rf --
  printf '%s\n' "$dir"
}

rollback_integration() {
  local last state rel unit
  # `|| true`: with no backup at all, pipefail would end the script
  # silently instead of saying why.
  last="$({ own_backups || true; } | tail -n 1)"
  if [[ -z "$last" || ! -f "$last/manifest" ]]; then
    dire "Aucune sauvegarde d'intégration de $HOME dans $BACKUP_ROOT : rien à restaurer." "No integration backup of $HOME in $BACKUP_ROOT: nothing to restore." >&2
    exit 1
  fi
  # Avant de retirer les unités : `disable` a besoin d'elles. Une sauvegarde plus ancienne ne porte pas `demarres` et
  # ne dit donc rien du démarrage : on n'y touche pas.
  if [[ -f "$last/demarres" ]]; then
    for unit in "${SESSION_UNITS[@]}"; do
      grep -qxF "$unit" "$last/demarres" || user_systemctl disable "$unit" 2>/dev/null || true
    done
  fi
  while IFS=$'\t' read -r state rel; do
    [[ -n "$rel" ]] || continue
    rm -f "$HOME/$rel"
    if [[ "$state" == "present" ]]; then
      mkdir -p "$(dirname "$HOME/$rel")"
      cp -P "$last/files/$rel" "$HOME/$rel"
    fi
  done < "$last/manifest"
  user_systemctl daemon-reload
  if [[ -s "$last/demarres" ]]; then
    while IFS= read -r unit; do user_systemctl enable "$unit" || true; done < "$last/demarres"
  fi
  # Consumed: a second --rollback steps further back, not in place.
  rm -rf -- "$last"
  dire "Intégration restaurée depuis $(basename "$last")." "Integration restored from $(basename "$last")."
}

if [[ "${1:-}" == "--rollback" ]]; then
  rollback_integration
  exit 0
fi

# Préréglage d'usage (§9.3 Lot E, item 30) : presets.conf, appliqué par
# preset.sh une fois l'intégration posée. `--dry-run` dit ce que le
# préréglage ferait et s'arrête là : rien n'est installé.
PRESET=""
A_BLANC=0
# Démarrage avec la session : vide = garder le choix déjà écrit, ou activer s'il n'y en a pas encore.
DEMARRAGE=""
while (( $# )); do
  case "$1" in
    --preset) PRESET="${2:-}"; shift 2 || { dire "--preset sans nom" "--preset needs a name" >&2; exit 2; } ;;
    --dry-run) A_BLANC=1; shift ;;
    --demarrage) DEMARRAGE=1; shift ;;
    --sans-demarrage) DEMARRAGE=0; shift ;;
    *) dire "Option inconnue : $1 (--preset <nom>, --dry-run, --demarrage, --sans-demarrage, --rollback)" "Unknown option: $1 (--preset <name>, --dry-run, --demarrage, --sans-demarrage, --rollback)" >&2; exit 2 ;;
  esac
done
if (( A_BLANC )); then
  [[ -n "$PRESET" ]] || { dire "--dry-run demande --preset <nom>" "--dry-run needs --preset <name>" >&2; exit 2; }
  exec "$ROOT/packaging/omarchy/preset.sh" "$PRESET" --dry-run
fi

mkdir -p "$BIN_DIR" "$UNIT_DIR" "$APP_DIR" "$ENV_DIR"
BACKUP_DIR="$(backup_integration)"

for name in "${LAUNCHERS[@]}"; do
  ln -sfn "$ROOT/packaging/omarchy/$name" "$BIN_DIR/$name"
done
for name in "${UNITS[@]}"; do
  install -m 0644 "$ROOT/packaging/omarchy/$name" "$UNIT_DIR/$name"
done
# Le raccourci nomme son programme et son logo en entier. Un Ubuntu neuf n'ajoute ~/.local/bin à la session qu'à la connexion suivante, et GNOME
# cache un raccourci dont il ne trouve pas le programme : « Hermes OS » n'était pas dans le menu, la recherche partait sur le web (2027-01-01).
for name in "$DESKTOP_ENTRY" "$ENVOYER_ENTRY"; do
  while IFS= read -r line || [[ -n "$line" ]]; do
    case "$line" in Exec=*) line="Exec=$BIN_DIR/${line#Exec=}" ;; Icon=*) line="Icon=$ROOT/frontend/src/app/icon.png" ;; esac
    printf '%s\n' "$line"
  done < "$ROOT/packaging/omarchy/$name" > "$APP_DIR/$name"
  chmod 0644 "$APP_DIR/$name"
done

# Ces fichiers sont du contenu packagé, jamais touché par
# l'utilisateur : les réécrire à chaque install est la mise à jour
# voulue. "$ENV_DIR/environment" est différent — c'est le seul fichier où
# l'utilisateur pose ses propres valeurs (ports, chemin ComfyUI, etc.), et
# un `cat > ... <<EOF` inconditionnel les effacerait à chaque réinstallation
# ou mise à jour. HERMES_OS_ROOT fait exception : il décrit où l'app est
# installée, pas une préférence, et doit rester synchronisé même si le
# dépôt a été déplacé.
ENV_FILE="$ENV_DIR/environment"
DEFAULT_ENV="$(cat <<EOF
HERMES_OS_ROOT=$ROOT
HERMES_BACKEND_HOST=127.0.0.1
HERMES_BACKEND_PORT=8000
HERMES_FRONTEND_HOST=127.0.0.1
HERMES_FRONTEND_PORT=3000
HERMES_FRONTEND_SCRIPT=${HERMES_FRONTEND_SCRIPT_DEFAULT:-dev}
HERMES_STARTUP_TIMEOUT_S=40
HERMES_AGENT_DASHBOARD_HOST=127.0.0.1
HERMES_AGENT_DASHBOARD_PORT=9119
# HERMES_AGENT_CLI=/chemin/vers/hermes
# HERMES_COMFYUI_ROOT=/chemin/vers/ComfyUI
# HERMES_COMFYUI_PYTHON=/chemin/vers/ComfyUI/python_embedded/python
# HERMES_COMFYUI_PORT=8188
HERMES_LAYA_HOST=127.0.0.1
HERMES_LAYA_PORT=8097
# LAYA_MODEL_DIR=/chemin/vers/Laya
HERMES_EMBEDDING_HOST=127.0.0.1
HERMES_EMBEDDING_PORT=8095
# HERMES_EMBEDDING_GGUF=/chemin/vers/granite-embedding-r2-311m-Q8_0.gguf
EOF
)"

if [[ ! -f "$ENV_FILE" ]]; then
  printf '%s\n' "$DEFAULT_ENV" > "$ENV_FILE"
else
  if grep -q '^HERMES_OS_ROOT=' "$ENV_FILE"; then
    sed -i "s|^HERMES_OS_ROOT=.*|HERMES_OS_ROOT=$ROOT|" "$ENV_FILE"
  else
    printf 'HERMES_OS_ROOT=%s\n' "$ROOT" >> "$ENV_FILE"
  fi
  while IFS= read -r line; do
    case "$line" in
      HERMES_OS_ROOT=* | '' | '#'*) continue ;;
    esac
    key="${line%%=*}"
    grep -q "^${key}=" "$ENV_FILE" || printf '%s\n' "$line" >> "$ENV_FILE"
  done <<< "$DEFAULT_ENV"
fi

# Jeton d'API (§9.3 Lot C, item 11). Créé par le code du backend — une
# seule implémentation — puis transmis à Hermes Agent, qui le présente au
# `/mcp` de Hermes OS via `${HERMES_OS_API_TOKEN}` dans ses `mcp_servers`
# (config/hermes_agent_mcp.example.yaml). Ajouté au `.env` de l'agent s'il
# n'y est pas ; jamais réécrit : une valeur posée à la main est respectée.
API_TOKEN="$(cd "$ROOT" && "$ROOT/.venv/bin/python" -c 'from backend.security.jeton_api import jeton; print(jeton())')"
AGENT_ENV="${HERMES_HOME:-$HOME/.hermes}/.env"
if [[ -d "$(dirname "$AGENT_ENV")" ]] && ! grep -q '^HERMES_OS_API_TOKEN=' "$AGENT_ENV" 2>/dev/null; then
  ( umask 077; printf 'HERMES_OS_API_TOKEN=%s\n' "$API_TOKEN" >> "$AGENT_ENV" )
fi
unset API_TOKEN

user_systemctl daemon-reload
# Démarrage avec la session (audit du 2026-12-23, point A6). Le backend et le
# frontend sont activés par défaut. Jusque-là ils ne l'étaient exprès pas :
# leur vie appartenait à `hermes-os-session`, qui les démarrait à l'ouverture
# de la fenêtre et les arrêtait à sa fermeture. Mais les routines vivent dans
# le backend : après un redémarrage du PC, rien ne le relançait, et le
# briefing de 5 h ne partait pas tant que personne n'ouvrait Hermes OS.
#
# `--sans-demarrage` refuse. Le choix est écrit dans l'environnement et n'est
# décidé qu'une fois : une mise à jour qui repasse ici ne réactive pas ce que
# l'opérateur a refusé, ou désactivé lui-même. `--demarrage` le rétablit.
#
# `enable` sans `--now` : rien ne démarre pendant une installation, la
# prochaine ouverture (de Hermes OS ou de la session) s'en charge.
# Le tableau de bord de l'agent et ComfyUI restent hors de tout cela :
# l'opérateur les pilote depuis le Runtime Center.
DEJA="$(sed -n 's/^HERMES_DEMARRAGE_SESSION=//p' "$ENV_FILE" | tail -n 1)"
VOULU="${DEMARRAGE:-${DEJA:-1}}"
if [[ "$VOULU" != "$DEJA" ]]; then
  if [[ -n "$DEJA" ]]; then
    sed -i "s|^HERMES_DEMARRAGE_SESSION=.*|HERMES_DEMARRAGE_SESSION=$VOULU|" "$ENV_FILE"
  else
    printf 'HERMES_DEMARRAGE_SESSION=%s\n' "$VOULU" >> "$ENV_FILE"
  fi
fi
if [[ -n "$DEMARRAGE" || -z "$DEJA" ]]; then
  verbe=enable; [[ "$VOULU" == 1 ]] || verbe=disable
  for unit in "${SESSION_UNITS[@]}"; do user_systemctl "$verbe" "$unit"; done
fi

dire "Hermes OS installé pour l'utilisateur courant." "Hermes OS installed for the current user."
dire "Intégration précédente sauvegardée : $BACKUP_DIR (retour : install.sh --rollback)" "Previous integration saved: $BACKUP_DIR (to go back: install.sh --rollback)"
dire "Lancement : menu applications → Hermes OS (ou 'hermes-os-session')." "To open it: applications menu → Hermes OS (or 'hermes-os-session')."
if [[ "$VOULU" == 1 ]]; then
  dire "Backend (http://127.0.0.1:8000) et frontend (http://127.0.0.1:3000) : démarrent avec la session." "Backend (http://127.0.0.1:8000) and frontend (http://127.0.0.1:3000): start with your session."
  dire "  Pour refuser : packaging/omarchy/install.sh --sans-demarrage" "  To turn that off: packaging/omarchy/install.sh --sans-demarrage"
  if grep -q '^HERMES_FRONTEND_SCRIPT=dev' "$ENV_FILE"; then
    # Mesuré le 2026-11-15 : `next dev` 5,4 Gio, `next start` 0,16.
    dire "  Le frontend est en mode développement (5,4 Gio de RAM en permanence) : HERMES_FRONTEND_SCRIPT=start dans $ENV_FILE" "  The frontend is in development mode (5.4 GiB of RAM at all times): HERMES_FRONTEND_SCRIPT=start in $ENV_FILE"
  fi
else
  dire "Backend et frontend : démarrés à l'ouverture de Hermes OS, arrêtés à sa fermeture." "Backend and frontend: started when Hermes OS opens, stopped when it closes."
  dire "  Fenêtre fermée, aucune routine ne part (briefing compris). Pour changer : install.sh --demarrage" "  With the window closed, no routine runs (briefing included). To change: install.sh --demarrage"
fi
dire "Hermes Agent: service enregistré mais démarré à la demande." "Hermes Agent: service registered, started on demand."
dire "ComfyUI: service enregistré mais désactivé par défaut." "ComfyUI: service registered, off by default."
if [[ -n "$PRESET" ]]; then
  "$ROOT/packaging/omarchy/preset.sh" "$PRESET"
else
  dire "Résidents CPU (mémoire, routage Decide, résumé) : choisir un préréglage —" "CPU services (memory, Decide routing, summary): choose a preset —"
  dire "  packaging/omarchy/preset.sh complet|standard|minimal   (voir presets.conf)" "  packaging/omarchy/preset.sh complet|standard|minimal   (see presets.conf)"
fi
dire "Diagnostic : .venv/bin/python -m backend.diagnostic" "Diagnostics: .venv/bin/python -m backend.diagnostic"
