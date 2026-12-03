"""Render a dataset guide from the saved inventory and primary measurements."""
from collections import defaultdict
from pathlib import Path
import os
import re
from urllib.parse import quote

from .io import read_json


def row(*cells):
    return '| ' + ' | '.join(str(c).replace('|', r'\|').replace('\n', ' ') for c in cells) + ' |'


def size(n):
    if n < 1000:
        return f'{n} B'
    if n < 1_000_000:
        return f'{n / 1000:.2f} kB'
    return f'{n / 1_000_000:.2f} MB'


def span(values, fmt=str):
    lo, hi = min(values), max(values)
    return fmt(lo) if lo == hi else f'{fmt(lo)}–{fmt(hi)}'


def dataset(path):
    if path.parent.name in {'original', 'cleaned'}:
        name = path.stem.lower().removesuffix('_cleaned').removesuffix('_dataset')
        if name in {'cardiovascular', 'cardiovascular_disease'}:
            name = 'cardiovascular_disease'
        return str(path.parent.parent / name)
    return path.parts[0] if len(path.parts) > 1 else path.stem


def title(key):
    return key.replace('_', ' ').title() if key != 'ventricular data' else 'Ventricular Imaging'


def table_section(metadata, meanings, tables, dictionary, analysis):
    lines = metadata
    versions = set()
    columns = defaultdict(set)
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
        if not meaning:
            words = re.sub(r'(?<=[a-z])(?=[A-Z])', ' ', name).replace('_', ' ').strip()
            meaning = ('Likely a patient identifier, based on the column name.' if words == 'patient id'
                       else f'The header reads “{words}”. Its definition is undocumented.')
        label = f'`{name}`'
        if present != versions:
            label += ' (' + ', '.join(sorted(present)) + ' only)'
        lines.append(row(label, meaning, entry.get('values_units', '—')))


def file_section(metadata, meanings, files, semantic):
    lines = metadata
    groups = defaultdict(list)
    for path, source, measurement in files:
        kind = path.parent.name if path.parent != Path('.') else ''
        extension = path.suffix.lower()
        if 'width' in measurement or (kind == 'ROIvalues' and extension == '.txt'):
            label = kind or 'Images'
        else:
            label = path.name
        groups[label, extension].append((path, source, measurement))
    lines.extend([row('Contents', 'File type', 'Count', 'File size', 'Measured detail'), row(*(['---'] * 5))])
    descriptions = []
    docs = {p.name: '\n'.join(s['text'] for s in m.get('sections', [])) for p, _, m in files}
    readme_name = 'sankarankutty_readme_20210921.txt'
    readme = docs.get(readme_name, '')
    for (label, ext), entries in groups.items():
        first, _, m = entries[0]
        measurements = [e[2] for e in entries]
        detail = 'Inventory only'
        description = ''
        if 'width' in m:
            detail = (f"Width {span([v['width'] for v in measurements])} px, "
                      f"height {span([v['height'] for v in measurements])} px")
            if all(v.get('channels') == v.get('frame_count') == 1 for v in measurements):
                detail += ', single channel and frame'
            if label == 'Masks' and 'manually segmented non-myocyte regions' in readme:
                description = 'Binary masks mark manually outlined regions outside heart muscle cells.'
            elif semantic.get(entries[0][1]['source_id']) and len(entries) == 1:
                description = semantic[entries[0][1]['source_id']]
            else:
                description = f'These images are grouped by their shared location ({label}). Their subject is undocumented.'
        elif label == 'ROIvalues' and '4 pairs of coordinate define the ROI' in readme:
            detail = 'Four coordinate pairs per file' if all(len(docs[p.name].split()) == 8 for p, _, _ in entries) else 'Coordinate files'
            description = 'Each row gives an x coordinate followed by a y coordinate. Four points outline the region selected for analysis.'
        elif first.name == 'orientationStack.txt' and 'angle needed for rotation' in readme:
            detail = f'{max(0, len(docs[first.name].strip().splitlines()) - 1)} data rows'
            description = 'Each row pairs an image identifier (filename) with the rotation (angle) used to align the tissue for analysis.'
        elif first.name == readme_name and 'Etiology-Specific Remodeling' in readme:
            description = 'The study readme explains how left ventricular tissue was imaged, how regions were selected, and how fibrosis and electrical conduction were studied.'
        elif first.name == 'fibrosisAnalysis.m' and 'MATLAB file to analyze fibrosis and generate meshes' in readme:
            description = 'The readme identifies this as the MATLAB script for analyzing fibrosis and generating meshes. The investigator inventoried the script without executing it.'
        if detail == 'Inventory only' and 'word_count' in m:
            detail = f"{m['word_count']:,} words"
        if not description:
            description = semantic.get(entries[0][1]['source_id'], '')
            if not description:
                excerpt = ' '.join(docs[first.name].split())[:160]
                description = f'Opening text: “{excerpt}”' if excerpt else 'Purpose undocumented.'
        count = len(entries)
        file_type = {'.m': 'MATLAB', '.tif': 'TIFF'}.get(ext, ext.lstrip('.').upper() or 'Unknown')
        display = {'ROIvalues': 'Region-of-interest coordinates', 'orientationStack.txt': 'Image orientations',
                   'fibrosisAnalysis.m': 'Analysis script', readme_name: 'Study readme'}.get(label, label)
        lines.append(row(display, file_type, count, span([s['size_bytes'] for _, s, _ in entries], size), detail))
        descriptions.append(f'**{display}** — {description}')
    lines = meanings
    if readme:
        source = next(p for p, _, _ in files if p.name == readme_name)
        lines.extend([f'Material descriptions follow the [study readme](../{quote(str(source))}).', ''])
    lines.extend('- ' + d for d in descriptions)


