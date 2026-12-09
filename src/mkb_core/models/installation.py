from __future__ import annotations

import hashlib
import json
import logging
import shutil
import sys
import tarfile
import threading
import zipfile
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from typing import Literal, cast

from pydantic import BaseModel, ConfigDict

from mkb_core.models.catalog import (
    CatalogComponent,
    CatalogFile,
    ExperienceProfile,
    ModelCatalog,
)
from mkb_core.models.downloader import DownloadError, DownloadPaused, ResumableDownloader
from mkb_core.service.database import ApplicationDatabase

InstallationStatus = Literal[
    "NOT_INSTALLED",
    "PENDING",
    "DOWNLOADING",
    "PAUSED",
    "VERIFYING",
    "ACTIVATING",
    "READY",
    "FAILED",
    "CANCELLED",
]

_DISK_SAFETY_BYTES = 2 * 1024**3

_LOGGER = logging.getLogger(__name__)


class _Unset:
    pass


_UNSET = _Unset()


class InstalledModel(BaseModel):
    """随应用安装的一个模型，给用户展示用（name=模型名，role=用途）。"""

    model_config = ConfigDict(frozen=True)

    id: str
    name: str
    role: str


class InstallationState(BaseModel):
    model_config = ConfigDict(frozen=True)

    status: InstallationStatus
    profile: ExperienceProfile | None
    bytes_downloaded: int
    bytes_total: int
    component_label: str | None
    error_code: str | None
    error_message: str | None
    ai_available: bool
    # 当前体验档里的模型清单（带模型名），用户据此知道内嵌的是什么模型。
    models: tuple[InstalledModel, ...] = ()


