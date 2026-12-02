# LIFX Personal MCP integration

Optional local stdio MCP server for AI agents. Uses the same REST client as the CLI. No backend changes, extra listening port, database access or Docker required.

## Setup (Linux / WSL)

From the repository root, using Python 3.10+:

```bash
python3 -m venv ~/.local/share/lifx-mcp/venv
~/.local/share/lifx-mcp/venv/bin/python -m pip install -r integrations/mcp/requirements.txt
```

Enable the external API and issue a **separate** service account token in User Management. Include read scope; add only the control scopes your agent requires. Set the environment in the process launching the MCP client:

```bash
export LIFX_MCP_URL=http://localhost:8080/api/v1
read -rs -p 'MCP token: ' LIFX_MCP_TOKEN
export LIFX_MCP_TOKEN
echo
```

Read-only mode is the default. To explicitly enable scoped control tools:

```bash
export LIFX_MCP_ALLOW_CONTROL=1
```

Configure your MCP client to launch the following command using absolute paths (replace the paths with your installation):

```json
{
  "mcpServers": {
    "lifx-personal": {
      "command": "/home/USER/.local/share/lifx-mcp/venv/bin/python",
      "args": ["/absolute/path/to/lifx_personal/integrations/mcp/server.py"],
      "env": {
        "LIFX_MCP_URL": "http://localhost:8080/api/v1",
        "LIFX_MCP_ALLOW_CONTROL": "0"
      }
    }
  }
}
```

The client must inherit LIFX_MCP_TOKEN or inject it through its private secret configuration. Some clients do not inherit shell environment variables; consult your client's configuration. Never put the real token into a tracked file. Restart the MCP client after changing the configuration. This is a stdio server, not a remote HTTP endpoint; stdout is reserved for protocol messages.

## Tools

Read tools: capabilities, list_lights, list_groups, list_scenes, list_patterns, list_presets, list_schedules, get_state, get_resource_details.

Control tools are advertised only if LIFX_MCP_ALLOW_CONTROL=1 and the token has the matching operation scope at startup: set_light, set_group, set_all (power only, explicit confirmation flag), apply_scene, apply_pattern, stop_pattern, apply_preset.

Try asking your agent to list online lights, inspect the Basement group, or preview which lights are in a scene. With appropriate control permissions, ask it to set a specific light to 25% brightness or start Brimstone on an identified light.

The REST backend validates every request, including after token revocation. Restart the adapter to refresh its advertised tool set after a permission change. Operation scopes do not restrict particular rooms or bulbs. Groups and scenes can affect many lights. Use a narrowly scoped token and client-side approval for mutations. The confirmation flag is not a substitute for actual human approval.

Commands report optimistic controller state, not guaranteed UDP delivery. Never expose the backend directly to the internet.

## Verification

Run the repository CLI tests with `python3 -m unittest discover -s tests -p 'test_cli.py' -v`. MCP-specific tests require the optional SDK and use a mocked REST client, not physical bulbs.
