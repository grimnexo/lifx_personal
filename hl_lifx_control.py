#!/usr/bin/env python3
"""hl_lifx_control: local LIFX controller. Speaks the LIFX LAN UDP protocol and serves a web UI + JSON API.
Standard library only (Python 3.8+). See README.md."""
import datetime as dt, hashlib, hmac, ipaddress, json, math, mimetypes, os, random, re, secrets, socket, sqlite3, struct, threading, time
import html, sys
import lifx_external_api
from lifx_service_accounts import admin_route as service_admin_route
from lifx_starters import STANDARD_PATTERNS, STANDARD_PRESETS, merge_starters
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from lifx_db import DATA_KEYS, LIST_KEYS, SESSION_SECONDS, Store, import_legacy_if_empty

VERSION = '1.1.0'  # bump on every release and add an entry to CHANGELOG.md
PORT = int(os.environ.get('PORT', 8080))
LIFX = 56700
SRC = 0x4C494658
HERE = os.path.dirname(os.path.abspath(__file__))
DIST = os.path.join(HERE, 'web', 'dist')  # built by `npm run build` in web/
DATA_DIR = os.path.abspath(os.environ.get('LIFX_DATA_DIR') or HERE)
os.makedirs(DATA_DIR, exist_ok=True)
DB_FILE = os.path.join(DATA_DIR, 'lifx.db')
store = Store(DB_FILE)
import_legacy_if_empty(store, DATA_DIR)


def clean_light_ips(items):
    out, seen = [], set()
    for x in (items if isinstance(items, list) else []):
        raw_ip, name = (x.get('ip'), x.get('name')) if isinstance(x, dict) else (x, '')
        ip = str(raw_ip or '').strip()
        try:
            ipaddress.IPv4Address(ip)
        except ValueError:
            continue
        if ip in seen:
            continue
        seen.add(ip)
        out.append({'ip': ip, 'name': str(name or '').strip()[:60]})
    return out


DEFAULT_WARM_PRESETS = [2000, 2700, 3500, 4000, 5000, 6500]
db = {'settings': {'broadcast': '255.255.255.255', 'ips': [], 'poll': 3, 'transition': 0.5, 'scan': [], 'lat': None, 'lon': None, 'light_order': [], 'offline_after': None,
                   'warm_presets': DEFAULT_WARM_PRESETS, 'favorite_colors': [], 'page_title': 'LIFX Personal', 'external_api_enabled': False}}
db['settings'].update(store.get_data('settings', {}))
db['settings']['ips'] = clean_light_ips(db['settings']['ips'])
for _key in LIST_KEYS:
    db[_key] = store.get_data(_key, [])

lock = threading.RLock()
devices = {}
_seq = 0
sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
sock.bind(('', 0))


def save():
    with store.lock:
        store.save_data({k: db[k] for k in DATA_KEYS})


def num(v, default=0.0):
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


def macs_of(lst):
    return [m for m in lst if isinstance(m, str)] if isinstance(lst, list) else []


def clean_patterns(lst):
    out = []
    for p in lst if isinstance(lst, list) else []:
        if not isinstance(p, dict) or not str(p.get('id', '')).strip():
            continue
        steps = [{'h': num(c.get('h')) % 360, 's': min(100, max(0, num(c.get('s')))), 'b': min(100, max(0, num(c.get('b'), 100))),
                  'k': max(1500, min(9000, num(c.get('k'), 3500))), 'seconds': min(60, max(0.5, num(c.get('seconds'), 2)))}
                 for c in (p.get('steps') if isinstance(p.get('steps'), list) else []) if isinstance(c, dict)][:32]
        if steps:
            out.append({'id': str(p['id']), 'name': str(p.get('name', '')).strip()[:40] or 'Pattern', 'steps': steps})
    return out


def validate_global_presets(raw):
    """Shared, device-independent single-light presets; reject invalid writes."""
    if not isinstance(raw, list) or len(raw) > 200:
        raise ValueError('Provide a list of at most 200 global presets')
    result, ids = [], set()
    for p in raw:
        if not isinstance(p, dict):
            raise ValueError('Invalid global preset')
        pid, name = p.get('id'), p.get('name')
        if not isinstance(pid, str) or not re.fullmatch(r'[A-Za-z0-9_.-]{1,80}', pid) or pid in ids:
            raise ValueError('Invalid or duplicate preset ID')
        if not isinstance(name, str) or not 1 <= len(name.strip()) <= 80:
            raise ValueError('Preset name must be 1 to 80 characters')
        power = p.get('power')
        if power not in ('keep', 'on', 'off'):
            raise ValueError('Invalid preset power behavior')
        values = {}
        for key, lo, hi in (('h', 0, 360), ('s', 0, 100), ('b', 0, 100), ('k', 1500, 9000)):
            v = p.get(key)
            if key == 'b' and v is None:
                values[key] = None  # keep the target light's current brightness
                continue
            if isinstance(v, bool) or not isinstance(v, (int, float)) or not lo <= v <= hi or not math.isfinite(v):
                raise ValueError(f'Invalid preset {key} setting')
            values[key] = v
        ids.add(pid)
        result.append({'id': pid, 'name': name.strip(), 'power': power, **values})
    return result


def global_preset_command(preset):
    command = {key: preset[key] for key in ('h', 's', 'k')}
    if preset['b'] is not None:
        command['b'] = preset['b']
    if preset['power'] != 'keep':
        command['power'] = preset['power'] == 'on'
    return command


def preset_light_config(raw, members):
    """Validate a preset draft against the group's current membership."""
    if not isinstance(raw, dict) or not raw:
        raise ValueError('Select at least one group light')
    allowed = set(members)
    result = {}
    for mac, c in raw.items():
        if mac not in allowed:
            raise ValueError('Group membership changed; reopen the preset editor')
        if not isinstance(c, dict) or not isinstance(c.get('on'), bool):
            raise ValueError('Invalid light power setting')
        values = {}
        for key, lo, hi in (('h', 0, 360), ('s', 0, 100), ('b', 0, 100), ('k', 1500, 9000)):
            value = c.get(key)
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or not lo <= value <= hi:
                raise ValueError(f'Invalid light {key} setting')
            values[key] = value
        label = c.get('label')
        result[mac] = {'label': label[:80] if isinstance(label, str) and label.strip() else mac,
                       'on': c['on'], **values}
    return result


def clean_scenes(lst):
    out = []
    for s in lst if isinstance(lst, list) else []:
        if not isinstance(s, dict) or not str(s.get('id', '')).strip() or not isinstance(s.get('lights'), dict):
            continue
        lights = {m: {'on': bool(c.get('on')), 'h': num(c.get('h')), 's': num(c.get('s')), 'b': num(c.get('b')), 'k': num(c.get('k'), 3500)}
                  for m, c in s['lights'].items() if isinstance(c, dict)}
        runs = [{'pattern': str(r['pattern']), 'lights': macs_of(r.get('lights'))}
                for r in (s.get('patterns') if isinstance(s.get('patterns'), list) else [])
                if isinstance(r, dict) and r.get('pattern')]
        out.append({'id': str(s['id']), 'name': str(s.get('name', '')).strip()[:40] or 'Scene', 'lights': lights, 'patterns': runs})
    return out


def clean_kelvin(lst):
    out = set()
    for x in lst:
        try:
            out.add(max(1500, min(9000, int(float(x)))))
        except (TypeError, ValueError):
            pass
    return sorted(out)


def clean_favorites(lst):
    return [{'type': f['type'], 'id': str(f['id'])} for f in (lst if isinstance(lst, list) else [])
            if isinstance(f, dict) and f.get('type') in ('light', 'group', 'scene') and f.get('id')]


db['scenes'] = clean_scenes(db['scenes'])
db['patterns'] = clean_patterns(db['patterns'])
# Seed only absent libraries; preserve intentionally empty and migrated collections.
for _key, _starters in (('patterns', STANDARD_PATTERNS), ('global_presets', STANDARD_PRESETS)):
    if store.get_data(_key, None) is None:
        db[_key] = merge_starters(db[_key], _starters)
        store.save_data({_key: db[_key]})


PBKDF2_ROUNDS = 200_000
attempts = {}  # username -> [failed count, locked until]


def hash_secret(secret, salt=None):
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac('sha256', secret.encode(), salt, PBKDF2_ROUNDS)
    return {'salt': salt.hex(), 'hash': digest.hex()}


def check_secret(secret, rec):
    if not rec:
        return False
    digest = hashlib.pbkdf2_hmac('sha256', secret.encode(), bytes.fromhex(rec['salt']), PBKDF2_ROUNDS)
    return hmac.compare_digest(digest.hex(), rec['hash'])


