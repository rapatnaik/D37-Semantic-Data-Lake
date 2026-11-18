"""Expected values are specified independently of the transformation code."""
import tempfile
import unittest
from pathlib import Path

from agents.investigator.contracts import ComponentRef
from agents.investigator.discovery import discover
from agents.investigator.tools import ExecutionContext, run_tool


class TransformationAcceptance(unittest.TestCase):
    def test_normalization_preserves_lexical_identifiers_and_literal_missing_codes(self):
        import pandas as pd
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / 'codes.csv').write_text('id,value\n001,NA\n002,-999\n003,\n')
            inventory = discover(root)
            result = run_tool('table.write', component=inventory.components[0], sources=inventory.sources,
                parameters={}, context=ExecutionContext(root, root / 'analysis'))
            self.assertEqual(result.status, 'complete')
            normalized = next(a for a in result.artifacts if a.relative_path.endswith('.parquet'))
            frame = pd.read_parquet(root / 'analysis' / normalized.relative_path)
            self.assertEqual(frame['id'].tolist(), ['001', '002', '003'])
            self.assertEqual(frame['value'].tolist(), ['NA', '-999', ''])
            self.assertEqual(result.measurements['columns']['value']['null_count'], 1)
            indexed = root / 'indexed.parquet'
            pd.DataFrame({'value': [4, 8]}, index=pd.Index(['001', '002'], name='patient_id')).to_parquet(indexed)
            inventory = discover(root)
            source = next(s for s in inventory.sources if s.relative_path == 'indexed.parquet')
            component = next(c for c in inventory.components if source.source_id in c.source_ids)
            result = run_tool('table.write', component=component, sources=[source], parameters={},
                context=ExecutionContext(root, root / 'analysis'))
            self.assertEqual(result.status, 'complete', result.limitations)
            normalized = next(a for a in result.artifacts if a.relative_path.endswith('.parquet'))
            frame = pd.read_parquet(root / 'analysis' / normalized.relative_path)
            self.assertEqual(frame['patient_id'].tolist(), ['001', '002'])
            self.assertEqual(frame['value'].tolist(), [4, 8])

    def test_documented_missing_codes_record_exact_changed_count(self):
        import pandas as pd
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / 'codes.csv').write_text('id,value\n1,-999\n2,4\n3,-999\n')
            inventory = discover(root)
            context = ExecutionContext(root, root / 'analysis', evidence={
                'document': {'kind': 'documented_missing_codes', 'column': 'value', 'values': ['-999']}})
            result = run_tool('table.transform', component=inventory.components[0], sources=inventory.sources,
                parameters={'operations': [{'operation': 'replace_missing', 'column': 'value',
                    'values': ['-999'], 'evidence_id': 'document'}]}, context=context)
            self.assertEqual(result.status, 'complete', result.limitations)
            self.assertEqual(result.measurements['changes'][0]['changed_count'], 2)
            normalized = next(a for a in result.artifacts if a.relative_path.endswith('.parquet'))
            frame = pd.read_parquet(root / 'analysis' / normalized.relative_path)
            self.assertTrue(pd.isna(frame['value'][0]))
            self.assertEqual(frame['value'][1], '4')
            self.assertTrue(pd.isna(frame['value'][2]))

    def test_relationships_are_candidates_without_performing_a_join(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / 'visits.csv').write_text('patient_id\n1\n1\n2\n')
            (root / 'patients.csv').write_text('patient_id\n1\n2\n')
            inventory = discover(root)
            ordered = sorted(inventory.sources, key=lambda s: s.relative_path, reverse=True)
            component = ComponentRef('relationship', 'table', [s.source_id for s in ordered])
            result = run_tool('table.relationships', component=component, sources=ordered,
                parameters={}, context=ExecutionContext(root, root / 'analysis'))
            self.assertEqual(result.measurements['relationships'][0]['matching_values'], 2)
            self.assertTrue(result.measurements['relationships'][0]['candidate_foreign_key'])
            self.assertFalse(any(a.relative_path.startswith('cleaned/') for a in result.artifacts))


if __name__ == '__main__':
    unittest.main()
