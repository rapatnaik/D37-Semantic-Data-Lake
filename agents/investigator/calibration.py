"""Extract explicitly linked physical pixel sizes and preserve their provenance."""
import math
from pathlib import Path
import re
from xml.etree import ElementTree

from .io import fingerprint


_UNIT = {'µm': 1, 'um': 1, 'micron': 1, 'micrometer': 1, 'nm': .001,
         'mm': 1_000, 'cm': 10_000, 'm': 1_000_000, 'inch': 25_400, 'in': 25_400}
_SIZE = re.compile(r'(x|y|horizontal|vertical)\s*(?:calibration\s*)?[:=]\s*'
                   r'(\d+(?:\.\d+)?|\.\d+)\s*(µm|μm|um|nm|mm|cm|m|inch|in)\s*/\s*(?:px|pixel)\b', re.I)


def _size(value, unit):
    try:
        converted = float(value) * _UNIT[unit.lower().replace('μ', 'µ')]
        return converted if converted > 0 and math.isfinite(converted) else None
    except (KeyError, TypeError, ValueError, OverflowError):
        return None


def embedded_sizes(image, source_id, frame):
    """Read calibration tags; generic print/display DPI is not acquisition evidence."""
    tags = getattr(image, 'tag_v2', {})
    description = tags.get(270, '')
    if not isinstance(description, str):
        return
    source = {'kind': 'metadata', 'source_id': source_id, 'frame': frame + 1}
    if description.startswith('ImageJ='):
        unit = re.search(r'^unit=(.+)$', description, re.MULTILINE)
        for axis, tag, field in [('x', 282, 'XResolution'), ('y', 283, 'YResolution')]:
            resolution = tags.get(tag)
            # ImageJ explicitly supplies the physical unit for TIFF resolution tags.
            if not unit or resolution is None:
                continue
            try:
                density = float(resolution)
            except (TypeError, ValueError, OverflowError):
                continue
            value = _size(1 / density, unit[1].strip()) if density > 0 else None
            if value is not None:
                raw = (f'{resolution.numerator}/{resolution.denominator}'
                       if hasattr(resolution, 'numerator') else str(resolution))
                yield axis, {'value': value, 'source': {**source, 'fields': {
                    'ImageDescription': unit[0], field: raw, 'ResolutionUnit': tags.get(296)}}}
    if frame or len(description) > 2_000_000 or '<OME' not in description or '<!' in description:
        return
    try:
        root = ElementTree.fromstring(description)
    except ElementTree.ParseError:
        return
    pixels = root.findall('./{*}Image/{*}Pixels')
    if (root.tag.rsplit('}', 1)[-1] != 'OME' or len(pixels) != 1
        or any(pixels[0].get('Size' + axis) != str(length)
               for axis, length in [('X', image.width), ('Y', image.height)])):
        return
    # A single matching OME series can still refer to an external TIFF.
    if pixels[0].find('.//{*}UUID') is not None:
        return
    for axis in 'xy':
        field = 'PhysicalSize' + axis.upper()
        unit = pixels[0].get(field + 'Unit', 'µm')  # OME schema default.
        raw = pixels[0].get(field)
        value = _size(raw, unit)
        if value is not None:
            yield axis, {'value': value, 'source': {**source, 'fields': {
                'ImageDescription/OME/Image/Pixels/@' + field: raw,
                field + 'Unit': pixels[0].get(field + 'Unit'),
                'interpreted_unit': unit}}}


def documented_sizes(results, inventory):
    """Read explicit filename: X=… µm/px lines in extracted documentation."""
    sources = {s.source_id: s for s in inventory.sources}
    images = {s.relative_path: s.source_id for s in inventory.sources
              if s.format in {'png', 'jpeg', 'tiff'}}
    evidence = {}
    for result in results:
        if result['method'] != 'document.extract' or result['parameters'].get('max_pages') is not None:
            continue
        sid = result['inputs'][0]
        folder = Path(sources[sid].relative_path).parent
        for section in result['measurements'].get('sections', []):
            reference = section['reference']
            for number, line in enumerate(section['text'].split('\n'), 1):
                target, _, sizes = line.partition(':')
                target = target.strip().removeprefix('- ').strip('`')
                candidates = {images[p] for p in (target, (folder / target).as_posix()) if p in images}
                if len(candidates) != 1:
                    continue
                image_id = candidates.pop()
                location = f'line:{number}' if reference == 'line:1' else f'{reference}, line:{number}'
                parts = [_SIZE.fullmatch(part.strip()) for part in re.split('[,;]', sizes)]
                if not all(parts):
                    continue
                for part in parts:
                    axis, raw, unit = part.groups()
                    value = _size(raw, unit)
                    if value is None:
                        continue
                    axis = 'x' if axis.lower() in {'x', 'horizontal'} else 'y'
                    item = {'axis': axis, 'value': value, 'source': {
                        'kind': 'documentation', 'source_id': sid, 'reference': location, 'quote': line}}
                    evidence.setdefault(image_id, {})[fingerprint(item)] = item
    return {image_id: [items[key] for key in sorted(items)] for image_id, items in evidence.items()}


def calibration(candidates):
    result = {}
    for axis in 'xy':
        readings = [item for direction, item in candidates if direction == axis]
        values = [item['value'] for item in readings]
        status = ('unknown' if not values else 'known'
                  if math.isclose(min(values), max(values), rel_tol=1e-12) else 'conflict')
        result[axis] = {'unit': 'µm/px', 'status': status, 'readings': readings}
    return result
