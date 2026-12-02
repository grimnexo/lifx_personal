"""Optional external API, independent of the browser session API."""
import math
from lifx_openapi import specification
from urllib.parse import parse_qs, urlsplit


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
    if not app.db['settings'].get('external_api_enabled'):
        return fail('External API disabled', 404)
    auth = handler.headers.get('Authorization', '')
    identity = app.store.service_token_identity(auth[7:]) if auth.startswith('Bearer ') else None
    if not identity:
        return fail('Invalid or expired API token', 401)
    scopes = set(identity['scopes'])
    route = parts[2:]
    if method == 'GET':
        if 'read' not in scopes:
            return fail('Read scope required', 403)
        if route == ['openapi.json']:
            return reply(specification())
        resources = {'lights': 'lights', 'groups': 'groups', 'scenes': 'scenes', 'patterns': 'patterns',
                     'global-presets': 'global_presets', 'schedules': 'schedules'}
        if route == ['capabilities']:
            return reply({'ok': True, 'version': '1', 'scopes': sorted(scopes), 'resources': list(resources)})
        if route != ['state'] and (len(route) not in (1, 2) or route[0] not in resources):
            return fail('Unknown endpoint', 404)
        def collection(key):
            if key == 'lights':
                with app.lock:
                    return [app.view(d) for d in app.devices.values()]
            return list(app.db.get(key, []))
        if route == ['state']:
            return reply({'ok': True, **{key: collection(key) for key in resources.values()}})
        key = resources[route[0]]
        items = collection(key)
        if len(route) == 2:
            item = next((x for x in items if x.get('mac' if key == 'lights' else 'id') == route[1]), None)
            return reply({'ok': True, 'item': item}) if item is not None else fail('Resource not found', 404)
        params = parse_qs(urlsplit(handler.path).query)
        search = params.get('search', [''])[0].casefold()
        if search:
            items = [x for x in items if search in str(x.get('label' if key == 'lights' else 'name', '')).casefold()]
        if key == 'lights' and 'online' in params:
            online = params['online'][0].lower()
            if online not in ('true', 'false'):
                return fail('online must be true or false', 400)
            items = [x for x in items if bool(x.get('online')) == (online == 'true')]
        return reply({'ok': True, key: items})
    if method != 'POST':
        return fail('Method not allowed', 405)
    required = None
    if route == ['all']:
        required = 'all:control'
    elif len(route) == 2 and route[0] in ('light', 'group'):
        required = 'lights:control' if route[0] == 'light' else 'groups:control'
    elif len(route) == 3 and route[0] == 'scene' and route[2] == 'apply':
        required = 'scenes:control'
    elif route == ['stop-lights'] or (len(route) == 3 and route[0] == 'pattern' and route[2] == 'apply'):
        required = 'patterns:control'
    elif len(route) == 4 and route[0] == 'light' and route[2] == 'global-preset':
        required = 'presets:apply'
    if required is None:
        return fail('Unknown endpoint', 404)
    if required not in scopes:
        return fail('Scope required: ' + required, 403)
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
