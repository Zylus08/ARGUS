"""Atomic JSON artifact writing within an explicit output directory."""
import json
import os
from pathlib import Path
import tempfile


def write_json(directory, filename, value):
    directory = Path(directory)
    if Path(filename).name != filename or filename in ('', '.', '..') or any(c in filename for c in '<>:"/\\|?*'):
        raise ValueError('filename must be a safe single path component')
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / filename
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=directory, prefix='.argus-', suffix='.tmp', delete=False) as stream:
            temporary = Path(stream.name)
            json.dump(value, stream, ensure_ascii=False, allow_nan=False, indent=2)
            stream.write('\n')
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, target)
    finally:
        if temporary is not None and temporary.exists():
            temporary.unlink()
    return target