class InstallationService:
    def __init__(
        self,
        database: ApplicationDatabase,
        models_root: Path,
        catalog: ModelCatalog,
        downloader: ResumableDownloader,
        *,
        disk_free: Callable[[], int],
        on_activate: Callable[[dict[str, Path]], None] | None = None,
        on_remove: Callable[[], None] | None = None,
    ) -> None:
        self._database = database
        self._models_root = models_root
        self._catalog = catalog
        self._downloader = downloader
        self._disk_free = disk_free
        self._on_activate = on_activate or (lambda _: None)
        self._on_remove = on_remove or (lambda: None)
        self._lock = threading.RLock()
        self._worker: threading.Thread | None = None
        self._pause_requested = threading.Event()
        interrupted = self.status()
        if interrupted.status in {
            "PENDING",
            "DOWNLOADING",
            "VERIFYING",
            "ACTIVATING",
        } and interrupted.profile is not None:
            self.start(interrupted.profile)

    def status(self) -> InstallationState:
        with self._lock:
            row = self._database.execute(
                "SELECT * FROM model_installation WHERE singleton_id = 1"
            ).fetchone()
        assert row is not None  # 迁移 003 保证 singleton 行恒存在
        profile = None if row["profile"] is None else ExperienceProfile(str(row["profile"]))
        return InstallationState(
            status=cast(InstallationStatus, str(row["status"])),
            profile=profile,
            bytes_downloaded=int(row["bytes_downloaded"]),
            bytes_total=int(row["bytes_total"]),
            component_label=None
            if row["component_label"] is None
            else str(row["component_label"]),
            error_code=None if row["error_code"] is None else str(row["error_code"]),
            error_message=None if row["error_message"] is None else str(row["error_message"]),
            ai_available=bool(row["ai_available"]),
            models=self._profile_models(profile),
        )

    def _profile_models(self, profile: ExperienceProfile | None) -> tuple[InstalledModel, ...]:
        """当前体验档里的模型清单；档位未知时回退到内置目录里可用的档。"""
        candidates = [
            item
            for item in self._catalog.profiles
            if item.available and item.component_ids
        ]
        if profile is not None:
            chosen = next((item for item in candidates if item.profile is profile), None)
        else:
            chosen = next(
                (item for item in candidates if "local-generation" in item.component_ids),
                None,
            )
        if chosen is None:
            return ()
        platform = "macos" if sys.platform == "darwin" else "windows"
        seen: set[str] = set()
        models: list[InstalledModel] = []
        for component in self._catalog.components:
            if component.id in seen or component.id not in chosen.component_ids:
                continue
            if component.platform not in ("all", platform):
                continue
            seen.add(component.id)
            if component.display_name is None:
                continue  # 运行组件不是模型，不在清单里
            models.append(
                InstalledModel(id=component.id, name=component.display_name, role=component.label)
            )
        return tuple(models)

    def start(self, profile: ExperienceProfile) -> InstallationState:
        selected = self._catalog.profile(profile)
        if not selected.available:
            self._set_state(
                status="FAILED",
                profile=profile,
                error_code="PROFILE_UNAVAILABLE",
                error_message="当前版本暂未提供这个体验模式。",
            )
            return self.status()
        if self._disk_free() < selected.install_bytes + _DISK_SAFETY_BYTES:
            self._set_state(
                status="FAILED",
                profile=profile,
                error_code="DISK_SPACE_LOW",
                error_message="磁盘空间不足，请清理空间后重试。",
            )
            return self.status()
        with self._lock:
            if self._worker is not None and self._worker.is_alive():
                return self.status()
            self._pause_requested.clear()
            components = self._components_for(profile)
            total = sum(file.size_bytes for item in components for file in item.files)
            self._set_state(
                status="PENDING",
                profile=profile,
                bytes_downloaded=0,
                bytes_total=total,
                component_label=None,
                error_code=None,
                error_message=None,
            )
            self._worker = threading.Thread(
                target=self._install,
                args=(profile, components),
                name="mkb-model-installer",
                daemon=True,
            )
            self._worker.start()
        return self.status()

    def install_from_bundle(self, bundle_packages_root: Path) -> InstallationState:
        """Import pre-extracted packages shipped inside the installer.

        Runs entirely offline: verifies loose-file hashes against the catalog,
        copies each component under ``packages/<id>/<version>`` and activates
        through the same path as a downloaded installation.

        READY 状态下若内置包版本与已激活版本不一致（随应用升级更换模型），
        也会重新导入并热激活新版本。
        """
        with self._lock:
            current = self.status()
            if current.status == "READY" and self._active_matches_catalog():
                return current
            if current.status == "READY":
                _LOGGER.info(
                    "Bundled model versions changed; re-importing to upgrade active models"
                )
        profile = ExperienceProfile.BALANCED
        components = self._components_for(profile)
        total_bytes = sum(
            file.size_bytes for component in components for file in component.files
        )
        if self._disk_free() < total_bytes + _BUNDLE_MIN_FREE_BYTES:
            self._set_state(
                status="FAILED",
                error_code="INSUFFICIENT_DISK",
                error_message="磁盘空间不足，无法启用内置本地 AI。",
                ai_available=(self._models_root / "active.json").is_file(),
            )
            return self.status()
        packages: dict[str, Path] = {}
        try:
            for component in components:
                source = bundle_packages_root / component.id / component.version
                if not source.is_dir():
                    raise FileNotFoundError(
                        f"bundled component missing: {component.id}/{component.version}"
                    )
                self._set_state(
                    status="ACTIVATING",
                    profile=profile,
                    bytes_total=total_bytes,
                    component_label=component.label,
                )
                packages[component.id] = self._stage_bundled(component, source)
            self._set_state(
                status="ACTIVATING",
                profile=profile,
                bytes_downloaded=total_bytes,
                component_label=None,
            )
            self._on_activate(packages)
            self._write_active({component.id: component.version for component in components})
            self._set_state(
                status="READY",
                profile=profile,
                bytes_downloaded=total_bytes,
                bytes_total=total_bytes,
                component_label=None,
                error_code=None,
                error_message=None,
                ai_available=True,
            )
        except (OSError, ValueError, RuntimeError):
            self._set_state(
                status="FAILED",
                profile=profile,
                error_code="BUNDLE_IMPORT_FAILED",
                error_message="内置本地 AI 无法启用，请重新安装应用。",
                ai_available=(self._models_root / "active.json").is_file(),
            )
        return self.status()

    def _stage_bundled(self, component: CatalogComponent, source: Path) -> Path:
        staging = self._models_root / "staging" / component.id / component.version
        target = self._models_root / "packages" / component.id / component.version
        if self._package_already_staged(target, component):
            _LOGGER.info(
                "Component %s/%s already matches catalog; skipping copy",
                component.id,
                component.version,
            )
            return target
        shutil.rmtree(staging, ignore_errors=True)
        staging.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(source, staging, ignore=shutil.ignore_patterns("*.part-*"))
        for artifact in component.files:
            if artifact.archive != "none":
                continue
            candidate = source / artifact.path
            if candidate.is_file():
                if _file_sha256(candidate) != artifact.sha256:
                    raise ValueError(f"bundled file hash mismatch: {artifact.path}")
                continue
            # 散文件布局下缺失的小文件（如 refs/main）由目录内联内容补齐，
            # 保持离线可装；其余缺失仍是硬错误。
            if artifact.inline is not None:
                destination = staging / artifact.path
                destination.parent.mkdir(parents=True, exist_ok=True)
                destination.write_bytes(artifact.inline.encode("utf-8"))
                if _file_sha256(destination) != artifact.sha256:
                    raise ValueError(f"bundled file hash mismatch: {artifact.path}")
                continue
            parts = sorted(source.glob(f"{artifact.path}.part-*"))
            if not parts:
                raise FileNotFoundError(f"bundled file missing: {artifact.path}")
            self._join_bundled_parts(parts, artifact, staging / artifact.path)
        manifest = {
            "component_id": component.id,
            "version": component.version,
            "files": [file.model_dump(mode="json") for file in component.files],
        }
        (staging / "install-manifest.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.exists():
            shutil.rmtree(staging)
        else:
            staging.replace(target)
        return target

    def _package_already_staged(self, target: Path, component: CatalogComponent) -> bool:
        """包目录已存在且全部 artifact 完整（哈希一致）时无需重新拷贝。

        版本升级重导入时，未变化的组件（如运行时、嵌入模型）直接复用，
        避免每次升级都整包重拷数 GB。
        """
        if not target.is_dir():
            return False
        for artifact in component.files:
            candidate = target / artifact.path
            if candidate.is_file():
                if _file_sha256(candidate) != artifact.sha256:
                    return False
                continue
            # 内联文件允许缺失：激活前 _stage_bundled 会按目录内容补写。
            if artifact.inline is not None:
                continue
            parts = sorted(target.glob(f"{artifact.path}.part-*"))
            if not parts:
                return False
            digest = hashlib.sha256()
            for part in parts:
                with part.open("rb") as handle:
                    for block in iter(lambda: handle.read(1024 * 1024), b""):
                        digest.update(block)
            if digest.hexdigest() != artifact.sha256:
                return False
        return True

    @staticmethod
    def _join_bundled_parts(parts: list[Path], artifact: CatalogFile, destination: Path) -> None:
        """Reassemble a >2 GiB model shipped as NSIS-safe part files."""
        destination.parent.mkdir(parents=True, exist_ok=True)
        scratch = destination.with_name(f".joining-{artifact.path}")
        digest = hashlib.sha256()
        try:
            with scratch.open("wb") as output:
                for part in parts:
                    with part.open("rb") as handle:
                        for block in iter(lambda: handle.read(1024 * 1024), b""):
                            digest.update(block)
                            output.write(block)
            if digest.hexdigest() != artifact.sha256:
                raise ValueError(f"bundled file hash mismatch: {artifact.path}")
            scratch.replace(destination)
        finally:
            scratch.unlink(missing_ok=True)

    def remove(self) -> InstallationState:
        with self._lock:
            if self._worker is not None and self._worker.is_alive():
                raise RuntimeError("model installation is still active")
            self._on_remove()
            for name in ("packages", "staging", "downloads"):
                shutil.rmtree(self._models_root / name, ignore_errors=True)
            (self._models_root / "active.json").unlink(missing_ok=True)
            self._set_state(
                status="NOT_INSTALLED",
                profile=None,
                bytes_downloaded=0,
                bytes_total=0,
                component_label=None,
                error_code=None,
                error_message=None,
                ai_available=False,
            )
        return self.status()

    def retry(self) -> InstallationState:
        current = self.status()
        if current.profile is None:
            raise RuntimeError("no model installation can be retried")
        worker = self._worker
        if worker is not None and worker.is_alive():
            worker.join(timeout=5)
        return self.start(current.profile)

    def pause(self) -> InstallationState:
        current = self.status()
        if current.status not in {"PENDING", "DOWNLOADING", "VERIFYING"}:
            return current
        self._pause_requested.set()
        worker = self._worker
        if worker is not None and worker.is_alive():
            worker.join(timeout=5)
        return self.status()

    def resume(self) -> InstallationState:
        current = self.status()
        if current.status != "PAUSED":
            return current
        self._pause_requested.clear()
        return self.retry()

    def _install(
        self,
        profile: ExperienceProfile,
        components: tuple[CatalogComponent, ...],
    ) -> None:
        completed_bytes = 0
        packages: dict[str, Path] = {}
        try:
            for component in components:
                self._set_state(status="DOWNLOADING", component_label=component.label)
                download_root = self._models_root / "downloads" / component.id / component.version
                downloaded: list[tuple[CatalogFile, Path]] = []
                for artifact in component.files:
                    base = completed_bytes
                    path = self._downloader.download(
                        artifact,
                        download_root,
                        on_progress=self._progress_callback(base),
                        should_pause=self._pause_requested.is_set,
                    )
                    downloaded.append((artifact, path))
                    completed_bytes += artifact.size_bytes
                self._set_state(status="VERIFYING", bytes_downloaded=completed_bytes)
                packages[component.id] = self._stage_component(component, downloaded)
            self._set_state(status="ACTIVATING", component_label=None)
            self._on_activate(packages)
            self._write_active({component.id: component.version for component in components})
            self._set_state(
                status="READY",
                profile=profile,
                bytes_downloaded=self.status().bytes_total,
                component_label=None,
                error_code=None,
                error_message=None,
                ai_available=True,
            )
        except DownloadPaused:
            self._set_state(
                status="PAUSED",
                profile=profile,
                component_label=None,
                error_code=None,
                error_message=None,
            )
        except DownloadError as error:
            self._set_state(
                status="FAILED",
                profile=profile,
                component_label=None,
                error_code="INSTALL_DOWNLOAD_FAILED",
                error_message=f"本地 AI 下载失败（{error}），请检查网络后重试。",
                ai_available=(self._models_root / "active.json").is_file(),
            )
        except (OSError, ValueError, RuntimeError):
            self._set_state(
                status="FAILED",
                profile=profile,
                component_label=None,
                error_code="INSTALLATION_FAILED",
                error_message="本地 AI 安装失败，请检查网络和磁盘空间后重试。",
                ai_available=(self._models_root / "active.json").is_file(),
            )

    def _stage_component(
        self,
        component: CatalogComponent,
        downloaded: list[tuple[CatalogFile, Path]],
    ) -> Path:
        staging = self._models_root / "staging" / component.id / component.version
        target = self._models_root / "packages" / component.id / component.version
        shutil.rmtree(staging, ignore_errors=True)
        staging.mkdir(parents=True, exist_ok=True)
        for artifact, source in downloaded:
            if artifact.archive == "none":
                destination = staging / artifact.path
                destination.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source, destination)
            elif artifact.archive == "zip":
                self._extract_zip(source, staging)
            else:
                self._extract_tar(source, staging, artifact.strip_prefix)
        manifest = {
            "component_id": component.id,
            "version": component.version,
            "files": [file.model_dump(mode="json") for file in component.files],
        }
        (staging / "install-manifest.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.exists():
            shutil.rmtree(staging)
        else:
            staging.replace(target)
        return target

    def _write_active(self, active: dict[str, str]) -> None:
        self._models_root.mkdir(parents=True, exist_ok=True)
        temporary = self._models_root / "active.json.tmp"
        temporary.write_text(json.dumps(active, indent=2), encoding="utf-8")
        temporary.replace(self._models_root / "active.json")

    def _components_for(self, profile: ExperienceProfile) -> tuple[CatalogComponent, ...]:
        selected = self._catalog.profile(profile)
        by_id = {component.id: component for component in self._catalog.components}
        return tuple(by_id[item] for item in selected.component_ids)

    def active_matches_catalog(self) -> bool:
        """active.json 里记录的版本是否与当前内置目录一致（平台相关组件除外）。"""
        return self._active_matches_catalog()

    def _active_matches_catalog(self) -> bool:
        """active.json 里记录的版本是否与当前内置目录一致（平台相关组件除外）。"""
        active_path = self._models_root / "active.json"
        if not active_path.is_file():
            return False
        try:
            active = json.loads(active_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return False
        if not isinstance(active, dict):
            return False
        platform = "macos" if sys.platform == "darwin" else "windows"
        for component in self._catalog.components:
            if component.platform not in ("all", platform):
                continue
            if active.get(component.id) != component.version:
                return False
        return True

    def _progress_callback(self, base: int) -> Callable[[int, int], None]:
        def update(current: int, total: int) -> None:
            del total
            self._set_state(bytes_downloaded=base + current)

        return update

    def _set_state(
        self,
        *,
        status: InstallationStatus | None = None,
        profile: ExperienceProfile | _Unset | None = _UNSET,
        bytes_downloaded: int | None = None,
        bytes_total: int | None = None,
        component_label: str | _Unset | None = _UNSET,
        error_code: str | _Unset | None = _UNSET,
        error_message: str | _Unset | None = _UNSET,
        ai_available: bool | None = None,
    ) -> None:
        with self._lock:
            current = self.status()
            values = {
                "status": status or current.status,
                "profile": current.profile if profile is _UNSET else profile,
                "bytes_downloaded": current.bytes_downloaded
                if bytes_downloaded is None
                else bytes_downloaded,
                "bytes_total": current.bytes_total if bytes_total is None else bytes_total,
                "component_label": current.component_label
                if component_label is _UNSET
                else component_label,
                "error_code": current.error_code if error_code is _UNSET else error_code,
                "error_message": current.error_message
                if error_message is _UNSET
                else error_message,
                "ai_available": current.ai_available
                if ai_available is None
                else ai_available,
            }
            selected_profile = values["profile"]
            self._database.execute(
                """
                UPDATE model_installation
                SET status = ?, profile = ?, bytes_downloaded = ?, bytes_total = ?,
                    component_label = ?, error_code = ?, error_message = ?,
                    ai_available = ?, updated_at = ?
                WHERE singleton_id = 1
                """,
                (
                    values["status"],
                    None
                    if selected_profile is None
                    else cast(ExperienceProfile, selected_profile).value,
                    values["bytes_downloaded"],
                    values["bytes_total"],
                    values["component_label"],
                    values["error_code"],
                    values["error_message"],
                    int(bool(values["ai_available"])),
                    datetime.now(UTC).isoformat(),
                ),
            )

    @staticmethod
    def _safe_member(name: str, strip_prefix: str | None = None) -> Path | None:
        path = PurePosixPath(name)
        if path.is_absolute() or ".." in path.parts:
            raise ValueError("archive contains an unsafe path")
        parts = path.parts
        if strip_prefix:
            if not parts or parts[0] != strip_prefix:
                raise ValueError("archive prefix does not match catalog")
            parts = parts[1:]
        if not parts:
            return None
        return Path(*parts)

    @classmethod
    def _extract_zip(cls, source: Path, destination: Path) -> None:
        with zipfile.ZipFile(source) as archive:
            for member in archive.infolist():
                relative = cls._safe_member(member.filename)
                if relative is None or member.is_dir():
                    continue
                target = destination / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(member) as input_file, target.open("wb") as output:
                    shutil.copyfileobj(input_file, output)

    @classmethod
    def _extract_tar(cls, source: Path, destination: Path, strip_prefix: str | None) -> None:
        with tarfile.open(source, "r:gz") as archive:
            for member in archive.getmembers():
                relative = cls._safe_member(member.name, strip_prefix)
                if relative is None or not member.isfile():
                    continue
                input_file = archive.extractfile(member)
                if input_file is None:
                    continue
                target = destination / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                with input_file, target.open("wb") as output:
                    shutil.copyfileobj(input_file, output)


_BUNDLE_MIN_FREE_BYTES = 512 * 1024 * 1024


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()
