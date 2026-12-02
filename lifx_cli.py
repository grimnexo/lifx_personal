#!/usr/bin/env python3
"""Standalone LIFX Personal REST API command line client (Python 3.8+)."""
import argparse
import getpass
import json
import math
import os
import re
import sys
import stat
import tempfile
import warnings
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

VERSION = '1.1.1'
DEFAULT_URL = 'http://localhost:8080/api/v1'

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


def config_path():
    base = os.environ.get('XDG_CONFIG_HOME')
    root = Path(base) if base and Path(base).is_absolute() else Path.home() / '.config'
    return root / 'lifx-personal' / 'cli.json'


def validate_token(token):
    if not isinstance(token, str) or not token or not token.isascii() or any(c.isspace() for c in token):
        raise CliError('Invalid or missing API token')
    return token


def load_config():
    path = config_path()
    try:
        fd = os.open(str(path), os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_NONBLOCK', 0))
    except FileNotFoundError:
        return {}
    except OSError as exc:
        raise CliError('Could not open CLI config: ' + str(exc)) from None
    with os.fdopen(fd, 'r', encoding='utf-8') as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode):
            raise CliError('CLI config must be a regular file')
        if os.name == 'posix' and (info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) & 0o077):
            raise CliError('CLI config must be owned by you and private (chmod 600 ' + str(path) + ')')
        try:
            data = json.load(stream)
            if not isinstance(data, dict):
                raise ValueError()
            return {'url': normalize_url(data['url']), 'token': validate_token(data['token'])}
        except (ValueError, KeyError, TypeError, CliError):
            raise CliError('Invalid CLI config; use lifx config clear and lifx config setup') from None


def save_config(url, token):
    path = config_path()
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if os.name == 'posix':
        info = path.parent.stat()
        if info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) & 0o022:
            raise CliError('CLI config directory must be owned by you and not group/world writable')
    fd, tmp = tempfile.mkstemp(prefix='.cli-', dir=str(path.parent))
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as stream:
            json.dump({'url': normalize_url(url), 'token': validate_token(token)}, stream, indent=2)
            stream.write('\n')
        os.replace(tmp, str(path))
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def credentials(explicit_url=None):
    env_url = os.environ.get('LIFX_API_URL')
    env_token = os.environ.get('LIFX_API_TOKEN', '').strip()
    saved = load_config()
    url = normalize_url(explicit_url or env_url or saved.get('url') or DEFAULT_URL)
    if env_token:
        # Environment overrides explicitly supply a credential for the chosen URL.
        return url, validate_token(env_token), 'environment'
    if saved:
        if url != saved['url']:
            raise CliError('Saved token belongs to a different backend; supply LIFX_API_TOKEN or run lifx config setup')
        return url, saved['token'], 'saved config'
    return url, None, 'not configured'


def prompt_token():
    if not sys.stdin.isatty():
        raise CliError('Interactive token entry requires a terminal; use LIFX_API_TOKEN for automation')
    with warnings.catch_warnings():
        warnings.simplefilter('error', getpass.GetPassWarning)
        try:
            return validate_token(getpass.getpass('Service account token (hidden): ').strip())
        except getpass.GetPassWarning:
            raise CliError('Could not safely hide token input') from None


def configure(args):
    path = config_path()
    if args.config_command == 'clear':
        try:
            path.unlink()
        except FileNotFoundError:
            pass
        print('Local credentials removed. Revoke the token in User Management to invalidate it on the server.')
        if os.environ.get('LIFX_API_TOKEN'):
            print('LIFX_API_TOKEN is still set in this shell; unset it separately.')
        return
    if args.config_command == 'status':
        url, token, source = credentials(args.url)
        output({'api_url': url, 'token_configured': bool(token), 'token_source': source,
                'config_file': str(path)})
        return
    if args.config_command == 'verify':
        url, token, _ = credentials(args.url)
        output(Client(url, token or prompt_token(), args.timeout).request('capabilities'))
        return
    saved = load_config()
    if args.if_needed and saved:
        print('Existing CLI configuration retained. Run lifx config setup to change it.')
        return
    default_url = normalize_url(args.url or os.environ.get('LIFX_API_URL') or saved.get('url') or DEFAULT_URL)
    if not sys.stdin.isatty():
        raise CliError('Configuration requires an interactive terminal; use --no-config during unattended installation')
    print('Configure LIFX Personal CLI (stored on this machine only).')
    url = normalize_url(input('Backend URL [{}]: '.format(default_url)).strip() or default_url)
    token = prompt_token()
    if not args.skip_check:
        Client(url, token, args.timeout).request('capabilities')
        print('API authentication verified.')
    save_config(url, token)
    print('Saved credentials to ' + str(path))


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


