"""Explicit live NRP + Docker smoke; no mocks or silent skips."""
import json
import os
from pathlib import Path
import tempfile
import unittest

from agents.investigator.model import Limits
from agents.investigator.pipeline import run


class LiveNRPSmoke(unittest.TestCase):
    def test_live_pipeline_and_fresh_critique(self):
        self.assertTrue(os.environ.get('NRP_KEY'), 'Explicit live smoke requires NRP_KEY')
        with tempfile.TemporaryDirectory(prefix='d37-live-test-') as temporary:
            root = Path(temporary)
            (root / 'counts.csv').write_text('id,count\nA,1\nB,2\n')
            (root / 'README.md').write_text('Synthetic counts for two invented samples A and B. '
                'id is the sample identifier. count is an integer item count. No values are missing. '
                'The data is for pipeline testing and supports no external scientific claims.')
            manifest = run(root, limits=Limits(seconds=420, evaluation_seconds=120,
                                              model_requests=12, execution_seconds=30))
            self.assertIn(manifest['status'], {'complete', 'partial'}, manifest['errors'])
            checks = json.loads((root / 'analysis/evaluation/checks.json').read_text())
            self.assertTrue(checks['passed'], checks)
            critique = json.loads((root / 'analysis/evaluation/critique.json').read_text())
            self.assertEqual(critique['label'], 'model judgment, not independent ground truth')
            self.assertGreaterEqual(manifest['model_requests'], 3)
            self.assertEqual((root / 'counts.csv').read_text(), 'id,count\nA,1\nB,2\n')


if __name__ == '__main__':
    unittest.main()
