"""Optional external API, independent of the browser session API."""
import hmac
import math
import os


def configured_token():
    token = os.environ.get('LIFX_API_TOKEN', '')
    return token if len(token) >= 32 and token.isascii() and not any(c.isspace() for c in token) else ''


def allowed_command(body):
    ranges = {'h': (0, 360), 's': (0, 100), 'b': (0, 100), 'k': (1500, 9000), 'transition': (0, 7200)}
    if not isinstance(body, dict) or not body or not set(body) <= set(ranges) | {'power'} or not set(body) - {'transition'}:
        return False
    for key, value in body.items():
        if key == 'power':
            if not isinstance(value, bool):
                return False
        elif isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or not ranges[key][0] <= value <= ranges[key][1]:
            return False
    return True


def dispatch(handler, parts, method, body, app):
    """Run only explicitly allowed operations through the existing controller."""
    reply = handler.send_json
    def fail(message, status):
        return reply({'ok': False, 'error': message}, status)
    if not app.db['settings'].get('external_api_enabled') or not configured_token():
        return fail('External API disabled', 404)
    auth = handler.headers.get('Authorization', '')
    if not hmac.compare_digest(auth.encode('utf-8'), ('Bearer ' + configured_token()).encode('utf-8')):
        return fail('Invalid API token', 401)
    route = parts[2:]
    if method == 'GET':
        if route == ['state']:
            with app.lock:
                lights = [app.view(d) for d in app.devices.values()]
            return reply({'ok': True, 'lights': lights, **{k: app.db[k] for k in ('groups', 'scenes', 'patterns', 'global_presets')}})
        return fail('Unknown endpoint', 404)
    if method != 'POST':
        return fail('Method not allowed', 405)
    if route == ['all'] or (len(route) == 2 and route[0] in ('light', 'group')):
        if not allowed_command(body):
            return fail('Invalid light command', 400)
        with app.lock:
            if route == ['all']:
                macs = list(app.devices)
            elif route[0] == 'light':
                if route[1] not in app.devices:
                    return fail('Light not found', 404)
                macs = [route[1]]
            else:
                group = next((g for g in app.db['groups'] if g['id'] == route[1]), None)
                if group is None:
                    return fail('Group not found', 404)
                macs = group['members']
            online = [m for m in dict.fromkeys(macs) if m in app.devices and app.is_online(app.devices[m])]
            if not online:
                return fail('No online target lights', 409)
            app.apply(online, body)
            return reply({'ok': True, 'lights': app.light_views(online), 'skipped': [m for m in macs if m not in online]})
    if len(route) == 3 and route[0] == 'scene' and route[2] == 'apply':
        scene = next((s for s in app.db['scenes'] if s['id'] == route[1]), None)
        if not scene:
            return fail('Scene not found', 404)
        return reply({'ok': True, 'lights': app.light_views(app.apply_scene(scene))})
    if route == ['stop-lights'] or (len(route) == 3 and route[0] == 'pattern' and route[2] == 'apply'):
        macs = body.get('lights')
        if not isinstance(macs, list) or not macs or not all(isinstance(m, str) for m in macs):
            return fail('Provide a nonempty list of light IDs', 400)
        if route == ['stop-lights']:
            app.stop_effect(macs)
            return reply({'ok': True, 'lights': app.light_views(macs)})
        pattern = next((p for p in app.db['patterns'] if p['id'] == route[1]), None)
        if not pattern:
            return fail('Pattern not found', 404)
        changed = app.run_pattern(macs, pattern)
        return reply({'ok': True, 'lights': app.light_views(changed), 'skipped': [m for m in macs if m not in changed]})
    if len(route) == 4 and route[0] == 'light' and route[2] == 'global-preset':
        preset = next((p for p in app.db['global_presets'] if p['id'] == route[3]), None)
        if not preset:
            return fail('Global preset not found', 404)
        with app.lock:
            d = app.devices.get(route[1])
            if not d or not app.is_online(d):
                return fail('Light is offline or unknown', 409)
            app.apply([route[1]], app.global_preset_command(preset))
            return reply({'ok': True, 'lights': app.light_views([route[1]])})
    return fail('Unknown endpoint', 404)