class CliArgumentParser(argparse.ArgumentParser):
    """Normalize and validate light selections before touching credentials or the API."""
    def parse_args(self, args=None, namespace=None):
        result = super().parse_args(args, namespace)
        if result.command == 'pattern':
            if result.target and result.pattern_name:
                self.error('pattern: specify the pattern once, either positionally or with --pattern')
            result.target = result.target or result.pattern_name
            if not result.target:
                self.error('pattern: specify a pattern before --lights, or use --pattern NAME; '
                           'example: lifx pattern Brimstone --light LIGHT_ID')
            if not result.selected_lights:
                self.error('pattern: select at least one light with --light or --lights')
            result.lights = result.selected_lights
        elif result.command == 'stop':
            result.lights = (result.lights or []) + (result.selected_lights or [])
            if not result.lights:
                self.error('stop: select at least one light; example: lifx stop --light LIGHT_ID')
        return result


def add_examples(command, examples, note=None):
    command.formatter_class = argparse.RawDescriptionHelpFormatter
    command.epilog = 'Examples:\n  ' + '\n  '.join(examples)
    if note:
        command.epilog += '\n\n' + note
    return command


def add_light_options(command):
    command.add_argument('--light', dest='selected_lights', action='append', metavar='LIGHT',
                         help='One light name or ID; repeat for multiple lights')
    command.add_argument('--lights', dest='selected_lights', action='extend', nargs='+', metavar='LIGHT',
                         help='One or more light names or IDs; consumes values until the next option')


