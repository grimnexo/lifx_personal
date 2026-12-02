import importlib
import os
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from lifx_db import Store


class GlobalPresetTests(unittest.TestCase):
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
        self.preset = dict(id='warm', name='Warm white', h=0, s=0, k=2700, b=None, power='keep')
        self.a = dict(mac='a', label='A', ip='127.0.0.1', seen=time.time(), h=12000, s=32000, b=22000, k=3500, on=False)
        self.b = dict(self.a, mac='b', on=True)
        for p in (patch.object(self.app, 'store', self.store),
                  patch.dict(self.app.db, {'global_presets': [], 'patterns': []}),
                  patch.dict(self.app.devices, {'a': self.a, 'b': self.b}, clear=True),
                  patch.object(self.app, 'tx'), patch.object(self.app, 'packet', return_value=b'')):
            p.start()
            self.addCleanup(p.stop)
        for username in ('owner', 'member'):
            user = self.app.new_user(username, username, 'long-password')
            self.store.insert_user(user)
            self.store.create_session(username, user['id'], time.time() + 600)

    def request(self, method, path, body=None, token='owner'):
        handler = object.__new__(self.app.Handler)
        handler.path = '/api/' + path
        handler.headers = {'Authorization': 'Bearer ' + token} if token else {}
        handler.read_body = lambda: body or {}
        result = {}
        handler.send_json = lambda obj, code=200, headers=(): result.update(body=obj, code=code)
        handler._route(method)
        return result

    def test_admin_only_mutation_and_member_application(self):
        body = {'presets': [self.preset], 'expected': []}
        self.assertEqual(self.request('PUT', 'admin/global-presets', body, None)['code'], 401)
        self.assertEqual(self.request('PUT', 'admin/global-presets', body, 'member')['code'], 403)
        self.assertEqual(self.request('PUT', 'admin/global-presets', body)['code'], 200)
        self.assertEqual(self.store.get_data('global_presets', []), [self.preset])
        original_b = dict(self.b)
        r = self.request('POST', 'light/a/global-preset/warm', token='member')
        self.assertEqual(r['code'], 200)
        self.assertEqual(self.a['k'], 2700)
        self.assertEqual(self.a['s'], 0)
        self.assertEqual(self.a['b'], 22000)
        self.assertFalse(self.a['on'])
        self.assertEqual(self.b, original_b)
        self.assertEqual(r['body']['lights'][0]['mac'], 'a')

    def test_brightness_power_and_offline(self):
        p = dict(self.preset, b=50, power='on')
        self.request('PUT', 'admin/global-presets', {'presets': [p]})
        self.assertEqual(self.request('POST', 'light/a/global-preset/warm')['code'], 200)
        self.assertTrue(self.a['on'])
        self.assertEqual(self.app.view(self.a)['b'], 50)
        self.b['seen'] = 0
        self.assertEqual(self.request('POST', 'light/b/global-preset/warm')['code'], 409)
        self.assertEqual(self.request('POST', 'light/a/global-preset/missing')['code'], 404)

    def test_invalid_and_conflicting_changes_do_not_mutate(self):
        for invalid in (dict(self.preset, k=100), dict(self.preset, b=True), dict(self.preset, power='invalid')):
            self.assertEqual(self.request('PUT', 'admin/global-presets', {'presets': [invalid]})['code'], 400)
        self.assertEqual(self.request('PUT', 'admin/global-presets', {'presets': [self.preset, self.preset]})['code'], 400)
        self.request('PUT', 'admin/global-presets', {'presets': [self.preset]})
        self.assertEqual(self.request('PUT', 'admin/global-presets', {'presets': [], 'expected': []})['code'], 409)
        self.assertEqual(self.app.db['global_presets'], [self.preset])

    def test_patterns_reorder_keeps_ids(self):
        step = dict(h=120, s=100, b=30, k=3500, seconds=2)
        a, b = (dict(id=i, name=i, steps=[step]) for i in ('first', 'second'))
        self.assertEqual(self.request('PUT', 'patterns', {'patterns': [a, b], 'expected': []}, 'member')['code'], 200)
        previous = self.app.db['patterns']
        self.assertEqual(self.request('PUT', 'patterns', {'patterns': list(reversed(previous)), 'expected': previous})['code'], 200)
        self.assertEqual([p['id'] for p in self.store.get_data('patterns', [])], ['second', 'first'])
        self.assertEqual(self.request('PUT', 'patterns', {'patterns': [], 'expected': []})['code'], 409)
