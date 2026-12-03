"""Cross-file evidence for the MedPix demo layout."""
from collections import Counter
from pathlib import Path

from .io import contained
from .tools import read_table


def medpix_evidence(root, inventory):
    split = 'splitted_dataset.extracted/splitted_dataset/'
    names = ['Case_topic.json', 'Descriptions.json', 'images_overview.csv', split + 'uid_list.json']
    names += [split + f'{prefix}_{part}.jsonl' for part in ('train', 'dev', 'test', 'train_1', 'train_2')
              for prefix in ('data', 'descriptions')]
    paths = {source.relative_path for source in inventory.sources}
    if not set(names) <= paths:
        return None
    tables = {name: read_table(contained(root, name, must_exist=True)).to_dict('records') for name in names}
    cases, descriptions = tables[names[0]], tables[names[1]]
    if not cases or not descriptions or not {'TAC', 'MRI', 'U_id'} <= cases[0].keys() or not {
            'U_id', 'image', 'Type', 'Location Category'} <= descriptions[0].keys():
        return None
    case_ids = {r['U_id'] for r in cases}
    labels = {}
    for r in descriptions:
        labels.setdefault((r['U_id'], r['image']), set()).add(r['Type'])
    images = {Path(p).stem for p in paths if p.startswith('images.extracted/images/') and p.endswith('.png')}
    rows = []

    def add(measure, value, evidence):
        rows.append([measure, value, evidence])

    add('Case IDs', f'{len(case_ids)} distinct in {len(cases)} case rows',
        'Case_topic.json · U_id')
    add('Case IDs in descriptions', f"{len({r['U_id'] for r in descriptions})} distinct across "
        f"{len(descriptions)} rows, {sum(r['U_id'] in case_ids for r in descriptions)} rows match a case",
        'Descriptions.json.U_id joined to Case_topic.json.U_id')
    for column in ('TAC', 'MRI'):
        counts = Counter(', '.join(sorted(labels.get((r['U_id'], image), []))) or 'unmatched'
                         for r in cases for image in r[column])
        add(column + ' image references', ', '.join(f'{n} labeled {label}' for label, n in sorted(counts.items())),
            f'Case_topic.json.{column} joined on case ID and image ID to Descriptions.json.Type')
    add('Image files', f"{sum(r['image'] in images for r in descriptions)} of {len(descriptions)} description "
        'rows match a PNG filename stem', 'Descriptions.json.image joined to images.extracted/images/*.png')
    overview = {(r['U_id'], r['ID_Image']) for r in tables['images_overview.csv']}
    for part in ('train', 'dev', 'test', 'train_1', 'train_2'):
        data = tables[split + f'data_{part}.jsonl']
        descriptions_part = tables[split + f'descriptions_{part}.jsonl']
        add(f'{part} · case join', f"{sum(r['U_id'] in case_ids for r in data)} of {len(data)} case rows match",
            f'data_{part}.jsonl.U_id joined to Case_topic.json.U_id')
        matched = sum((r['U_id'], r['image']) in overview for r in descriptions_part)
        add(f'{part} · image join', f'{matched} of {len(descriptions_part)} image rows match; '
            f'{len(descriptions_part) - matched} lack an overview match. All split rows contribute to the '
            'reported distributions. Filtering to overview matches could change the proportions.', f'descriptions_{part}.jsonl (U_id, image) '
            'joined to images_overview.csv (U_id, ID_Image)')
    compositions = {}
    for part in ('train', 'dev', 'test'):
        name = f'descriptions_{part}.jsonl'
        records = tables[split + name]
        for col in ('Type', 'Location Category'):
            counts = Counter(r[col] for r in records)
            compositions.setdefault(col, []).append({k: v / len(records) for k, v in counts.items()})
            add(f'{part} · {col}', ', '.join(f'{k} {v} ({v/len(records):.1%})' for k,v in sorted(counts.items())),
                f'{name} · {len(records)} image rows')
    for column, shares in compositions.items():
        ranges = {}
        for label in set().union(*shares):
            values = [share.get(label, 0) for share in shares]
            ranges[label] = max(values) - min(values)
        label = max(sorted(ranges), key=ranges.get)
        add(f'Observed split balance · {column}', f'Largest difference: {100*ranges[label]:.1f} percentage '
            f'points for {label}. ' + ('Exact equality is ruled out.' if ranges[label] else 'All shares match.'), 'Maximum minus minimum within-split share across train, dev, and test. '
            'Descriptive comparison only. The authors did not specify an acceptance threshold; approximate balance is ungraded.')
    splits = tables[names[3]]
    add('Split membership', f"{sum(v in case_ids for r in splits for v in r['values'])} of "
        f"{sum(len(r['values']) for r in splits)} list entries match case IDs (includes training subsets)",
        'uid_list.json values joined to Case_topic.json.U_id')
    for name in names:
        records = tables[name]
        # Count top-level cells, preserving empty arrays separately from missing scalars.
        counts = Counter({'null or absent': 0, 'blank strings': 0, 'empty lists': 0})
        for record in records:
            for col, value in record.items():
                if value is None or isinstance(value, float) and value != value:
                    counts['null or absent'] += 1
                elif isinstance(value, str) and not value.strip():
                    counts['blank strings'] += 1
                elif isinstance(value, list) and not value:
                    counts['empty lists'] += 1
                    counts['empty lists in ' + col] += 1
        add('Missingness · ' + Path(name).name, ', '.join(f'{k}: {v}' for k,v in sorted(counts.items()))
            or '0 null/absent, blank, or empty-list cells', 'Top-level cells. Values preserved without imputation.')
    return rows


def table_semantics(name, component_id, columns):
    """Describe fields from the measured MedPix schema and attribute each interpretation."""
    fields = {
        'U_id': 'Case identifier. Image rows belonging to the same case share this value.',
        'TAC': 'List of image IDs associated with this case. See the TAC-to-modality counts in MedPix evidence. An empty list contains zero references.',
        'MRI': 'List of MRI image IDs associated with this case. An empty list contains zero references.',
        'Case': 'Nested record containing case details.',
        'Topic': 'Nested record containing topic details.',
        'Type': 'Source modality label for the image.',
        'image': 'Image identifier used as the PNG filename stem.',
        'Description': 'Source description record for the image.',
        'Location': 'Source anatomical location label.',
        'Location Category': 'Source anatomical location category.',
        'ID_Image': 'Image identifier in the overview.',
        'Img_Large': 'Source URL for the large image.',
        'URL_Article_image': 'Source URL for the image article.',
        'key': 'Name of the dataset split.',
        'values': 'List of case IDs assigned to this split.',
    }
    descriptions = []
    for column, examples in columns.items():
        meaning = fields.get(column, 'Source field with undocumented meaning.')
        # Never include patient narratives in a citation.
        if column in {'Case', 'Topic', 'Description'}:
            evidence = f'{name}, field {column}; see the source record for its contents.'
        else:
            example = str(examples[0])[:80] if examples else '(no sampled value)'
            evidence = f'{name}, field {column}, observed example {example}.'
        descriptions.append(dict(column=column, meaning=meaning, evidence=evidence))
    return dict(component_id=component_id, hypotheses=[], documented_claims=[], measured_facts=[],
                column_descriptions=descriptions)
