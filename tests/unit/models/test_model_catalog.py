import json
import sys

import pytest
from pydantic import ValidationError

from mkb_core.models.catalog import ExperienceProfile, ModelCatalog
from mkb_core.models.hardware import HardwareReport


def catalog_payload() -> dict[str, object]:
    return {
        "catalog_version": 1,
        "components": [
            {
                "id": "local-generation",
                "version": "1.0.0",
                "label": "本地问答能力",
                "license": "Apache-2.0",
                "files": [
                    {
                        "path": "Qwen3-4B-Instruct-2507-Q4_K_M.gguf",
                        "size_bytes": 2_497_281_120,
                        "sha256": (
                            "3605803b982cb64aead44f6c1b2ae36e3acdb41d8e46c8a94c6533bc4c67e597"
                        ),
                        "mirrors": [
                            "https://huggingface.co/unsloth/Qwen3-4B-Instruct-2507-GGUF/resolve/main/Qwen3-4B-Instruct-2507-Q4_K_M.gguf"
                        ],
                    }
                ],
            }
        ],
        "profiles": [
            {
                "profile": "FAST",
                "label": "快速",
                "component_ids": ["local-generation"],
                "install_bytes": 3_000_000_000,
                "available": True,
            },
            {
                "profile": "BALANCED",
                "label": "均衡",
                "component_ids": ["local-generation"],
                "install_bytes": 3_000_000_000,
                "available": True,
            },
            {
                "profile": "QUALITY",
                "label": "高质量",
                "component_ids": [],
                "install_bytes": 0,
                "available": False,
            },
        ],
    }


def report(*, memory_gib: int, disk_gib: int, vram_gib: int | None = None) -> HardwareReport:
    return HardwareReport(
        windows_version="Windows 11",
        physical_cores=8,
        logical_cores=16,
        total_memory_bytes=memory_gib * 1024**3,
        available_memory_bytes=memory_gib * 1024**3 // 2,
        free_disk_bytes=disk_gib * 1024**3,
        nvidia_gpu_name=None if vram_gib is None else "NVIDIA RTX Test",
        nvidia_vram_bytes=None if vram_gib is None else vram_gib * 1024**3,
    )


@pytest.mark.parametrize(
    ("memory_gib", "vram_gib", "expected"),
    [
        (8, None, ExperienceProfile.FAST),
        (16, None, ExperienceProfile.BALANCED),
        (32, 8, ExperienceProfile.BALANCED),
    ],
)
def test_catalog_recommends_a_supported_profile(
    memory_gib: int,
    vram_gib: int | None,
    expected: ExperienceProfile,
) -> None:
    catalog = ModelCatalog.model_validate(catalog_payload())

    recommendation = catalog.recommend(
        report(memory_gib=memory_gib, disk_gib=20, vram_gib=vram_gib)
    )

    assert recommendation.profile is expected
    assert recommendation.install_allowed is True


def test_catalog_blocks_install_when_disk_safety_margin_is_missing() -> None:
    catalog = ModelCatalog.model_validate(catalog_payload())

    recommendation = catalog.recommend(report(memory_gib=16, disk_gib=4))

    assert recommendation.install_allowed is False
    assert "空间" in recommendation.reason


@pytest.mark.parametrize(
    "change",
    [
        {"mirrors": ["http://example.com/model.gguf"]},
        {"path": "../model.gguf"},
        {"sha256": "not-a-sha"},
        {"size_bytes": -1},
    ],
)
def test_catalog_rejects_unsafe_file_entries(change: dict[str, object]) -> None:
    payload = catalog_payload()
    file_payload = payload["components"][0]["files"][0]  # type: ignore[index]
    file_payload.update(change)  # type: ignore[union-attr]

    with pytest.raises(ValidationError):
        ModelCatalog.model_validate(payload)


def test_builtin_catalog_is_valid_and_hides_unavailable_quality_profile() -> None:
    catalog = ModelCatalog.load_builtin()

    serialized = json.loads(catalog.model_dump_json())
    quality = next(item for item in serialized["profiles"] if item["profile"] == "QUALITY")
    assert quality["available"] is False
    assert catalog.profile(ExperienceProfile.QUALITY).available is False
    embedding = next(item for item in catalog.components if item.id == "local-embedding")
    assert embedding.files[0].strip_prefix is None


def test_builtin_catalog_filters_runtime_by_platform(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """运行组件按平台各留一条；模型/嵌入平台无关，两边都在。"""
    monkeypatch.setattr(sys, "platform", "win32")
    windows = ModelCatalog.load_builtin()
    by_id = {item.id: item for item in windows.components}
    assert by_id["local-runtime"].platform == "windows"
    assert by_id["local-runtime"].version == "llama-b10964-win-cpu-x64"
    assert "local-embedding" in by_id and "local-generation" in by_id

    monkeypatch.setattr(sys, "platform", "darwin")
    macos = ModelCatalog.load_builtin()
    by_id = {item.id: item for item in macos.components}
    assert by_id["local-runtime"].platform == "macos"
    assert by_id["local-runtime"].version == "llama-b10964-macos-arm64"
    assert by_id["local-runtime"].files[0].archive == "tar.gz"
    assert by_id["local-runtime"].files[0].strip_prefix is None
    assert "local-embedding" in by_id and "local-generation" in by_id