def parser():
    root = CliArgumentParser(prog='lifx', description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog='Examples:\n  lifx config setup\n  lifx check\n  lifx list lights --online true\n  lifx --dry-run set light "Desk Lamp" --brightness 25\n\nUse lifx help COMMAND or lifx COMMAND --help for more details. Global options go before the command.')
    root.add_argument('--version', action='version', version='LIFX Personal CLI ' + VERSION)
    root.add_argument('--url', help='Backend URL override (default: environment, saved URL, or localhost:8080)')
    root.add_argument('--timeout', type=number(0.1, 120), default=10, metavar='SECONDS', help='HTTP request timeout (default: 10 seconds)')
    root.add_argument('--json', action='store_true', help='Print resource lists as JSON')
    root.add_argument('--ids', action='store_true', help='Use literal IDs without discovery (for control-only tokens)')
    root.add_argument('--dry-run', action='store_true', help='Preview a change without sending a POST')
    sub = root.add_subparsers(dest='command', metavar='COMMAND')
    help_cmd = sub.add_parser('help', help='Show help for any command or subcommand')
    help_cmd.add_argument('topic', nargs='*', metavar='COMMAND')
    config = sub.add_parser('config', help='Set up, inspect, verify, or remove local credentials')
    conf = config.add_subparsers(dest='config_command', required=True, metavar='ACTION')
    setup = conf.add_parser('setup', help='Prompt for a server URL and token; verify and save privately')
    setup.add_argument('--if-needed', action='store_true', help='Keep an existing configuration')
    setup.add_argument('--skip-check', action='store_true', help='Save without verifying (offline or control-only tokens)')
    add_examples(setup, ['lifx config setup', 'lifx --url http://192.168.1.100:8080 config setup',
                         'lifx config setup --skip-check'],
                 'Setup verifies the read scope unless --skip-check is selected. Existing credentials are replaced only after successful setup.')
    add_examples(config, ['lifx config setup', 'lifx config status', 'lifx config verify', 'lifx config clear'])
    add_examples(conf.add_parser('status', help='Show effective URL and token source; never print the token'),
                 ['lifx config status'])
    add_examples(conf.add_parser('verify', help='Verify credentials with a read-only capabilities request'),
                 ['lifx config verify'], 'Requires the read scope.')
    add_examples(conf.add_parser('clear', help='Remove stored credentials (does not revoke the server token)'),
                 ['lifx config clear'], 'Revoke the token in User Management to invalidate it on the server.')
    sub.add_parser('examples', help='Print common usage examples')
    for name, help_text in (
        ('check', 'Read-only API smoke test'), ('capabilities', 'Inspect token scopes'),
        ('state', 'Get complete lighting state'), ('openapi', 'Get the OpenAPI document')):
        add_examples(sub.add_parser(name, help=help_text), ['lifx ' + name],
                     'Requires the read scope. Does not change lighting.')
    listing = sub.add_parser('list', help='List available resources')
    listing.add_argument('resource', choices=RESOURCES)
    listing.add_argument('--search', metavar='TEXT', help='Filter names or labels (case-insensitive substring)')
    listing.add_argument('--online', choices=('true', 'false'), help='Filter online/offline lights only')
    get = sub.add_parser('get', help='Inspect an individual resource')
    get.add_argument('resource', choices=RESOURCES)
    get.add_argument('target', help='Exact resource ID or unique display name')
    add_examples(listing, ['lifx list lights', 'lifx list lights --online true',
                           'lifx list lights --search desk', 'lifx list patterns',
                           'lifx --json list scenes'], 'Requires the read scope. --json is a global option.')
    add_examples(get, ['lifx get lights "Desk Lamp"', 'lifx get patterns Brimstone',
                       'lifx --ids get lights LIGHT_ID'], 'Requires the read scope.')

    set_root = sub.add_parser('set', help='Change light settings')
    add_examples(set_root, ['lifx set light "Desk Lamp" --brightness 50',
                            'lifx set group "Basement" --power on',
                            'lifx --dry-run set all --power off'])
    target = set_root.add_subparsers(dest='kind', required=True)
    for kind in ('light', 'group', 'all'):
        p = target.add_parser(kind)
        if kind != 'all':
            p.add_argument('target', help='Exact ID or unique display name')
        else:
            p.add_argument('--yes', action='store_true', help='Confirm whole-house change')
        p.add_argument('--power', choices=('on', 'off'), help='Turn power on or off')
        p.add_argument('--hue', type=number(0, 360), dest='h', metavar='DEGREES', help='Hue: 0 to 360 degrees')
        p.add_argument('--saturation', type=number(0, 100), dest='s', metavar='PERCENT', help='Saturation: 0 to 100; use 0 for white')
        p.add_argument('--brightness', type=number(0, 100), dest='b', metavar='PERCENT', help='Brightness: 0 to 100')
        p.add_argument('--kelvin', type=number(1500, 9000), dest='k', metavar='K', help='White color temperature: 1500 to 9000 K')
        p.add_argument('--transition', type=number(0, 7200), metavar='SECONDS', help='Fade duration: 0 to 7200 seconds')
        if kind == 'all':
            add_examples(p, ['lifx --dry-run set all --power off',
                             'lifx set all --power off --yes'], 'Requires all:control. Live whole-house changes require --yes.')
        else:
            subject = '"Desk Lamp"' if kind == 'light' else '"Basement"'
            prefix = 'lifx set ' + kind + ' ' + subject
            add_examples(p, [prefix + ' --power on',
                             prefix + ' --brightness 50 --transition 2',
                             prefix + ' --hue 275 --saturation 90 --brightness 40',
                             prefix + ' --saturation 0 --kelvin 2700',
                             'lifx --dry-run set ' + kind + ' ' + subject + ' --power off'],
                         'Requires ' + kind + 's:control. Name lookup requires read; use global --ids for literal IDs.')

    scene = sub.add_parser('scene', help='Apply a saved scene')
    scene.add_argument('target', metavar='SCENE', help='Scene name or ID')
    add_examples(scene, ['lifx list scenes', 'lifx scene "Evening"',
                         'lifx --dry-run scene "Evening"'], 'Requires scenes:control; name lookup requires read.')
    pattern = sub.add_parser('pattern', help='Start a saved pattern on selected lights',
                             usage='lifx pattern PATTERN (--light LIGHT | --lights LIGHT [LIGHT ...]) [options]')
    pattern.add_argument('target', nargs='?', metavar='PATTERN', help='Pattern name or ID (put before --lights)')
    pattern.add_argument('--pattern', dest='pattern_name', metavar='PATTERN', help='Explicit pattern name or ID; alternative to the positional pattern')
    add_light_options(pattern)
    add_examples(pattern, ['lifx list patterns',
                           'lifx pattern Brimstone --light LIGHT_ID',
                           'lifx pattern --light LIGHT_ID Brimstone',
                           'lifx pattern Brimstone --lights "Desk Lamp" "Floor Lamp"',
                           'lifx pattern --lights LIGHT_ID1 LIGHT_ID2 --pattern Brimstone',
                           'lifx pattern Brimstone --light "Desk Lamp" --light "Floor Lamp"',
                           'lifx --dry-run pattern Brimstone --light LIGHT_ID'],
                 'Requires patterns:control; name lookup requires read. Targets must be online and powered on. '
                 'With --lights, put the positional pattern first or use --pattern NAME to avoid ambiguity. '
                 'Use lifx stop --light LIGHT_ID to stop an effect.')
    stop = sub.add_parser('stop', help='Stop effects on selected lights',
                          usage='lifx stop [LIGHT ...] [--light LIGHT] [--lights LIGHT [LIGHT ...]]')
    stop.add_argument('lights', nargs='*', metavar='LIGHT', help='One or more light names or IDs (positional form)')
    add_light_options(stop)
    add_examples(stop, ['lifx stop LIGHT_ID', 'lifx stop --light LIGHT_ID',
                        'lifx stop --lights "Desk Lamp" "Floor Lamp"',
                        'lifx stop --light LIGHT_ID1 --light LIGHT_ID2',
                        'lifx --dry-run stop --light LIGHT_ID'],
                 'Requires patterns:control; name lookup requires read. Select at least one light.')
    preset = sub.add_parser('preset', help='Apply a global preset to an individual light')
    preset.add_argument('target', metavar='PRESET', help='Global preset name or ID')
    preset.add_argument('--light', required=True, help='Light name or ID')
    add_examples(preset, ['lifx list global-presets', 'lifx preset "Warm White" --light "Desk Lamp"',
                          'lifx --dry-run preset "Warm White" --light "Desk Lamp"'],
                 'Requires presets:apply; name lookup requires read.')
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

    def resolve_lights(values):
        return list(dict.fromkeys(resolve('lights', value) for value in values))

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
               {'lights': resolve_lights(args.lights)})
    elif command == 'stop':
        mutate('stop-lights', {'lights': resolve_lights(args.lights)})
    elif command == 'preset':
        mutate('light/' + resolve('lights', args.light) + '/global-preset/' +
               resolve('global-presets', args.target))


EXAMPLES = '''Discovery:
  lifx check
  lifx list lights --online true
  lifx list groups --search basement
  lifx get lights "Desk Lamp"
  lifx --json list scenes

Control (replace names with ones from your installation):
  lifx --dry-run set light "Desk Lamp" --brightness 25
  lifx set light "Desk Lamp" --power on --hue 275 --saturation 90 --brightness 50 --transition 2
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
  lifx set all --power off --yes

Credentials:
  lifx config setup
  lifx config status
  lifx config verify
'''


def main(argv=None):
    root = parser()
    args = root.parse_args(argv)
    try:
        if not args.command:
            root.print_help()
            return 0
        if args.command == 'help':
            if any(topic.startswith('-') for topic in args.topic):
                raise CliError('Specify command names only')
            root.parse_args(args.topic + ['--help'])
            return 0
        if args.command == 'examples':
            print(EXAMPLES)
            return 0
        if args.command == 'config':
            configure(args)
            return 0
        url, token, _ = credentials(args.url)
        if not token:
            token = prompt_token()
        execute(args, Client(url, token, args.timeout))
        return 0
    except (CliError, ValueError, EOFError, OSError) as exc:
        print('Error: ' + str(exc), file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130


if __name__ == '__main__':
    sys.exit(main())
