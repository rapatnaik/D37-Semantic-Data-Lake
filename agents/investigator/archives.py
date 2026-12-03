"""Unpack dataset ZIPs before inventorying their contents."""

import os
from pathlib import Path, PurePosixPath
import stat
import tempfile
import time
import zipfile

from .discovery import _excluded
from .io import sha256

_MARKER = '.d37-archive-sha256'
_CHUNK_SIZE = 1024 * 1024


def _unpack(archive_path, destination, digest, deadline):
    if destination.exists() or destination.is_symlink():
        marker = destination / _MARKER
        if (not destination.is_symlink() and not marker.is_symlink()
                and marker.is_file() and marker.read_text(encoding='ascii').strip() == digest):
            return
        raise ValueError(f'{destination.name} already exists or was extracted from a different ZIP')

    with tempfile.TemporaryDirectory(dir=destination.parent, prefix='.d37-unpack-') as temporary:
        staging = Path(temporary)
        with zipfile.ZipFile(archive_path) as archive:
            for entry in archive.infolist():
                if time.monotonic() >= deadline:
                    raise TimeoutError('ZIP extraction time budget exhausted')
                name = PurePosixPath(entry.filename)
                mode = stat.S_IFMT(entry.external_attr >> 16)
                if (not name.parts or name.is_absolute() or '..' in name.parts
                        or any(char in entry.orig_filename for char in ('\\', ':', '\x00'))
                        or name.parts[0].casefold() == _MARKER
                        or mode not in (0, stat.S_IFREG, stat.S_IFDIR)):
                    raise ValueError(f'Unsafe ZIP entry {entry.filename!r}')
                output = staging.joinpath(*name.parts)
                if entry.is_dir():
                    output.mkdir(parents=True, exist_ok=True)
                    continue
                output.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(entry) as source, output.open('xb') as target:
                    while chunk := source.read(_CHUNK_SIZE):
                        if time.monotonic() >= deadline:
                            raise TimeoutError('ZIP extraction time budget exhausted')
                        target.write(chunk)
        (staging / _MARKER).write_text(digest + '\n', encoding='ascii')
        staging.rename(destination)


def unpack_dataset_zips(root, *, deadline):
    """Return hashes of successfully unpacked ZIPs for the source inventory."""
    extracted = {}
    for directory, dirs, files in os.walk(root, followlinks=False):
        parent = Path(directory)
        dirs[:] = sorted(name for name in dirs if not _excluded(name)
                         and not (parent / name).is_symlink()
                         and not (parent / name / '.d37-replay').exists()
                         and not (parent / name / _MARKER).is_file())
        for name in sorted(files):
            path = parent / name
            if path.suffix.lower() != '.zip' or _excluded(name) or path.is_symlink() or not path.is_file():
                continue
            relative = path.relative_to(root).as_posix()
            try:
                digest = sha256(path, deadline=deadline)
                _unpack(path, path.with_suffix('.extracted'), digest, deadline)
            except (OSError, RuntimeError, ValueError, zipfile.BadZipFile) as error:
                raise ValueError(f'Cannot extract ZIP {relative}: {error}') from error
            extracted[relative] = digest
    return extracted
