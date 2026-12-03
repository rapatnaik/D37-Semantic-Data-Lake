"""Render a dataset guide from the saved inventory and primary measurements."""
from collections import defaultdict
from pathlib import Path
import os
import re
from urllib.parse import quote

from .io import read_json
from .model_context import content_tasks


def row(*cells):
    return '| ' + ' | '.join(str(c).replace('|', r'\|').replace('\n', ' ') for c in cells) + ' |'


def size(n):
    if n < 1000:
        return f'{n} B'
    if n < 1_000_000:
        return f'{n / 1000:.2f} kB'
    return f'{n / 1_000_000:.2f} MB'


def dataset(path):
    if path.parent.name in {'original', 'cleaned'}:
        name = path.stem.lower().removesuffix('_cleaned').removesuffix('_dataset')
        if name in {'cardiovascular', 'cardiovascular_disease'}:
            name = 'cardiovascular_disease'
        return str(path.parent.parent / name)
    return path.parts[0] if len(path.parts) > 1 else path.stem


def title(key):
    return key.replace('_', ' ').title() if key != 'ventricular data' else 'Ventricular Imaging'


def table_section(metadata, meanings, tables, dictionary, analysis, interpretations):
    lines = metadata
    versions = set()
    columns = defaultdict(set)
    inferred = {}
    metrics = defaultdict(list)
    headers = []
    for path, source, measurement in tables:
        version = path.parent.name if path.parent.name in {'original', 'cleaned'} else path.name
        versions.add(version)
        headers.append(version.title() if version in {'original', 'cleaned'} else version)
        metrics['File type'].append(source['format'].upper())
        metrics['Records (rows)'].append(f"{measurement['row_count']:,}")
        metrics['Columns'].append(len(measurement['columns']))
        metrics['File size'].append(size(source['size_bytes']))
        metrics['Duplicate rows'].append(measurement.get('duplicate_row_count', 'Unknown'))
        for entry in interpretations.get(source['source_id'], []):
            inferred.setdefault(entry['column'], entry)
        for name in measurement['columns']:
            columns[name].add(version)
    if len(headers) <= 3:
        lines.extend([row('Measure', *headers), row(*(['---'] * (1 + len(headers))))])
        lines.extend(row(key, *values) for key, values in metrics.items())
    else:
        lines.extend([row('File', *metrics), row(*(['---'] * (1 + len(metrics))))])
        lines.extend(row(*values) for values in zip(headers, *metrics.values()))
    lines = meanings
    definitions = {}
    if dictionary and dictionary.is_file():
        definitions = {d['column']: d for d in read_json(dictionary)}
        link = quote(os.path.relpath(dictionary, analysis))
        lines.extend([f'Column definitions and value codes come from the [dataset dictionary]({link}).', ''])
    lines.extend([row('Column', 'What it means', 'Units or values'), row('---', '---', '---')])
    for name, present in columns.items():
        entry = definitions.get(name, {})
        meaning = entry.get('meaning')
        if not meaning and name in inferred:
            interpretation = inferred[name]
            meaning = f"Inferred: {interpretation['meaning']} Evidence: {interpretation['evidence']}"
        if not meaning:
            words = re.sub(r'(?<=[a-z])(?=[A-Z])', ' ', name).replace('_', ' ').strip()
            meaning = ('Likely a patient identifier, based on the column name.' if words == 'patient id'
                       else f'The header reads “{words}”. Its definition is undocumented.')
        label = f'`{name}`'
        if present != versions:
            label += ' (' + ', '.join(sorted(present)) + ' only)'
        lines.append(row(label, meaning, entry.get('values_units', '—')))


def source_link(path, label=None):
    return f'[{label or path}](../{quote(str(path))})'


def calibration_detail(measurement, paths):
    lines = []
    for axis, label in [('x', 'Horizontal'), ('y', 'Vertical')]:
        data = measurement.get('calibration', {}).get(axis, {'status': 'unknown', 'readings': []})
        readings = []
        for reading in data['readings']:
            source = reading['source']
            link = source_link(paths[source['source_id']])
            if source['kind'] == 'metadata':
                fields = ', '.join(f'`{key}={value}`' for key, value in source['fields'].items() if value is not None)
                clue = f"{link}, frame {source['frame']}, {fields}"
            else:
                clue = f"{link}, {source['reference']}, “{source['quote']}”"
            readings.append(f"{reading['value']:.15g} {data['unit']} ({clue})")
        detail = ' / '.join(readings) if readings else 'Unknown'
        if data['status'] == 'conflict':
            detail = '**Conflict** — ' + detail
        lines.append(f'{label} {detail}')
    if measurement.get('calibration_frames_checked', measurement['frame_count']) < measurement['frame_count']:
        lines.append(f"Calibration metadata checked in {measurement['calibration_frames_checked']} of "
                     f"{measurement['frame_count']} frames")
    return '<br>'.join(lines)