def new_user(username, name, password):
    return {'id': secrets.token_hex(6), 'username': username, 'name': name, 'theme': 'auto',
            'password': hash_secret(password), 'pin': None}


APPEARANCE_OPTIONS = {
    'theme': ('auto', 'light', 'dark'),
    'accent': ('blue', 'teal', 'green', 'violet', 'amber', 'orange', 'rose', 'slate'),
    'palette': ('default', 'paper', 'mist', 'sage', 'dusk'),
    'layout': ('top', 'side'),
    'contrast': ('standard', 'high'),
    'textSize': ('small', 'default', 'large'),
    'motion': ('system', 'reduce'),
    'favoritesView': ('list', 'small', 'large', 'grid'),
}
APPEARANCE_DEFAULTS = {'theme': 'auto', 'accent': 'blue', 'palette': 'default', 'layout': 'top',
                       'contrast': 'standard', 'textSize': 'default', 'motion': 'system', 'favoritesView': 'large'}


def appearance_of(u):
    return {k: u.get(k, APPEARANCE_DEFAULTS[k]) for k in APPEARANCE_OPTIONS}


NAVIGATION_LINKS = ('users', 'scenes', 'patterns', 'devices')


def clean_navigation_links(value, role):
    if not isinstance(value, list) or any(not isinstance(x, str) or x not in NAVIGATION_LINKS for x in value):
        raise ValueError('Unknown navigation link')
    return [x for x in dict.fromkeys(value) if x != 'users' or role == 'admin']


def public_user(u):
    return {'id': u['id'], 'username': u['username'], 'name': u['name'], **appearance_of(u),
            'hasPin': bool(u.get('pin')), 'role': u['role'],
            'showIps': u.get('showIps', False), 'hour24': u.get('hour24', True),
            'navigationLinks': clean_navigation_links(u.get('navigationLinks', []), u['role'])}


if store.user_count() == 0:
    if os.environ.get('LIFX_REQUIRE_ADMIN') == '1':
        raise SystemExit('No accounts exist. Run ./manage.sh install to create an administrator first.')
    store.insert_user(new_user('test', 'Test user', 'test'))  # legacy direct-start development behavior


def packet(mtype, mac=None, payload=b''):
    global _seq
    _seq = (_seq + 1) & 255
    flags = 1024 | 0x1000 | (0 if mac else 0x2000)  # protocol, addressable, tagged if broadcast
    target = (bytes.fromhex(mac) if mac else b'\0' * 6) + b'\0\0'
    hdr = struct.pack('<HHI8s6sBB8sH2s', 36 + len(payload), flags, SRC, target,
                      b'\0' * 6, 1, _seq, b'\0' * 8, mtype, b'\0\0')  # res_required = 1
    return hdr + payload


send_failures = {}


def tx(buf, ip):
    try:
        sock.sendto(buf, (ip, LIFX))
    except OSError as e:
        send_failures[e.errno] = send_failures.get(e.errno, 0) + 1
        if send_failures[e.errno] == 1:
            print('send error:', ip, e, '(further errors of this type are suppressed)')


stats = {'replies': 0}


def local_ip(target):
    for t in (target, '8.8.8.8'):
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.connect((t, LIFX))
            ip = s.getsockname()[0]
            s.close()
            return ip
        except OSError:
            pass
    return None


def scan_targets():
    """Unicast addresses to probe: configured CIDR ranges, else the /24 around this machine."""
    nets = []
    for c in db['settings'].get('scan', []):
        try:
            nets.append(ipaddress.ip_network(c, strict=False))
        except ValueError:
            pass
    if not nets:
        ip = local_ip(db['settings']['broadcast'])
        if ip:
            nets.append(ipaddress.ip_network(ip + '/24', strict=False))
    return [str(h) for n in nets if n.num_addresses <= 1024 for h in n.hosts()]


def rx_loop():
    while True:
        try:
            m, (ip, _) = sock.recvfrom(1024)
        except OSError:
            continue
        if len(m) < 36 or struct.unpack_from('<I', m, 4)[0] != SRC:
            continue
        mtype = struct.unpack_from('<H', m, 32)[0]
        mac = m[8:14].hex()
        if mtype == 3:
            stats['replies'] += 1
        if mtype in (3, 107):
            with lock:
                d = devices.setdefault(mac, {'mac': mac, 'label': mac, 'h': 0, 's': 0, 'b': 0, 'k': 3500, 'on': False})
                d['ip'] = ip
                d['seen'] = time.time()
                if mtype == 107:
                    h, s, b, k, _, power = struct.unpack_from('<HHHHhH', m, 36)
                    receive_light_state(d, h, s, b, k, power > 0, time.time())
                    d['label'] = m[48:80].split(b'\0')[0].decode('utf8', 'replace') or mac


def poll_loop():
    n = 0
    while True:
        try:
            poll_once(n)
        except Exception as e:
            print('poll error:', repr(e))
        n += 1
        time.sleep(max(1, db['settings']['poll']))


def poll_once(n):
    if True:
        s = db['settings']
        tx(packet(2), s['broadcast'])  # GetService: discovers new lights
        tx(packet(2), '255.255.255.255')
        for rec in s['ips']:
            tx(packet(2), rec['ip'])
        if not devices or n % 10 == 0:  # broadcasts can be filtered; also probe each address directly
            for ip in scan_targets():
                tx(packet(2), ip)
        with lock:
            known = [(d['mac'], d['ip']) for d in devices.values()]
        for mac, ip in known:
            tx(packet(101, mac), ip)  # LightGet: current state


def u16(v, mx):
    return max(0, min(65535, round(v / mx * 65535)))


def clear_scene(d):
    for key in ('scene_id', 'scene_name', 'scene_kind', 'scene_target', 'scene_settle_until', 'scene_before'):
        d.pop(key, None)


def pattern_color(d, now=None):
    now = time.time() if now is None else now
    if d.get('fx') == 'pattern' and now < d.get('fx_until', 0):
        return d.get('pat', {}).get('target')
    return None


def scene_baseline(d, scene_id):
    """Reapplying a scene must not replace its original restore point."""
    if d.get('scene_id') == scene_id and d.get('scene_before') is not None:
        return d['scene_before']
    color = pattern_color(d) or (d['h'], d['s'], d['b'], d['k'])
    return (*color, d['on'])


def restore_scene(d, duration=None):
    """Restore this light only, without restarting an earlier effect or scene."""
    before = d.get('scene_before')
    if before is None:
        return False
    if duration is None:
        duration = round(db['settings']['transition'] * 1000)
    h, s, b, k, on = before
    turning_on = on and not d['on']
    # If the light was off, send power-off first; if on, set color before power-on.
    if not on:
        tx(packet(117, d['mac'], struct.pack('<HI', 0, duration)), d['ip'])
    tx(packet(102, d['mac'], struct.pack('<BHHHHI', 0, h, s, b, k, 0 if turning_on else duration)), d['ip'])
    if on:
        tx(packet(117, d['mac'], struct.pack('<HI', 65535, duration)), d['ip'])
    d.update(h=h, s=s, b=b, k=k, on=on, fx_until=0)
    for key in ('fx', 'fl', 'pat', 'base'):
        d.pop(key, None)
    clear_scene(d)
    # Old poll replies and in-progress fades must not immediately overwrite the restored state.
    d['state_settle_until'] = time.time() + duration / 1000 + 1
    return True


def receive_light_state(d, h, s, b, k, on, now):
    """Keep scene targets during their fade; thereafter accept actual bulb state."""
    if now < d.get('state_settle_until', 0):
        return
    d.pop('state_settle_until', None)
    if d.get('scene_kind') == 'static':
        if now < d.get('scene_settle_until', 0):
            return
        th, ts, tb, tk, ton = d['scene_target']
        # Hue is circular and irrelevant for white. Allow small device rounding.
        hue_diff = min(abs(h - th), 65536 - abs(h - th))
        if (on != ton or (on and (abs(s - ts) > 655 or abs(b - tb) > 655
                                  or (ts > 655 and hue_diff > 655)
                                  or (ts <= 655 and abs(k - tk) > 100)))):
            clear_scene(d)
    elif d.get('fx') == 'pattern':
        if now < d.get('scene_settle_until', 0):
            return
        if not on:
            # An external power-off ends the running pattern; do not turn it back on.
            d['fx_until'] = 0
            d.pop('fx', None)
            d.pop('pat', None)
            clear_scene(d)
    d.update(on=on)
    if now >= d.get('fx_until', 0) and d.get('fx') != 'pattern':
        d.update(h=h, s=s, b=b, k=k)
        d.pop('fx', None)


