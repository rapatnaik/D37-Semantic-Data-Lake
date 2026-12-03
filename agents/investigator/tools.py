"""Explicit composable measurements and conservative transformations.

These are trusted library operations. Generated Python is handled exclusively
by execution.py and is never evaluated here.
"""
from dataclasses import dataclass, field
import json
from pathlib import Path

from .calibration import calibration, embedded_sizes
from .contracts import ArtifactRef, Coverage, ToolResult
from .io import contained, fingerprint, save_json, sha256

VERSION = '2'
TOOLS = frozenset({'table.inspect', 'table.sample', 'table.plot', 'table.write',
                   'table.transform', 'table.relationships', 'image.inspect',
                   'image.preview', 'image.summary', 'document.extract'})
PARAMETERS = {
    'table.inspect': {'sheet'}, 'table.write': {'sheet'},
    'table.sample': {'sheet', 'rows', 'seed'}, 'table.plot': {'sheet', 'column', 'bins'},
    'table.transform': {'sheet', 'operations'},
    'table.relationships': {'sheet', 'target_component_id', 'target_sheet'},
    'image.inspect': {'max_frames'}, 'image.preview': {'max_frames'},
    'image.summary': {'max_frames'}, 'document.extract': {'max_pages'},
}


@dataclass
class ExecutionContext:
    dataset_root: Path
    output_root: Path
    evidence: dict = field(default_factory=dict)
    max_file_bytes: int = 256 * 1024 * 1024
    max_pixels: int = 20_000_000


def _plain(value):
    """Convert scalar measurements to finite JSON, preserving nested records."""
    import numpy as np
    import pandas as pd
    if isinstance(value, dict):
        return {str(k): _plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(v) for v in value]
    if value is None or value is pd.NA or value is pd.NaT or (isinstance(value, float) and not np.isfinite(value)):
        return None
    if isinstance(value, np.ndarray):
        return _plain(value.tolist())
    if isinstance(value, np.generic):
        return _plain(value.item())
    if isinstance(value, (str, int, float, bool)):
        return value
    return str(value)


def read_table(path, parameters=None):
    import pandas as pd
    parameters = parameters or {}
    extension = path.suffix.lower()
    if extension in {'.csv', '.tsv'}:
        import csv
        with path.open(encoding='utf-8-sig', newline='') as handle:
            reader = csv.reader(handle, delimiter='\t' if extension == '.tsv' else ',', strict=True)
            header = next(reader, [])
            if any(row and len(row) != len(header) for row in reader):
                raise ValueError('Inconsistent CSV/TSV field count; no rows were dropped or truncated')
        if len(header) != len(set(header)) or any(not c for c in header):
            raise ValueError('Duplicate or empty column names must be resolved explicitly')
        # Preserve CSV lexical values, including leading zeros, literal NA, and
        # blank strings. Profiling counts blanks without rewriting the values.
        return pd.read_csv(path, sep='\t' if extension == '.tsv' else ',', encoding='utf-8-sig',
                           keep_default_na=False, dtype='string', low_memory=False, skip_blank_lines=False)
    if extension == '.parquet':
        import pyarrow.parquet as pq
        # Physical columns may contain meaningful identifiers encoded as a
        # pandas index. Keep them as fields instead of silently dropping them.
        return pq.read_table(path).to_pandas(ignore_metadata=True)
    if extension == '.xlsx':
        return pd.read_excel(path, sheet_name=parameters.get('sheet', 0),
                             keep_default_na=False, na_values=[''])
    if extension in {'.json', '.jsonl'}:
        text = path.read_text(encoding='utf-8-sig')
        records = ([json.loads(line) for line in text.splitlines() if line.strip()]
                   if extension == '.jsonl' else json.loads(text))
        if isinstance(records, dict) and records and all(isinstance(v, list) for v in records.values()):
            records = [{'key': key, 'values': values} for key, values in records.items()]
        if not isinstance(records, list) or not all(isinstance(row, dict) for row in records):
            raise ValueError('Expected a list of record objects')
        return pd.DataFrame(records, dtype=object)
    raise NotImplementedError('Unsupported table format: ' + extension)


def parquet_matches(frame, path, json_columns=()):
    import pyarrow.parquet as pq
    table = pq.read_table(path)
    if table.column_names != list(frame.columns):
        return False
    rows = table.to_pylist()
    for row in rows:
        for column in json_columns:
            row[column] = json.loads(row[column])
    return _plain(frame.to_dict('records')) == _plain(rows)


