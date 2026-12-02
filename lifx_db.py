"""SQLite storage for the LIFX controller: app data, user accounts and login sessions.

Standard library only. The database file is lifx.db beside hl_lifx_control.py."""
import hashlib, json, sqlite3, threading, time, secrets
from pathlib import Path
from lifx_service_accounts import SERVICE_SCHEMA, ServiceAccountStore

LIST_KEYS = ('groups', 'schedules', 'scenes', 'favorites', 'patterns', 'global_presets')
SESSION_SECONDS = 365 * 24 * 3600
DATA_KEYS = ('settings',) + LIST_KEYS

SCHEMA = """
CREATE TABLE IF NOT EXISTS app_data (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS users (
    id TEXT PRIMARY KEY,
    username TEXT NOT NULL UNIQUE COLLATE NOCASE,
    name TEXT NOT NULL,
    theme TEXT NOT NULL,
    accent TEXT NOT NULL,
    palette TEXT NOT NULL DEFAULT 'default',
    layout TEXT NOT NULL DEFAULT 'top',
    contrast TEXT NOT NULL DEFAULT 'standard',
    text_size TEXT NOT NULL DEFAULT 'default',
    motion TEXT NOT NULL DEFAULT 'system',
    password TEXT NOT NULL,
    pin TEXT,
    role TEXT NOT NULL DEFAULT 'member' CHECK(role IN ('admin', 'member')),
    show_ips INTEGER NOT NULL DEFAULT 0,
    hour24 INTEGER NOT NULL DEFAULT 1,
    favorites_view TEXT NOT NULL DEFAULT 'large' CHECK(favorites_view IN ('list', 'small', 'large', 'grid')),
    navigation_links TEXT NOT NULL DEFAULT '[]'
);
CREATE TABLE IF NOT EXISTS sessions (
    token_hash TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    expires REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS sessions_user ON sessions(user_id);
"""

UPSERT_DATA = ('INSERT INTO app_data (key, value) VALUES (?, ?) '
               'ON CONFLICT(key) DO UPDATE SET value = excluded.value')
UPSERT_USER = ('INSERT INTO users (id, username, name, theme, accent, palette, layout, contrast, text_size, motion, password, pin, role, show_ips, hour24, favorites_view, navigation_links) '
               'VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) '
               'ON CONFLICT(id) DO UPDATE SET name = excluded.name, theme = excluded.theme, '
               'accent = excluded.accent, palette = excluded.palette, layout = excluded.layout, contrast = excluded.contrast, text_size = excluded.text_size, '
               'motion = excluded.motion, password = excluded.password, pin = excluded.pin, '
               'show_ips = excluded.show_ips, hour24 = excluded.hour24, favorites_view = excluded.favorites_view, navigation_links = excluded.navigation_links')

USER_MIGRATIONS = {
    'navigation_links': "TEXT NOT NULL DEFAULT '[]'",
    'palette': "TEXT NOT NULL DEFAULT 'default'",
    'layout': "TEXT NOT NULL DEFAULT 'top'",
    'contrast': "TEXT NOT NULL DEFAULT 'standard'",
    'text_size': "TEXT NOT NULL DEFAULT 'default'",
    'motion': "TEXT NOT NULL DEFAULT 'system'",
    'role': "TEXT NOT NULL DEFAULT 'member' CHECK(role IN ('admin', 'member'))",
    'show_ips': 'INTEGER NOT NULL DEFAULT 0',
    'hour24': 'INTEGER NOT NULL DEFAULT 1',
    'favorites_view': "TEXT NOT NULL DEFAULT 'large' CHECK(favorites_view IN ('list', 'small', 'large', 'grid'))",
}


def token_hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


def _user(row):
    if row is None:
        return None
    return {'id': row['id'], 'username': row['username'], 'name': row['name'], 'theme': row['theme'],
            'accent': row['accent'], 'palette': row['palette'], 'layout': row['layout'], 'contrast': row['contrast'], 'textSize': row['text_size'],
            'motion': row['motion'], 'role': row['role'], 'showIps': bool(row['show_ips']), 'hour24': bool(row['hour24']), 'favoritesView': row['favorites_view'], 'navigationLinks': json.loads(row['navigation_links']), 'password': json.loads(row['password']),
            'pin': json.loads(row['pin']) if row['pin'] else None}


