"""Verify ZIP preparation through the normal pipeline entry point."""

from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from agents.investigator.pipeline import run


class ArchiveTests(unittest.TestCase):
    def test_pipeline_discovers_extracted_inputs_and_reuses_them(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            nested = root / 'nested'
            nested.mkdir()
            archive_path = nested / 'data.ZIP'
            with zipfile.ZipFile(archive_path, 'w') as archive:
                archive.writestr('tables/visits.csv', 'age\n25\n')
            csv_path = nested / 'data.extracted/tables/visits.csv'

            with patch('agents.investigator.pipeline._run_locked', side_effect=lambda *args: args[2]):
                inventory = run(root, model=object())
                self.assertTrue(archive_path.is_file())
                self.assertEqual(csv_path.read_text(), 'age\n25\n')
                self.assertEqual([source.format for source in inventory.sources], ['zip', 'csv'])
                self.assertEqual([component.kind for component in inventory.components], ['table'])
                with patch.object(zipfile.ZipFile, 'open', side_effect=AssertionError('ZIP re-extracted')):
                    self.assertEqual(run(root, model=object()), inventory)

                with zipfile.ZipFile(archive_path, 'w') as archive:
                    archive.writestr('tables/visits.csv', 'age\n26\n')
                with self.assertRaisesRegex(ValueError, 'extracted from a different ZIP'):
                    run(root, model=object())
                self.assertEqual(csv_path.read_text(), 'age\n25\n')

    def test_failed_extraction_does_not_publish_partial_files(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            with zipfile.ZipFile(root / 'data.zip', 'w') as archive:
                archive.writestr('visits.csv', 'age\n25\n')
                archive.writestr('visits.csv/notes.txt', 'conflicts with the first entry')
            with self.assertRaisesRegex(ValueError, 'Cannot extract ZIP data.zip'):
                run(root, model=object())
            self.assertFalse((root / 'data.extracted').exists())
            self.assertEqual(list(root.glob('.d37-unpack-*')), [])
