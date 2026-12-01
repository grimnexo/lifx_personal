import importlib
import os
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from lifx_db import Store


class PresetEditorTests(unittest.TestCase):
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
        self.addCleanup(patch.stopall)
        patch.object(self.app, 'store', self.store).start()
        self.groups = [{'id': 'g', 'name': 'Kitchen', 'members': ['a', 'b'], 'presets': []},
                       {'id': 'other', 'name': 'Other', 'members': []}]
        patch.dict(self.app.db, {'groups': self.groups}).start()
        self.state = {'label': 'A', 'on': True, 'h': 180, 's': 50, 'b': 30, 'k': 3500}
        owner = self.app.new_user('owner', 'Owner', 'owner-password')
        self.store.insert_user(owner)
        self.store.create_session('token', owner['id'], time.time() + 60)

    def request(self, method, path, body, authenticated=True):
        handler = object.__new__(self.app.Handler)
        handler.path = path
        handler.headers = {'Authorization': 'Bearer token'} if authenticated else {}
        handler.read_body = lambda: body
        result = {}
        handler.send_json = lambda obj, code=200, headers=(): result.update(body=obj, code=code)
        handler._route(method)
        return result

    def test_create_edit_and_retry_preserve_id_and_other_groups(self):
        path = '/api/group/g/presets/p1'
        body = {'create': True, 'name': 'Evening', 'lights': {'a': self.state}, 'hidden': True}
        self.assertEqual(self.request('PUT', path, body)['code'], 200)
        self.assertEqual(self.request('PUT', path, body)['code'], 200)
        self.assertEqual(len(self.app.db['groups'][0]['presets']), 1)
        edited = dict(body, create=False, name='Late', lights={'b': dict(self.state, on=False)})
        self.assertEqual(self.request('PUT', path, edited)['code'], 200)
        groups = self.store.get_data('groups', [])
        self.assertEqual(groups[0]['presets'][0]['id'], 'p1')
        self.assertEqual(groups[0]['presets'][0]['lights'], edited['lights'])
        self.assertEqual(groups[1], self.groups[1])

    def test_validation_and_authentication(self):
        path = '/api/group/g/presets/p1'
        body = {'create': True, 'name': 'Evening', 'lights': {'a': self.state}}
        self.assertEqual(self.request('PUT', path, body, False)['code'], 401)
        for invalid in ({'outside': self.state}, {'a': dict(self.state, b=101)}, {'a': dict(self.state, on='yes')}, {}):
            self.assertEqual(self.request('PUT', path, dict(body, lights=invalid))['code'], 400)
        self.assertEqual(self.app.db['groups'][0]['presets'], [])

    def test_preview_does_not_save_and_skips_offline(self):
        path = '/api/group/g/preset-preview'
        device = {'mac': 'a', 'label': 'A', 'ip': '127.0.0.1', 'seen': time.time(),
                  'on': False, 'h': 0, 's': 0, 'b': 65535, 'k': 2700}
        with patch.dict(self.app.devices, {'a': device}, clear=True), patch.object(self.app, 'set_light') as send:
            r = self.request('POST', path, {'lights': {'a': self.state, 'b': self.state}})
            self.assertEqual(r['code'], 200)
            self.assertEqual(r['body']['skipped'], ['b'])
            self.assertFalse(r['body']['before']['a']['on'])
            send.assert_called_once()
        self.assertEqual(self.app.db['groups'][0]['presets'], [])
        self.assertEqual(self.store.get_data('groups', []), [])