def set_light(d, c, dur=None):
    """Apply color and/or power changes. dur is the fade in ms (default: the Settings fade time)."""
    # A manual adjustment starts from the displayed pattern color, not its saved base.
    target = pattern_color(d)
    if target:
        d.update(zip(('h', 's', 'b', 'k'), target))
    clear_scene(d)
    d.pop('state_settle_until', None)
    d['fx_until'] = 0  # manual control cancels our idea of a running effect
    d.pop('fx', None)
    d.pop('fl', None)
    d.pop('pat', None)
    if dur is None:
        dur = round(db['settings']['transition'] * 1000)
    turning_on = c.get('power') is True and not d.get('on')
    if any(k in c for k in ('h', 's', 'b', 'k')):
        h = c.get('h', d['h'] / 65535 * 360)
        s = c.get('s', d['s'] / 65535 * 100)
        b = c.get('b', d['b'] / 65535 * 100)
        k = int(max(1500, min(9000, c.get('k', d['k']))))
        hh, ss, bb = u16(h % 360, 360), u16(s, 100), u16(b, 100)
        # a light that is off and about to turn on gets its color instantly, so the power-on fade rises smoothly to it
        tx(packet(102, d['mac'], struct.pack('<BHHHHI', 0, hh, ss, bb, k, 0 if turning_on else dur)), d['ip'])
        d.update(h=hh, s=ss, b=bb, k=k)
    if 'power' in c:
        tx(packet(117, d['mac'], struct.pack('<HI', 65535 if c['power'] else 0, dur)), d['ip'])
        d['on'] = bool(c['power'])


def clamp_secs(v, hi):
    try:
        v = float(v)
        return max(0.0, min(float(hi), v)) if math.isfinite(v) else None
    except (TypeError, ValueError):
        return None


def apply(macs, c):
    """Apply changes to lights. An optional 'transition' (seconds, max 7200) overrides the default fade for this call."""
    c = dict(c)
    t = clamp_secs(c.pop('transition', None), 7200)
    dur = None if t is None else round(t * 1000)
    with lock:
        for m in macs:
            if m in devices:
                set_light(devices[m], c, dur)


# ---- Effects: the bulb itself runs LIFX "SetWaveform" (type 103), so no cloud and no flicker from network lag ----
# kind -> (waveform id, period in ms, dip: fraction of own brightness used when no color is given)
WAVES = {'breathe': (1, 3000, 0.03), 'pulse': (4, 1000, 0.0), 'strobe': (4, 100, 0.0)}  # 1 = SINE, 4 = PULSE
CONTINUOUS_SECONDS = 3600  # toggled-on breathe/pulse/flicker run up to an hour; strobe is capped at 60 s
EFFECTS = set(WAVES) | {'flicker'}
# 'flicker' (candle) has no bulb-side waveform, so the server emulates it: see flicker_loop()


def offline_limit():
    s = db['settings']
    return s['offline_after'] or s['poll'] * 4 + 3


def is_online(d):
    return time.time() - d['seen'] < offline_limit()


def run_effect(macs, kind, color=None, times=None, seconds=None):
    """Breathe/pulse/strobe lights that are ON, then the bulb returns to its previous color by itself."""
    if kind == 'stop':
        return stop_effect(macs)
    if kind == 'flicker':
        return start_flicker(macs, color, seconds)
    wave, period, dip = WAVES[kind]
    if kind == 'strobe':
        cycles = min(float(seconds or 30), 60) * 1000 / period
    else:
        cycles = min(float(times), 1000) if times else CONTINUOUS_SECONDS * 1000 / period
    with lock:
        for m in macs:
            d = devices.get(m)
            if not d or not d.get('on') or not is_online(d):
                continue  # lights that are off (or unreachable) are skipped
            if time.time() >= d.get('fx_until', 0):
                d['base'] = (d['h'], d['s'], d['b'], d['k'])  # remember the real state, polls are gated during the effect
            bh, bs, bb, bk = d['base']
            if d.get('fx') == 'flicker':  # leaving candle mode: snap back so the wave returns to the real color
                tx(packet(102, m, struct.pack('<BHHHHI', 0, bh, bs, bb, bk, 0)), d['ip'])
                d.pop('fl', None)
            if color:
                h, s, b, k = u16(color['h'] % 360, 360), u16(color['s'], 100), u16(color['b'], 100), int(color.get('k', 3500))
            else:
                h, s, b, k = bh, bs, int(bb * dip), bk
            payload = struct.pack('<BBHHHHIfhB', 0, 1, h, s, b, max(1500, min(9000, k)), period, cycles, 0, wave)
            tx(packet(103, m, payload), d['ip'])
            clear_scene(d)
            d.pop('pat', None)
            d['fx'] = kind
            d['fx_until'] = time.time() + cycles * period / 1000 + 1


def start_flicker(macs, color, seconds):
    """Candle flicker: the flicker_loop thread sends randomized SetColor commands until the time is up."""
    secs = min(float(seconds or CONTINUOUS_SECONDS), CONTINUOUS_SECONDS)
    now = time.time()
    with lock:
        for m in macs:
            d = devices.get(m)
            if not d or not d.get('on') or not is_online(d):
                continue
            if now >= d.get('fx_until', 0):
                d['base'] = (d['h'], d['s'], d['b'], d['k'])
            if color:
                peak = (u16(color['h'] % 360, 360), u16(color['s'], 100), u16(color['b'], 100), int(color.get('k', 3500)))
            else:
                peak = d['base']
            clear_scene(d)
            d.pop('pat', None)
            d['fx'] = 'flicker'
            d['fl'] = {'end': now + secs, 'next': now, 'peak': peak, 'lvl': 1.0}
            d['fx_until'] = now + secs + 2  # keep polls from overwriting the saved state while we run and restore


def flicker_step(d, now):
    """One candle update for a bulb (called under the lock). Returns False when its flicker is over."""
    f = d.get('fl')
    if d.get('fx') != 'flicker' or not f:
        return False  # cancelled by hand or replaced by another effect: leave the bulb alone
    h, s, b, k = f['peak']
    if now >= f['end']:
        bh, bs, bb, bk = d['base']
        tx(packet(102, d['mac'], struct.pack('<BHHHHI', 0, bh, bs, bb, bk, 400)), d['ip'])  # fade back
        d.pop('fx', None)
        d.pop('fl', None)
        return False
    if now < f['next']:
        return True
    r = random.random()  # mostly gentle wobble, sometimes a deeper gust
    target = random.uniform(0.7, 1.0) if r < 0.7 else random.uniform(0.45, 0.7) if r < 0.93 else random.uniform(0.25, 0.45)
    f['lvl'] += (target - f['lvl']) * 0.8
    gap = random.uniform(0.15, 0.4)
    if s > 0:  # colored light: wiggle the hue a few degrees
        h = (h + random.randint(-700, 700)) % 65536
    else:      # white light: wiggle the warmth
        k = max(1500, min(9000, k + random.randint(-250, 250)))
    tx(packet(102, d['mac'], struct.pack('<BHHHHI', 0, h, s, max(1, int(b * f['lvl'])), k, int(gap * 1000))), d['ip'])
    f['next'] = now + gap
    return True


def flicker_loop():
    while True:
        try:
            now = time.time()
            with lock:
                for d in list(devices.values()):
                    if d.get('fx') == 'flicker':
                        flicker_step(d, now)
        except Exception as e:
            print('flicker error:', repr(e))
        time.sleep(0.05)


def run_pattern(macs, pattern, scene_id=None, scene_name=None):
    """Start a pattern on online lights. A scene may also power its assigned lights on."""
    now = time.time()
    started = []
    if not pattern.get('steps'):
        return started
    with lock:
        for m in dict.fromkeys(macs):
            d = devices.get(m)
            if not d or not is_online(d) or (not d.get('on') and scene_id is None):
                continue
            was_off = not d.get('on')
            before = scene_baseline(d, scene_id) if scene_id is not None else None
            if now >= d.get('fx_until', 0) or not d.get('base'):
                d['base'] = (d['h'], d['s'], d['b'], d['k'])
            clear_scene(d)
            d.pop('state_settle_until', None)
            if was_off:
                # Send the first step before power-on to avoid flashing the old color.
                d['on'] = True
            d['fx'] = 'pattern'
            d['pat'] = {'steps': pattern['steps'], 'i': -1, 'next': now,
                        'id': pattern.get('id'), 'name': pattern.get('name', 'Pattern'),
                        'restore_off': was_off}
            d['fx_until'] = now + CONTINUOUS_SECONDS
            d.pop('fl', None)
            if scene_id is not None:
                d['scene_id'] = scene_id
                d['scene_name'] = scene_name or 'Scene'
                d['scene_before'] = before
                d['scene_kind'] = 'pattern'
                d['scene_settle_until'] = now + 1
            pattern_step(d, now, instant=was_off)
            if was_off:
                fade = round(db['settings']['transition'] * 1000)
                tx(packet(117, m, struct.pack('<HI', 65535, fade)), d['ip'])
                d['scene_settle_until'] = now + fade / 1000 + 1
            started.append(m)
    return started


