"""Freeze study declarations and archive the exact sources they were declared with."""

import errno
import hashlib
import json
import os
from pathlib import Path
import tempfile

from core.local_state import file_lock


def digest(path):
    checksum = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            checksum.update(chunk)
    return checksum.hexdigest()


def source_hashes(root, names):
    return {name: digest(root / name) for name in names}


def _publish_once(path, content):
    """Publish complete bytes without replacing any file another run already wrote."""
    path.parent.mkdir(parents=True, exist_ok=True)
    stream = tempfile.NamedTemporaryFile(dir=path.parent, delete=False)
    temporary = Path(stream.name)
    try:
        with stream:
            stream.write(content)
        try:
            if os.name == "nt":
                temporary.rename(path)  # Windows rename fails if the target exists.
            else:
                os.link(temporary, path)
        except FileExistsError:
            pass
        except OSError as error:
            if error.errno not in (errno.ENOTSUP, errno.EPERM, errno.ENOSYS):
                raise
            # POSIX volumes without hard links still support atomic replacement.
            with file_lock(path.parent / ".freeze.lock") as acquired:
                if not acquired:
                    raise BlockingIOError(f"Concurrent study archive write: {path}") from error
                if not path.exists():
                    temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def _archive_sources(root, folder, current):
    for name, expected in current.items():
        target = folder / name
        if not target.exists():
            data = (root / name).read_bytes()
            if hashlib.sha256(data).hexdigest() != expected:
                raise ValueError(f"Study source changed while archiving: {name}")
            _publish_once(target, data)
        if digest(target) != expected:
            raise ValueError(f"Frozen source archive changed: {name}")


def freeze(
    path, value, *, source_root=None, mismatch="Frozen experiment changed; use a new version"
):
    """Compare the whole declaration and preserve the original manifest on resume."""
    encoded = json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False)
    current = json.loads(encoded)
    if not path.exists():
        # Match the existing write_json format, including platform newline handling.
        _publish_once(path, encoded.replace("\n", os.linesep).encode("utf-8"))
    recorded = json.loads(path.read_text(encoding="utf-8"))
    if recorded != current:
        raise ValueError(mismatch)
    if source_root is not None and current.get("code_sha256"):
        _archive_sources(source_root, path.parent / "source", current["code_sha256"])
    return current
