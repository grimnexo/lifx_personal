#!/usr/bin/env python3
"""Standalone LIFX Personal REST API command line client (Python 3.8+)."""
import argparse
import getpass
import json
import math
import os
import re
import sys
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

RESOURCES = ('lights', 'groups', 'scenes', 'patterns', 'global-presets', 'schedules')


class CliError(Exception):
    pass


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        # Do not send service credentials to redirected destinations.
        return None


def normalize_url(value):
    parts = urlsplit(value.strip())
    if (parts.scheme not in ('http', 'https') or not parts.hostname or parts.username is not None
            or parts.password is not None or parts.query or parts.fragment):
        raise CliError('Use an HTTP(S) backend URL, e.g. http://localhost:8080/api/v1')
    path = parts.path.rstrip('/') or '/api/v1'
    if path != '/api/v1':
        raise CliError('URL must be the backend address or its /api/v1 base')
    return parts.scheme + '://' + parts.netloc + path


def safe_id(value):
    if not re.fullmatch(r'[A-Za-z0-9_.-]+', value) or value in ('.', '..'):
        raise CliError('Resource ID contains unsupported path characters')
    return value


class Client:
    def __init__(self, url, token, timeout=10):
        self.url = normalize_url(url)
        self.token = token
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
            raise CliError('HTTP {}: {}'.format(exc.code, detail)) from None
        except (URLError, OSError) as exc:
            raise CliError('Could not reach {}: {}'.format(self.url, exc)) from None
        except (ValueError, UnicodeError):
            raise CliError('Server did not return valid JSON; check the backend URL') from None
        if not isinstance(result, dict):
            raise CliError('Unexpected response format')
        if result.get('ok') is False:
            raise CliError(str(result.get('error', 'Request failed')))
        return result

    def collection(self, resource, params=None):
        result = self.request(resource, params=params)
        items = result.get(resource.replace('-', '_'))
        if not isinstance(items, list):
            raise CliError('Missing resource collection: ' + resource)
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
            raise CliError(('Ambiguous' if matches else 'Unknown') + ' ' + resource + ': ' + value
                           + '; use list to find the ID')
        return safe_id(str(matches[0][id_key]))


def number(lo, hi):
    def convert(value):
        try:
            n = float(value)
        except ValueError:
            raise argparse.ArgumentTypeError('Expected a number') from None
        if not math.isfinite(n) or not lo <= n <= hi:
            raise argparse.ArgumentTypeError('Must be between {} and {}'.format(lo, hi))
        return n
    return convert


def parser():
    root = argparse.ArgumentParser(description=__doc__)
    root.add_argument('--url', default=os.environ.get('LIFX_API_URL', 'http://localhost:8080/api/v1'),
                      help='Backend URL (or LIFX_API_URL)')
    root.add_argument('--timeout', type=number(0.1, 120), default=10)
    root.add_argument('--json', action='store_true', help='Print resource lists as JSON')
    root.add_argument('--ids', action='store_true', help='Use literal IDs without discovery (for control-only tokens)')
    root.add_argument('--dry-run', action='store_true', help='Preview a change without sending a POST')
    sub = root.add_subparsers(dest='command', required=True)
    for name, help_text in (
        ('check', 'Read-only API smoke test'), ('capabilities', 'Inspect token scopes'),
        ('state', 'Get complete lighting state'), ('openapi', 'Get the OpenAPI document')):
        sub.add_parser(name, help=help_text)
    listing = sub.add_parser('list', help='List available resources')
    listing.add_argument('resource', choices=RESOURCES)
    listing.add_argument('--search')
    listing.add_argument('--online', choices=('true', 'false'))
    get = sub.add_parser('get', help='Inspect an individual resource')
    get.add_argument('resource', choices=RESOURCES)
    get.add_argument('target')

    set_root = sub.add_parser('set', help='Change light settings')
    target = set_root.add_subparsers(dest='kind', required=True)
    for kind in ('light', 'group', 'all'):
        p = target.add_parser(kind)
        if kind != 'all':
            p.add_argument('target')
        else:
            p.add_argument('--yes', action='store_true', help='Confirm whole-house change')
        p.add_argument('--power', choices=('on', 'off'))
        p.add_argument('--hue', type=number(0, 360), dest='h')
        p.add_argument('--saturation', type=number(0, 100), dest='s')
        p.add_argument('--brightness', type=number(0, 100), dest='b')
        p.add_argument('--kelvin', type=number(1500, 9000), dest='k')
        p.add_argument('--transition', type=number(0, 7200), help='Fade duration in seconds')

    scene = sub.add_parser('scene', help='Apply a saved scene')
    scene.add_argument('target')
    pattern = sub.add_parser('pattern', help='Start a saved pattern on selected lights')
    pattern.add_argument('target')
    pattern.add_argument('--lights', nargs='+', required=True)
    stop = sub.add_parser('stop', help='Stop effects on selected lights')
    stop.add_argument('lights', nargs='+')
    preset = sub.add_parser('preset', help='Apply a global preset to an individual light')
    preset.add_argument('target')
    preset.add_argument('--light', required=True)
    return root


