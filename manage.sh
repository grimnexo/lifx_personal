#!/usr/bin/env bash
# Native LIFX installation and management on Linux.
set -Eeuo pipefail

ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
STATE="$ROOT/.lifx"
MODE_FILE="$STATE/mode"
PORT_FILE="$STATE/port"
PID_FILE="$STATE/lifx.pid"
LOG_FILE="$STATE/lifx.log"
DB_FILE="$ROOT/lifx.db"

info() { printf '[lifx] %s\n' "$*"; }
fail() { printf '[lifx] ERROR: %s\n' "$*" >&2; exit 1; }
ensure_state() { mkdir -p -- "$STATE"; }

mode() {
  if [[ -f "$MODE_FILE" ]]; then cat "$MODE_FILE"; fi
}
saved_port() {
  if [[ -f "$PORT_FILE" ]]; then
    printf '%s' "$(<"$PORT_FILE")"
  else
    printf '8080'
  fi
}
valid_port() {
  # Limit the digits before Bash arithmetic to avoid integer overflow on corrupted input.
  [[ "$1" =~ ^[0-9]{1,5}$ ]] && ((10#$1 >= 1 && 10#$1 <= 65535))
}
port() {
  local value
  value="$(saved_port)"
  valid_port "$value" || fail 'Invalid saved port. Run ./manage.sh port to repair it.'
  printf '%d' "$((10#$value))"
}
port_for_repair() {
  local value
  value="$(saved_port)"
  if valid_port "$value"; then
    printf '%d' "$((10#$value))"
  else
    printf '8080'
  fi
}
port_display() {
  local value
  value="$(saved_port)"
  if valid_port "$value"; then
    printf '%d' "$((10#$value))"
  else
    printf 'invalid (choose option 8 to repair)'
  fi
}
validate_port() {
  valid_port "$1" || fail 'Port must be an integer from 1 to 65535.'
}
configure_port() {
  local proposed default_port
  default_port="$(port_for_repair)"
  if [[ "$(port_display)" == invalid* ]]; then
    info "Saved port is invalid; using $default_port as the replacement default."
  fi
  read -r -p "HTTP port [$default_port]: " proposed
  proposed="${proposed:-$default_port}"
  validate_port "$proposed"
  ensure_state
  printf '%d\n' "$((10#$proposed))" > "$PORT_FILE"
  info "Port set to $(port). Restart the service if already running."
}
require_mode() {
  [[ "$(mode)" == native ]] || fail 'Run ./manage.sh install native first. Former container installs must be stopped manually before migration.'
}
check_python() {
  command -v python3 >/dev/null || fail 'Python 3.8+ is required for native mode.'
  python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 8) else 1)' || fail 'Python 3.8+ is required.'
}
check_node() {
  command -v node >/dev/null && command -v npm >/dev/null || fail 'Node.js and npm are required for native builds (Node 20.19+ or 22.12+).'
  node -e 'const [v,m]=process.versions.node.split(".").map(Number);process.exit((v===20&&m>=19)||(v===22&&m>=12)||v>22?0:1)' || fail 'Unsupported Node version. Use Node 20.19+ or 22.12+.'
}
native_pid() {
  [[ -f "$PID_FILE" ]] || return 1
  local pid args
  pid="$(<"$PID_FILE")"
  [[ "$pid" =~ ^[0-9]+$ ]] || return 1
  kill -0 "$pid" 2>/dev/null || return 1
  args="$(ps -p "$pid" -o args= 2>/dev/null || :)"
  [[ "$args" == *"$ROOT/hl_lifx_control.py"* ]] || return 1
  printf '%s' "$pid"
}
native_stop() {
  local pid i
  if ! pid="$(native_pid)"; then
    rm -f -- "$PID_FILE"
    info 'No wrapper-managed native process is running.'
    return
  fi
  kill -TERM "$pid"
  for ((i=0; i<30; i++)); do
    if ! native_pid >/dev/null; then
      rm -f -- "$PID_FILE"
      info 'Native service stopped.'
      return
    fi
    sleep 0.2
  done
  fail "Process $pid did not exit; investigate manually."
}
native_start() {
  check_python
  [[ -d "$ROOT/web/dist" ]] || fail 'Missing web/dist. Run ./manage.sh install native first.'
  local pid current_port
  current_port="$(port)"
  if pid="$(native_pid)"; then info "Native service already running (PID $pid)."; return; fi
  ensure_state
  rm -f -- "$PID_FILE"
  (
    cd "$ROOT"
    nohup env PYTHONUNBUFFERED=1 LIFX_REQUIRE_ADMIN=1 PORT="$current_port" \
      python3 "$ROOT/hl_lifx_control.py" >>"$LOG_FILE" 2>&1 </dev/null &
    echo $! > "$PID_FILE"
  )
  sleep 1
  if pid="$(native_pid)"; then
    info "Native service running (PID $pid): http://localhost:$(port)"
  else
    tail -n 20 "$LOG_FILE" >&2 || :
    fail 'Native service failed to start. Check the log or whether the port is already in use.'
  fi
}
install_native() {
  check_python; check_node
  if [[ "$(mode)" == docker ]]; then
    fail 'Stop the old container and change the saved mode to native as described in INSTALL.md before installing.'
  fi
  info 'Installing the React UI locally (npm ci + build)...'
  (cd "$ROOT/web" && npm ci --no-audit --no-fund && npm run build)
  info 'Checking administrator account...'
  python3 "$ROOT/scripts/bootstrap_user.py" --db "$DB_FILE"
  ensure_state
  printf 'native\n' > "$MODE_FILE"
  info 'Native installation ready. Existing database and legacy files were not overwritten.'
}
install() {
  [[ "${1:-native}" == native ]] || fail 'Only native installation is supported.'
  install_native
  if [[ -t 0 ]]; then
    local answer
    read -r -p 'Start the application now? [Y/n]: ' answer
    [[ "$answer" =~ ^[Nn]$ ]] || start
  fi
}
start() { require_mode; native_start; }
stop() { require_mode; native_stop; }
restart() { stop; start; }
status() {
  require_mode
  local pid current_port
  current_port="$(port)"
  info "Mode: native | Port: $current_port | Database: $DB_FILE"
  if pid="$(native_pid)"; then info "Running (PID $pid)"; else info 'Not running under the wrapper'; fi
}
logs() {
  require_mode
  [[ -f "$LOG_FILE" ]] || fail 'No native log yet.'
  tail -n 100 -f "$LOG_FILE"
}
backup() {
  require_mode
  [[ -f "$DB_FILE" ]] || fail 'No lifx.db exists yet.'
  local destination
  ensure_state
  mkdir -p "$STATE/backups"
  destination="$STATE/backups/lifx-$(date +%Y%m%d-%H%M%S).db"
  check_python
  python3 - "$DB_FILE" "$destination" <<'PY'
import sqlite3, sys
with sqlite3.connect(sys.argv[1]) as source, sqlite3.connect(sys.argv[2]) as target:
    source.backup(target)
PY
  chmod 600 "$destination" 2>/dev/null || :
  info "Database backup created: $destination"
}
update() {
  require_mode
  [[ -d "$ROOT/.git" ]] || fail 'Updates require a Git checkout. Downloaded archives should be updated manually.'
  command -v git >/dev/null || fail 'git is required for updates.'
  [[ -z "$(git -C "$ROOT" status --porcelain --untracked-files=no)" ]] || fail 'Tracked files have local changes; commit or stash before updating.'

  info 'Fetching fast-forward updates from the configured upstream branch...'
  git -C "$ROOT" pull --ff-only
  check_python; check_node
  (cd "$ROOT/web" && npm ci --no-audit --no-fund && npm run build)
  if native_pid >/dev/null; then native_stop; native_start; fi
  info 'Update complete. Your lifx.db was preserved.'
}
password() {
  require_mode
  check_python
  python3 "$ROOT/scripts/bootstrap_user.py" --db "$DB_FILE" --reset
}
usage() {
  cat <<'HELP'
Usage: ./manage.sh [command]
  (no command)             Interactive menu
  install [native]   Build and configure an installation
  start | stop | restart    Control the native process
  status | logs             Inspect the service (Ctrl-C exits logs)
  update                    Pull fast-forward changes and rebuild
  port                      Change HTTP port (restart afterward)
  backup                    Safely back up live SQLite database
  password                  Reset a local account password
  help                      Show this help

Native installation preserves lifx.db in the repository directory. LAN use only.
HELP
}
menu() {
  while true; do
    printf '\n=== LIFX Personal Manager ===\n'
    printf 'Mode: %s | Port: %s\n' "$(mode)" "$(port_display)"
    printf '1) Install / rebuild\n2) Start\n3) Stop\n4) Restart\n5) Status\n6) Logs\n7) Update\n8) Change port\n9) Back up database\n10) Reset password\n0) Exit\n'
    local choice
    read -r -p 'Select: ' choice || return
    case "$choice" in
      1) install;; 2) start;; 3) stop;; 4) restart;; 5) status;;
      6) logs;; 7) update;; 8) configure_port;; 9) backup;;
      10) password;; 0) return;; *) info 'Invalid option.';;
    esac
  done
}
case "${1:-}" in
  '') menu;;
  install) install "${2:-}";;
  start) start;; stop) stop;; restart) restart;; status) status;; logs) logs;;
  update) update;; port) configure_port;; backup) backup;; password) password;;
  help|-h|--help) usage;; *) usage; exit 2;;
esac
