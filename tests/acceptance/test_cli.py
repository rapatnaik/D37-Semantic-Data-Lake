"""User-facing CLI defaults, configuration, and machine-readable output."""
import json
from pathlib import Path
import tempfile
import unittest

from test_pipeline import cli


class FriendlyCLIAcceptance(unittest.TestCase):
    def test_main_command_and_grouped_help(self):
        with tempfile.TemporaryDirectory() as directory:
            result = cli(directory, '--help')
            self.assertEqual(result.returncode, 0)
            for text in ('d37_agent', '--path', '--model-timeout', '--json', 'One-time setup'):
                self.assertIn(text, result.stdout)

    def test_configure_remembers_only_the_env_file_reference(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            secret = 'synthetic-key-never-save-in-config-or-output'
            env_file = root / '.env'
            env_file.write_text('NRP_KEY=' + secret + '\n')
            config = root / 'settings.json'
            result = cli(root, '--configure', '--env-file', env_file, '--config', config, '--json')
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(json.loads(config.read_text()), {'env_file': str(env_file.resolve())})
            self.assertNotIn(secret, config.read_text() + result.stdout + result.stderr)
            self.assertEqual(config.stat().st_mode & 0o777, 0o600)
            self.assertFalse((root / 'analysis').exists())

    def test_json_output_is_separate_from_progress(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'a.csv').write_text('id\n1\n')
            result = cli(root, '--json')
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(json.loads(result.stdout)['status'], 'failed')
            self.assertIn('Discovery:', result.stderr)
            self.assertLess(len(result.stderr.splitlines()), 5)
            self.assertIn('NRP_KEY', result.stdout)

    def test_configure_cannot_overwrite_its_credential_file(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / '.env'
            original = 'NRP_KEY=synthetic-key\n'
            source.write_text(original)
            result = cli(root, '--configure', '--env-file', source, '--config', source)
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(source.read_text(), original)
            self.assertIn('must be different', result.stderr)

    def test_named_path_quiet_mode_and_dashed_limits(self):
        with tempfile.TemporaryDirectory() as caller, tempfile.TemporaryDirectory() as dataset:
            root = Path(dataset)
            (root / 'a.csv').write_text('id\n1\n')
            result = cli(caller, '--path', root, '--quiet', '--json', '--model-timeout', '30', '--model-retries', '0')
            self.assertEqual(result.stderr, '')
            self.assertEqual(json.loads(result.stdout)['report'], str(root.resolve() / 'analysis/report.md'))
            manifest = json.loads((root / 'analysis/manifest.json').read_text())
            self.assertEqual(manifest['config']['limits']['model_timeout'], 30)
            self.assertEqual(manifest['config']['limits']['model_retries'], 0)
            self.assertFalse((Path(caller) / 'analysis').exists())

    def test_conflicting_dataset_arguments_are_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            result = cli(directory, directory, '--path', directory)
            self.assertEqual(result.returncode, 2)
            self.assertIn('choose either', result.stderr)


if __name__ == '__main__':
    unittest.main()