def output(value):
    print(json.dumps(value, indent=2, ensure_ascii=True))


def print_list(resource, items):
    if resource == 'lights':
        print('{:<18} {:<30} {:<8} {:<6} {:>10}'.format('ID', 'LABEL', 'ONLINE', 'POWER', 'BRIGHTNESS'))
        for x in items:
            print('{:<18} {:<30} {:<8} {:<6} {:>10}'.format(
                str(x.get('mac', '')), str(x.get('label', '')), 'yes' if x.get('online') else 'no',
                'on' if x.get('on') else 'off', str(x.get('b', '?')) + '%'))
    else:
        print('{:<36} {}'.format('ID', 'NAME'))
        for x in items:
            print('{:<36} {}'.format(str(x.get('id', '')), str(x.get('name', ''))))
    print('{} item(s)'.format(len(items)))


def execute(args, client):
    def resolve(resource, value):
        return client.resolve(resource, value, args.ids)

    def mutate(route, body=None):
        if args.dry_run:
            output({'dry_run': True, 'method': 'POST', 'path': '/api/v1/' + route, 'body': body})
        else:
            output(client.request(route, 'POST', body))

    command = args.command
    if command == 'check':
        caps = client.request('capabilities')
        counts = {resource: len(client.collection(resource)) for resource in RESOURCES}
        spec = client.request('openapi.json')
        output({'ok': True, 'version': caps.get('version'), 'scopes': caps.get('scopes'),
                'counts': counts, 'openapi': spec.get('openapi'), 'mutations_sent': 0})
    elif command in ('capabilities', 'state', 'openapi'):
        output(client.request('openapi.json' if command == 'openapi' else command))
    elif command == 'list':
        if args.online is not None and args.resource != 'lights':
            raise CliError('--online is only supported for lights')
        params = {k: v for k, v in (('search', args.search), ('online', args.online)) if v is not None}
        items = client.collection(args.resource, params)
        if args.json:
            output(items)
        else:
            print_list(args.resource, items)
    elif command == 'get':
        output(client.request(args.resource + '/' + resolve(args.resource, args.target)))
    elif command == 'set':
        body = {key: getattr(args, key) for key in ('h', 's', 'b', 'k', 'transition')
                if getattr(args, key) is not None}
        if args.power is not None:
            body['power'] = args.power == 'on'
        if not set(body) - {'transition'}:
            raise CliError('Provide at least one light setting other than transition')
        if args.kind == 'all':
            if not args.yes and not args.dry_run:
                raise CliError('Use --yes to confirm changing every light')
            route = 'all'
        else:
            route = args.kind + '/' + resolve(args.kind + 's', args.target)
        mutate(route, body)
    elif command == 'scene':
        mutate('scene/' + resolve('scenes', args.target) + '/apply')
    elif command == 'pattern':
        mutate('pattern/' + resolve('patterns', args.target) + '/apply',
               {'lights': [resolve('lights', value) for value in args.lights]})
    elif command == 'stop':
        mutate('stop-lights', {'lights': [resolve('lights', value) for value in args.lights]})
    elif command == 'preset':
        mutate('light/' + resolve('lights', args.light) + '/global-preset/' +
               resolve('global-presets', args.target))


def main(argv=None):
    args = parser().parse_args(argv)
    try:
        token = os.environ.get('LIFX_API_TOKEN', '').strip()
        if not token and sys.stdin.isatty():
            token = getpass.getpass('LIFX service account token: ').strip()
        if not token:
            raise CliError('Set LIFX_API_TOKEN in your client environment')
        if not token.isascii() or any(c.isspace() for c in token):
            raise CliError('Invalid API token format')
        execute(args, Client(args.url, token, args.timeout))
        return 0
    except (CliError, ValueError, EOFError) as exc:
        print('Error: ' + str(exc), file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130


if __name__ == '__main__':
    sys.exit(main())