def _user_values(u):
    return (u['id'], u['username'], u['name'], u.get('theme', 'auto'), u.get('accent', 'blue'),
            u.get('palette', 'default'), u.get('layout', 'top'), u.get('contrast', 'standard'),
            u.get('textSize', 'default'), u.get('motion', 'system'),
            json.dumps(u['password']), json.dumps(u['pin']) if u.get('pin') else None, u.get('role', 'member'), int(u.get('showIps', False)), int(u.get('hour24', True)), u.get('favoritesView', 'large'), json.dumps(u.get('navigationLinks', [])))


class Store(ServiceAccountStore):
    def __init__(self, path):
        self.conn = sqlite3.connect(path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute('PRAGMA foreign_keys = ON')
        self.conn.executescript(SCHEMA + SERVICE_SCHEMA)
        have = {row['name'] for row in self.conn.execute('PRAGMA table_info(users)')}
        for column, decl in USER_MIGRATIONS.items():
            if column not in have:
                self.conn.execute(f'ALTER TABLE users ADD COLUMN {column} {decl}')
        # Before roles existed, the installer created the first account. Promote
        # only that account (in insertion order), not every legacy account.
        if 'role' not in have:
            self.conn.execute("UPDATE users SET role = 'admin' WHERE rowid = (SELECT MIN(rowid) FROM users)")
        self.conn.commit()
        self.lock = threading.RLock()
        self.migrate_rooms()

    def migrate_rooms(self):
        """Convert former rooms to groups once, remapping pinned favorites atomically."""
        with self.lock, self.conn:
            rooms = self.get_data('rooms', [])
            if not rooms:
                return
            groups = self.get_data('groups', [])
            favorites = self.get_data('favorites', [])
            ids = {g['id'] for g in groups}
            remap = {}
            for room in rooms:
                members = list(dict.fromkeys(room.get('lights', [])))
                name = room.get('name') or 'Room'
                existing = next((g for g in groups if str(g.get('name', '')).casefold() == name.casefold()
                                 and set(g.get('members', [])) == set(members)), None)
                if existing:
                    remap[room['id']] = existing['id']
                    continue
                gid = 'room-' + str(room['id'])
                while gid in ids:
                    gid = 'group-' + secrets.token_hex(8)
                ids.add(gid)
                groups.append({'id': gid, 'name': name, 'members': members, 'presets': []})
                remap[room['id']] = gid
            converted, seen = [], set()
            for favorite in favorites:
                if favorite.get('type') == 'room':
                    gid = remap.get(favorite['id'])
                    if not gid:
                        continue
                    favorite = {'type': 'group', 'id': gid}
                key = (favorite.get('type'), favorite.get('id'))
                if key not in seen:
                    converted.append(favorite)
                    seen.add(key)
            self._write_data({'groups': groups, 'favorites': converted})
            self.conn.execute("DELETE FROM app_data WHERE key = 'rooms'")

    def has_app_data(self):
        with self.lock:
            return self.conn.execute('SELECT 1 FROM app_data LIMIT 1').fetchone() is not None

    def get_data(self, key, default):
        with self.lock:
            row = self.conn.execute('SELECT value FROM app_data WHERE key = ?', (key,)).fetchone()
        return json.loads(row['value']) if row else default

    def save_data(self, values):
        with self.lock, self.conn:
            self._write_data(values)

    def _write_data(self, values):
        self.conn.executemany(UPSERT_DATA, [(k, json.dumps(v)) for k, v in values.items()])

    def user_count(self):
        with self.lock:
            return self.conn.execute('SELECT COUNT(*) FROM users').fetchone()[0]

    def user_by_name(self, name):
        with self.lock:
            return _user(self.conn.execute('SELECT * FROM users WHERE username = ?', (name,)).fetchone())

    def user_by_id(self, user_id):
        with self.lock:
            return _user(self.conn.execute('SELECT * FROM users WHERE id = ?', (user_id,)).fetchone())

    def list_users(self):
        with self.lock:
            return [_user(row) for row in self.conn.execute('SELECT * FROM users ORDER BY username COLLATE NOCASE')]

    def insert_user(self, u):
        with self.lock, self.conn:
            # An empty installation always gets an administrator, even when
            # bootstrapped by the CLI or direct-start development mode.
            u = dict(u, role='admin' if not self.user_count() else u.get('role', 'member'))
            self.conn.execute(UPSERT_USER, _user_values(u))

    def update_user(self, u):
        with self.lock, self.conn:
            # The ordinary account/CLI update never changes an existing role.
            # Do not recreate an account removed by an administrator.
            if not self.user_by_id(u['id']):
                raise ValueError('User no longer exists')
            self.conn.execute(UPSERT_USER, _user_values(u))

    def update_managed_user(self, u, revoke=False):
        with self.lock, self.conn:
            if not self.user_by_id(u['id']):
                raise ValueError('User no longer exists')
            self.conn.execute(UPSERT_USER, _user_values(u))
            self.conn.execute('UPDATE users SET role = ? WHERE id = ?', (u['role'], u['id']))
            if revoke:
                self.conn.execute('DELETE FROM sessions WHERE user_id = ?', (u['id'],))

    def delete_user(self, user_id):
        # Foreign-key cascade removes all sessions for the account.
        with self.lock, self.conn:
            self.conn.execute('DELETE FROM users WHERE id = ?', (user_id,))

    def create_session(self, token, user_id, expires):
        with self.lock, self.conn:
            self.conn.execute('DELETE FROM sessions WHERE expires <= ?', (time.time(),))
            self.conn.execute('INSERT INTO sessions (token_hash, user_id, expires) VALUES (?, ?, ?)',
                              (token_hash(token), user_id, expires))

    def session_user(self, token):
        if not token:
            return None
        with self.lock:
            row = self.conn.execute('SELECT u.* FROM sessions s JOIN users u ON u.id = s.user_id '
                                    'WHERE s.token_hash = ? AND s.expires > ?',
                                    (token_hash(token), time.time())).fetchone()
        return _user(row)

    def renew_session(self, token):
        """Extend only a still-valid session, never revive a revoked/expired one."""
        if not token:
            return False
        now = time.time()
        with self.lock, self.conn:
            cur = self.conn.execute('UPDATE sessions SET expires = ? WHERE token_hash = ? AND expires > ?',
                                    (now + SESSION_SECONDS, token_hash(token), now))
            return cur.rowcount == 1

    def delete_session(self, token):
        if not token:
            return
        with self.lock, self.conn:
            self.conn.execute('DELETE FROM sessions WHERE token_hash = ?', (token_hash(token),))

    def delete_other_sessions(self, user_id, keep_token):
        with self.lock, self.conn:
            self.conn.execute('DELETE FROM sessions WHERE user_id = ? AND token_hash != ?',
                              (user_id, token_hash(keep_token or '')))

    def import_legacy(self, data):
        """Copy accounts and app data from the older config.json format in one transaction."""
        with self.lock, self.conn:
            for u in data.get('users', []):
                u.setdefault('name', u['username'])
                u = dict(u, role='admin' if not self.user_count() else 'member')
                self.conn.execute(UPSERT_USER, _user_values(u))
            self._write_data({k: data[k] for k in DATA_KEYS + ('rooms',) if k in data})
            self.migrate_rooms()


def read_legacy_config(directory):
    """Read upstream 2.x split files or a 1.x monolithic file without modifying them."""
    root = Path(directory)
    def read(path):
        with path.open(encoding='utf-8') as source:
            value = json.load(source)
        if not isinstance(value, dict):
            raise ValueError(f'{path}: expected a JSON object')
        return value

    paths = {key: root / '.config' / (key + '.json') for key in ('config', 'devices', 'routines')}
    if any(path.exists() for path in paths.values()):
        c, d, r = (read(paths[key]) if paths[key].exists() else {} for key in paths)
        settings = dict(c)
        if 'light_order' in d:
            if not isinstance(d['light_order'], list):
                raise ValueError('devices.json: light_order must be a list')
            settings['light_order'] = d['light_order']
        data = {'settings': settings}
        for source, key in ((d, 'groups'), (r, 'schedules')):
            if key in source:
                if not isinstance(source[key], list):
                    raise ValueError(f'{key} must be a list')
                data[key] = source[key]
        return data, str(root / '.config')
    for name in ('config.json', 'data.json'):
        path = root / name
        if path.exists():
            return read(path), str(path)
    return None, None


def import_legacy_if_empty(store, directory):
    """Initialize SQLite once; never overwrite an existing database or source files."""
    if store.has_app_data() or store.user_count():
        return False
    data, source = read_legacy_config(directory)
    if data is None:
        return False
    store.import_legacy(data)
    print(f'Imported existing configuration from {source}; original files retained.')
    return True