def finish_pattern(d, duration=400):
    """Restore the saved base color (and original off state for scene-started lights)."""
    if restore_scene(d, duration):
        return
    p = d.get('pat', {})
    h, s, b, k = d['base']
    if p.get('restore_off'):
        tx(packet(117, d['mac'], struct.pack('<HI', 0, duration)), d['ip'])
        d['on'] = False
    tx(packet(102, d['mac'], struct.pack('<BHHHHI', 0, h, s, b, k, duration)), d['ip'])
    d.update(h=h, s=s, b=b, k=k, fx_until=0)
    d.pop('fx', None)
    d.pop('pat', None)
    clear_scene(d)
    d['state_settle_until'] = time.time() + duration / 1000 + 1


def pattern_step(d, now, instant=False):
    """Advance one light's pattern (called under the lock)."""
    p = d.get('pat')
    if d.get('fx') != 'pattern' or not p:
        return
    if now >= d['fx_until']:
        # Keep a scene's restore point if its bulb is unreachable. Retry when
        # it returns instead of discarding the snapshot after an unconfirmed send.
        if d.get('scene_before') is not None and not is_online(d):
            return
        finish_pattern(d)
        return
    if now < p['next']:
        return
    p['i'] = (p['i'] + 1) % len(p['steps'])
    c = p['steps'][p['i']]
    h, s, b = u16(c['h'] % 360, 360), u16(c['s'], 100), u16(c['b'], 100)
    k = int(c['k'])
    tx(packet(102, d['mac'], struct.pack('<BHHHHI', 0, h, s, b, k, 0 if instant else round(c['seconds'] * 500))), d['ip'])
    # Publish the current step target, keeping the original base for restoration.
    p['target'] = (h, s, b, k)
    p['next'] = now + c['seconds']


def pattern_loop():
    while True:
        try:
            now = time.time()
            with lock:
                for d in list(devices.values()):
                    if d.get('fx') == 'pattern':
                        pattern_step(d, now)
        except Exception as e:
            print('pattern error:', repr(e))
        time.sleep(0.05)


def stop_effect(macs):
    with lock:
        for m in macs:
            d = devices.get(m)
            if d and d.get('fx') == 'pattern' and d.get('pat') and d.get('base'):
                finish_pattern(d, duration=0)
            elif d and d.get('base') and d.get('fx_until', 0) > time.time():
                h, s, b, k = d['base']
                tx(packet(102, m, struct.pack('<BHHHHI', 0, h, s, b, k, 0)), d['ip'])
                d.update(h=h, s=s, b=b, k=k, fx_until=0)
                d.pop('fx', None)
                d.pop('fl', None)


def view(d):
    now = time.time()
    online = now - d['seen'] < offline_limit()
    fx = d.get('fx') if now < d.get('fx_until', 0) else None
    h, s, b, k = pattern_color(d, now) or (d['h'], d['s'], d['b'], d['k'])
    p = d.get('pat', {}) if online and fx == 'pattern' else {}
    pattern = {'id': p.get('id'), 'name': p.get('name', 'Pattern')} if p else None
    scene = None
    # Preserve attribution for unreachable lights with a pending restore point.
    if d.get('scene_id') and d.get('scene_before') is not None:
        sc = next((sc for sc in db['scenes'] if sc['id'] == d['scene_id']), None)
        scene = {'id': d['scene_id'], 'name': sc['name'] if sc else d.get('scene_name', 'Scene'),
                 'kind': d['scene_kind']}
    return {'mac': d['mac'], 'label': d['label'], 'ip': d['ip'], 'online': online, 'on': d['on'],
            'h': round(h / 65535 * 360), 's': round(s / 65535 * 100),
            'b': round(b / 65535 * 100), 'k': k, 'fx': fx, 'scene': scene, 'pattern': pattern}


def light_views(macs):
    with lock:
        return [view(devices[m]) for m in dict.fromkeys(macs) if m in devices]


def apply_scene(scene):
    """Recall a scene and tag only the lights that actually receive commands."""
    changed = []
    fade = round(db['settings']['transition'] * 1000)
    with lock:
        for mac, c in scene['lights'].items():
            d = devices.get(mac)
            if not d or not is_online(d):
                continue
            before = scene_baseline(d, scene['id'])
            set_light(d, {'h': c['h'], 's': c['s'], 'b': c['b'], 'k': c['k'], 'power': c['on']}, fade)
            d['scene_id'] = scene['id']
            d['scene_name'] = scene['name']
            d['scene_before'] = before
            d['scene_kind'] = 'static'
            d['scene_target'] = (d['h'], d['s'], d['b'], d['k'], d['on'])
            d['scene_settle_until'] = time.time() + fade / 1000 + 1
            changed.append(mac)
        for run in scene['patterns']:
            p = next((p for p in db['patterns'] if p['id'] == run['pattern']), None)
            if p:
                changed.extend(run_pattern(run['lights'], p, scene_id=scene['id'], scene_name=scene['name']))
    return changed


def set_scene_active(scene_id, active):
    """Idempotently activate or restore a scene's remaining owned lights."""
    with lock:
        sc = next((s for s in db['scenes'] if s['id'] == scene_id), None)
        owned = [d for d in devices.values()
                 if d.get('scene_id') == scene_id and d.get('scene_before') is not None]
        if active and not sc:
            return {'ok': False, 'error': 'Scene not found'}, 404
        targets = set(sc['lights']) if sc else set()
        for run in sc['patterns'] if sc else []:
            targets.update(run['lights'])
        affected = set(d['mac'] for d in owned) | targets
        skipped = []
        if active:
            if not owned:
                changed = apply_scene(sc)
                affected.update(changed)
                skipped = sorted(targets - set(changed))
                if not changed:
                    return {'ok': False, 'error': 'No available lights for this scene'}, 409
            else:
                # Another browser may already have activated it. Don't restart
                # patterns or replace their original restore points.
                skipped = sorted(d['mac'] for d in owned if not is_online(d))
        else:
            for d in owned:
                if not is_online(d):
                    skipped.append(d['mac'])
                    continue
                restore_scene(d)
        still_active = any(d.get('scene_id') == scene_id and d.get('scene_before') is not None
                           for d in devices.values())
        return {'ok': True, 'active': still_active, 'skipped': skipped,
                'lights': light_views(sorted(affected))}, 200


# ---- Schedules: run by a background thread, so they work with the browser closed ----
fired = {}  # schedule id -> date it last ran


def sun_event(day, lat, lon, rise):
    """Sunrise/sunset (Almanac for Computers algorithm, good to a few minutes) as a local datetime, or None."""
    n = day.timetuple().tm_yday
    lng = lon / 15
    tt = n + ((6 if rise else 18) - lng) / 24
    M = 0.9856 * tt - 3.289
    L = (M + 1.916 * math.sin(math.radians(M)) + 0.02 * math.sin(math.radians(2 * M)) + 282.634) % 360
    RA = math.degrees(math.atan(0.91764 * math.tan(math.radians(L)))) % 360
    RA = (RA + (math.floor(L / 90) - math.floor(RA / 90)) * 90) / 15
    sin_dec = 0.39782 * math.sin(math.radians(L))
    cos_dec = math.cos(math.asin(sin_dec))
    cos_h = (math.cos(math.radians(90.833)) - sin_dec * math.sin(math.radians(lat))) / (cos_dec * math.cos(math.radians(lat)))
    if not -1 <= cos_h <= 1:
        return None  # sun never rises/sets that day (polar)
    H = math.degrees(math.acos(cos_h))
    H = (360 - H if rise else H) / 15
    ut = (H + RA - 0.06571 * tt - 6.622 - lng) % 24
    loc = (dt.datetime(day.year, day.month, day.day, tzinfo=dt.timezone.utc) + dt.timedelta(hours=ut)).astimezone()
    for _ in range(2):  # keep it on the requested local date
        if loc.date() < day:
            loc += dt.timedelta(days=1)
        elif loc.date() > day:
            loc -= dt.timedelta(days=1)
    return loc


