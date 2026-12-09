from pathlib import Path

from mkb_core.service.config import ServiceConfig
from mkb_core.service.paths import ServicePaths


def test_service_paths_are_scoped_under_explicit_root(tmp_path: Path) -> None:
    paths = ServicePaths.for_root(tmp_path / "MKB 数据")

    assert paths.root == (tmp_path / "MKB 数据").resolve()
    assert paths.database == paths.root / "database" / "mkb.db"
    assert paths.indexes == paths.root / "indexes"
    assert paths.models == paths.root / "models"
    assert paths.logs == paths.root / "logs"
    assert paths.backups == paths.root / "backups"
    assert paths.install_token == paths.root / "private" / "install-token"


def test_install_token_is_created_once_without_personal_data(tmp_path: Path) -> None:
    config = ServiceConfig.load(tmp_path)

    first = config.ensure_install_token()
    second = ServiceConfig.load(tmp_path).ensure_install_token()

    assert first == second
    assert len(first) >= 43
    assert str(tmp_path).casefold() not in first.casefold()
    assert config.paths.install_token.read_text(encoding="utf-8") == first


def test_load_creates_required_runtime_directories(tmp_path: Path) -> None:
    paths = ServiceConfig.load(tmp_path).paths

    assert paths.database.parent.is_dir()
    assert paths.indexes.is_dir()
    assert paths.models.is_dir()
    assert paths.logs.is_dir()
    assert paths.backups.is_dir()
    assert paths.install_token.parent.is_dir()
