import hashlib
import mimetypes
from pathlib import Path

from mkb_core.domain.errors import ErrorCode, MkbError
from mkb_core.domain.models import SourceDocument

_BLOCK_SIZE = 1024 * 1024
_MEDIA_TYPE_OVERRIDES = {
    ".md": "text/markdown",
}


def fingerprint_file(path: Path) -> SourceDocument:
    try:
        resolved = path.resolve(strict=True)
        stat = resolved.stat()
        digest = hashlib.sha256()
        with resolved.open("rb") as source:
            while block := source.read(_BLOCK_SIZE):
                digest.update(block)
    except OSError as error:
        raise MkbError(ErrorCode.SOURCE_UNREADABLE, f"Cannot read source: {path}") from error

    content_hash = digest.hexdigest()
    media_type = _MEDIA_TYPE_OVERRIDES.get(resolved.suffix.lower())
    if media_type is None:
        media_type = mimetypes.guess_type(resolved.name)[0] or "application/octet-stream"

    return SourceDocument(
        id=content_hash,
        path=resolved,
        content_hash=content_hash,
        size_bytes=stat.st_size,
        modified_ns=stat.st_mtime_ns,
        media_type=media_type,
    )
