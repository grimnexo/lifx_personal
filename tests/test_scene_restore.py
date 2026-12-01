import importlib
import os
import sys
import tempfile
import time
import unittest
from unittest.mock import patch


class SceneRestoreTests(unittest.TestCase):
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
        self.a = dict(mac='a', label='A', ip='127.0.0.1', seen=time.time(), h=0, s=0, b=22000, k=2700, on=True)
        self.b = dict(self.a, mac='b', on=False)
        self.scene = {'id': 's', 'name': 'Evening', 'lights': {'a': {'h': 240, 's': 100, 'b': 50, 'k': 3500, 'on': True}}, 'patterns': []}
        self.pattern = {'id': 'p', 'name': 'Cycle', 'steps': [{'h': 120, 's': 100, 'b': 50, 'k': 3500, 'seconds': 2}, {'h': 240, 's': 100, 'b': 50, 'k': 3500, 'seconds': 2}]}
        for p in (patch.dict(self.app.devices, {'a': self.a, 'b': self.b}, clear=True),
                  patch.dict(self.app.db, {'scenes': [self.scene], 'patterns': [self.pattern]}),
                  patch.object(self.app, 'tx'), patch.object(self.app, 'packet', return_value=b'')):
            p.start()
            self.addCleanup(p.stop)

    def test_static_scene_reapply_and_restore(self):
        self.app.apply_scene(self.scene)
        self.assertEqual(self.app.view(self.a)['scene']['name'], 'Evening')
        self.assertEqual(self.app.view(self.a)['h'], 240)
        before = self.a['scene_before']
        self.app.apply_scene(self.scene)
        self.assertEqual(self.a['scene_before'], before)
        self.assertTrue(self.app.restore_scene(self.a))
        self.assertEqual((self.a['h'], self.a['s'], self.a['b'], self.a['k'], self.a['on']), (0, 0, 22000, 2700, True))
        self.assertIsNone(self.app.view(self.a)['scene'])
        self.assertFalse(self.app.restore_scene(self.a))
        self.assertFalse(self.b['on'])

    def test_pattern_colors_and_restore_original_off_state(self):
        self.scene['patterns'] = [{'pattern': 'p', 'lights': ['b']}]
        self.app.apply_scene(self.scene)
        self.assertTrue(self.b['on'])
        self.assertEqual(self.app.view(self.b)['h'], 120)
        self.app.pattern_step(self.b, self.b['pat']['next'] + .01)
        self.assertEqual(self.app.view(self.b)['h'], 240)
        self.app.apply_scene(self.scene)
        self.app.restore_scene(self.b)
        self.assertFalse(self.b['on'])
        self.assertEqual(self.b['k'], 2700)
        self.assertIsNone(self.app.view(self.b)['pattern'])
        self.assertIsNotNone(self.app.view(self.a)['scene'])

    def test_manual_override_clears_restore_point(self):
        self.app.apply_scene(self.scene)
        self.app.set_light(self.a, {'b': 80})
        self.assertIsNone(self.app.view(self.a)['scene'])
        self.assertFalse(self.app.restore_scene(self.a))

    def test_pattern_expiry_restores_scene(self):
        self.scene['patterns'] = [{'pattern': 'p', 'lights': ['b']}]
        self.app.apply_scene(self.scene)
        self.app.pattern_step(self.b, self.b['fx_until'] + 1)
        self.assertFalse(self.b['on'])
        self.assertIsNone(self.app.view(self.b)['scene'])
