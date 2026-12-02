import time
import unittest
from lifx_db import Store, SESSION_SECONDS


class MigrationTests(unittest.TestCase):
    def test_rooms_and_favorites_convert_without_losing_presets(self):
        store = Store(':memory:')
        self.addCleanup(store.conn.close)
        store.save_data({
            'groups': [{'id': 'g', 'name': 'Kitchen', 'members': ['a'], 'presets': [{'id': 'p'}]}],
            'rooms': [{'id': 'r', 'name': 'Kitchen', 'lights': ['a']},
                      {'id': 'r2', 'name': 'Office', 'lights': ['b']}],
            'favorites': [{'type': 'room', 'id': 'r'}, {'type': 'group', 'id': 'g'},
                          {'type': 'room', 'id': 'r2'}],
        })
        store.migrate_rooms()
        groups = store.get_data('groups', [])
        self.assertEqual(len(groups), 2)
        self.assertEqual(groups[0]['presets'], [{'id': 'p'}])
        self.assertEqual(groups[1]['members'], ['b'])
        self.assertEqual(store.get_data('favorites', []), [{'type': 'group', 'id': 'g'},
                                                         {'type': 'group', 'id': groups[1]['id']}])
        self.assertEqual(store.get_data('rooms', []), [])
        store.migrate_rooms()
        self.assertEqual(store.get_data('groups', []), groups)

    def test_session_renews_but_does_not_revive(self):
        store = Store(':memory:')
        self.addCleanup(store.conn.close)
        store.insert_user({'id': 'a', 'username': 'owner', 'name': 'Owner', 'password': {}})
        store.create_session('active', 'a', time.time() + 60)
        self.assertTrue(store.renew_session('active'))
        expires = store.conn.execute('SELECT expires FROM sessions').fetchone()[0]
        self.assertGreater(expires, time.time() + SESSION_SECONDS - 5)
        store.delete_session('active')
        self.assertFalse(store.renew_session('active'))
        store.create_session('expired', 'a', time.time() - 1)
        self.assertFalse(store.renew_session('expired'))
