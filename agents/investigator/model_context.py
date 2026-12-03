"""Small, explicitly partial model views; full evidence stays in local artifacts."""
from bisect import bisect_right
from copy import deepcopy
import json
from pathlib import Path
import re
from statistics import mean

from .discovery import image_group


_IDENTIFIER = re.compile(r'\b(?:source|component|result|evidence|artifact)_[0-9a-f]{64}\b')


def _measurements(value):
    selected = {key: value[key] for key in (
        'row_count', 'duplicate_row_count', 'candidate_keys', 'width', 'height',
        'channels', 'frame_count', 'mode', 'frame_coverage', 'file_count',
        'character_count', 'word_count', 'dimension_unit', 'extraction_coverage', 'changes', 'relationships', 'available_sheets',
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


def content_group(path, method, format_name):
    folder = (path if method == 'document.extract' and path.parent == Path('.')
              else image_group(path))
    return folder, method, format_name if method == 'document.extract' else ''


def _excerpt_windows(sections, limit=1000):
    """Sample disjoint character windows, retaining exact excerpt locations."""
    readable = [s for s in sections if s['text'].strip()]
    text = '\n'.join(s['text'] for s in readable)
    if not text:
        return []
    starts, ends = [], []
    offset = 0
    for section in readable:
        starts.append(offset)
        ends.append(offset + len(section['text']))
        offset = ends[-1] + 1
    length = len(text)
    third = length // 3
    if length <= limit:
        windows = [(0, length)]
    else:
        size = min(third, limit)
        middle = (length - size) // 2
        windows = [(0, size), (middle, middle + size), (length - size, length)]

    def location(index):
        section_index = bisect_right(starts, index) - 1
        reference = readable[section_index]['reference']
        line = text.count('\n', starts[section_index], index) + 1
        return f'line:{line}' if reference == 'line:1' else reference

    excerpts = []
    for start, end in windows:
        sample = text[start:end]
        if not sample.strip():
            continue
        left = start + len(sample) - len(sample.lstrip())
        right = start + len(sample.rstrip())
        # Character slices are zero-based within the saved extracted text.
        first, last = location(left), location(right - 1)
        excerpts.append({'reference': first if first == last else first + '–' + last,
                         'character_range': [left, right], 'text': text[left:right]})
    return excerpts


def _image_doc_clues(folder, paths, documents):
    # A nearby document must name the folder or a member file before it can
    # supply subject evidence. A few following lines allow headings with notes.
    names = {p.name for p in paths} | ({folder.name} if folder.name else set())
    mentions = re.compile(r'(?<![\w.])(?:' + '|'.join(map(re.escape, sorted(names))) + r')(?!\w)',
                          re.IGNORECASE)
    clues = []
    for path, measurement in documents:
        if path.parent != folder and path.parent not in folder.parents and folder not in path.parents:
            continue
        for section in measurement.get('sections', []):
            lines = section['text'].splitlines()
            for index, line in enumerate(lines):
                if not mentions.search(line):
                    continue
                selected = lines[index:index + 5]
                reference = section['reference']
                if reference == 'line:1':
                    reference = f'line:{index + 1}'
                    if len(selected) > 1:
                        reference += f'–{index + len(selected)}'
                clues.append({'path': str(path), 'reference': reference,
                              'quote': '\n'.join(selected)[:600]})
                if len(clues) == 6:
                    return clues
    return clues


def content_tasks(inventory, results):
    sources = {source['source_id']: source for source in inventory['sources']}
    primary = {}
    unmeasured = {}
    for result in sorted(results, key=lambda r: (
            bool({'max_pages', 'max_frames'} & r.get('parameters', {}).keys()), r.get('result_id', ''))):
        method = result.get('method')
        if method not in {'image.inspect', 'document.extract'}:
            continue
        for sid, measurement in zip(result['inputs'], result['measurements'].get('images', [result['measurements']])):
            profiles = primary if measurement else unmeasured
            profiles.setdefault(sid, (result, measurement))
    groups = {}
    documents = []
    omitted = {}
    for source in sources.values():
        if source.get('sampled_out'):
            path = Path(source['relative_path'])
            omitted.setdefault(image_group(path), []).append(path)
    for sid, (result, measurement) in {**unmeasured, **primary}.items():
        source = sources[sid]
        path = Path(source['relative_path'])
        method = result['method']
        if method == 'document.extract':
            documents.append((path, measurement))
        key = content_group(path, method, source['format'])
        groups.setdefault(key, []).append((path, result['component_id'], measurement, source['size_bytes']))
    documents.sort(key=lambda doc: doc[0])
    tasks = {}
    for (folder, method, format_name), members in sorted(groups.items()):
        members.sort(key=lambda member: member[0])
        examples, evidence = [], []
        contributors = set()
        is_document = method == 'document.extract'
        for path, _, measurement, _ in members:
            if len(examples) == 3:
                break
            excerpts = _excerpt_windows(measurement.get('sections', [])) if is_document else []
            if is_document and not excerpts:
                continue
            example = {'path': str(path), 'text_excerpts': excerpts}
            examples.append(example)
            contributors.add(str(path))
            if is_document:
                evidence.extend({'path': str(path), 'reference': excerpt['reference'],
                                 'quote': excerpt['text'], 'character_range': excerpt['character_range']}
                                for excerpt in excerpts)
            else:
                evidence.append({'path': str(path), 'reference': 'inventory path',
                                 'quote': str(path)})
                if description := measurement.get('description'):
                    evidence.append({'path': str(path), 'reference': description['field'],
                                     'quote': description['text']})
        paths = [member[0] for member in members]
        sample = {}
        if not is_document:
            evidence.extend(_image_doc_clues(folder, paths, documents))
            measured = [(m, size) for _, _, m, size in members if 'width' in m]
            channels = {}
            for measurement, _ in measured:
                count = str(measurement['channels'])
                channels[count] = channels.get(count, 0) + 1
            sample = {'image_sample': {
                'selection': 'lowest SHA-256 ranks of relative paths',
                'selected_paths': list(map(str, paths)),
                'files_measured': len(measured),
                'mean_file_size_bytes': mean(size for _, size in measured) if measured else None,
                'mean_width_px': mean(m['width'] for m, _ in measured) if measured else None,
                'mean_height_px': mean(m['height'] for m, _ in measured) if measured else None,
                'sample_channel_counts': channels}}
            paths = sorted([*paths, *omitted.get(folder, [])])
        tasks[members[0][1]] = {'kind': method, 'format': format_name, 'group': str(folder),
                                'files_in_group': len(paths), 'files_contributed': len(contributors),
                                'member_paths': list(map(str, paths)), 'examples': examples,
                                'evidence': evidence, **sample}
    return tasks


def content_profile(tasks, components):
    """Resolve model citation numbers into the exact clues saved with each summary."""
    profiles = []
    by_id = {component['component_id']: component for component in components}
    for cid, task in tasks.items():
        component = by_id[cid]
        hypotheses = component['hypotheses']
        citations = component.get('content_evidence', [])
        clues = task['evidence']
        if not clues:
            if hypotheses or citations:
                raise ValueError('A group without readable evidence cannot have a model summary.')
            summary = 'No readable text was extracted. The subject is unknown.'
        else:
            if len(hypotheses) != 1 or not hypotheses[0].strip() or not citations:
                raise ValueError(f"Expected one cited group summary for {task['group']}")
            if len(set(citations)) != len(citations) or any(i < 1 or i > len(clues) for i in citations):
                raise ValueError(f"Invalid group evidence citation for {task['group']}")
            summary = hypotheses[0]
        profiles.append({**task, 'component_id': cid, 'summary': summary,
                         'citations': [clues[i - 1] for i in citations]})
    return profiles


def semantic_batches(context):
    """Bound the number of interpretations requested in one model completion."""
    inventory = context['inventory']
    tasks = content_tasks(inventory, context['results'])
    components = [c for c in inventory['components'] if c.get('kind') not in {'images', 'documents'}]
    batch_size = 8
    batches = [components[start:start + batch_size] for start in range(0, len(components), batch_size)]
    # Each group summary has its own numbered evidence and citation requirement.
    batches.extend([c] for c in inventory['components'] if c['component_id'] in tasks)
    catalog = context['evidence_catalog']
    # A data dictionary may describe components outside its own batch.
    documents = {claim['source_id'] for claim in catalog['documented_claims']}
    for batch in batches:
        ids = {c['component_id'] for c in batch}
        sources = documents.union(source for c in batch for source in c['source_ids'])
        yield {
            'inventory': {**inventory, 'components': batch,
                          'sources': [s for s in inventory['sources'] if s['source_id'] in sources]},
            'content_tasks': {cid: task for cid, task in tasks.items() if cid in ids},
            'results': [r for r in context['results'] if r['component_id'] in ids],
            'evidence_catalog': {**catalog, 'measured_facts': {
                key: facts for key, facts in catalog['measured_facts'].items() if key in ids}},
        }


def column_tasks(results):
    tasks = {}
    for result in sorted(results, key=lambda r: r['method'] != 'table.inspect'):
        if result['method'] not in {'table.inspect', 'table.write'}:
            continue
        columns = tasks.setdefault(result['component_id'], {})
        for name, profile in result['measurements'].get('columns', {}).items():
            columns.setdefault(name, [
                str(item['value'] if isinstance(item, dict) else item)[:160]
                for item in profile.get('top_values', [])[:3]
            ])
    return tasks


def compact_context(phase, context):
    """Project metadata without changing the caller's measurements or references."""
    selected = deepcopy(context)
    if phase in {'investigate', 'critique'} and 'inventory' in selected:
        inventory = selected['inventory']
        result_key = 'results' if phase == 'investigate' else 'metadata'
        tasks = content_tasks(inventory, selected.get(result_key, []))
        groups = [task for task in tasks.values()
                  if task['kind'] == 'image.inspect' and task['files_in_group'] > len(task['examples'])]
        if groups:
            omitted = {path for task in groups for path in task['member_paths']}
            omitted.difference_update(example['path'] for task in groups for example in task['examples'])
            source_ids = {source['source_id'] for source in inventory['sources']
                          if source['relative_path'] in omitted}
            component_ids = {c['component_id'] for c in inventory['components']
                             if set(c['source_ids']) <= source_ids}
            inventory['sources'] = [s for s in inventory['sources'] if s['source_id'] not in source_ids]
            inventory['components'] = [c for c in inventory['components'] if c['component_id'] not in component_ids]
            selected[result_key] = [r for r in selected[result_key] if r['component_id'] not in component_ids]
            if 'semantics' in selected:
                selected['semantics']['components'] = [c for c in selected['semantics']['components']
                                                       if c['component_id'] not in component_ids]
            selected['sampled_image_groups'] = [
                {'path': task['group'], 'files_in_group': task['files_in_group'],
                 'shown': [example['path'] for example in task['examples']]} for task in groups]
    if 'inventory' in selected:
        selected['inventory']['sources'] = [
            {key: source[key] for key in ('source_id', 'relative_path', 'format', 'size_bytes') if key in source}
            for source in selected['inventory'].get('sources', []) if not source.get('sampled_out')
        ]
    for key in ('results', 'metadata'):
        if key in selected:
            selected[key] = _results(selected[key])
    if phase == 'semantics':
        for task in selected.get('content_tasks', {}).values():
            task.pop('member_paths')
            task.pop('examples')
            task.pop('image_sample', None)
            task['evidence'] = {str(i): clue for i, clue in enumerate(task['evidence'], 1)}
        selected['column_tasks'] = column_tasks(context.get('results', []))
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
    if 'deterministic_evaluation' in selected and 'report_markdown' not in selected:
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
            'note': 'Large image groups may show representative files. Omitted details are not evidence of absence. '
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
