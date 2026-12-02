# LIFX Personal CLI

A dependency-free Python 3.8+ command-line client for the optional external LIFX Personal REST API. It runs on Linux/WSL without administrator privileges, Node.js, jq, or pip packages. It never accesses the controller database or UDP devices directly.

## Install

From the repository root:

```bash
bash install-cli.sh
```

Enable the external API in **Settings → Admin** and create a service account token in **User Management** before running setup. Accept the default backend URL for a local server, or enter the actual trusted LAN address. Paste the token at the hidden prompt. Setup checks the capabilities endpoint (requires read scope) before saving.

The executable is copied into `~/.local/bin/lifx`. The installer adds this directory to Bash startup files unless you pass `--no-path`. To use the command immediately in a terminal that does not already include that directory:

```bash
export PATH="$HOME/.local/bin:$PATH"
lifx check
```

The installer cannot modify its parent shell. New Bash terminals use the saved PATH. For other shells, add ~/.local/bin to PATH yourself. Run from any working directory afterward. If an old alias shadows the installed executable, run `unalias lifx` and remove the alias from your startup file.

## Configuration

| Command | Purpose |
|---|---|
| `lifx config setup` | Prompt for the URL and token; verify and save |
| `lifx config status` | Show effective URL, token source and config location without revealing the secret |
| `lifx config verify` | Verify authentication and read scope |
| `lifx config clear` | Delete local saved credentials (not server-side revocation) |
| `lifx config setup --skip-check` | Configure offline or with a control-only token |

The credential file is `$XDG_CONFIG_HOME/lifx-personal/cli.json` (default `~/.config/lifx-personal/cli.json`), with owner-only permissions. It contains a plaintext bearer credential and must remain private. On WSL, keep it in the Linux home filesystem, not a shared Windows mount. Do not commit it, share it, or include it in unprotected backups. Revoke compromised tokens in User Management.

The URL precedence is `--url`, then `LIFX_API_URL`, then the saved URL, then localhost:8080. A supplied `LIFX_API_TOKEN` overrides the saved credential; a saved credential is never sent to a different URL. Without a saved or environment token, interactive commands prompt securely. To override the configured credentials temporarily, use your own sourced environment script. Unset the variables to return to saved settings.

## Help and command reference

```bash
lifx
lifx --help
lifx help
lifx help set light
lifx config --help
lifx examples
lifx --version
```

Global options precede the command: `--url URL`, `--timeout SECONDS`, `--json`, `--ids`, `--dry-run`.

| Command | Required permission |
|---|---|
| check, capabilities, state, openapi | read |
| list RESOURCE, get RESOURCE TARGET | read |
| set light TARGET | lights:control |
| set group TARGET | groups:control |
| set all --yes | all:control |
| scene TARGET | scenes:control |
| pattern TARGET --light LIGHT (or --lights LIGHT...) | patterns:control |
| stop LIGHT... (or --light LIGHT / --lights LIGHT...) | patterns:control |
| preset TARGET --light LIGHT | presets:apply |

Name resolution also requires read scope; use literal IDs with global `--ids` for control-only tokens. Exact IDs take precedence over case-insensitive exact names. Ambiguous names are rejected.

## Examples

Start with read-only discovery:

```bash
lifx check
lifx list lights
lifx list lights --online true
lifx list lights --search desk
lifx list groups
lifx list scenes
lifx list patterns
lifx list global-presets
lifx list schedules
lifx get lights "Desk Lamp"
lifx --json list lights
```

Replace example names with real names from your installation. Preview and control:

```bash
lifx --dry-run set light "Desk Lamp" --brightness 25
lifx set light "Desk Lamp" --power on
lifx set light "Desk Lamp" --hue 275 --saturation 90 --brightness 50 --transition 2
lifx set group "Basement" --power on --saturation 0 --kelvin 2700 --brightness 60
lifx scene "Evening"
lifx pattern "Aurora" --light "Desk Lamp"
lifx pattern --light "Desk Lamp" "Aurora"
lifx pattern "Aurora" --lights "Desk Lamp" "Floor Lamp"
lifx pattern --lights "Desk Lamp" "Floor Lamp" --pattern "Aurora"
lifx stop --light "Desk Lamp"
lifx stop --lights "Desk Lamp" "Floor Lamp"
lifx preset "Warm White" --light "Desk Lamp"
lifx --ids set light LIGHT_ID --power on
lifx --dry-run set all --power off
lifx set all --power off --yes
```

Power is on/off; hue is 0–360 degrees; saturation and brightness are percentages (0–100); kelvin is 1500–9000; transition is seconds (0–7200). For white light set saturation to zero. Standalone patterns require online powered-on bulbs. Dry runs resolve names but send no POST; they do not prove that the token has permission for the eventual mutation. Live whole-house changes require --yes.

### Pattern and stop syntax

Use repeatable `--light LIGHT` for single targets or `--lights LIGHT [LIGHT ...]` for multiple targets. Because `--lights` consumes consecutive values, place the positional pattern before it, or use the explicit `--pattern PATTERN` option. `stop` also accepts the original positional light list. Duplicate resolved IDs are removed before sending a request.

Run `lifx help pattern`, `lifx help stop`, or `lifx help set light` to see command-specific examples and permissions.

## Troubleshooting

- HTTP 401: token invalid, expired, revoked or account disabled.
- HTTP 403: missing permission; name discovery requires read.
- HTTP 404: API disabled, wrong backend version, or missing resource.
- HTTP 409: target unavailable.
- Connection refused: verify backend host, port and service status.
- A successful response describes the controller's optimistic state, not guaranteed UDP delivery. Inspect the state again after polling.

The CLI returns nonzero status for failed requests and does not automatically retry mutations. It refuses redirects and ignores ambient HTTP proxy variables. HTTP is unencrypted; use a trusted local network or secure private transport. Never expose the controller directly to the internet.

## Update and uninstall

```bash
git pull --ff-only
bash install-cli.sh --no-config
lifx --version
```

Reinstalling normally retains existing credentials. The installed executable is a copy, so pull alone does not update it. To remove it:

```bash
lifx config clear
bash install-cli.sh --uninstall
```

Uninstall preserves the saved configuration unless you explicitly clear it, and leaves the harmless PATH entry in Bash startup files. Revoke the token server-side if it is no longer needed.

See also the [main README](README.md) for backend setup.
