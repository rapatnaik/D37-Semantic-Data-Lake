"""Summary fidelity and reference restoration at the real HTTP boundary."""
from copy import deepcopy
from io import BytesIO
import json
import os
import unittest
from unittest.mock import patch

from agents.investigator.contracts import ComponentRef, Inventory, SourceRef
from agents.investigator.model import NRPModel, evidence_catalog, validate_semantics
from agents.investigator.model_context import compact_context, restore_references, semantic_batches, wire_context


class ModelContextAcceptance(unittest.TestCase):
    def setUp(self):
        self.source = 'source_' + 'a' * 64
        self.component = 'component_' + 'b' * 64
        self.result = 'result_' + 'c' * 64
        self.inventory = Inventory([SourceRef(self.source, 'patients.csv', 'csv', 10, 123, 'f' * 64)],
                                   [ComponentRef(self.component, 'table', [self.source])])
        self.profile = {'result_id': self.result, 'component_id': self.component,
                        'method': 'table.inspect', 'status': 'complete', 'inputs': [self.source],
                        'measurements': {'row_count': 2, 'duplicate_row_count': 0,
                            'columns': {'age': {'dtype': 'int64', 'null_count': 0, 'unique_count': 2,
                                               'top_values': ['private-value']}}},
                        'coverage': {'kind': 'full'}, 'limitations': []}
        self.context = {'inventory': self.inventory.to_dict(), 'results': [self.profile],
                        'evidence_catalog': evidence_catalog({self.result: self.profile}),
                        'documented_transformations': {}}

    def test_duplicate_profiles_and_private_samples_are_removed_without_changing_evidence(self):
        duplicate = deepcopy(self.profile)
        duplicate.update(method='table.write', result_id='result_' + 'd' * 64)
        self.context['results'].insert(0, duplicate)  # Independent of hash/list ordering.
        original = deepcopy(self.context)
        slim = compact_context('investigate', self.context)
        self.assertEqual(self.context, original)
        self.assertEqual(slim['inventory']['components'], original['inventory']['components'])
        self.assertEqual(slim['inventory']['sources'][0]['relative_path'], 'patients.csv')
        self.assertNotIn('sha256', slim['inventory']['sources'][0])
        self.assertNotIn('mtime_ns', slim['inventory']['sources'][0])
        self.assertEqual(len(slim['results']), 1)
        self.assertEqual(slim['results'][0]['measurements']['row_count'], 2)
        self.assertNotIn('private-value', json.dumps(slim))
        self.assertNotIn('evidence_catalog', slim)
        # Partial and changed exports must still reach the investigator.
        duplicate['status'] = 'partial'
        duplicate['limitations'] = ['Only the first sheet was read.']
        self.assertEqual(len(compact_context('investigate', self.context)['results']), 2)
        duplicate['status'] = 'complete'
        duplicate['measurements']['row_count'] = 3
        self.assertEqual(len(compact_context('investigate', self.context)['results']), 2)

    def test_semantic_reply_keeps_exact_provenance_after_wire_aliases(self):
        def response(request, **kwargs):
            context = json.loads(json.loads(request.data)['messages'][-1]['content'])['context']
            component = context['inventory']['components'][0]['component_id']
            self.assertNotEqual(component, self.component)
            content = {'components': [{'component_id': component,
                'measured_facts': context['evidence_catalog']['measured_facts'][component],
                'documented_claims': [], 'hypotheses': []}]}
            return BytesIO(json.dumps({'choices': [{'message': {'content': json.dumps(content)}}]}).encode())
        with patch.dict(os.environ, {'NRP_KEY': 'synthetic-key'}), patch('agents.investigator.model.urlopen', side_effect=response):
            actual = NRPModel().complete(phase='semantics', context=self.context, timeout=5)
        self.assertEqual(validate_semantics(actual, self.inventory, {self.result: self.profile}), actual)
        self.assertEqual(actual['components'][0]['component_id'], self.component)
        self.assertEqual(actual['components'][0]['measured_facts'][0],
                         {'result_id': self.result, 'pointer': '/measurements/row_count', 'value': 2})

    def test_large_semantics_request_partitions_targets_and_keeps_shared_documents(self):
        components = [{'component_id': f'c{i}', 'source_ids': [f's{i}']} for i in range(49)]
        sources = [{'source_id': f's{i}'} for i in range(49)]
        quote = {'source_id': 's48', 'reference': 'page:1', 'quote': 'Shared dictionary'}
        context = {'inventory': {'components': components, 'sources': sources},
                   'results': [{'component_id': c['component_id']} for c in components],
                   'evidence_catalog': {'measured_facts': {c['component_id']: [] for c in components},
                                        'documented_claims': [quote]}}
        batches = list(semantic_batches(context))
        self.assertEqual([len(b['inventory']['components']) for b in batches], [8, 8, 8, 8, 8, 8, 1])
        self.assertEqual([c for b in batches for c in b['inventory']['components']], components)
        for batch in batches:
            ids = {c['component_id'] for c in batch['inventory']['components']}
            self.assertEqual(set(batch['evidence_catalog']['measured_facts']), ids)
            self.assertEqual({r['component_id'] for r in batch['results']}, ids)
            self.assertEqual(batch['evidence_catalog']['documented_claims'], [quote])
            self.assertIn({'source_id': 's48'}, batch['inventory']['sources'])

    def test_malformed_reply_is_retained_and_retryable(self):
        from agents.investigator.model import transient_error
        data = {'choices': [{'message': {'content': '{"components": ['}}]}
        with patch.dict(os.environ, {'NRP_KEY': 'synthetic-key'}), patch('agents.investigator.model.urlopen', return_value=BytesIO(json.dumps(data).encode())):
            with self.assertRaises(json.JSONDecodeError) as caught:
                NRPModel().complete(phase='semantics', context=self.context, timeout=5)
        self.assertEqual(caught.exception.model_reply, '{"components": [')
        self.assertTrue(transient_error(caught.exception))

    def test_references_round_trip_in_code_paths_keys_and_collision_text(self):
        value = {'d37ref_0': 'literal alias-like text', 'source': self.source,
                 'python': f"open('/inputs/{self.source}.csv')", self.component: [self.result]}
        encoded, reverse = wire_context(value)
        self.assertEqual(restore_references(encoded, reverse), value)
        self.assertEqual(encoded['d37ref_0'], value['d37ref_0'])
        self.assertNotIn(self.source, encoded['python'])

    def test_document_quotes_remain_exact_and_failed_checks_remain_visible(self):
        document = deepcopy(self.profile)
        document.update(method='document.extract', result_id='result_' + 'e' * 64)
        text = 'Exact documentation ' * 80
        document['measurements'] = {'sections': [{'reference': 'page:1', 'text': text}],
                                    'character_count': len(text), 'word_count': len(text.split())}
        context = {**self.context, 'results': [document],
                   'evidence_catalog': evidence_catalog({document['result_id']: document}),
                   'deterministic_evaluation': {'passed': False, 'checks': [
                       {'check': 'a', 'passed': True}, {'check': 'b', 'passed': False, 'detail': 'mismatch'}]}}
        slim = compact_context('semantics', context)
        quote = slim['evidence_catalog']['documented_claims'][0]['quote']
        self.assertIn(quote, text)
        self.assertLessEqual(len(quote), 240)
        checks = slim['deterministic_evaluation']
        self.assertEqual(checks['check_count'], 2)
        self.assertEqual(checks['passed_count'], 1)
        self.assertEqual(checks['checks'], [{'check': 'b', 'passed': False, 'detail': 'mismatch'}])
