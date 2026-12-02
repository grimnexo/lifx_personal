"""Shared dependency-free REST client for LIFX Personal integrations."""
import json
import math
import re
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

DEFAULT_URL = 'http://localhost:8080/api/v1'

RESOURCES = ('lights', 'groups', 'scenes', 'patterns', 'global-presets', 'schedules')


class ApiError(Exception):
    pass


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        # Do not send service credentials to redirected destinations.
        return None


def normalize_url(value):
    parts = urlsplit(value.strip())
    if (parts.scheme not in ('http', 'https') or not parts.hostname or parts.username is not None
            or parts.password is not None or parts.query or parts.fragment):
        raise ApiError('Use an HTTP(S) backend URL, e.g. http://localhost:8080/api/v1')
    path = parts.path.rstrip('/') or '/api/v1'
    if path != '/api/v1':
        raise ApiError('URL must be the backend address or its /api/v1 base')
    return parts.scheme + '://' + parts.netloc + path


def validate_token(token):
    if not isinstance(token, str) or not token or not token.isascii() or any(c.isspace() for c in token):
        raise ApiError('Invalid or missing API token')
    return token


def safe_id(value):
    if not re.fullmatch(r'[A-Za-z0-9_.-]+', value) or value in ('.', '..'):
        raise ApiError('Resource ID contains unsupported path characters')
    return value


class Client:
    def __init__(self, url, token, timeout=10):
        self.url = normalize_url(url)
        self.token = validate_token(token)
        self.timeout = timeout
        # Direct LAN requests; do not forward credentials through ambient proxies.
        self.opener = build_opener(ProxyHandler({}), NoRedirect())

    def request(self, route, method='GET', body=None, params=None):
        url = self.url + '/' + route.lstrip('/')
        if params:
            url += '?' + urlencode(params)
        headers = {'Authorization': 'Bearer ' + self.token, 'Accept': 'application/json'}
        data = None
        if body is not None:
            data = json.dumps(body, allow_nan=False).encode('utf-8')
            headers['Content-Type'] = 'application/json'
        req = Request(url, data=data, headers=headers, method=method)
        try:
            with self.opener.open(req, timeout=self.timeout) as response:
                result = json.load(response)
        except HTTPError as exc:
            try:
                with exc:
                    detail = json.load(exc).get('error', 'Request failed')
            except (ValueError, AttributeError, OSError):
                detail = 'Request failed'
            raise ApiError('HTTP {}: {}'.format(exc.code, detail)) from None
        except (URLError, OSError) as exc:
            raise ApiError('Could not reach {}: {}'.format(self.url, exc)) from None
        except (ValueError, UnicodeError):
            raise ApiError('Server did not return valid JSON; check the backend URL') from None
        if not isinstance(result, dict):
            raise ApiError('Unexpected response format')
        if result.get('ok') is False:
            raise ApiError(str(result.get('error', 'Request failed')))
        return result

    def collection(self, resource, params=None):
        if resource not in RESOURCES:
            raise ApiError('Unknown resource collection: ' + str(resource))
        result = self.request(resource, params=params)
        items = result.get(resource.replace('-', '_'))
        if not isinstance(items, list) or any(not isinstance(x, dict) for x in items):
            raise ApiError('Missing resource collection: ' + resource)
        return items

    def resolve(self, resource, value, raw_id=False):
        """Resolve an exact ID or a unique case-insensitive exact display name."""
        if raw_id:
            return safe_id(value)
        items = self.collection(resource)
        id_key = 'mac' if resource == 'lights' else 'id'
        name_key = 'label' if resource == 'lights' else 'name'
        matches = [x for x in items if x.get(id_key) == value]
        if not matches:
            matches = [x for x in items if str(x.get(name_key, '')).casefold() == value.casefold()]
        if len(matches) != 1:
            raise ApiError(('Ambiguous' if matches else 'Unknown') + ' ' + resource + ': ' + value
                           + '; use list to find the ID')
        return safe_id(str(matches[0][id_key]))


CONTROL_RANGES = {'h': (0, 360), 's': (0, 100), 'b': (0, 100),
                  'k': (1500, 9000), 'transition': (0, 7200)}


def validate_command(body):
    if not isinstance(body, dict) or not set(body) - {'transition'}:
        raise ApiError('Provide at least one light setting other than transition')
    for key, value in body.items():
        if key == 'power':
            if not isinstance(value, bool):
                raise ApiError('power must be a boolean')
        elif key in CONTROL_RANGES:
            lo, hi = CONTROL_RANGES[key]
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not lo <= value <= hi or not math.isfinite(value):
                raise ApiError('{} must be between {} and {}'.format(key, lo, hi))
        else:
            raise ApiError('Unknown light setting: ' + str(key))
    return dict(body)


def plan_set(client, kind, target, body, raw_id=False):
    body = validate_command(body)
    if kind == 'all':
        if target is not None:
            raise ApiError('Whole-house control does not accept a target')
        return 'all', body
    if kind not in ('light', 'group') or not target:
        raise ApiError('Select an individual light or group')
    return kind + '/' + client.resolve(kind + 's', target, raw_id), body


def resolve_lights(client, lights, raw_id=False):
    if not isinstance(lights, list) or not lights or any(not isinstance(x, str) or not x.strip() for x in lights):
        raise ApiError('Select at least one light')
    return list(dict.fromkeys(client.resolve('lights', light, raw_id) for light in lights))


def plan_scene(client, scene, raw_id=False):
    return 'scene/' + client.resolve('scenes', scene, raw_id) + '/apply', None


def plan_pattern(client, pattern, lights, raw_id=False):
    return ('pattern/' + client.resolve('patterns', pattern, raw_id) + '/apply',
            {'lights': resolve_lights(client, lights, raw_id)})


def plan_stop(client, lights, raw_id=False):
    return 'stop-lights', {'lights': resolve_lights(client, lights, raw_id)}


def plan_preset(client, preset, light, raw_id=False):
    return ('light/' + client.resolve('lights', light, raw_id) + '/global-preset/' +
            client.resolve('global-presets', preset, raw_id), None)


def get_resource(client, resource, target, raw_id=False):
    if resource not in RESOURCES:
        raise ApiError('Unknown resource collection: ' + str(resource))
    return client.request(resource + '/' + client.resolve(resource, target, raw_id))
