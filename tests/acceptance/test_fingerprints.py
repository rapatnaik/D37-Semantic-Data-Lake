"""Real copied code and installed-distribution records, without helper mocks."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


class FingerprintAcceptance(unittest.TestCase):
    def test_code_and_environment_changes_are_detected(self):
        package = Path(__file__).resolve().parents[2] / 'agents/investigator'
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            copied = root / 'agents/investigator'
            shutil.copytree(package, copied, ignore=shutil.ignore_patterns('__pycache__', '.venv'))
            (root / 'agents/__init__.py').write_text('')
            def snapshot():
                result = subprocess.run([sys.executable, '-c',
                    'import json; from agents.investigator.pipeline import code_fingerprint, environment_fingerprint; '
                    'print(json.dumps([code_fingerprint(), environment_fingerprint()]))'],
                    cwd=root, env={**os.environ, 'PYTHONPATH': str(root)},
                    capture_output=True, text=True, check=True, timeout=30)
                return json.loads(result.stdout)
            initial_code, initial_environment = snapshot()
            with (copied / 'tools.py').open('a') as handle:
                handle.write('\n# An actual saved-code change invalidates prior work.\n')
            changed_code, same_environment = snapshot()
            self.assertNotEqual(initial_code, changed_code)
            self.assertEqual(initial_environment, same_environment)
            distribution = root / 'numpy-999.0.dist-info'
            distribution.mkdir()
            (distribution / 'METADATA').write_text('Metadata-Version: 2.1\nName: numpy\nVersion: 999.0\n')
            final_code, changed_environment = snapshot()
            self.assertEqual(final_code, changed_code)
            self.assertEqual(changed_environment['libraries']['numpy'], '999.0')
            self.assertNotEqual(changed_environment, initial_environment)


if __name__ == '__main__':
    unittest.main()