def fire_time(s, day):
    w = s.get('when', {})
    if w.get('type') == 'time':
        h, m = (int(x) for x in str(w.get('time', '00:00')).split(':')[:2])
        return dt.datetime.combine(day, dt.time(h, m)).astimezone()
    lat, lon = db['settings'].get('lat'), db['settings'].get('lon')
    if lat is None or lon is None:
        return None
    t0 = sun_event(day, lat, lon, w.get('type') == 'sunrise')
    return t0 + dt.timedelta(minutes=int(w.get('offset') or 0)) if t0 else None


def next_fire(s):
    if s.get('enabled', True) is False:
        return None
    now = dt.datetime.now().astimezone()
    for i in range(9):
        day = now.date() + dt.timedelta(days=i)
        if day.weekday() in (s.get('days') or range(7)):
            ft = fire_time(s, day)
            if ft and ft > now:
                return ft.isoformat()
    return None


def eff_fade(a):
    """The fade for an action: its own 'fade' (seconds) when set, otherwise the default from Settings."""
    f = clamp_secs(a.get('fade'), 7200) if a.get('fade') not in (None, '') else None
    return (clamp_secs(db['settings']['transition'], 7200) or 0.0) if f is None else f


def do_action(a):
    """Run one action now. Returns (seconds until the action is complete, the lights it acts on)."""
    tgt, kind = a.get('target', 'all'), a.get('type')
    g = next((g for g in db['groups'] if g['id'] == tgt), None)
    with lock:
        macs = list(devices) if tgt == 'all' else (list(g['members']) if g else [])
    fade = eff_fade(a)
    if kind in ('on', 'off'):
        apply(macs, {'power': kind == 'on', 'transition': fade})
        return fade, macs
    if kind in EFFECTS:  # match the duration actually sent to the lights
        if kind in ('strobe', 'flicker'):
            limit = 60 if kind == 'strobe' else CONTINUOUS_SECONDS
            secs = max(1.0, clamp_secs(a.get('seconds'), limit) or (30 if kind == 'strobe' else limit))
            run_effect(macs, kind, a.get('color'), seconds=secs)
        else:
            times = max(1.0, clamp_secs(a.get('times'), 1000) or 1.0)
            secs = times * WAVES[kind][1] / 1000
            run_effect(macs, kind, a.get('color'), times=times)
        return secs, macs
    if kind == 'preset' and g:
        p = next((p for p in g.get('presets', []) if p['id'] == a.get('preset')), None)
        for mac, c in (p['lights'].items() if p else []):
            if mac in g['members']:
                apply([mac], {'h': c['h'], 's': c['s'], 'b': c['b'], 'k': c['k'], 'power': c['on'], 'transition': fade})
        return fade, macs
    return 0.0, macs


# A routine is a schedule's first action plus optional steps. Each step waits "delay" seconds AFTER the previous
# step has completed (its fade or effect finished), then runs its own action. Runs live only in memory.
running = {}  # schedule id -> {'step', 'of', 'stop' (Event), 'macs', 'kind'}
run_lock = threading.Lock()


def start_routine(s):
    """Start a schedule/routine in its own thread. False if it is already running."""
    sid = s['id']
    steps = [{'delay': 0, 'action': s.get('action') or {}}] + [x for x in (s.get('steps') or []) if isinstance(x, dict)]
    r = {'step': 1, 'of': len(steps), 'stop': threading.Event(), 'macs': [], 'kind': None}
    with run_lock:
        if sid in running:
            return False
        running[sid] = r
    threading.Thread(target=_routine_thread, args=(s.get('name'), sid, steps, r), daemon=True).start()
    return True


def _routine_thread(name, sid, steps, r):
    try:
        for i, st in enumerate(steps):
            if i and r['stop'].wait(clamp_secs(st.get('delay'), 86400) or 0):
                break
            if r['stop'].is_set():
                break
            r['step'] = i + 1
            a = st.get('action') or {}
            secs, macs = do_action(a)
            r['macs'], r['kind'] = macs, a.get('type')
            print(f"[schedule] '{name}' step {i + 1}/{len(steps)}: {a.get('type')} {a.get('target', 'all')}")
            if r['stop'].is_set():  # stopped while this step was starting
                if r['kind'] in EFFECTS:
                    stop_effect(macs)
                break
            if r['stop'].wait(secs):
                break
    except Exception as e:
        print('routine error:', repr(e))
    finally:
        with run_lock:
            running.pop(sid, None)


def stop_routine(sid):
    """Stop where it is: remaining steps never run and any effect it started ends. A fade in progress finishes by itself."""
    with run_lock:
        r = running.get(sid)
    if not r:
        return False
    r['stop'].set()
    if r['kind'] in EFFECTS:
        stop_effect(r['macs'])
    print(f'[schedule] stopped {sid} at step {r["step"]}/{r["of"]}')
    return True


def running_view(sid):
    with run_lock:
        r = running.get(sid)
        return {'step': r['step'], 'of': r['of']} if r else None


def schedule_loop():
    while True:
        try:
            now = dt.datetime.now().astimezone()
            for s in list(db['schedules']):
                if s.get('enabled', True) is False or fired.get(s['id']) == now.date():
                    continue
                if now.weekday() not in (s.get('days') or range(7)):
                    continue
                ft = fire_time(s, now.date())
                if ft and ft <= now < ft + dt.timedelta(minutes=5):  # missed runs older than 5 min are skipped
                    fired[s['id']] = now.date()
                    if start_routine(s):
                        s['runs'] = s.get('runs', 0) + 1
                        save()
        except Exception as e:
            print('schedule error:', repr(e))
        time.sleep(15)


