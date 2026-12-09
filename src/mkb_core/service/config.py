from __future__ import annotations

import os
import secrets
import tempfile
from dataclasses import dataclass
from pathlib import Path

from mkb_core.service.paths import ServicePaths


@dataclass(frozen=True)
class ServiceConfig:
    paths: ServicePaths

    @classmethod
    def load(cls, root: Path | None = None) -> ServiceConfig:
        paths = ServicePaths.default() if root is None else ServicePaths.for_root(root)
        for directory in (
            paths.database.parent,
            paths.indexes,
            paths.models,
            paths.logs,
            paths.backups,
            paths.install_token.parent,
        ):
            directory.mkdir(parents=True, exist_ok=True)
        return cls(paths=paths)

    def ensure_install_token(self) -> str:
        token_path = self.paths.install_token
        if token_path.exists():
            return token_path.read_text(encoding="utf-8").strip()

        token = secrets.token_urlsafe(32)
        descriptor, temporary_name = tempfile.mkstemp(
            prefix=".install-token-",
            dir=token_path.parent,
            text=True,
        )
        temporary = Path(temporary_name)
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8", newline="") as stream:
                stream.write(token)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, token_path)
        finally:
            temporary.unlink(missing_ok=True)
        return token