def write_report(analysis, manifest, checks, critique):
    analysis = Path(analysis)
    inventory = read_json(analysis / 'inventory.json')
    primary = {}
    for result in manifest.get('results', []):
        if result['method'] in {'table.inspect', 'image.inspect', 'document.extract'}:
            measurements = result['measurements']
            profiles = measurements.get('images', [measurements])
            primary.update(zip(result['inputs'], profiles))
    semantic = {}
    for component in inventory.get('components', []):
        path = analysis / 'semantics' / (component['component_id'] + '.json')
        if path.is_file():
            claims = read_json(path).get('hypotheses', [])
            if claims:
                for sid in component['source_ids']:
                    semantic[sid] = 'Possible interpretation: ' + claims[0]
    groups = defaultdict(list)
    for source in inventory['sources']:
        path = Path(source['relative_path'])
        groups[dataset(path)].append((path, source, primary.get(source['source_id'], {})))
    lines = ['# Dataset investigation', '', f"Run status: **{manifest['status']}**."]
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
            table_section(lines, meanings, tables, dictionary_path, analysis)
        if files:
            if tables:
                lines.extend(['', '#### Other files', ''])
                meanings.append('')
            file_section(lines, meanings, files, semantic)
        lines.extend(['', '### Semantic representation', '', *meanings])
    lines.extend(['', '## Analysis notes', ''])
    for check in checks.get('checks', []):
        if not check['passed']:
            lines.append(f"- {check['check']}: {check.get('detail', 'Check failed.')}")
    lines.extend('- ' + error for error in manifest.get('errors', []))
    if checks.get('passed') is True:
        lines.append('All saved validation checks passed.')
    paths = {source['source_id']: source['relative_path'] for source in inventory['sources']}
    unsupported = [r for r in manifest.get('results', []) if r['status'] == 'unsupported']
    if unsupported:
        lines.extend(['', '### Unsupported inputs', ''])
        for result in unsupported:
            names = ', '.join(f'`{paths.get(sid, sid)}`' for sid in result['inputs'])
            reason = ' '.join(result.get('limitations', [])) or 'The investigator could not analyze this input.'
            lines.append(f'- {names} — {reason}')
    lines.extend(['', 'See the [run manifest](manifest.json) for file-level results and limitations.'])
    if checks:
        lines.append('See the [validation results](evaluation/checks.json) for checks performed.')
    if critique:
        lines.extend(['', '## Independent review', '',
                      "*What a second model said about d37-agent's analysis.*", '',
                      critique['judgment'], ''])
        lines.extend('- ' + concern for concern in critique.get('concerns', []))
        lines.extend(['', 'See the [saved review](evaluation/critique.json).'])
    (analysis / 'report.md').write_text('\n'.join(lines) + '\n', encoding='utf-8')