def sun_today():
    s = db['settings']
    if s.get('lat') is None or s.get('lon') is None:
        return None
    day = dt.datetime.now().astimezone().date()
    out = {}
    for key, rise in (('sunrise', True), ('sunset', False)):
        t = sun_event(day, s['lat'], s['lon'], rise)
        out[key] = t.strftime('%H:%M') if t else None
    return out


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def stream_events(self):
        self.send_response(200)
        self.send_header('Content-Type', 'text/event-stream')
        self.send_header('Cache-Control', 'no-cache')
        self.send_header('Connection', 'close')
        self.end_headers()
        last, idle = None, 0
        try:
            while self.session_user():
                with lock:
                    snap = json.dumps([view(d) for d in devices.values()])
                if snap != last:
                    last, idle = snap, 0
                    self.wfile.write(b'data: ' + snap.encode() + b'\n\n')
                else:
                    idle += 1
                    if idle >= 15:
                        idle = 0
                        self.wfile.write(b': keep-alive\n\n')
                self.wfile.flush()
                time.sleep(1)
        except OSError:
            pass
        self.close_connection = True

    def send_json(self, obj, code=200, headers=()):
        data = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(data)))
        for k, v in headers:
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def session_token(self):
        auth = self.headers.get('Authorization', '')
        if auth.startswith('Bearer '):
            return auth[7:]
        try:
            morsel = SimpleCookie(self.headers.get('Cookie', '')).get('lifx_session')
        except Exception:
            return None
        return morsel.value if morsel else None

    def session_user(self):
        return store.session_user(self.session_token())

    def session_cookie(self, token):
        return ('Set-Cookie', f'lifx_session={token}; Path=/; HttpOnly; SameSite=Strict; Max-Age={SESSION_SECONDS}')

    def login(self, b):
        name = str(b.get('username', '')).strip()
        user = store.user_by_name(name)
        key = name.casefold()
        tries = attempts.setdefault(key, [0, 0.0])
        if tries[1] > time.time():
            return self.send_json({'ok': False, 'error': 'Too many attempts. Wait a minute and try again.'}, 429)
        use_pin = 'pin' in b
        secret = str(b.get('pin' if use_pin else 'password', ''))
        ok = bool(user) and check_secret(secret, user['pin' if use_pin else 'password'])
        if not ok:
            tries[0] += 1
            if tries[0] >= 5:
                tries[:] = [0, time.time() + 60]
            return self.send_json({'ok': False, 'error': 'Wrong username or ' + ('PIN' if use_pin else 'password')}, 401)
        attempts.pop(key, None)
        token = secrets.token_urlsafe(32)
        store.create_session(token, user['id'], time.time() + SESSION_SECONDS)
        self.send_json({'ok': True, 'user': public_user(user)}, headers=[self.session_cookie(token)])

    def auth_route(self, path, method, b):
        if path == '/api/auth/login' and method == 'POST':
            # Serialize login with password resets and account deletion.
            with store.lock:
                return self.login(b)
        if path == '/api/auth/logout' and method == 'POST':
            store.delete_session(self.session_token())
            return self.send_json({'ok': True}, headers=[('Set-Cookie', 'lifx_session=; Path=/; HttpOnly; SameSite=Strict; Max-Age=0')])
        user = self.session_user()
        if not user:
            return self.send_json({'ok': False, 'error': 'Not signed in'}, 401)
        if path == '/api/auth/me' and method == 'GET':
            with store.lock:
                token = self.session_token()
                user = store.session_user(token)
                if not user or not store.renew_session(token):
                    return self.send_json({'ok': False, 'error': 'Not signed in'}, 401)
                return self.send_json({'ok': True, 'user': public_user(user)}, headers=[self.session_cookie(token)])
        self.send_json({'error': 'not found'}, 404)

    def update_account(self, user, b):
        name = str(b['name']).strip()[:40] if 'name' in b else user['name']
        if not name:
            return self.send_json({'ok': False, 'error': 'Name cannot be empty'}, 400)
        appearance = appearance_of(user)
        for key, options in APPEARANCE_OPTIONS.items():
            value = b.get(key, appearance[key])
            if value not in options:
                return self.send_json({'ok': False, 'error': f'Unknown value for {key}'}, 400)
            appearance[key] = value
        changes_secret = 'newPassword' in b or 'pin' in b
        if changes_secret and not check_secret(str(b.get('currentPassword', '')), user['password']):
            return self.send_json({'ok': False, 'error': 'Current password is wrong'}, 403)
        new_pw = str(b['newPassword']) if 'newPassword' in b else None
        if new_pw is not None and not 12 <= len(new_pw) <= 1024:
            return self.send_json({'ok': False, 'error': 'Password must be 12 to 1024 characters'}, 400)
        pin = str(b['pin']).strip() if 'pin' in b else None
        if pin and not (pin.isdigit() and 4 <= len(pin) <= 8):
            return self.send_json({'ok': False, 'error': 'PIN must be 4 to 8 digits'}, 400)
        for key in ('showIps', 'hour24'):
            if key in b:
                if not isinstance(b[key], bool):
                    return self.send_json({'ok': False, 'error': f'{key} must be a boolean'}, 400)
                user[key] = b[key]
        if 'navigationLinks' in b:
            try:
                user['navigationLinks'] = clean_navigation_links(b['navigationLinks'], user['role'])
            except ValueError as exc:
                return self.send_json({'ok': False, 'error': str(exc)}, 400)
        user['name'] = name
        user.update(appearance)
        if new_pw is not None:
            user['password'] = hash_secret(new_pw)
        if pin is not None:
            user['pin'] = hash_secret(pin) if pin else None
        try:
            store.update_user(user)
        except sqlite3.Error as e:
            return self.send_json({'ok': False, 'error': f'Could not save account: {e}'}, 500)
        if changes_secret:
            store.delete_other_sessions(user['id'], self.session_token())
        self.send_json({'ok': True, 'user': public_user(user)})

    def manage_users(self, parts, method, b):
        # Check permissions on the server, not just the navigation. Hold the
        # store lock through authorization and mutation to prevent stale roles
        # or concurrent edits from undoing a reset/deletion.
        with store.lock:
            actor = self.session_user()
            if not actor:
                return self.send_json({'ok': False, 'error': 'Not signed in'}, 401)
            if actor['role'] != 'admin':
                return self.send_json({'ok': False, 'error': 'Administrator access required'}, 403)

            def error(message, status=400):
                return self.send_json({'ok': False, 'error': message}, status)

            if len(parts) == 3 and method == 'GET':
                return self.send_json({'ok': True, 'users': [public_user(u) for u in store.list_users()]})
            creating = len(parts) == 3 and method == 'POST'
            editing = len(parts) == 4 and method == 'PUT'
            deleting = len(parts) == 5 and parts[4] == 'delete' and method == 'POST'
            revoking = len(parts) == 5 and parts[4] == 'revoke' and method == 'POST'
            if not (creating or editing or deleting or revoking):
                return error('Not found', 404)
            target = None if creating else store.user_by_id(parts[3])
            if not creating and not target:
                return error('User not found', 404)
            if target and target['id'] == actor['id']:
                return error('Manage your own account in Profile; you cannot delete or change your own role here.', 400)
            if revoking:
                store.delete_other_sessions(target['id'], '')
                return self.send_json({'ok': True})
            if deleting:
                store.delete_user(target['id'])
                return self.send_json({'ok': True})

            name = b.get('name', target['name'] if target else '')
            if not isinstance(name, str) or not 1 <= len(name.strip()) <= 40:
                return error('Display name must be 1 to 40 characters')
            role = b.get('role', target['role'] if target else 'member')
            if role not in ('admin', 'member'):
                return error('Unknown account role')
            appearance = appearance_of(target or {})
            for key, options in APPEARANCE_OPTIONS.items():
                value = b.get(key, appearance[key])
                if value not in options:
                    return error(f'Unknown value for {key}')
                appearance[key] = value

            for key, default in (('showIps', False), ('hour24', True)):
                value = b.get(key, (target or {}).get(key, default))
                if not isinstance(value, bool):
                    return error(f'{key} must be a boolean')
                appearance[key] = value

            new_pw = b.get('password')
            if (creating or 'password' in b) and (not isinstance(new_pw, str) or not 12 <= len(new_pw) <= 1024):
                return error('Password must be 12 to 1024 characters')
            clear_pin = b.get('clearPin', False)
            if not isinstance(clear_pin, bool):
                return error('clearPin must be a boolean')
            if creating:
                username = b.get('username', '')
                if not isinstance(username, str) or not re.fullmatch(r'[A-Za-z0-9_.-]{3,32}', username):
                    return error('Username must be 3-32 letters, numbers, underscores, periods, or hyphens')
                if store.user_by_name(username):
                    return error('Username already exists', 409)
                target = new_user(username, name.strip(), new_pw)
                target.update(appearance, role=role)
                try:
                    store.insert_user(target)
                except sqlite3.IntegrityError:
                    return error('Username already exists', 409)
            else:
                revoke = new_pw is not None or clear_pin or role != target['role']
                target.update(appearance, name=name.strip(), role=role)
                if new_pw is not None:
                    target['password'] = hash_secret(new_pw)
                    # A reset must invalidate the old PIN as well.
                    target['pin'] = None
                if clear_pin:
                    target['pin'] = None
                store.update_managed_user(target, revoke=revoke)
            return self.send_json({'ok': True, 'user': public_user(target)}, 201 if creating else 200)

    def save_group_preset(self, group_id, preset_id, b):
        # Update only this preset, not a stale browser's entire group list.
        with store.lock:
            group = next((g for g in db['groups'] if g['id'] == group_id), None)
            if group is None:
                return self.send_json({'ok': False, 'error': 'Group not found'}, 404)
            name = b.get('name')
            hidden = b.get('hidden', False)
            creating = b.get('create', False)
            if not isinstance(name, str) or not name.strip() or len(name.strip()) > 80:
                return self.send_json({'ok': False, 'error': 'Preset name must be 1 to 80 characters'}, 400)
            if not isinstance(hidden, bool) or not isinstance(creating, bool) or not re.fullmatch(r'[A-Za-z0-9_.-]{1,80}', preset_id):
                return self.send_json({'ok': False, 'error': 'Invalid preset options'}, 400)
            try:
                lights = preset_light_config(b.get('lights'), group['members'])
            except ValueError as exc:
                return self.send_json({'ok': False, 'error': str(exc)}, 400)
            presets = group.get('presets', [])
            existing = next((p for p in presets if p['id'] == preset_id), None)
            if not existing and not creating:
                return self.send_json({'ok': False, 'error': 'Preset no longer exists'}, 404)
            item = {**(existing or {}), 'id': preset_id, 'name': name.strip(), 'lights': lights, 'hidden': hidden}
            if existing and creating:
                if all(existing.get(k) == item[k] for k in ('name', 'lights', 'hidden')):
                    return self.send_json({'ok': True, 'group': group})
                return self.send_json({'ok': False, 'error': 'Preset ID already exists; reopen the editor'}, 409)
            updated = {**group, 'presets': [item if p['id'] == preset_id else p for p in presets] if existing else [*presets, item]}
            groups = [updated if g['id'] == group_id else g for g in db['groups']]
            store.save_data({'groups': groups})
            db['groups'] = groups
            return self.send_json({'ok': True, 'group': updated})

    def preview_group_preset(self, group_id, b):
        group = next((g for g in db['groups'] if g['id'] == group_id), None)
        if group is None:
            return self.send_json({'ok': False, 'error': 'Group not found'}, 404)
        try:
            lights = preset_light_config(b.get('lights'), group['members'])
        except ValueError as exc:
            return self.send_json({'ok': False, 'error': str(exc)}, 400)
        before, skipped = {}, []
        with lock:
            for mac, c in lights.items():
                d = devices.get(mac)
                # Avoid interrupting effects/patterns that a static snapshot cannot restore.
                if not d or not is_online(d) or d.get('fx_until', 0) > time.time():
                    skipped.append(mac)
                    continue
                before[mac] = {k: v for k, v in view(d).items() if k in ('label', 'on', 'h', 's', 'b', 'k')}
                set_light(d, dict({k: c[k] for k in ('h', 's', 'b', 'k')}, power=c['on']), 300)
        # Preview sends LAN commands but never writes group/preset data.
        return self.send_json({'ok': True, 'before': before, 'skipped': skipped})

    def save_global_presets(self, b):
        # Check the current role under the same lock as the mutation.
        with store.lock:
            actor = self.session_user()
            if not actor:
                return self.send_json({'ok': False, 'error': 'Not signed in'}, 401)
            if actor['role'] != 'admin':
                return self.send_json({'ok': False, 'error': 'Administrator access required'}, 403)
            if not isinstance(b, dict):
                return self.send_json({'ok': False, 'error': 'Invalid preset request'}, 400)
            try:
                presets = validate_global_presets(b.get('presets'))
            except ValueError as exc:
                return self.send_json({'ok': False, 'error': str(exc)}, 400)
            if 'expected' in b and b['expected'] != db['global_presets']:
                return self.send_json({'ok': False, 'error': 'Global presets changed on another device. Reload and try again.'}, 409)
            store.save_data({'global_presets': presets})
            db['global_presets'] = presets
            return self.send_json({'ok': True, 'global_presets': presets})

    def read_body(self):
        try:
            n = int(self.headers.get('Content-Length') or 0)
            b = json.loads(self.rfile.read(n) or b'{}')
            return b if isinstance(b, dict) else {}
        except Exception:
            return {}

    def serve_web(self, path):
        full = os.path.abspath(os.path.join(DIST, path.lstrip('/') or 'index.html'))
        if not full.startswith(DIST + os.sep) or not os.path.isfile(full):
            full = os.path.join(DIST, 'index.html')  # client-side fallback for unknown paths
        try:
            with open(full, 'rb') as f:
                data = f.read()
        except OSError:
            data = b'Web UI not built. Run: cd web && npm install && npm run build'
            return self.send_bytes(data, 'text/plain; charset=utf-8', 503)
        if full == os.path.join(DIST, 'index.html'):
            title = html.escape(str(db['settings'].get('page_title') or 'LIFX Personal'))
            data = data.replace(b'<title>LIFX Personal</title>', ('<title>' + title + '</title>').encode('utf-8'))
        self.send_bytes(data, mimetypes.guess_type(full)[0] or 'application/octet-stream')

    def send_bytes(self, data, ctype, code=200):
        self.send_response(code)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def route(self, method):
        try:
            self._route(method)
        except Exception as e:
            import traceback
            traceback.print_exc()
            try:
                self.send_json({'ok': False, 'error': f'Server error: {e!r}'}, 500)
            except OSError:
                pass

    def _route(self, method):
        path = self.path.split('?')[0]
        parts = [p for p in path.split('/') if p]
        if not parts or parts[0] != 'api':
            return self.serve_web(path)
        b = {} if method == 'GET' else self.read_body()
        if parts[1:2] == ['v1']:
            return lifx_external_api.dispatch(self, parts, method, b, sys.modules[__name__])
        if parts[1:2] == ['auth']:
            return self.auth_route(path, method, b)
        user = self.session_user()
        if not user:
            return self.send_json({'ok': False, 'error': 'Not signed in'}, 401)
        if parts[1:3] == ['admin', 'service-accounts']:
            return service_admin_route(self, store, parts, method, b)
        if parts[1:3] == ['admin', 'users']:
            return self.manage_users(parts, method, b)
        if path == '/api/admin/application' and method in ('GET', 'PUT'):
            with store.lock:
                actor = self.session_user()
                if not actor or actor['role'] != 'admin':
                    return self.send_json({'ok': False, 'error': 'Administrator access required'}, 403)
                if method == 'PUT':
                    title = b.get('page_title')
                    enabled = b.get('external_api_enabled')
                    if not isinstance(title, str) or not 1 <= len(title.strip()) <= 80 or any(ord(x) < 32 for x in title) or not isinstance(enabled, bool):
                        return self.send_json({'ok': False, 'error': 'Provide a title (1–80 characters) and API toggle'}, 400)
                    updated = dict(db['settings'], page_title=title.strip(), external_api_enabled=enabled)
                    store.save_data({'settings': updated})
                    db['settings'].update(updated)
                return self.send_json({'ok': True, 'page_title': db['settings']['page_title'], 'external_api_enabled': db['settings']['external_api_enabled'], 'service_accounts': len(store.list_service_accounts())})
        if path in ('/api/patterns/standard', '/api/admin/global-presets/standard') and method == 'POST':
            with store.lock:
                actor = self.session_user()
                if not actor or (path.startswith('/api/admin/') and actor['role'] != 'admin'):
                    return self.send_json({'ok': False, 'error': 'Permission denied'}, 403)
                key, starters = ('global_presets', STANDARD_PRESETS) if path.startswith('/api/admin/') else ('patterns', STANDARD_PATTERNS)
                items = merge_starters(db[key], starters)
                if key == 'global_presets':
                    try:
                        items = validate_global_presets(items)
                    except ValueError as exc:
                        return self.send_json({'ok': False, 'error': str(exc)}, 400)
                store.save_data({key: items})
                db[key] = items
                return self.send_json({'ok': True, key: items})
        if path == '/api/admin/global-presets' and method == 'PUT':
            return self.save_global_presets(b)
        if path == '/api/account' and method == 'PUT':
            with store.lock:
                current = self.session_user()
                if not current:
                    return self.send_json({'ok': False, 'error': 'Not signed in'}, 401)
                return self.update_account(current, b)
        if path == '/api/events' and method == 'GET':
            return self.stream_events()
        if path == '/api/state':
            with lock:
                lights = [view(d) for d in devices.values()]
            now = dt.datetime.now().astimezone()
            return self.send_json({'lights': lights, 'groups': db['groups'], 'settings': db['settings'],
                                   'schedules': [dict(s, next=next_fire(s), running=running_view(s['id'])) for s in db['schedules']],
                                   'server_time': {'epoch': time.time(), 'utc_offset': int(now.utcoffset().total_seconds()),
                                                   'hms': now.strftime('%H:%M:%S')},
                                   'scenes': db['scenes'], 'favorites': db['favorites'],
                                   'patterns': db['patterns'], 'global_presets': db['global_presets'],
                                   'sun': sun_today(), 'version': VERSION,
                                   'diag': {'local_ip': local_ip(db['settings']['broadcast']), 'replies': stats['replies']}})
        if len(parts) == 5 and parts[1] == 'light' and parts[3] == 'global-preset' and method == 'POST':
            preset = next((p for p in db['global_presets'] if p['id'] == parts[4]), None)
            if preset is None:
                return self.send_json({'ok': False, 'error': 'Global preset not found'}, 404)
            with lock:
                d = devices.get(parts[2])
                if not d or not is_online(d):
                    return self.send_json({'ok': False, 'error': 'Light is offline'}, 409)
                fade = round(db['settings']['transition'] * 1000)
                set_light(d, global_preset_command(preset), fade)
                d['state_settle_until'] = time.time() + fade / 1000 + 1
                result = view(d)
            return self.send_json({'ok': True, 'lights': [result]})
        if len(parts) == 5 and parts[1] == 'light' and parts[3:] == ['scene', 'stop'] and method == 'POST':
            mac = parts[2]
            with lock:
                d = devices.get(mac)
                if not d or not is_online(d):
                    return self.send_json({'ok': False, 'error': 'Light is offline'}, 409)
                # Avoid stopping a newer scene when another browser changed this light.
                if not d.get('scene_id') or d.get('scene_id') != b.get('sceneId'):
                    return self.send_json({'ok': False, 'error': 'Scene has changed or is no longer active'}, 409)
                if not restore_scene(d):
                    return self.send_json({'ok': False, 'error': 'Previous light state is unavailable'}, 409)
                result = view(d)
            return self.send_json({'ok': True, 'lights': [result]})
        if len(parts) == 4 and parts[1] == 'light' and parts[3] == 'label':
            label = str(b.get('label', '')).strip().encode()[:32].decode('utf8', 'ignore')
            if not label:
                return self.send_json({'ok': False, 'error': 'Name cannot be empty'}, 400)
            with lock:
                d = devices.get(parts[2])
                if d:
                    d['label'] = label
                    tx(packet(24, d['mac'], label.encode().ljust(32, b'\0')), d['ip'])
            return self.send_json({'ok': bool(d)}, 200 if d else 404)
        if len(parts) == 3 and parts[1] == 'light':
            apply([parts[2]], b)
            return self.send_json({'ok': True})
        if parts[1] == 'all':
            macs = b.pop('macs', None)
            if not isinstance(macs, list):
                with lock:
                    macs = list(devices)
            apply([str(m) for m in macs], b)
            return self.send_json({'ok': True})
        if len(parts) == 5 and parts[1] == 'group' and parts[3] == 'presets' and method == 'PUT':
            return self.save_group_preset(parts[2], parts[4], b)
        if len(parts) == 4 and parts[1] == 'group' and parts[3] == 'preset-preview' and method == 'POST':
            return self.preview_group_preset(parts[2], b)
        if len(parts) == 3 and parts[1] == 'group':
            g = next((g for g in db['groups'] if g['id'] == parts[2]), None)
            if g:
                apply(g['members'], b)
            return self.send_json({'ok': bool(g)})
        if len(parts) == 3 and parts[1] == 'effect':
            tgt = parts[2]
            g = next((g for g in db['groups'] if g['id'] == tgt), None)
            kind = b.get('effect')
            if tgt != 'all' and not g and tgt not in devices:
                return self.send_json({'ok': False, 'error': 'unknown group or light'}, 404)
            if kind not in EFFECTS and kind != 'stop':
                return self.send_json({'ok': False, 'error': 'effect must be breathe, pulse, strobe, flicker or stop'}, 400)
            with lock:
                macs = list(devices) if tgt == 'all' else list(g['members']) if g else [tgt]
            run_effect(macs, kind, b.get('color'), b.get('times'), b.get('seconds'))
            return self.send_json({'ok': True})
        if len(parts) == 4 and parts[1] == 'schedule' and parts[3] in ('run', 'stop') and method == 'POST':
            s = next((s for s in db['schedules'] if s['id'] == parts[2]), None)
            if not s:
                return self.send_json({'ok': False, 'error': 'unknown schedule'}, 404)
            if parts[3] == 'stop':
                return self.send_json({'ok': stop_routine(s['id'])})
            if not start_routine(s):
                return self.send_json({'ok': False, 'error': 'already running'}, 409)
            s['manual_runs'] = s.get('manual_runs', 0) + 1
            save()
            return self.send_json({'ok': True})
        if path == '/api/schedules' and method == 'PUT':
            lst = b.get('schedules')
            old = {o['id']: o for o in db['schedules']}
            db['schedules'] = [s for s in lst if isinstance(s, dict) and isinstance(s.get('id'), str)] if isinstance(lst, list) else []
            for removed in old.keys() - {s['id'] for s in db['schedules']}:
                stop_routine(removed)
            for s in db['schedules']:
                s.pop('next', None)
                s.pop('running', None)
                if 'steps' in s:
                    steps = s['steps'] if isinstance(s['steps'], list) else []
                    s['steps'] = [dict(x, delay=clamp_secs(x.get('delay'), 86400) or 0.0)
                                  for x in steps if isinstance(x, dict) and isinstance(x.get('action'), dict)]
                o = old.get(s['id'], {})  # counters belong to the server; a stale page can't overwrite them
                s['runs'] = o.get('runs', 0)
                s['manual_runs'] = o.get('manual_runs', 0)
            save()
            return self.send_json({'ok': True})
        if len(parts) == 4 and parts[1] == 'scene' and parts[3] == 'toggle' and method == 'POST':
            if not isinstance(b, dict) or not isinstance(b.get('active'), bool):
                return self.send_json({'ok': False, 'error': 'Provide the desired scene state'}, 400)
            result, status = set_scene_active(parts[2], b['active'])
            return self.send_json(result, status)
        if len(parts) == 4 and parts[1] == 'scene' and parts[3] == 'apply' and method == 'POST':
            sc = next((s for s in db['scenes'] if s['id'] == parts[2]), None)
            if not sc:
                return self.send_json({'ok': False, 'error': 'Scene not found'}, 404)
            changed = apply_scene(sc)
            return self.send_json({'ok': True, 'lights': light_views(changed)})
        if len(parts) == 4 and parts[1] == 'pattern' and parts[3] == 'apply' and method == 'POST':
            p = next((p for p in db['patterns'] if p['id'] == parts[2]), None)
            if not p:
                return self.send_json({'ok': False, 'error': 'Pattern not found'}, 404)
            changed = run_pattern(macs_of(b.get('lights')), p)
            return self.send_json({'ok': True, 'lights': light_views(changed)})
        if path == '/api/stop-lights' and method == 'POST':
            macs = macs_of(b.get('lights'))
            stop_effect(macs)
            return self.send_json({'ok': True, 'lights': light_views(macs)})
        if path == '/api/patterns' and method == 'PUT':
            if not isinstance(b.get('patterns'), list):
                return self.send_json({'ok': False, 'error': 'Expected a pattern list'}, 400)
            patterns = clean_patterns(b['patterns'])
            with store.lock:
                if 'expected' in b and b['expected'] != db['patterns']:
                    return self.send_json({'ok': False, 'error': 'Patterns changed on another device. Reload and try again.'}, 409)
                store.save_data({'patterns': patterns})
                db['patterns'] = patterns
            return self.send_json({'ok': True, 'patterns': patterns})
        if path == '/api/scenes' and method == 'PUT':
            # Editing or removing a saved scene does not undo an already-applied
            # scene or discard its restore point. Its active lights can still stop it.
            db['scenes'] = clean_scenes(b.get('scenes'))
            save()
            return self.send_json({'ok': True})
        if path == '/api/favorites' and method == 'PUT':
            db['favorites'] = clean_favorites(b.get('favorites'))
            save()
            return self.send_json({'ok': True})
        if path == '/api/groups' and method == 'PUT':
            groups = b.get('groups')
            with store.lock:
                groups = groups if isinstance(groups, list) else []
                store.save_data({'groups': groups})
                db['groups'] = groups
            return self.send_json({'ok': True})
        if path == '/api/settings' and method == 'PUT':
            s = db['settings']
            if isinstance(b.get('broadcast'), str) and b['broadcast'].strip():
                s['broadcast'] = b['broadcast'].strip()
            if isinstance(b.get('ips'), list):
                s['ips'] = clean_light_ips(b['ips'])
            for k, lim in (('lat', 90), ('lon', 180)):
                if k in b:
                    try:
                        v = float(b[k])
                        s[k] = v if abs(v) <= lim else s.get(k)
                    except (TypeError, ValueError):
                        s[k] = None
            if isinstance(b.get('light_order'), list):
                s['light_order'] = [str(x) for x in b['light_order']]
            if isinstance(b.get('scan'), list):
                s['scan'] = [str(x).strip() for x in b['scan'] if str(x).strip()]
            try:
                if float(b.get('poll', 0)) >= 1:
                    s['poll'] = float(b['poll'])
                if float(b.get('transition', -1)) >= 0:
                    s['transition'] = float(b['transition'])
                if 'offline_after' in b:
                    s['offline_after'] = None if b['offline_after'] in (None, '') else max(3.0, float(b['offline_after']))
            except (TypeError, ValueError):
                pass
            if isinstance(b.get('warm_presets'), list):
                s['warm_presets'] = clean_kelvin(b['warm_presets'])
            if isinstance(b.get('favorite_colors'), list):
                s['favorite_colors'] = [str(x).lower() for x in b['favorite_colors']
                                        if re.fullmatch(r'#[0-9a-fA-F]{6}', str(x))]
            try:
                save()
            except sqlite3.Error as e:
                return self.send_json({'ok': False, 'error': f'Could not save settings: {e}'}, 500)
            return self.send_json({'ok': True})
        self.send_json({'error': 'not found'}, 404)

    def do_GET(self): self.route('GET')
    def do_POST(self): self.route('POST')
    def do_PUT(self): self.route('PUT')


if __name__ == '__main__':
    threading.Thread(target=rx_loop, daemon=True).start()
    threading.Thread(target=poll_loop, daemon=True).start()
    threading.Thread(target=schedule_loop, daemon=True).start()
    threading.Thread(target=flicker_loop, daemon=True).start()
    threading.Thread(target=pattern_loop, daemon=True).start()
    print(f'hl_lifx_control v{VERSION} running at http://localhost:{PORT}')
    try:
        ThreadingHTTPServer(('0.0.0.0', PORT), Handler).serve_forever()
    except OSError as e:
        print(f'\nCould not start on port {PORT}: {e}\nAnother program is probably using it. '
              f'Stop it, or run with a different port, e.g. PORT=9000 python3 hl_lifx_control.py')
    except KeyboardInterrupt:
        pass
