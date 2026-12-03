"""Small, explicitly partial model views; full evidence stays in local artifacts."""
from copy import deepcopy
import json
import re


_IDENTIFIER = re.compile(r'\b(?:source|component|result|evidence|artifact)_[0-9a-f]{64}\b')


def _measurements(value):
    selected = {key: value[key] for key in (
        'row_count', 'duplicate_row_count', 'candidate_keys', 'width', 'height',
        'channels', 'frame_count', 'mode', 'frame_coverage', 'file_count',
        'character_count', 'word_count', 'changes', 'relationships', 'available_sheets',
        'formula_cell_count', 'column', 'plot',
    ) if key in value}
    if 'columns' in value:
        selected['columns'] = {
            name: {key: profile[key] for key in ('dtype', 'null_count', 'unique_count') if key in profile}
            for name, profile in list(value['columns'].items())[:100]
        }
        selected['column_count'] = len(value['columns'])
        selected['omitted_column_count'] = max(0, len(value['columns']) - 100)
    if 'sections' in value:
        selected['sections'] = [{'reference': section['reference'], 'text': section['text'][:600]}
                                for section in value['sections'][:3]]
    if 'images' in value:
        selected['images'] = [_measurements(image) for image in value['images'][:5]]
        selected['omitted_image_count'] = max(0, len(value['images']) - 5)
    if 'outputs' in value:
        selected['outputs'] = {name: output for name, output in value['outputs'].items()
                               if len(json.dumps(output)) <= 2000}
        selected['omitted_output_count'] = len(value['outputs']) - len(selected['outputs'])
    return selected


def _results(values):
    summaries = []
    profiles = {result['component_id']: result for result in values
                if result['method'] == 'table.inspect' and result['status'] == 'complete'}
    for result in values:
        measurements = result.get('measurements', {})
        original = profiles.get(result['component_id'])
        # table.write repeats the already measured profile after lossless export.
        if (result['method'] == 'table.write' and result['status'] == 'complete' and original
            and all(original.get(key) == result.get(key) for key in ('measurements', 'coverage', 'limitations'))):
            continue
        summary = {key: result[key] for key in (
            'result_id', 'component_id', 'method', 'status', 'coverage', 'limitations'
        ) if key in result}
        summary['measurements'] = _measurements(measurements)
        summaries.append(summary)
    return summaries


def semantic_batches(context):
    """Bound the number of interpretations requested in one model completion."""
    inventory = context['inventory']
    components = inventory['components']
    batch_size = 8
    if len(components) <= batch_size:
        yield context
        return
    catalog = context['evidence_catalog']
    # A data dictionary may describe components outside its own batch.
    documents = {claim['source_id'] for claim in catalog['documented_claims']}
    for start in range(0, len(components), batch_size):
        batch = components[start:start + batch_size]
        ids = {c['component_id'] for c in batch}
        sources = documents.union(source for c in batch for source in c['source_ids'])
        yield {
            'inventory': {**inventory, 'components': batch,
                          'sources': [s for s in inventory['sources'] if s['source_id'] in sources]},
            'results': [r for r in context['results'] if r['component_id'] in ids],
            'evidence_catalog': {**catalog, 'measured_facts': {
                key: facts for key, facts in catalog['measured_facts'].items() if key in ids}},
        }


def compact_context(phase, context):
    """Project metadata without changing the caller's measurements or references."""
    selected = deepcopy(context)
    if 'inventory' in selected:
        selected['inventory']['sources'] = [
            {key: source[key] for key in ('source_id', 'relative_path', 'format', 'size_bytes') if key in source}
            for source in selected['inventory'].get('sources', [])
        ]
    for key in ('results', 'metadata'):
        if key in selected:
            selected[key] = _results(selected[key])
    catalog = selected.pop('evidence_catalog', None)
    if phase == 'semantics' and catalog:
        # The model copies a few exact facts; it does not need two full profiles.
        facts = {}
        for component, values in catalog['measured_facts'].items():
            seen, facts[component] = set(), []
            for fact in values:
                signature = (fact['pointer'], json.dumps(fact['value'], sort_keys=True))
                if signature not in seen:
                    seen.add(signature)
                    facts[component].append(fact)
                if len(facts[component]) == 3:
                    break
        quotes, counts = [], {}
        for claim in catalog['documented_claims']:
            source = claim['source_id']
            if counts.get(source, 0) < 2:
                quotes.append({**claim, 'quote': claim['quote'][:240]})
                counts[source] = counts.get(source, 0) + 1
        selected['evidence_catalog'] = {'measured_facts': facts, 'documented_claims': quotes}
        for result in selected.get('results', []):
            result.pop('measurements', None)
    if 'deterministic_evaluation' in selected:
        evaluation = selected['deterministic_evaluation']
        checks = evaluation.get('checks', [])
        selected['deterministic_evaluation'] = {
            **{key: value for key, value in evaluation.items() if key != 'checks'},
            'check_count': len(checks),
            'passed_count': sum(check.get('passed') is True for check in checks),
            'checks': [check for check in checks if check.get('passed') is not True],
        }
    if 'inventory' in selected:
        selected['model_view'] = {
            'summary_only': True,
            'note': 'All inventory components are included. Omitted details are not evidence of absence. '
                    'Full measurements remain in local artifacts. Successful duplicate table exports, '
                    'file hashes/timestamps, artifacts, value frequencies, row samples, numeric parse '
                    'distributions, and per-frame statistics are omitted. Table summaries show at most '
                    '100 columns; document excerpts show at most 3 sections of 600 characters. '
                    'Semantic evidence offers at most 3 distinct facts per component and 2 short '
                    'quotes per document. Request available tools for more measurements.',
        }
    return selected


def wire_context(context):
    """Use short request-local IDs, including in Python paths; restore replies exactly."""
    encoded = json.dumps(context, ensure_ascii=False, separators=(',', ':'), allow_nan=False)
    prefix = 'd37ref_'
    while prefix in encoded:
        prefix = 'x' + prefix
    aliases = {identifier: f'{prefix}{index}'
               for index, identifier in enumerate(sorted(set(_IDENTIFIER.findall(encoded))))}
    encoded = _IDENTIFIER.sub(lambda match: aliases[match[0]], encoded)
    reverse = {alias: identifier for identifier, alias in aliases.items()}
    return json.loads(encoded), reverse


def restore_references(value, reverse):
    if not reverse:
        return value
    encoded = json.dumps(value, ensure_ascii=False)
    prefix = next(iter(reverse)).rsplit('_', 1)[0] + '_'
    pattern = re.compile(r'\b' + re.escape(prefix) + r'\d+\b')
    return json.loads(pattern.sub(lambda match: reverse.get(match[0], match[0]), encoded))
