"""Only the external HTTP response is substituted, never the coordinator."""
from io import BytesIO
import importlib
import json
import os
import ssl
import unittest
from unittest.mock import patch
from urllib.error import HTTPError


class ModelAcceptance(unittest.TestCase):
    def test_http_error_includes_bounded_provider_explanation_without_credentials(self):
        api = importlib.import_module('agents.investigator.model')
        cases = [
            (400, {'error': {'message': 'Maximum context length exceeded'}}, 'Maximum context length exceeded'),
            (429, {'detail': 'Too many requests'}, 'Too many requests'),
            (400, {'message': 'Invalid synthetic-key'}, 'Invalid [redacted]'),
            (400, {'error': ['unexpected shape']}, 'Bad Request'),
        ]
        with patch.dict(os.environ, {'NRP_KEY': 'synthetic-key'}):
            for status, body, expected in cases:
                error = HTTPError('https://example.test', status, 'Bad Request', {}, BytesIO(json.dumps(body).encode()))
                with self.subTest(body=body), patch.object(api, 'urlopen', side_effect=error):
                    with self.assertRaises(HTTPError) as failure:
                        api.NRPModel().complete(phase='investigate', context={}, timeout=5)
                    self.assertIn(expected, str(failure.exception))
                    self.assertNotIn('synthetic-key', str(failure.exception))
                    self.assertEqual(failure.exception.code, status)
                    self.assertEqual(api.transient_error(failure.exception), status == 429)

    def test_invalid_json_and_wrong_message_shape_are_rejected(self):
        api = importlib.import_module('agents.investigator.model')
        with patch.dict(os.environ, {'NRP_KEY': 'synthetic-key'}):
            for content in ('not json', '[]', '{"actions": []}'):
                response = json.dumps({'choices': [{'message': {'content': content}}]}).encode()
                with patch.object(api, 'urlopen', return_value=BytesIO(response)) as boundary:
                    if content.startswith('{'):
                        self.assertEqual(api.NRPModel().complete(phase='investigate', context={}, timeout=5), {'actions': []})
                    else:
                        with self.assertRaises(ValueError):
                            api.NRPModel().complete(phase='investigate', context={}, timeout=5)
                    payload = json.loads(boundary.call_args.args[0].data)
                    self.assertEqual(len(payload['messages']), 2)
                    tls = boundary.call_args.kwargs['context']
                    self.assertEqual(tls.verify_mode, ssl.CERT_REQUIRED)
                    self.assertTrue(tls.check_hostname)

    def test_budget_reserves_critique_request(self):
        api = importlib.import_module('agents.investigator.model')
        budget = api.Budget(api.Limits(model_requests=3))
        budget.request()
        budget.request()
        with self.assertRaises(api.BudgetExceeded):
            budget.request()
        budget.request(evaluation=True)
        with self.assertRaises(api.BudgetExceeded):
            budget.request(evaluation=True)

    def test_semantic_value_must_match_referenced_measurement(self):
        api = importlib.import_module('agents.investigator.model')
        from agents.investigator.contracts import ComponentRef, Inventory, SourceRef
        inventory = Inventory([SourceRef('s', 'a.csv', 'csv', 1, 0)],
                              [ComponentRef('c', 'table', ['s'])])
        result = {'r': {'component_id': 'c', 'method': 'table.inspect', 'inputs': ['s'],
                        'measurements': {'row_count': 2}}}
        semantics = {'components': [{'component_id': 'c', 'measured_facts': [
            {'result_id': 'r', 'pointer': '/measurements/row_count', 'value': 99}],
            'documented_claims': [], 'hypotheses': []}]}
        with self.assertRaisesRegex(ValueError, 'evidence'):
            api.validate_semantics(semantics, inventory, result)


if __name__ == '__main__':
    unittest.main()
