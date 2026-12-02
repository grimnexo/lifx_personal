import unittest
from unittest.mock import Mock
from lifx_db import Store
from lifx_external_api import allowed_command, dispatch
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
        app.store = Store(':memory:')
        self.addCleanup(app.store.conn.close)
        app.db = {'settings': {'external_api_enabled': False}, 'scenes': [{'id': 's1', 'name': 'Evening'}]}
        account = app.store.create_service_account('Agent')
        token = app.store.issue_service_token(account, 'Read only', ['read'], 90)
        handler = Mock()
        handler.path = '/api/v1/scenes'
        handler.headers = {'Authorization': 'Bearer ' + token}
        def request(route, method='GET', body=None):
            handler.send_json.reset_mock()
            dispatch(handler, ['api', 'v1'] + route, method, body or {}, app)
            args = handler.send_json.call_args.args
            return args[1] if len(args) > 1 else 200, args[0]
        self.assertEqual(request(['scenes'])[0], 404)
        app.db['settings']['external_api_enabled'] = True
        handler.headers = {'Cookie': 'lifx_session=x'}
        self.assertEqual(request(['scenes'])[0], 401)
        handler.headers = {'Authorization': 'Bearer ' + token}
        self.assertEqual(request(['scenes'])[1]['scenes'][0]['id'], 's1')
        self.assertEqual(request(['scenes', 's1'])[0], 200)
        self.assertEqual(request(['all'], 'POST', {'power': False})[0], 403)
        self.assertEqual(request(['admin', 'users'], 'POST')[0], 404)
        app.apply.assert_not_called()
        token_id = app.store.list_service_accounts()[0]['tokens'][0]['id']
        self.assertNotIn('token_hash', app.store.list_service_accounts()[0]['tokens'][0])
        app.store.update_service_account(account, 'Agent', False)
        self.assertEqual(request(['scenes'])[0], 401)
        app.store.update_service_account(account, 'Agent', True)
        self.assertEqual(request(['scenes'])[0], 200)
        app.store.revoke_service_token(account, token_id)
        self.assertEqual(request(['scenes'])[0], 401)
        app.store.delete_service_account(account)
        self.assertEqual(app.store.list_service_accounts(), [])