def profile_table(frame):
    import pandas as pd
    columns = {}
    if not frame.columns.is_unique or any(not isinstance(c, str) for c in frame.columns):
        raise ValueError('Column names must be unique strings')
    for name in frame.columns:
        series = frame[name]
        counts = series.astype('string').value_counts(dropna=True).head(20)
        missing = series.isna() | series.astype('string').eq('').fillna(False)
        entry = {'dtype': str(series.dtype), 'null_count': int(missing.sum()),
                 'unique_count': int(series.astype('string').nunique()),
                 'top_values': [{'value': str(k), 'count': int(v)} for k, v in counts.items()]}
        if pd.api.types.is_numeric_dtype(series):
            entry['distribution'] = _plain(series.describe().to_dict())
            entry['distribution'].update(min=_plain(series.min()), max=_plain(series.max()))
        else:
            try:
                numeric = pd.to_numeric(series[~missing], errors='raise')
                if len(numeric):
                    entry['numeric_parse_distribution'] = _plain(numeric.describe().to_dict())
                    entry['numeric_parse_distribution'].update(min=_plain(numeric.min()), max=_plain(numeric.max()))
            except (ValueError, TypeError):
                pass
        columns[name] = entry
    comparable = frame.astype('string')
    return {'row_count': len(frame), 'columns': columns,
            'duplicate_row_count': int(comparable.duplicated().sum()),
            'candidate_keys': [c for c in frame if len(frame) > 0
                               and not frame[c].isna().any() and not comparable[c].eq('').any()
                               and comparable[c].is_unique]}


def transform_table(frame, operations, evidence):
    """Validate every operation before publishing any changed values."""
    import pandas as pd
    original = frame
    frame = frame.copy()
    changes = []
    if not isinstance(operations, list):
        raise ValueError('operations must be a list')
    for operation in operations:
        if not isinstance(operation, dict):
            raise ValueError('Every transformation must be an operation object')
        expected = ({'operation', 'column', 'values', 'evidence_id'} if operation.get('operation') == 'replace_missing'
                    else {'operation', 'column', 'dtype'})
        if set(operation) != expected:
            raise ValueError('Invalid transformation fields; replacements require evidence_id')
        column = operation['column']
        before = frame[column].copy()
        kind = operation['operation']
        if kind == 'replace_missing':
            reference = evidence.get(operation.get('evidence_id', ''))
            if not reference or reference.get('kind') != 'documented_missing_codes':
                raise ValueError('Missing-code replacement requires explicit documentation evidence')
            if reference.get('column') != column or reference.get('values') != operation.get('values'):
                raise ValueError('Operation does not match documented evidence')
            mask = before.isin(operation['values'])
            if pd.api.types.is_string_dtype(before):
                mask |= before.isin([str(value) for value in operation['values']])
            frame.loc[mask, column] = pd.NA
        elif kind == 'convert_type':
            dtype = operation['dtype']
            if dtype not in {'int64', 'Int64', 'float64', 'string', 'boolean'}:
                raise ValueError('Unsupported conversion dtype')
            converted = before.astype(dtype)
            if dtype in {'int64', 'Int64', 'float64'}:
                pd.to_numeric(before, errors='raise')
                # Pandas vector comparisons can coerce large integers to float
                # and conceal precision loss. Python scalar equality avoids it.
                if any(_plain(left) != _plain(right) for left, right in zip(before.tolist(), converted.tolist())
                       if not isinstance(left, str)):
                    raise ValueError('Conversion would lose values')
                # Numeric spelling can encode identifiers; preserve significant formatting.
                if pd.api.types.is_string_dtype(before) and any(
                    str(x) != str(y) for x, y in zip(before.dropna(), converted[before.notna()])):
                    raise ValueError('Conversion changes string representation; recommend it instead')
            elif dtype == 'boolean' and not before.dropna().isin([True, False]).all():
                raise ValueError('Boolean conversion would reinterpret values')
            frame[column] = converted
        else:
            raise ValueError('Unsupported transformation; record it as a recommendation')
        changed = ~((before == frame[column]).fillna(False) | (before.isna() & frame[column].isna()))
        changes.append({'operation': operation, 'changed_count': int(changed.sum()),
                        'before_dtype': str(before.dtype), 'after_dtype': str(frame[column].dtype)})
    assert len(frame) == len(original)
    return frame, changes


