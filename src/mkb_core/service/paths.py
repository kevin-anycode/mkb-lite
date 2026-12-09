from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from platformdirs import user_data_path


@dataclass(frozen=True)
class ServicePaths:
    root: Path
    database: Path
    indexes: Path
    models: Path
    logs: Path
    backups: Path
    install_token: Path

    @classmethod
    def for_root(cls, root: Path) -> ServicePaths:
        resolved = root.resolve()
        return cls(
            root=resolved,
            database=resolved / "database" / "mkb.db",
            indexes=resolved / "indexes",
            models=resolved / "models",
            logs=resolved / "logs",
            backups=resolved / "backups",
            install_token=resolved / "private" / "install-token",
        )

    @classmethod
    def default(cls) -> ServicePaths:
        return cls.for_root(Path(user_data_path("MKB", "MKB")))