def extraction_detail(measurement):
    detail = f"{measurement['word_count']:,} words, {measurement['character_count']:,} characters"
    coverage = measurement.get('extraction_coverage')
    if coverage is None:
        return detail
    references = coverage['readable_references']
    readable, total = len(references), coverage['total']
    if not readable:
        detail += '. No readable text extracted'
    detail += f". {readable} of {total} {coverage['unit']} yielded text"
    if coverage['unit'] == 'pages' and references:
        label = 'page' if readable == 1 else 'pages'
        detail += f' ({label} ' + ', '.join(ref.removeprefix('page:') for ref in references) + ')'
    if coverage['attempted'] < total:
        detail += f" with {coverage['attempted']} attempted"
    return detail


def image_sample_detail(group):
    sample = group['image_sample']
    total = group['files_in_group']
    selected = len(sample['selected_paths'])
    measured = sample['files_measured']
    detail = f'{measured:,} measured from {selected:,} selected of {total:,} files'
    if selected < total:
        detail += f" by {sample['selection']}"
    if measured:
        channels = ', '.join(f'{count} channels in {files:,} file(s)'
                             for count, files in sorted(sample['sample_channel_counts'].items(), key=lambda row: int(row[0])))
        detail += (f". Sample averages {sample['mean_file_size_bytes']:,.1f} B, "
                   f"width {sample['mean_width_px']:,.1f} px, height {sample['mean_height_px']:,.1f} px. "
                   f"Observed {channels}.")
    return detail


def file_section(metadata, meanings, files, groups, paths, semantic):
    metadata.extend([row('File', 'File type', 'File size', 'Measured detail'), row(*(['---'] * 4))])
    file_paths = {str(path) for path, _, _ in files}
    groups = [g for g in groups if g['member_paths'] and g['member_paths'][0] in file_paths]
    for group in groups:
        if 'image_sample' in group:
            name = group['group'] if group['group'] != '.' else 'Root'
            metadata.append(row(f'{name} (image group)', '—', '—', image_sample_detail(group)))
    for path, source, measurement in files:
        if source.get('sampled_out'):
            continue
        detail = 'Inventory only'
        if 'width' in measurement:
            dtypes = ', '.join(sorted({frame['dtype'] for frame in measurement['frames']})) or 'Unknown'
            detail = (f"Width {measurement['width']:,} px, height {measurement['height']:,} px, "
                      f"{measurement['channels']} channel(s), {measurement['frame_count']} frame(s), "
                      f"pixel dtype {dtypes}.<br>{calibration_detail(measurement, paths)}")
        elif 'word_count' in measurement:
            detail = extraction_detail(measurement)
        elif source['format'] in {'pdf', 'docx', 'txt', 'md'}:
            detail = 'No extraction results available'
        file_type = measurement.get('file_format') or ('MATLAB' if path.suffix.lower() == '.m' else source['format'].upper())
        metadata.append(row(source_link(path, path.name), file_type, size(source['size_bytes']), detail))
    summaries = [group for group in groups if 'summary' in group]
    for group in summaries:
        name = group['group'] if group['group'] != '.' else 'Root'
        content_type = (f" ({group['format'].upper()} documents)" if group['format'] else ' (images)')
        meanings.append(f"- **{name}{content_type}** — {group['summary']} "
                        f"({group['files_contributed']} of {group['files_in_group']} files supplied examples.)")
        if group['format']:
            for example in group['examples']:
                locations = ', '.join(excerpt['reference'] for excerpt in example['text_excerpts'])
                meanings.append(f"  - Excerpts from {source_link(example['path'])} ({locations})")
        for clue in group['citations']:
            excerpt = ' '.join(clue['quote'].split())
            meanings.append(f"  - {source_link(clue['path'])}, {clue['reference']} — “{excerpt}”")
    if not summaries:
        meanings.extend(f"- **{path.name}** — {semantic[source['source_id']]}"
                        for path, source, _ in files if source['source_id'] in semantic)


