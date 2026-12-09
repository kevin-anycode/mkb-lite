import hashlib
from pathlib import Path

import httpx
import pytest
from pydantic import ValidationError

from mkb_core.models.catalog import CatalogFile
from mkb_core.models.downloader import DownloadError, DownloadPaused, ResumableDownloader


def catalog_file(content: bytes, url: str = "https://models.example.test/model.bin") -> CatalogFile:
    return CatalogFile(
        path="model.bin",
        size_bytes=len(content),
        sha256=hashlib.sha256(content).hexdigest(),
        mirrors=(url,),
    )


def test_download_streams_to_part_then_verifies_and_renames(tmp_path: Path) -> None:
    content = b"verified model bytes"
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, content=content, headers={"ETag": '"v1"'})

    progress: list[tuple[int, int]] = []
    downloader = ResumableDownloader(
        httpx.Client(transport=httpx.MockTransport(handler)),
        allowed_hosts={"models.example.test"},
    )

    result = downloader.download(
        catalog_file(content),
        tmp_path,
        on_progress=lambda downloaded, total: progress.append((downloaded, total)),
    )

    assert result == tmp_path / "model.bin"
    assert result.read_bytes() == content
    assert not (tmp_path / "model.bin.part").exists()
    assert requests[0].headers.get("range") is None
    assert progress[-1] == (len(content), len(content))


def test_download_resumes_with_range_and_if_range(tmp_path: Path) -> None:
    content = b"0123456789"
    part = tmp_path / "model.bin.part"
    part.parent.mkdir(parents=True, exist_ok=True)
    part.write_bytes(content[:4])
    (tmp_path / "model.bin.part.etag").write_text('"v1"', encoding="utf-8")

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["Range"] == "bytes=4-"
        assert request.headers["If-Range"] == '"v1"'
        return httpx.Response(
            206,
            content=content[4:],
            headers={"Content-Range": "bytes 4-9/10", "ETag": '"v1"'},
        )

    downloader = ResumableDownloader(
        httpx.Client(transport=httpx.MockTransport(handler)),
        allowed_hosts={"models.example.test"},
    )

    result = downloader.download(catalog_file(content), tmp_path)

    assert result.read_bytes() == content


def test_server_ignoring_range_restarts_file_safely(tmp_path: Path) -> None:
    content = b"replacement"
    (tmp_path / "model.bin.part").write_bytes(b"stale")

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["Range"] == "bytes=5-"
        return httpx.Response(200, content=content)

    downloader = ResumableDownloader(
        httpx.Client(transport=httpx.MockTransport(handler)),
        allowed_hosts={"models.example.test"},
    )

    result = downloader.download(catalog_file(content), tmp_path)

    assert result.read_bytes() == content


def test_download_rejects_redirect_and_hash_mismatch(tmp_path: Path) -> None:
    def redirect(_: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"Location": "https://evil.test/model.bin"})

    downloader = ResumableDownloader(
        httpx.Client(transport=httpx.MockTransport(redirect)),
        allowed_hosts={"models.example.test"},
    )
    with pytest.raises(DownloadError, match="redirect"):
        downloader.download(catalog_file(b"expected"), tmp_path)

    def corrupted(_: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"corrupt!")

    downloader = ResumableDownloader(
        httpx.Client(transport=httpx.MockTransport(corrupted)),
        allowed_hosts={"models.example.test"},
    )
    with pytest.raises(DownloadError, match="integrity"):
        downloader.download(catalog_file(b"expected"), tmp_path)
    assert not (tmp_path / "model.bin.part").exists()


def test_download_follows_only_catalog_declared_redirect_host(tmp_path: Path) -> None:
    content = b"release asset"
    artifact = catalog_file(content).model_copy(
        update={"redirect_hosts": ("release-assets.example.test",)}
    )

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "models.example.test":
            return httpx.Response(
                302,
                headers={"Location": "https://release-assets.example.test/model.bin"},
            )
        return httpx.Response(200, content=content)

    downloader = ResumableDownloader(
        httpx.Client(transport=httpx.MockTransport(handler)),
        allowed_hosts={"models.example.test", "release-assets.example.test"},
    )

    result = downloader.download(artifact, tmp_path)

    assert result.read_bytes() == content


def test_download_follows_same_host_relative_redirect(tmp_path: Path) -> None:
    """镜像站返回相对路径跳转（如 hf-mirror 的 307）应按同一信任域放行。"""
    content = b"relative redirect payload"
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        if request.url.path == "/model.bin":
            return httpx.Response(307, headers={"Location": "/cached/model.bin"})
        return httpx.Response(200, content=content)

    downloader = ResumableDownloader(
        httpx.Client(transport=httpx.MockTransport(handler)),
        allowed_hosts={"models.example.test"},
    )

    result = downloader.download(catalog_file(content), tmp_path)

    assert result.read_bytes() == content
    assert len(calls) == 2


def test_download_writes_inline_content_without_network(tmp_path: Path) -> None:
    """无镜像可用的小文件（refs/main）由目录内联分发，不发请求、按哈希校验。"""
    content = "46fbe35fd4374a00fee7de77dfddaeb6dd6a2c59"
    artifact = CatalogFile(
        path="models--Qdrant--bge-small-zh-v1.5/refs/main",
        size_bytes=len(content),
        sha256=hashlib.sha256(content.encode()).hexdigest(),
        mirrors=("https://models.example.test/refs/main",),
        inline=content,
    )

    def fail(_: httpx.Request) -> httpx.Response:
        raise AssertionError("inline artifact must not touch the network")

    downloader = ResumableDownloader(
        httpx.Client(transport=httpx.MockTransport(fail)),
        allowed_hosts={"models.example.test"},
    )

    result = downloader.download(artifact, tmp_path)

    assert result.read_text(encoding="utf-8") == content


def test_download_rejects_inline_content_hash_mismatch() -> None:
    """inline 内容与声明 sha256 不一致时，目录加载阶段即拒绝。"""
    with pytest.raises(ValidationError):
        CatalogFile(
            path="refs/main",
            size_bytes=40,
            sha256="0" * 64,
            mirrors=("https://models.example.test/refs/main",),
            inline="not-the-declared-content",
        )


def test_download_rejects_hosts_outside_catalog_allowlist(tmp_path: Path) -> None:
    downloader = ResumableDownloader(
        httpx.Client(transport=httpx.MockTransport(lambda _: httpx.Response(200))),
        allowed_hosts={"models.example.test"},
    )

    with pytest.raises(DownloadError, match="trusted catalog"):
        downloader.download(catalog_file(b"x", "https://other.test/model.bin"), tmp_path)


def test_paused_download_keeps_verified_partial_bytes(tmp_path: Path) -> None:
    content = b"0123456789"
    downloader = ResumableDownloader(
        httpx.Client(
            transport=httpx.MockTransport(lambda _: httpx.Response(200, content=content))
        ),
        allowed_hosts={"models.example.test"},
        chunk_size=4,
    )
    progress = 0

    def record(downloaded: int, total: int) -> None:
        nonlocal progress
        del total
        progress = downloaded

    with pytest.raises(DownloadPaused):
        downloader.download(
            catalog_file(content),
            tmp_path,
            on_progress=record,
            should_pause=lambda: progress >= 4,
        )

    assert (tmp_path / "model.bin.part").read_bytes() == content[:4]
