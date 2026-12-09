from __future__ import annotations

import hashlib
import json
import sys
from enum import StrEnum
from importlib.resources import files
from pathlib import PurePosixPath
from typing import Literal
from urllib.parse import urlparse

from pydantic import BaseModel, ConfigDict, Field, ValidationInfo, field_validator, model_validator

from mkb_core.models.hardware import HardwareReport

_GIB = 1024**3
_DISK_SAFETY_BYTES = 2 * _GIB


class ExperienceProfile(StrEnum):
    FAST = "FAST"
    BALANCED = "BALANCED"
    QUALITY = "QUALITY"


class CatalogFile(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    path: str
    size_bytes: int = Field(gt=0)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    mirrors: tuple[str, ...] = Field(min_length=1)
    redirect_hosts: tuple[str, ...] = ()
    archive: Literal["none", "zip", "tar.gz"] = "none"
    strip_prefix: str | None = None
    # 无镜像可用的小文件（如 HF 缓存的 refs/main 提交号）直接内联在目录里，
    # 安装时写入本地、按 sha256 校验，不发起网络请求。
    inline: str | None = None

    @field_validator("path")
    @classmethod
    def validate_relative_path(cls, value: str) -> str:
        path = PurePosixPath(value)
        if path.is_absolute() or ".." in path.parts or not path.name:
            raise ValueError("catalog file path must stay within its component")
        return value

    @field_validator("mirrors")
    @classmethod
    def validate_https_mirrors(cls, mirrors: tuple[str, ...]) -> tuple[str, ...]:
        for mirror in mirrors:
            parsed = urlparse(mirror)
            if parsed.scheme != "https" or not parsed.hostname or parsed.username:
                raise ValueError("catalog mirrors must be anonymous HTTPS URLs")
        return mirrors

    @field_validator("inline")
    @classmethod
    def validate_inline(cls, inline: str | None, info: ValidationInfo) -> str | None:
        if inline is None:
            return None
        digest = hashlib.sha256(inline.encode("utf-8")).hexdigest()
        if digest != info.data.get("sha256"):
            raise ValueError("inline content does not match the catalog sha256")
        return inline

    @field_validator("redirect_hosts")
    @classmethod
    def validate_redirect_hosts(cls, hosts: tuple[str, ...]) -> tuple[str, ...]:
        for host in hosts:
            parsed = urlparse(f"https://{host}")
            if parsed.hostname != host or parsed.port is not None or "/" in host:
                raise ValueError("redirect host must be a plain hostname")
        return hosts


class CatalogComponent(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str = Field(pattern=r"^[a-z0-9][a-z0-9-]{1,63}$")
    version: str = Field(min_length=1, max_length=64)
    label: str = Field(min_length=1, max_length=80)
    # 给用户看的模型名（如 Qwen3-4B-Instruct-2507）；运行组件没有模型名，留空。
    display_name: str | None = Field(default=None, min_length=1, max_length=80)
    license: str = Field(min_length=1, max_length=80)
    files: tuple[CatalogFile, ...] = Field(min_length=1)
    # "all" = 平台无关（模型、embedding）；运行组件按平台各写一条。
    platform: Literal["windows", "macos", "all"] = "all"


class CatalogProfile(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    profile: ExperienceProfile
    label: str
    component_ids: tuple[str, ...]
    install_bytes: int = Field(ge=0)
    available: bool


class ProfileRecommendation(BaseModel):
    model_config = ConfigDict(frozen=True)

    profile: ExperienceProfile
    reason: str
    install_allowed: bool


class ModelCatalog(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    catalog_version: int = Field(gt=0)
    components: tuple[CatalogComponent, ...]
    profiles: tuple[CatalogProfile, ...]

    @model_validator(mode="after")
    def validate_references(self) -> ModelCatalog:
        component_ids = [component.id for component in self.components]
        if len(component_ids) != len(set(component_ids)):
            raise ValueError("catalog component IDs must be unique")
        profile_ids = [profile.profile for profile in self.profiles]
        if len(profile_ids) != len(set(profile_ids)):
            raise ValueError("catalog profiles must be unique")
        known = set(component_ids)
        for profile in self.profiles:
            if not set(profile.component_ids) <= known:
                raise ValueError("profile references an unknown component")
            if profile.available and not profile.component_ids:
                raise ValueError("available profiles must contain components")
        return self

    @classmethod
    def load_builtin(cls) -> ModelCatalog:
        payload = files("mkb_core.models").joinpath("builtin-catalog.json").read_text(
            encoding="utf-8"
        )
        # 先按当前平台过滤 components 再校验：两个平台的运行组件共用
        # `local-runtime` 这个 id，校验的唯一性只在过滤后的视图内成立。
        raw = json.loads(payload)
        current = "macos" if sys.platform == "darwin" else "windows"
        raw["components"] = [
            component
            for component in raw.get("components", [])
            if component.get("platform", "all") in ("all", current)
        ]
        return cls.model_validate(raw)

    def profile(self, profile: ExperienceProfile) -> CatalogProfile:
        try:
            return next(item for item in self.profiles if item.profile is profile)
        except StopIteration as error:
            raise KeyError(profile) from error

    def recommend(self, report: HardwareReport) -> ProfileRecommendation:
        preferred = (
            ExperienceProfile.FAST
            if report.total_memory_bytes < 12 * _GIB
            else ExperienceProfile.BALANCED
        )
        selected = self.profile(preferred)
        required_free = selected.install_bytes + _DISK_SAFETY_BYTES
        if report.free_disk_bytes < required_free:
            return ProfileRecommendation(
                profile=preferred,
                reason="磁盘空间不足，请先清理空间后再安装本地 AI。",
                install_allowed=False,
            )
        if preferred is ExperienceProfile.FAST:
            reason = "快速模式占用更少内存，适合这台电脑。"
        elif report.total_memory_bytes >= 24 * _GIB and (report.nvidia_vram_bytes or 0) >= 8 * _GIB:
            reason = "这台电脑性能充足；当前版本推荐稳定的均衡模式。"
        else:
            reason = "均衡模式兼顾回答质量和运行速度，适合这台电脑。"
        return ProfileRecommendation(
            profile=preferred,
            reason=reason,
            install_allowed=selected.available,
        )
