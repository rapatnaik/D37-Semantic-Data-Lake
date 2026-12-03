"""Read-only, bounded discovery; format labels are candidates, not profiles."""

from __future__ import annotations

from collections import defaultdict
import hashlib
import json
import os
import time
from pathlib import Path

from .contracts import ComponentRef, Inventory, SourceRef
from .io import sha256

_PREFIX_BYTES = 4096
_IMAGE_SUFFIXES = {'.png': 'png', '.jpg': 'jpeg', '.jpeg': 'jpeg', '.tif': 'tiff', '.tiff': 'tiff'}


def image_group(path):
    return path.parent


def _id(prefix: str, value: object) -> str:
    encoded = json.dumps(value, sort_keys=True, ensure_ascii=True).encode()
    return prefix + hashlib.sha256(encoded).hexdigest()


def _excluded(name: str) -> bool:
    lower = name.lower()
    return (
        lower.startswith('.')
        or lower in {'analysis', '__pycache__', 'node_modules', 'credentials', 'secrets', 'env', 'venv', 'cache', 'caches'}
        or any(word in lower for word in ('credential', 'secret', 'token', 'password'))
        or lower.startswith(('id_rsa', 'id_ed25519', 'id_ecdsa'))
        or Path(lower).suffix in {'.pem', '.key', '.p12', '.pfx', '.keystore'}
    )


def _identify(path: Path, prefix: bytes) -> tuple[str, str]:
    for signature, format_name in (
        (b'\x89PNG\r\n\x1a\n', 'png'), (b'\xff\xd8\xff', 'jpeg'),
        (b'II*\x00', 'tiff'), (b'MM\x00*', 'tiff'),
        (b'II+\x00', 'tiff'), (b'MM\x00+', 'tiff'),
    ):
        if prefix.startswith(signature):
            return format_name, 'images'
    if prefix.startswith(b'%PDF-'):
        return 'pdf', 'documents'
    suffix = path.suffix.lower()
    if prefix.startswith(b'PAR1') and suffix == '.parquet':
        return 'parquet', 'table'
    if prefix.startswith(b'PK\x03\x04') and len(prefix) > 4:
        import zipfile
        try:
            with zipfile.ZipFile(path) as archive:
                names = set(archive.namelist())
            if 'xl/workbook.xml' in names:
                return 'xlsx', 'table'
            if 'word/document.xml' in names:
                return 'docx', 'documents'
        except (OSError, zipfile.BadZipFile):
            pass
    # ZIP containers could be Excel/DOCX, but require a dedicated reader.
    if prefix.startswith(b'PK\x03\x04'):
        return 'zip', 'unknown'
    try:
        prefix.decode('utf-8-sig', errors='strict')
        text_like = b'\x00' not in prefix
    except UnicodeDecodeError:
        text_like = False
    suffix = path.suffix.lower()
    if text_like and suffix in {'.csv', '.tsv'}:
        return suffix[1:], 'table'
    if text_like and suffix in {'.txt', '.md'}:
        return suffix[1:], 'documents'
    if text_like and suffix in {'.json', '.jsonl'}:
        return suffix[1:], 'table'
    return 'unknown', 'unknown'


def discover(root: str | Path, *, deadline=None, image_sample_size=None, extracted_zips=None) -> Inventory:
    """Inventory a directory in relative-path order without following symlinks.

    Exclusions are filename-based, not a guarantee of secret-content detection.
    Use an explicitly selected data directory, not an arbitrary home directory.
    This starter is not a sandbox against concurrent filesystem replacement.
    """
    root = Path(root).resolve(strict=True)
    if not root.is_dir():
        raise NotADirectoryError(root)
    sources: list[SourceRef] = []
    components: list[ComponentRef] = []
    images = defaultdict(list)
    extracted_zips = extracted_zips or {}
    limitations = [
        'Format candidates use signatures and at most 4096 prefix bytes; contents are not profiled.',
        'CSV/TSV and text labels use UTF-8 prefixes and extensions; parsing is not validated.',
        'Discovery does not measure table records, image pixels, or document contents.',
        'Hidden entries, common credential names, caches, and all symlinks are excluded; secret contents are not detected.',
    ]

    def walk_error(error: OSError) -> None:
        # Do not leak absolute dataset roots through error messages.
        limitations.append('A directory could not be listed: ' + type(error).__name__)

    def hash_source(source):
        try:
            source.sha256 = sha256(root / source.relative_path, deadline=deadline)
        except OSError as error:
            limitations.append(f'Cannot fingerprint {source.relative_path}: {type(error).__name__}')

    def add_component(source, kind):
        sid = source.source_id
        components.append(ComponentRef(_id('component_', [sid, {}]), kind, [sid]))

    for directory, dirs, files in os.walk(root, followlinks=False, onerror=walk_error):
        parent = Path(directory)
        dirs[:] = sorted(name for name in dirs if not _excluded(name) and not (parent / name).is_symlink()
                         and not (parent / name / '.d37-replay').exists())
        for name in sorted(files):
            if deadline is not None and time.monotonic() >= deadline:
                raise TimeoutError('Discovery time budget exhausted')
            path = parent / name
            if _excluded(name) or path.is_symlink():
                continue
            relative = path.relative_to(root).as_posix()
            if any(char in relative for char in ('\\', ':', '\x00')):
                limitations.append(f'Unrepresentable source path skipped: {relative!r}')
                continue
            try:
                if not path.resolve(strict=True).is_relative_to(root) or not path.is_file():
                    limitations.append(f'Non-regular or outside-root input skipped: {relative}')
                    continue
                stat = path.stat()
            except OSError as error:
                limitations.append(f'Cannot stat {relative}: {type(error).__name__}')
                continue
            if relative in extracted_zips:
                sources.append(SourceRef(_id('source_', relative), relative, 'zip',
                                         stat.st_size, stat.st_mtime_ns, extracted_zips[relative]))
                continue
            format_name = _IMAGE_SUFFIXES.get(path.suffix.lower()) if image_sample_size is not None else None
            if format_name:
                kind = 'images'
            else:
                try:
                    with path.open('rb') as handle:
                        format_name, kind = _identify(path, handle.read(_PREFIX_BYTES))
                except OSError as error:
                    format_name, kind = 'unknown', 'unknown'
                    limitations.append(f'Cannot inspect {relative}: {type(error).__name__}')
            source_id = _id('source_', relative)
            source = SourceRef(source_id, relative, format_name, stat.st_size, stat.st_mtime_ns)
            sources.append(source)
            if kind == 'images' and image_sample_size is not None:
                images[image_group(Path(relative))].append(source)
                continue
            hash_source(source)
            add_component(source, kind)
            if kind == 'unknown':
                limitations.append(f'Unsupported input retained without analysis: {relative}')
    if images:
        limitations.append(f'Image groups use up to {image_sample_size} files ranked by a hash of their relative path. '
                           'Unsampled image filenames, sizes, and timestamps are inventoried without reading their contents.')
        for members in images.values():
            for index, source in enumerate(sorted(members, key=lambda source: source.source_id)):
                if index < image_sample_size:
                    hash_source(source)
                    add_component(source, 'images')
                else:
                    source.sampled_out = True
    sources.sort(key=lambda source: source.relative_path)
    order = {source.source_id: index for index, source in enumerate(sources)}
    components.sort(key=lambda component: order[component.source_ids[0]])
    return Inventory(sources, components, sorted(limitations))
