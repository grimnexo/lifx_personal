# Install and manage LIFX Personal

LIFX Personal runs natively on Linux (including WSL where LAN connectivity works). It uses Python 3.8+ and a locally built React UI (Node.js 20.19+ or 22.12+ with npm). Keep the HTTP port on a trusted LAN; never expose it directly to the internet.

## First installation

Clone the repository and run:

```bash
chmod +x manage.sh
./manage.sh install native
./manage.sh start
```

The installer creates the initial administrator account interactively (12+ character password) if there are no existing accounts. It retains existing accounts and configuration. Visit http://<server-LAN-IP>:8080. Use the account menu or mobile More > User Management to create additional users. Devices remain signed in with an HttpOnly cookie for up to one year, renewed on use. Clearing cookies, expiration, logout or administrator revocation requires another login.

## Existing native installation

Back up the database and pull the update:

```bash
./manage.sh backup
./manage.sh update
```

The first existing account becomes administrator automatically. Former Rooms are converted to Groups; matching groups are reused and favorites remapped. Browser-local IP and clock display preferences now default to the account settings and can be changed under Settings.

## Moving from a former container installation

Container deployment is no longer supported. Before updating, use the old version's management script to stop the container and back up the database. Remove the old container (do not delete the repository or its database). Ensure your native user owns the repository's database and can write to its directory. Then pull the update, remove only the old runtime marker and reinstall:

```bash
rm -f .lifx/mode
./manage.sh install native
./manage.sh start
```

The database remains in the repository root. Never run two controllers against the same database or port.

## Management commands

```bash
./manage.sh                  # Interactive menu
./manage.sh start
./manage.sh stop
./manage.sh restart
./manage.sh status
./manage.sh logs              # Ctrl-C exits log viewer
./manage.sh update            # Fast-forward pull, rebuild, restart if running
./manage.sh port              # Change HTTP port; restart afterward
./manage.sh backup            # SQLite online backup in .lifx/backups/
./manage.sh password          # Reset account password, clear PIN, revoke sessions
```

Native management runs a background process, not a registered OS service. For boot-time startup, configure your OS service manager (e.g. systemd) to launch Python directly or invoke the wrapper with appropriate process supervision. Do not run a second instance alongside the wrapper. The native process does not survive a reboot by itself.

For direct development startup, build the UI with `cd web && npm ci && npm run build`, then run `PORT=8080 python3 hl_lifx_control.py` from the repository root. Direct development startup retains the legacy test account behavior on a fresh database; use the installer for actual household deployments.

If discovery fails, verify the host and bulbs share the appropriate LAN/VLAN, inbound UDP replies are allowed, and broadcast or direct-IP scan settings are correct. Keep off-machine backups of the database.