def run_tool(name, *, component, sources, parameters, context):
    """Measure selected sources and return a validated result, including failures."""
    component.validate()
    if name not in TOOLS:
        raise ValueError('Unknown tool: ' + name)
    if not isinstance(parameters, dict):
        raise ValueError('parameters must be an object')
    if not sources or {s.source_id for s in sources} != set(component.source_ids):
        raise ValueError('Tool sources must match component sources')
    parameters = dict(parameters)
    recipe = [name, component.to_dict(), [s.sha256 for s in sources], parameters, VERSION]
    if name.startswith('image.'):
        recipe.append(context.evidence)
    result_id = 'result_' + fingerprint(recipe)
    result = ToolResult(result_id, component.component_id, 'complete',
                        [s.source_id for s in sources], name, parameters,
                        Coverage('none', 'files', 0, len(sources), 'not yet examined'), {})
    output = Path(context.output_root)
    def artifact(relative, media):
        path = contained(output, relative)
        path.parent.mkdir(parents=True, exist_ok=True)
        result.artifacts.append(ArtifactRef(result_id + '_' + str(len(result.artifacts)), relative, media))
        return path
    try:
        if set(parameters) - PARAMETERS[name]:
            raise ValueError('Unknown tool parameters: ' + ', '.join(sorted(set(parameters) - PARAMETERS[name])))
        if 'sheet' in parameters and type(parameters['sheet']) not in {str, int}:
            raise ValueError('sheet must be a name or integer index')
        paths = []
        for source in sources:
            path = contained(context.dataset_root, source.relative_path, must_exist=True)
            if not path.is_file() or path.stat().st_size > context.max_file_bytes:
                raise ValueError('Input exceeds file size bound or is not regular')
            if source.sha256 is None or sha256(path) != source.sha256:
                raise ValueError('Source fingerprint changed or unavailable')
            paths.append(path)
        path = paths[0]
        if name.startswith('table.'):
            frame = read_table(path, parameters)
            result.coverage = Coverage('full', 'rows', len(frame), len(frame), 'all records')
            if name == 'table.sample':
                count = parameters.get('rows', 100)
                seed = parameters.get('seed', 0)
                if type(count) is not int or count < 0 or count > 10000 or type(seed) is not int:
                    raise ValueError('Invalid sample bound or seed')
                sample = frame.sample(n=min(count, len(frame)), random_state=seed).sort_index()
                result.coverage = Coverage('sample', 'rows', len(sample), len(frame), 'seeded random rows', seed)
                result.measurements = {'records': _plain(sample.to_dict('records'))}
            elif name == 'table.relationships':
                relationships = []
                for other_source, other_path in zip(sources[1:], paths[1:]):
                    other = read_table(other_path, {'sheet': parameters.get('target_sheet', 0)})
                    for column in set(frame.columns) & set(other.columns):
                        left, right = set(frame[column].dropna().astype(str)), set(other[column].dropna().astype(str))
                        relationships.append({'column': column, 'target_source': other_source.source_id,
                                              'non_null_values': len(left), 'matching_values': len(left & right),
                                              'candidate_foreign_key': bool(left) and left <= right
                                              and other[column].is_unique})
                result.measurements = {'relationships': relationships}
            elif name == 'table.plot':
                import matplotlib
                matplotlib.use('Agg')
                import matplotlib.pyplot as plt
                import pandas as pd
                column = parameters['column']
                if type(parameters.get('bins', 20)) is not int or not 1 <= parameters.get('bins', 20) <= 100:
                    raise ValueError('Histogram bins must be between 1 and 100')
                figure, axis = plt.subplots()
                try:
                    values = pd.to_numeric(frame[column].replace('', pd.NA), errors='raise').dropna().astype(float)
                    values.plot.hist(ax=axis, bins=parameters.get('bins', 20))
                    axis.set_title(column)
                    figure.savefig(artifact('plots/' + result_id + '.png', 'image/png'))
                finally:
                    plt.close(figure)
                result.measurements = {'column': column, 'plot': 'histogram'}
            else:
                if name == 'table.transform':
                    frame, changes = transform_table(frame, parameters.get('operations', []), context.evidence)
                    result.measurements['changes'] = changes
                if name in {'table.transform', 'table.write'}:
                    normalized = artifact('cleaned/' + result_id + '.parquet', 'application/vnd.apache.parquet')
                    export = frame.copy(deep=False)
                    json_columns = []
                    for column in frame:
                        keys = {frozenset(value) for value in frame[column] if isinstance(value, dict)}
                        if len(keys) > 1:
                            # Arrow structs fill absent keys with null. JSON retains the exact keys.
                            export[column] = frame[column].map(lambda value: json.dumps(_plain(value), ensure_ascii=False))
                            json_columns.append(column)
                    if json_columns:
                        result.measurements['json_encoded_columns'] = json_columns
                    export.to_parquet(normalized, index=False)
                    if not parquet_matches(frame, normalized, json_columns):
                        raise ValueError('Normalized output would change logical values')
                result.measurements.update(profile_table(frame))
                if path.suffix.lower() == '.xlsx':
                    import pandas as pd
                    from openpyxl import load_workbook
                    with pd.ExcelFile(path) as book:
                        result.measurements['available_sheets'] = book.sheet_names
                    workbook = load_workbook(path, read_only=True, data_only=False)
                    try:
                        selection = parameters.get('sheet', 0)
                        sheet = workbook[selection] if isinstance(selection, str) else workbook.worksheets[selection]
                        formula_count = sum(cell.data_type == 'f' for row in sheet.iter_rows() for cell in row)
                    finally:
                        workbook.close()
                    result.measurements['formula_cell_count'] = formula_count
                    if formula_count:
                        result.status = 'partial'
                        result.limitations.append('Excel formulas are represented by cached values, which may be missing; formulas and formatting are not preserved in normalized derivatives.')
                    if 'sheet' not in parameters and len(result.measurements['available_sheets']) > 1:
                        result.status = 'partial'
                        result.limitations.append('Only the first sheet was measured; select other sheets explicitly.')
        elif name.startswith('image.'):
            from PIL import Image
            import numpy as np
            if sources[0].format not in {'png', 'jpeg', 'tiff'} and path.suffix.lower() not in {'.png', '.jpg', '.jpeg', '.tif', '.tiff'}:
                raise NotImplementedError('No native microscopy decoding')
            images = []
            total_frames = examined = 0
            for current, source in zip(paths, sources):
                with Image.open(current) as image:
                    frames = getattr(image, 'n_frames', 1)
                    total_frames += frames
                    info = {'width': image.width, 'height': image.height, 'channels': len(image.getbands()),
                            'mode': image.mode, 'file_format': image.format, 'dimension_unit': 'px', 'frame_count': frames, 'frames': []}
                    candidates = [(item['axis'], {'value': item['value'], 'source': item['source']})
                                  for item in context.evidence.get(source.source_id, [])]
                    seen_tags = set()
                    description = getattr(image, 'tag_v2', {}).get(270)
                    if isinstance(description, str) and description.strip() and '<OME' not in description:
                        info['description'] = {'field': 'ImageDescription', 'text': description[:1000]}
                    max_frames = parameters.get('max_frames', 32)
                    if type(max_frames) is not int or not 1 <= max_frames <= 128:
                        raise ValueError('max_frames must be between 1 and 128')
                    for index in range(min(frames, max_frames)):
                        image.seek(index)
                        for axis, item in embedded_sizes(image, source.source_id, index):
                            signature = (axis, fingerprint(item['source']['fields']))
                            if signature not in seen_tags:
                                candidates.append((axis, item))
                                seen_tags.add(signature)
                        if image.width * image.height > context.max_pixels:
                            result.limitations.append('Pixel bound exceeded; dimensions only.')
                            continue
                        array = np.asarray(image)
                        info['frames'].append({'index': index, 'dtype': str(array.dtype),
                            'min': _plain(np.min(array)), 'max': _plain(np.max(array)),
                            'mean': _plain(float(np.mean(array))),
                            'quantiles': _plain(np.quantile(array, [0, .25, .5, .75, 1]).tolist())})
                        examined += 1
                    if frames > max_frames:
                        result.limitations.append('Frame limit reached; remaining frames unmeasured.')
                    if name == 'image.preview':
                        image.seek(0)
                        if image.width * image.height > context.max_pixels:
                            raise ValueError('Preview exceeds pixel bound')
                        preview = image.copy()
                        preview.thumbnail((512, 512))
                        preview.convert('RGB').save(artifact('plots/' + result_id + '_' + str(len(images)) + '.png', 'image/png'))
                    info['calibration'] = calibration(candidates)
                    info['calibration_frames_checked'] = min(frames, max_frames)
                    images.append(info)
            result.measurements = images[0] if len(images) == 1 else {'images': images, 'file_count': len(images)}
            result.measurements['frame_coverage'] = {'examined': examined, 'total': total_frames}
            result.coverage = Coverage('full' if examined == total_frames else 'sample', 'files',
                                      len(paths), len(paths), 'selected files; frame coverage reported separately')
            if result.limitations:
                result.status = 'partial'
        else:
            sections = []
            total = None
            suffix = ('.' + sources[0].format if sources[0].format in {'txt', 'md', 'pdf', 'docx'}
                      else path.suffix.lower())
            if suffix in {'.txt', '.md'}:
                text = path.read_text(encoding='utf-8-sig')
                sections = [{'reference': 'line:1', 'text': text}]
            elif suffix == '.pdf':
                from pypdf import PdfReader
                reader = PdfReader(path)
                limit = parameters.get('max_pages', 200)
                if type(limit) is not int or not 1 <= limit <= 1000:
                    raise ValueError('Invalid page limit')
                total = len(reader.pages)
                for index in range(min(total, limit)):
                    reference = f'page:{index + 1}'
                    try:
                        page_text = reader.pages[index].extract_text() or ''
                    except Exception as error:
                        result.limitations.append(f'{reference} extraction failed ({type(error).__name__}).')
                        page_text = ''
                    sections.append({'reference': reference, 'text': page_text})
                if len(reader.pages) > limit:
                    result.limitations.append('Page limit reached.')
                if any(not section['text'].strip() for section in sections):
                    result.limitations.append('Some pages contain no extractable text; OCR is not supported.')
                result.limitations.append('PDF reading order and layout may differ from visual content.')
            elif suffix == '.docx':
                from docx import Document
                doc = Document(path)
                sections = [{'reference': f'paragraph:{i + 1}', 'text': p.text}
                            for i, p in enumerate(doc.paragraphs)]
                for i, table in enumerate(doc.tables):
                    sections.append({'reference': f'table:{i + 1}', 'text': '\n'.join(
                        '\t'.join(cell.text for cell in row.cells) for row in table.rows)})
                omitted = bool(doc.element.xpath('.//w:drawing')) or any(
                    p.text.strip() for section in doc.sections
                    for area in (section.header, section.footer) for p in area.paragraphs)
                if omitted:
                    result.limitations.append('DOCX drawings, headers or footers were omitted.')
            else:
                raise NotImplementedError('Unsupported document format')
            readable = [section for section in sections if section['text'].strip()]
            text = '\n'.join(section['text'] for section in readable)
            total = len(sections) if total is None else total
            result.measurements = {'sections': sections, 'character_count': len(text), 'word_count': len(text.split()),
                'extraction_coverage': {'unit': 'pages' if suffix == '.pdf' else 'sections',
                    'attempted': len(sections), 'total': total,
                    'readable_references': [section['reference'] for section in readable]}}
            if not readable:
                result.limitations.append('No readable text was extracted.')
            result.parameters['derivative'] = 'extracted_text'
            artifact('results/' + result_id + '.txt', 'text/plain').write_text(text, encoding='utf-8')
            result.coverage = Coverage('full', 'files', 1, 1, 'text extraction from selected file')
            if suffix == '.pdf':
                mode = 'none' if not readable else 'full' if len(readable) == total else 'sample'
                result.coverage = Coverage(mode, 'pages', len(readable), total, 'pages yielding readable text; no OCR')
            elif not readable:
                result.coverage = Coverage('none', 'files', 0, 1, 'no readable text')
            if result.limitations:
                result.status = 'partial'
        result.measurements = _plain(result.measurements)
        save_json(artifact('results/' + result_id + '.json', 'application/json'), result.measurements)
    except Exception as error:
        for item in result.artifacts:
            contained(output, item.relative_path).unlink(missing_ok=True)
        result.artifacts = []
        result.measurements = {}
        result.status = 'unsupported' if isinstance(error, (NotImplementedError, ImportError)) else 'failed'
        result.limitations.append(f'{type(error).__name__}: {error}')
        result.coverage = Coverage('none', 'files', 0, len(sources), 'operation did not complete')
    result.validate()
    return result
