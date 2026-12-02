"""Regression coverage for migration, authorization, account lifecycle and credentials."""
import importlib
import json
import os
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from lifx_db import SCHEMA, Store


class RoleMigrationTests(unittest.TestCase):
    def test_existing_database_promotes_only_first_account(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = str(Path(tmp) / 'lifx.db')
            conn = sqlite3.connect(path)
            conn.executescript(SCHEMA.replace(",\n    role TEXT NOT NULL DEFAULT 'member' CHECK(role IN ('admin', 'member'))", ""))
            for uid, username in [('1', 'owner'), ('2', 'guest')]:
                conn.execute('INSERT INTO users (id,username,name,theme,accent,password) VALUES (?,?,?,?,?,?)',
                             (uid, username, username, 'dark', 'teal', json.dumps({'salt': '00', 'hash': '00'})))
            conn.commit()
            conn.close()
            store = Store(path)
            try:
                self.assertEqual(store.user_by_name('owner')['role'], 'admin')
                self.assertEqual(store.user_by_name('guest')['role'], 'member')
                self.assertEqual(store.user_by_name('guest')['theme'], 'dark')
            finally:
                store.conn.close()
            store = Store(path)
            try:
                self.assertEqual(store.user_by_name('guest')['role'], 'member')
            finally:
                store.conn.close()

    def test_favorites_view_migration_preserves_accounts_and_sessions(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = str(Path(tmp) / 'lifx.db')
            conn = sqlite3.connect(path)
            conn.executescript(SCHEMA.replace(",\n    favorites_view TEXT NOT NULL DEFAULT 'large' CHECK(favorites_view IN ('list', 'small', 'large', 'grid'))", ""))
            conn.execute('INSERT INTO users (id,username,name,theme,accent,password,role) VALUES (?,?,?,?,?,?,?)',
                         ('1', 'owner', 'Owner', 'dark', 'teal', json.dumps({}), 'admin'))
            conn.commit()
            conn.close()
            store = Store(path)
            try:
                self.assertEqual(store.user_by_name('owner')['favoritesView'], 'large')
                self.assertEqual(store.user_by_name('owner')['theme'], 'dark')
                user = store.user_by_name('owner')
                store.update_user(dict(user, favoritesView='grid'))
                store.create_session('layout-token', user['id'], 9999999999)
            finally:
                store.conn.close()
            store = Store(path)
            try:
                self.assertEqual(store.session_user('layout-token')['favoritesView'], 'grid')
                self.assertEqual(store.session_user('layout-token')['role'], 'admin')
            finally:
                store.conn.close()

    def test_legacy_import_first_account_admin(self):
        store = Store(':memory:')
        try:
            store.import_legacy({'users': [
                {'id': 'a', 'username': 'owner', 'password': {}},
                {'id': 'b', 'username': 'member', 'password': {}},
            ]})
            self.assertEqual(store.user_by_name('owner')['role'], 'admin')
            self.assertEqual(store.user_by_name('member')['role'], 'member')
        finally:
            store.conn.close()


class AdminAPITests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        with patch.dict(os.environ, {'LIFX_DATA_DIR': cls.tmp.name, 'LIFX_REQUIRE_ADMIN': '0'}):
            cls.app = importlib.import_module('hl_lifx_control')

    @classmethod
    def tearDownClass(cls):
        cls.app.sock.close()
        cls.app.store.conn.close()
        sys.modules.pop('hl_lifx_control', None)
        cls.tmp.cleanup()

    def setUp(self):
        self.store = Store(':memory:')
        self.addCleanup(self.store.conn.close)
        patcher = patch.object(self.app, 'store', self.store)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.owner = self.app.new_user('owner', 'Owner', 'owner-password')
        self.member = self.app.new_user('member', 'Member', 'member-password')
        self.store.insert_user(self.owner)
        self.store.insert_user(self.member)
        self.store.create_session('owner-token', self.owner['id'], 9999999999)
        self.store.create_session('member-token', self.member['id'], 9999999999)

    def request(self, method, suffix='', body=None, token='owner-token'):
        handler = object.__new__(self.app.Handler)
        handler.path = '/api/admin/users' + suffix
        handler.headers = {'Authorization': 'Bearer ' + token}
        handler.read_body = lambda: body or {}
        response = {}
        handler.send_json = lambda obj, code=200, headers=(): response.update(body=obj, code=code)
        handler._route(method)
        return response['code'], response['body']

    def test_authorization(self):
        for method, suffix in [('GET', ''), ('POST', ''), ('PUT', '/' + self.owner['id']),
                               ('POST', '/' + self.owner['id'] + '/delete')]:
            self.assertEqual(self.request(method, suffix, token='invalid')[0], 401)
            self.assertEqual(self.request(method, suffix, token='member-token')[0], 403)
        code, result = self.request('GET')
        self.assertEqual(code, 200)
        self.assertEqual(len(result['users']), 2)
        for user in result['users']:
            self.assertNotIn('password', user)
            self.assertNotIn('pin', user)

    def test_create_edit_reset_delete(self):
        data = {'username': 'household', 'name': 'Household', 'password': 'strong-password', 'theme': 'dark'}
        code, result = self.request('POST', body=data)
        self.assertEqual(code, 201)
        user = result['user']
        self.assertEqual(user['role'], 'member')
        self.assertEqual(user['theme'], 'dark')
        self.assertEqual(self.request('POST', body=dict(data, username='HOUSEHOLD'))[0], 409)
        self.assertEqual(self.request('POST', body=dict(data, username='short', password='123'))[0], 400)
        self.assertEqual(self.request('POST', body=dict(data, username='bad', role='superuser'))[0], 400)
        self.assertTrue(self.app.check_secret('strong-password', self.store.user_by_name('household')['password']))
        uid = user['id']
        suffix = '/' + uid
        target = self.store.user_by_id(uid)
        target['pin'] = self.app.hash_secret('1234')
        self.store.update_user(target)
        self.store.create_session('other', uid, 9999999999)
        self.assertEqual(self.request('PUT', suffix, {'theme': 'light', 'role': 'admin', 'password': 'new-password-123'})[0], 200)
        target = self.store.user_by_id(uid)
        self.assertEqual(target['role'], 'admin')
        self.assertEqual(target['theme'], 'light')
        self.assertIsNone(target['pin'])
        self.assertIsNone(self.store.session_user('other'))
        self.assertTrue(self.app.check_secret('new-password-123', target['password']))
        self.assertFalse(self.app.check_secret('strong-password', target['password']))
        self.store.create_session('other2', uid, 9999999999)
        self.assertEqual(self.request('POST', suffix + '/delete')[0], 200)
        self.assertIsNone(self.store.user_by_id(uid))
        self.assertIsNone(self.store.session_user('other2'))

    def test_own_admin_protected_and_member_cannot_self_promote(self):
        self.assertEqual(self.request('PUT', '/' + self.owner['id'], {'role': 'member'})[0], 400)
        self.assertEqual(self.request('POST', '/' + self.owner['id'] + '/delete')[0], 400)
        member = self.store.user_by_id(self.member['id'])
        self.store.update_user(dict(member, role='admin'))
        self.assertEqual(self.store.user_by_id(member['id'])['role'], 'member')

    def test_preferences_do_not_revoke_sessions(self):
        code, _ = self.request('PUT', '/' + self.member['id'], {'name': 'New name', 'accent': 'rose'})
        self.assertEqual(code, 200)
        self.assertEqual(self.store.session_user('member-token')['accent'], 'rose')
        self.assertEqual(self.request('PUT', '/' + self.member['id'], {'theme': 'unknown'})[0], 400)

    def test_favorites_view_is_per_account_and_validated(self):
        uid = self.member['id']
        self.assertEqual(self.store.user_by_id(uid)['favoritesView'], 'large')
        for mode in ('list', 'small', 'large', 'grid'):
            code, result = self.request('PUT', '/' + uid, {'favoritesView': mode})
            self.assertEqual(code, 200)
            self.assertEqual(result['user']['favoritesView'], mode)
            self.assertEqual(self.store.session_user('member-token')['favoritesView'], mode)
            self.assertEqual(self.store.session_user('owner-token')['favoritesView'], 'large')
        self.assertEqual(self.request('PUT', '/' + uid, {'favoritesView': 'invalid'})[0], 400)
        self.assertEqual(self.store.user_by_id(uid)['favoritesView'], 'grid')

    def test_member_updates_own_favorites_layout_without_password(self):
        handler = object.__new__(self.app.Handler)
        handler.path = '/api/account'
        handler.headers = {'Authorization': 'Bearer member-token'}
        response = {}
        handler.send_json = lambda obj, code=200, headers=(): response.update(body=obj, code=code)
        handler.read_body = lambda: {'favoritesView': 'small'}
        handler._route('PUT')
        self.assertEqual(response['code'], 200)
        self.assertEqual(response['body']['user']['favoritesView'], 'small')
        self.assertEqual(self.store.session_user('member-token')['favoritesView'], 'small')
        handler.read_body = lambda: {'favoritesView': 'invalid'}
        handler._route('PUT')
        self.assertEqual(response['code'], 400)
        self.assertEqual(self.store.session_user('member-token')['favoritesView'], 'small')
