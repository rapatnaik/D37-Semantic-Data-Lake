"""Selected explicitly: requires the real Docker daemon and built pinned image."""
import importlib
import tempfile
import unittest
import os
from unittest.mock import patch
from pathlib import Path

from agents.investigator.contracts import AnalysisRequest
from agents.investigator.discovery import discover


class DockerAcceptance(unittest.TestCase):
    def execute(self, code, timeout=15):
        executor = importlib.import_module('agents.investigator.execution')
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        (root / 'input.txt').write_text('original')
        (root / 'private.txt').write_text('Unselected source must not be mounted')
        inventory = discover(root)
        request = AnalysisRequest('isolation test', code, [inventory.sources[0].source_id],
                                  {'seed': 7}, ['application/json'])
        return executor.execute(request, inventory=inventory, dataset_root=root,
                                output_root=root / 'output', timeout=timeout)

    def test_real_execution_and_readonly_inputs(self):
        with patch.dict(os.environ, {'NRP_KEY': 'host-credential-must-stay-outside'}):
            result = self.execute('''
import json, os
from pathlib import Path
assert len(list(Path('/inputs').iterdir())) == 1
source = next(Path('/inputs').iterdir())
assert source.read_text() == 'original'
try:
    source.write_text('changed')
except OSError:
    pass
else:
    raise AssertionError('input was writable')
assert 'NRP_KEY' not in os.environ
Path('/outputs/result.json').write_text(json.dumps({'ok': True}))
''')
        self.assertEqual(result['status'], 'complete', result)
        self.assertTrue(result['artifacts'])

    def test_network_is_blocked(self):
        result = self.execute('''
import socket
from pathlib import Path
try:
    socket.create_connection(('1.1.1.1', 443), timeout=2)
except OSError:
    Path('/outputs/blocked.json').write_text('{"blocked":true}')
else:
    raise AssertionError('network available')
''')
        self.assertEqual(result['status'], 'complete', result)

    def test_timeout_and_symlink_publication(self):
        result = self.execute('import time; time.sleep(60)', timeout=1)
        self.assertEqual(result['status'], 'failed')
        self.assertIn('timeout', result['error'].lower())
        result = self.execute("from pathlib import Path; Path('/outputs/leak.json').symlink_to('/etc/passwd')")
        self.assertEqual(result['status'], 'failed')
        self.assertFalse(result['artifacts'])

    def test_invalid_or_undeclared_artifacts_publish_nothing(self):
        result = self.execute("from pathlib import Path; Path('/outputs/valid.json').write_text('{}'); Path('/outputs/invalid.json').write_text('not json')")
        self.assertEqual(result['status'], 'failed')
        self.assertEqual(result['artifacts'], [])
        result = self.execute("from pathlib import Path; Path('/outputs/unknown.bin').write_bytes(b'unknown')")
        self.assertEqual(result['status'], 'failed')
        self.assertIn('Undeclared', result['error'])


if __name__ == '__main__':
    unittest.main()
