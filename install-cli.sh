#!/usr/bin/env bash
# Install the LIFX Personal CLI for the current Linux/WSL user.
set -euo pipefail
ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"

BIN_DIR="$HOME/.local/bin"
CONFIGURE=1
UPDATE_PATH=1
REMOVE=0
usage() {
    cat <<'HELP'
Usage: bash install-cli.sh [options]

Install or update lifx in ~/.local/bin. No sudo or Python packages needed.
On first install, prompt for the backend URL and service account token.

  --no-config    Install/update without prompting for credentials
  --no-path      Do not modify Bash startup files
  --uninstall    Remove the installed executable (keep credentials)
  -h, --help     Show this help
HELP
}
while (($#)); do
    case "$1" in
        --no-config) CONFIGURE=0 ;;
        --no-path) UPDATE_PATH=0 ;;
        --uninstall) REMOVE=1 ;;
        -h|--help) usage; exit 0 ;;
        *) echo "Unknown option: $1" >&2; usage >&2; exit 2 ;;
    esac
    shift
done
if ((REMOVE)); then
    if [[ -f "$BIN_DIR/lifx" ]] && grep -aq 'Standalone LIFX Personal REST API command line client' "$BIN_DIR/lifx"; then
        rm -- "$BIN_DIR/lifx"
        echo "Removed $BIN_DIR/lifx. Saved credentials were retained."
    elif [[ -e "$BIN_DIR/lifx" || -L "$BIN_DIR/lifx" ]]; then
        echo "Refusing to remove an unrecognized lifx executable." >&2; exit 1
    else
        echo "LIFX CLI is not installed here."
    fi
    exit 0
fi
command -v python3 >/dev/null || { echo "Python 3 is required." >&2; exit 1; }
python3 -c 'import sys; sys.exit(sys.version_info < (3, 8))' || { echo "Python 3.8+ is required." >&2; exit 1; }
mkdir -p -- "$BIN_DIR"
if [[ -L "$BIN_DIR/lifx" ]] || { [[ -e "$BIN_DIR/lifx" ]] && ! grep -aq 'Standalone LIFX Personal REST API command line client' "$BIN_DIR/lifx"; }; then
    echo "Refusing to overwrite an unrecognized lifx executable in $BIN_DIR." >&2; exit 1
fi
tmp="$(mktemp "$BIN_DIR/.lifx-install.XXXXXX")"
trap 'rm -f -- "$tmp"' EXIT
stage="$(mktemp -d)"
trap 'rm -f -- "$tmp"; rm -rf -- "$stage"' EXIT
install -m 644 -- "$ROOT/lifx_cli.py" "$stage/__main__.py"
install -m 644 -- "$ROOT/lifx_api_client.py" "$stage/lifx_api_client.py"
python3 -m zipapp "$stage" -p '/usr/bin/env python3' -o "$tmp"
chmod 755 "$tmp"
python3 "$tmp" --version
mv -f -- "$tmp" "$BIN_DIR/lifx"
echo "Installed $BIN_DIR/lifx"

if ((UPDATE_PATH)); then
    # Add an idempotent block for interactive Bash shells. Login Bash normally
    # reads .profile or .bash_profile; handle both kinds of terminal.
    marker='# LIFX Personal CLI PATH'
    files=("$HOME/.bashrc")
    if [[ -f "$HOME/.bash_profile" ]]; then
        files+=("$HOME/.bash_profile")
    elif [[ -f "$HOME/.bash_login" ]]; then
        files+=("$HOME/.bash_login")
    else
        files+=("$HOME/.profile")
    fi
    for file in "${files[@]}"; do
        if ! grep -Fq "$marker" "$file" 2>/dev/null; then
            printf '\n%s\n%s\n' "$marker" 'case ":$PATH:" in *":$HOME/.local/bin:"*) ;; *) export PATH="$HOME/.local/bin:$PATH" ;; esac' >> "$file"
        fi
    done
fi
if ((CONFIGURE)); then
    "$BIN_DIR/lifx" config setup --if-needed
fi
echo
echo "Try: lifx help, lifx config status, lifx check, lifx list lights"
case ":$PATH:" in
    *":$BIN_DIR:"*) ;;
    *) echo 'For this terminal, run: export PATH="$HOME/.local/bin:$PATH"'
       echo 'New Bash terminals will find lifx automatically if PATH setup was enabled.' ;;
esac
