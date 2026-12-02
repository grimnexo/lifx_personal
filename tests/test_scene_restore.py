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

    def test_scene_favorite_round_trip_is_idempotent(self):
        self.scene['patterns'] = [{'pattern': 'p', 'lights': ['b']}]
        before_a = (self.a['h'], self.a['s'], self.a['b'], self.a['k'], self.a['on'])
        before_b = (self.b['h'], self.b['s'], self.b['b'], self.b['k'], self.b['on'])
        result, code = self.app.set_scene_active('s', True)
        self.assertEqual(code, 200)
        self.assertTrue(result['active'])
        self.assertTrue(self.b['on'])
        pat = self.b['pat']
        self.assertEqual(self.app.set_scene_active('s', True)[1], 200)
        self.assertIs(self.b['pat'], pat)
        result, code = self.app.set_scene_active('s', False)
        self.assertEqual(code, 200)
        self.assertFalse(result['active'])
        self.assertEqual(result['skipped'], [])
        self.assertEqual((self.a['h'], self.a['s'], self.a['b'], self.a['k'], self.a['on']), before_a)
        self.assertEqual((self.b['h'], self.b['s'], self.b['b'], self.b['k'], self.b['on']), before_b)
        self.assertFalse(self.app.set_scene_active('s', False)[0]['active'])

    def test_scene_favorite_does_not_overwrite_manual_adjustments(self):
        self.scene['patterns'] = [{'pattern': 'p', 'lights': ['b']}]
        self.app.set_scene_active('s', True)
        self.app.set_light(self.a, {'b': 80})
        self.app.set_scene_active('s', False)
        self.assertEqual(self.app.view(self.a)['b'], 80)
        self.assertFalse(self.b['on'])

    def test_scene_favorite_offline_restore_can_be_retried(self):
        self.scene['lights']['b'] = dict(self.scene['lights']['a'])
        self.app.set_scene_active('s', True)
        self.b['seen'] = 0
        result, code = self.app.set_scene_active('s', False)
        self.assertEqual(code, 200)
        self.assertTrue(result['active'])
        self.assertEqual(result['skipped'], ['b'])
        self.assertIsNotNone(self.app.view(self.b)['scene'])
        self.assertIsNone(self.app.view(self.a)['scene'])
        self.b['seen'] = time.time()
        self.assertFalse(self.app.set_scene_active('s', False)[0]['active'])
        self.assertFalse(self.b['on'])

    def test_scene_favorite_does_not_restore_light_taken_by_another_scene(self):
        self.scene['patterns'] = [{'pattern': 'p', 'lights': ['b']}]
        self.app.set_scene_active('s', True)
        other = {'id': 'other', 'name': 'Other', 'lights': {'a': dict(self.scene['lights']['a'], b=20)}, 'patterns': []}
        self.app.apply_scene(other)
        self.app.set_scene_active('s', False)
        self.assertEqual(self.app.view(self.a)['scene']['id'], 'other')
        self.assertEqual(self.app.view(self.a)['b'], 20)
        self.assertFalse(self.b['on'])
