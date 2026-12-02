import unittest
import os
import tempfile
from pathlib import Path
from unittest.mock import Mock, patch
from lifx_cli import Client, CliError, parser, execute, normalize_url, save_config, load_config, credentials, config_path, main


class CliTests(unittest.TestCase):
    def test_url(self):
        self.assertEqual(normalize_url('http://localhost:8080'), 'http://localhost:8080/api/v1')
        with self.assertRaises(CliError):
            normalize_url('http://user:password@localhost:8080')

    def test_resolve(self):
        client = Client('http://localhost:8080', 'test')
        client.collection = Mock(return_value=[{'mac': 'abc', 'label': 'Desk'}])
        self.assertEqual(client.resolve('lights', 'desk'), 'abc')
        self.assertEqual(client.resolve('lights', 'abc'), 'abc')
        client.collection.return_value.append({'mac': 'def', 'label': 'Desk'})
        with self.assertRaises(CliError):
            client.resolve('lights', 'Desk')

    def test_dry_run(self):
        client = Mock()
        client.resolve.return_value = 'abc'
        with patch('lifx_cli.output') as output:
            execute(parser().parse_args(['--dry-run', 'set', 'light', 'Desk', '--brightness', '25']), client)
            client.request.assert_not_called()
            self.assertEqual(output.call_args.args[0]['body'], {'b': 25})

    def test_set_group(self):
        client = Mock()
        client.resolve.return_value = 'group1'
        with patch('lifx_cli.output'):
            execute(parser().parse_args(['set', 'group', 'Basement', '--power', 'on', '--brightness', '30']), client)
        client.request.assert_called_once_with('group/group1', 'POST', {'b': 30, 'power': True})

    def test_all_requires_confirmation(self):
        client = Mock()
        with self.assertRaises(CliError):
            execute(parser().parse_args(['set', 'all', '--power', 'off']), client)
        client.request.assert_not_called()

    def test_pattern(self):
        client = Mock()
        client.resolve.side_effect = ['p1', 'abc', 'def']
        with patch('lifx_cli.output'):
            execute(parser().parse_args(['pattern', 'Aurora', '--lights', 'Desk', 'Lamp']), client)
        client.request.assert_called_once_with('pattern/p1/apply', 'POST', {'lights': ['abc', 'def']})


    def test_config_private_and_url_bound(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {'XDG_CONFIG_HOME': directory, 'LIFX_API_URL': '', 'LIFX_API_TOKEN': ''}):
            save_config('http://localhost:8080', 'test-token')
            self.assertEqual(load_config()['token'], 'test-token')
            self.assertEqual(credentials()[2], 'saved config')
            if os.name == 'posix':
                self.assertEqual(config_path().stat().st_mode & 0o777, 0o600)
            with self.assertRaises(CliError):
                credentials('http://other:8080')
            with patch.dict(os.environ, {'LIFX_API_TOKEN': 'other-token'}):
                self.assertEqual(credentials('http://other:8080')[1], 'other-token')

    def test_help_examples_without_credentials(self):
        with patch('lifx_cli.credentials', side_effect=AssertionError('Unexpected credential access')):
            with self.assertRaises(SystemExit) as exc:
                main(['help', 'set', 'light'])
            self.assertEqual(exc.exception.code, 0)
            self.assertEqual(main(['examples']), 0)
            self.assertEqual(main([]), 0)


    def test_pattern_argument_forms(self):
        for argv in (
            ['pattern', 'Brimstone', '--light', 'abc'],
            ['pattern', '--light', 'abc', 'Brimstone'],
            ['pattern', '--lights', 'abc', '--pattern', 'Brimstone'],
            ['pattern', 'Brimstone', '--lights', 'abc'],
        ):
            with self.subTest(argv=argv):
                args = parser().parse_args(argv)
                self.assertEqual(args.target, 'Brimstone')
                self.assertEqual(args.lights, ['abc'])

    def test_stop_argument_forms(self):
        for argv in (
            ['stop', 'abc', 'def'],
            ['stop', '--lights', 'abc', 'def'],
            ['stop', '--light', 'abc', '--light', 'def'],
        ):
            with self.subTest(argv=argv):
                args = parser().parse_args(argv)
                self.assertEqual(args.lights, ['abc', 'def'])

    def test_invalid_pattern_and_stop_arguments(self):
        for argv in (
            ['pattern', '--lights', 'abc', 'Brimstone'],
            ['pattern', 'Brimstone'],
            ['pattern', 'Brimstone', '--pattern', 'Other', '--light', 'abc'],
            ['stop'],
        ):
            with self.subTest(argv=argv), self.assertRaises(SystemExit) as exc:
                parser().parse_args(argv)
            self.assertEqual(exc.exception.code, 2)

    def test_stop_deduplicates_resolved_targets(self):
        client = Mock()
        client.resolve.return_value = 'abc'
        with patch('lifx_cli.output'):
            execute(parser().parse_args(['stop', '--light', 'abc', '--light', 'Desk']), client)
        client.request.assert_called_once_with('stop-lights', 'POST', {'lights': ['abc']})

    def test_help_contains_examples(self):
        import io
        from contextlib import redirect_stdout
        for topic in (['pattern'], ['stop'], ['set', 'light'], ['list'], ['preset'], ['config', 'setup']):
            with self.subTest(topic=topic), io.StringIO() as stream, redirect_stdout(stream):
                with self.assertRaises(SystemExit) as exc:
                    main(['help'] + topic)
                self.assertEqual(exc.exception.code, 0)
                self.assertIn('Examples:', stream.getvalue())
