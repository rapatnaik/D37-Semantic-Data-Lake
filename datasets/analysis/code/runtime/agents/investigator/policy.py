"""Recognize explicit machine-readable documentation, never infer cleaning rules."""
import json

from .io import fingerprint


def documented_missing_codes(results, inventory):
    """Accept D37_MISSING_CODES: {"source":...,"column":...,"values":[...]}.

    Natural-language policy remains a recommendation until expressed explicitly.
    Declarations live in extracted documents and retain their exact source quote.
    """
    paths = {s.relative_path: s.source_id for s in inventory.sources}
    evidence = {}
    for result in results.values():
        if result['method'] != 'document.extract':
            continue
        for section in result['measurements'].get('sections', []):
            for line in section['text'].splitlines():
                if not line.startswith('D37_MISSING_CODES: '):
                    continue
                try:
                    declaration = json.loads(line.removeprefix('D37_MISSING_CODES: '))
                    if (set(declaration) != {'source', 'column', 'values'}
                        or declaration['source'] not in paths or not isinstance(declaration['column'], str)
                        or not isinstance(declaration['values'], list) or not declaration['values']
                        or not all(type(v) in (str, int, float) for v in declaration['values'])):
                        continue
                    key = 'evidence_' + fingerprint([result['result_id'], section['reference'], line])
                    evidence[key] = {'kind': 'documented_missing_codes', 'column': declaration['column'],
                        'values': declaration['values'], 'target_source_id': paths[declaration['source']],
                        'source_id': result['inputs'][0], 'reference': section['reference'], 'quote': line}
                except (ValueError, TypeError):
                    continue
    return evidence
