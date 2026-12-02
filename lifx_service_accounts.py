"""Non-human identities and independently scoped, revocable API credentials."""
import hashlib
import json
import secrets
import sqlite3
import time

SCOPES = ('read', 'lights:control', 'groups:control', 'all:control',
          'scenes:control', 'patterns:control', 'presets:apply')

SERVICE_SCHEMA = """
CREATE TABLE IF NOT EXISTS service_accounts (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL UNIQUE COLLATE NOCASE,
    enabled INTEGER NOT NULL DEFAULT 1 CHECK(enabled IN (0, 1)),
    created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS service_tokens (
    id TEXT PRIMARY KEY,
    account_id TEXT NOT NULL REFERENCES service_accounts(id) ON DELETE CASCADE,
    label TEXT NOT NULL,
    token_hash TEXT NOT NULL UNIQUE,
    scopes TEXT NOT NULL,
    created_at REAL NOT NULL,
    expires_at REAL,
    last_used_at REAL,
    revoked_at REAL
);
CREATE INDEX IF NOT EXISTS service_tokens_account ON service_tokens(account_id);
"""


def _hash(token):
    return hashlib.sha256(token.encode('utf-8')).hexdigest()


def _token_metadata(row):
    return dict({k: row[k] for k in ('id', 'label', 'created_at', 'expires_at', 'last_used_at', 'revoked_at')}, scopes=json.loads(row['scopes']))


class ServiceAccountStore:
    """Mixin for Store; uses its existing SQLite connection and lock."""

    def list_service_accounts(self):
        with self.lock:
            accounts = []
            for row in self.conn.execute('SELECT * FROM service_accounts ORDER BY name COLLATE NOCASE'):
                tokens = [_token_metadata(t) for t in self.conn.execute(
                    'SELECT * FROM service_tokens WHERE account_id = ? ORDER BY created_at DESC', (row['id'],))]
                accounts.append(dict(id=row['id'], name=row['name'], enabled=bool(row['enabled']),
                                     created_at=row['created_at'], tokens=tokens))
            return accounts

    def service_account_exists(self, account_id):
        with self.lock:
            return self.conn.execute('SELECT 1 FROM service_accounts WHERE id = ?', (account_id,)).fetchone() is not None

    def create_service_account(self, name):
        account_id = secrets.token_hex(16)
        with self.lock, self.conn:
            self.conn.execute('INSERT INTO service_accounts (id, name, created_at) VALUES (?, ?, ?)',
                              (account_id, name, time.time()))
        return account_id

    def update_service_account(self, account_id, name, enabled):
        with self.lock, self.conn:
            return self.conn.execute('UPDATE service_accounts SET name = ?, enabled = ? WHERE id = ?',
                                     (name, int(enabled), account_id)).rowcount == 1

    def delete_service_account(self, account_id):
        with self.lock, self.conn:
            return self.conn.execute('DELETE FROM service_accounts WHERE id = ?', (account_id,)).rowcount == 1

    def issue_service_token(self, account_id, label, scopes, days):
        if not scopes or any(scope not in SCOPES for scope in scopes):
            raise ValueError('Select valid token scopes')
        if days is not None and (type(days) is not int or not 1 <= days <= 3650):
            raise ValueError('Expiration must be 1–3650 days or null')
        token = 'lifx_sa_' + secrets.token_urlsafe(32)
        now = time.time()
        expires = None if days is None else now + days * 86400
        with self.lock, self.conn:
            self.conn.execute('INSERT INTO service_tokens (id, account_id, label, token_hash, scopes, created_at, expires_at) VALUES (?, ?, ?, ?, ?, ?, ?)',
                              (secrets.token_hex(16), account_id, label, _hash(token), json.dumps(list(dict.fromkeys(scopes))), now, expires))
        return token

    def revoke_service_token(self, account_id, token_id):
        with self.lock, self.conn:
            return self.conn.execute('UPDATE service_tokens SET revoked_at = COALESCE(revoked_at, ?) WHERE account_id = ? AND id = ?',
                                     (time.time(), account_id, token_id)).rowcount == 1

    def service_token_identity(self, token):
        if not isinstance(token, str) or not token.startswith('lifx_sa_') or len(token) > 128:
            return None
        now = time.time()
        with self.lock, self.conn:
            row = self.conn.execute(
                'SELECT t.id, t.account_id, t.scopes, t.last_used_at FROM service_tokens t JOIN service_accounts a ON a.id = t.account_id '
                'WHERE t.token_hash = ? AND t.revoked_at IS NULL AND a.enabled = 1 AND (t.expires_at IS NULL OR t.expires_at > ?)',
                (_hash(token), now)).fetchone()
            if row is None:
                return None
            if row['last_used_at'] is None or now - row['last_used_at'] >= 60:
                self.conn.execute('UPDATE service_tokens SET last_used_at = ? WHERE id = ?', (now, row['id']))
            return {'account_id': row['account_id'], 'token_id': row['id'], 'scopes': json.loads(row['scopes'])}


def admin_route(handler, store, parts, method, body):
    """Only browser administrators may manage service accounts and credentials."""
    reply = handler.send_json
    def fail(message, code=400):
        return reply({'ok': False, 'error': message}, code)
    def valid_text(value, limit):
        return isinstance(value, str) and 1 <= len(value.strip()) <= limit and all(ord(c) >= 32 for c in value)
    with store.lock:
        actor = handler.session_user()
        if not actor:
            return fail('Not signed in', 401)
        if actor['role'] != 'admin':
            return fail('Administrator access required', 403)
        route = parts[3:]
        if not route and method == 'GET':
            return reply({'ok': True, 'accounts': store.list_service_accounts(), 'scopes': list(SCOPES)})
        if not route and method == 'POST':
            name = body.get('name')
            if not valid_text(name, 80):
                return fail('Provide a service account name (1–80 characters)')
            try:
                account_id = store.create_service_account(name.strip())
            except sqlite3.IntegrityError:
                return fail('Service account name already exists', 409)
            return reply({'ok': True, 'id': account_id}, 201)
        if not route or not store.service_account_exists(route[0]):
            return fail('Service account not found', 404)
        account_id = route[0]
        if len(route) == 1 and method == 'PUT':
            name, enabled = body.get('name'), body.get('enabled')
            if not valid_text(name, 80) or not isinstance(enabled, bool):
                return fail('Provide a valid name and enabled state')
            try:
                store.update_service_account(account_id, name.strip(), enabled)
            except sqlite3.IntegrityError:
                return fail('Service account name already exists', 409)
            return reply({'ok': True})
        if route[1:] == ['delete'] and method == 'POST':
            store.delete_service_account(account_id)
            return reply({'ok': True})
        if route[1:] == ['tokens'] and method == 'POST':
            label, scopes, days = body.get('label'), body.get('scopes'), body.get('expires_in_days', 90)
            if not valid_text(label, 80) or not isinstance(scopes, list) or not scopes or any(s not in SCOPES for s in scopes):
                return fail('Provide a token label and valid scopes')
            try:
                token = store.issue_service_token(account_id, label.strip(), scopes, days)
            except ValueError as exc:
                return fail(str(exc))
            return reply({'ok': True, 'token': token}, 201, headers=[('Cache-Control', 'no-store')])
        if len(route) == 4 and route[1] == 'tokens' and route[3] == 'revoke' and method == 'POST':
            if not store.revoke_service_token(account_id, route[2]):
                return fail('Token not found', 404)
            return reply({'ok': True})
        return fail('Not found', 404)
