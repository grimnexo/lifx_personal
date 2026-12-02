import os
import unittest
from unittest.mock import patch, Mock
from lifx_external_api import allowed_command, configured_token, dispatch
from lifx_starters import STANDARD_PATTERNS, STANDARD_PRESETS, merge_starters


class ApplicationFeatureTests(unittest.TestCase):
    def test_standard_import_is_non_destructive_and_idempotent(self):
        custom = dict(STANDARD_PRESETS[0], name='My edited preset')
        existing = [custom, dict(id='my-warm', name='Warm White')]
        merged = merge_starters(existing, STANDARD_PRESETS)
        self.assertEqual(merged[:2], existing)
        self.assertEqual(len({p['id'] for p in merged}), len(merged))
        self.assertEqual(merge_starters(merged, STANDARD_PRESETS), merged)
        self.assertEqual(len(merge_starters([], STANDARD_PATTERNS)), len(STANDARD_PATTERNS))

    def test_command_validation(self):
        self.assertTrue(allowed_command({'power': True, 'h': 270, 'b': 25}))
        for invalid in ({}, {'b': True}, {'b': 101}, {'h': float('nan')}, {'admin': True}, {'transition': 2}, {'power': 'on'}):
            self.assertFalse(allowed_command(invalid))

    def test_external_api_is_opt_in_and_token_only(self):
        app = Mock()
        app.db = {'settings': {'external_api_enabled': False}}
        handler = Mock()
        handler.headers = {'Authorization': 'Bearer ' + 'x' * 32}
        with patch.dict(os.environ, {'LIFX_API_TOKEN': 'x' * 32}):
            dispatch(handler, ['api', 'v1', 'state'], 'GET', {}, app)
            self.assertEqual(handler.send_json.call_args.args[1], 404)
            app.db['settings']['external_api_enabled'] = True
            handler.headers = {'Cookie': 'lifx_session=x'}
            dispatch(handler, ['api', 'v1', 'state'], 'GET', {}, app)
            self.assertEqual(handler.send_json.call_args.args[1], 401)
            handler.headers = {'Authorization': 'Bearer ' + 'x' * 32}
            dispatch(handler, ['api', 'v1', 'admin', 'users'], 'POST', {}, app)
            self.assertEqual(handler.send_json.call_args.args[1], 404)
            dispatch(handler, ['api', 'v1', 'all'], 'POST', {'b': 101}, app)
            self.assertEqual(handler.send_json.call_args.args[1], 400)
            app.apply.assert_not_called()
        with patch.dict(os.environ, {'LIFX_API_TOKEN': 'short'}):
            self.assertEqual(configured_token(), '')
            dispatch(handler, ['api', 'v1', 'state'], 'GET', {}, app)
            self.assertEqual(handler.send_json.call_args.args[1], 404)