def write_report(analysis, manifest, checks, critique):
    analysis = Path(analysis)
    inventory = read_json(analysis / 'inventory.json')
    primary = {}
    for result in manifest.get('results', []):
        if result['method'] in {'table.inspect', 'image.inspect', 'document.extract'}:
            measurements = result['measurements']
            profiles = measurements.get('images', [measurements])
            for sid, profile in zip(result['inputs'], profiles):
                if profile:
                    primary.setdefault(sid, profile)
    content = analysis / 'content.json'
    summaries = (read_json(content) if content.is_file()
                 else list(content_tasks(inventory, manifest.get('results', [])).values()))
    paths = {source['source_id']: source['relative_path'] for source in inventory['sources']}
    semantic = {}
    interpretations = {}
    for component in inventory.get('components', []):
        path = analysis / 'semantics' / (component['component_id'] + '.json')
        if path.is_file():
            saved = read_json(path)
            for sid in component['source_ids']:
                interpretations[sid] = saved.get('column_descriptions', [])
            claims = saved.get('hypotheses', [])
            if claims:
                for sid in component['source_ids']:
                    semantic[sid] = 'Possible interpretation: ' + claims[0]
    groups = defaultdict(list)
    for source in inventory['sources']:
        path = Path(source['relative_path'])
        key = ('images' if path.parent == Path('.') and source['format'] in {'png', 'jpeg', 'tiff'}
               else dataset(path))
        groups[key].append((path, source, primary.get(source['source_id'], {})))
    lines = ['# Dataset investigation', '', f"Run status: **{manifest['status']}**."]
    if manifest.get('medpix_evidence'):
        transformations = [r for r in manifest.get('results', []) if r['method'] in {
            'table.transform', 'generated.python.cleaning'}]
        lines.extend(['', '## MedPix evidence', '',
                      'The README gives balance as a design goal. The observed split balance rows below test that claim against all image records. Each percentage uses image rows in that split as its denominator.', '',
                      f"Recorded table transformations and generated cleaning steps: {len(transformations)}. "
                      "The missingness counts describe source values before export. A source [] contains zero entries. It is preserved as an empty collection. The files do not establish whether an unlisted scan was never acquired or simply omitted.", '',
                      row('Measure', 'Observed result', 'Source or method'), row('---', '---', '---')])
        lines.extend(row(*entry) for entry in manifest['medpix_evidence'])
    root = Path(manifest.get('dataset_root', analysis.parent))
    for key, entries in sorted(groups.items()):
        lines.extend(['', '## ' + title(key), '', '### Metadata', ''])
        tables = sorted((e for e in entries if 'columns' in e[2]), key=lambda e: e[0].parent.name != 'original')
        files = [e for e in entries if 'columns' not in e[2]]
        meanings = []
        if tables:
            dictionary = {'heart_disease': 'heart_disease_metadata.json',
                          'cardiovascular_disease': 'cardiovascular_disease_dataset_metadata.json'}.get(key)
            repo = Path(__file__).resolve().parents[2]
            dictionary_path = None
            if dictionary and root.resolve() == repo / 'datasets':
                dictionary_path = repo / 'data_dictionaries' / dictionary
            table_section(lines, meanings, tables, dictionary_path, analysis, interpretations)
        if files:
            if tables:
                lines.extend(['', '#### Other files', ''])
                meanings.append('')
            file_section(lines, meanings, files, summaries, paths, semantic)
        lines.extend(['', '### Semantic representation', '', *meanings])
    lines.extend(['', '## Analysis notes', ''])
    for check in checks.get('checks', []):
        if not check['passed']:
            lines.append(f"- {check['check']}: {check.get('detail', 'Check failed.')}")
    lines.extend('- ' + error for error in manifest.get('errors', []))
    if checks.get('passed') is True:
        lines.append('All saved validation checks passed. [Named checks and outcomes](evaluation/checks.json)')
    unsupported = [r for r in manifest.get('results', []) if r['status'] == 'unsupported']
    if unsupported:
        lines.extend(['', '### Unsupported inputs', ''])
        for result in unsupported:
            names = ', '.join(f'`{paths.get(sid, sid)}`' for sid in result['inputs'])
            reason = ' '.join(result.get('limitations', [])) or 'The investigator could not analyze this input.'
            lines.append(f'- {names} — {reason}')
    lines.extend(['', 'See the [run manifest](manifest.json) for file-level results and limitations.'])
    if content.is_file() and summaries:
        lines.append('See the [saved group profiles](content.json) for exact excerpts and citations.')
    if checks:
        lines.append('See the [validation results](evaluation/checks.json) for checks performed.')
    if critique:
        lines.extend(['', '## Independent review', '',
                      "*What a second model said about d37-agent's analysis.*", '',
                      critique['judgment'], ''])
        lines.extend('- ' + concern for concern in critique.get('concerns', []))
        lines.extend(['', 'See the [saved review](evaluation/critique.json).'])
    (analysis / 'report.md').write_text('\n'.join(lines) + '\n', encoding='utf-8')
