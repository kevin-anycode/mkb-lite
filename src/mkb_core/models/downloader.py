from __future__ import annotations

import hashlib
from collections.abc import Callable
from pathlib import Path
from urllib.parse import urljoin, urlparse

import httpx

from mkb_core.models.catalog import CatalogFile

ProgressCallback = Callable[[int, int], None]


class DownloadError(RuntimeError):
    pass


class DownloadPaused(DownloadError):
    pass


class ResumableDownloader:
    def __init__(
        self,
        client: httpx.Client,
        *,
        allowed_hosts: set[str],
        chunk_size: int = 1024 * 1024,
    ) -> None:
        self._client = client
        self._allowed_hosts = {host.casefold() for host in allowed_hosts}
        self._chunk_size = chunk_size

    def download(
        self,
        artifact: CatalogFile,
        directory: Path,
        *,
        on_progress: ProgressCallback | None = None,
        should_pause: Callable[[], bool] | None = None,
    ) -> Path:
        directory.mkdir(parents=True, exist_ok=True)
        destination = directory / artifact.path
        part = destination.with_name(destination.name + ".part")
        etag_path = part.with_name(part.name + ".etag")
        if destination.is_file() and self._is_valid(destination, artifact):
            if on_progress:
                on_progress(artifact.size_bytes, artifact.size_bytes)
            return destination
        # 内联内容随目录分发：直接落盘校验，不走网络。
        if artifact.inline is not None:
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(artifact.inline.encode("utf-8"))
            if not self._is_valid(destination, artifact):
                destination.unlink()
                raise DownloadError("Inline content failed integrity verification.")
            if on_progress:
                on_progress(artifact.size_bytes, artifact.size_bytes)
            return destination

        last_error: DownloadError | None = None
        for mirror in artifact.mirrors:
            try:
                self._validate_mirror(mirror)
                self._download_mirror(
                    mirror,
                    artifact,
                    part,
                    etag_path,
                    on_progress,
                    should_pause,
                )
                if not self._is_valid(part, artifact):
                    part.unlink(missing_ok=True)
                    etag_path.unlink(missing_ok=True)
                    raise DownloadError("Downloaded file failed integrity verification.")
                destination.parent.mkdir(parents=True, exist_ok=True)
                part.replace(destination)
                etag_path.unlink(missing_ok=True)
                return destination
            except DownloadPaused:
                raise
            except DownloadError as error:
                last_error = error
            except httpx.HTTPError as error:
                last_error = DownloadError("Model download failed due to a network error.")
                last_error.__cause__ = error
        if last_error is not None:
            raise last_error
        raise DownloadError("No model download mirror is available.")

    def _download_mirror(
        self,
        mirror: str,
        artifact: CatalogFile,
        part: Path,
        etag_path: Path,
        on_progress: ProgressCallback | None,
        should_pause: Callable[[], bool] | None,
        redirect_count: int = 0,
    ) -> None:
        part.parent.mkdir(parents=True, exist_ok=True)
        offset = part.stat().st_size if part.exists() else 0
        if offset > artifact.size_bytes:
            part.unlink()
            offset = 0
        headers: dict[str, str] = {}
        if offset:
            headers["Range"] = f"bytes={offset}-"
            if etag_path.exists():
                headers["If-Range"] = etag_path.read_text(encoding="utf-8")
        with self._client.stream("GET", mirror, headers=headers) as response:
            if response.is_redirect:
                if redirect_count >= 3:
                    raise DownloadError("Model download exceeded its redirect limit.")
                location = response.headers.get("Location", "")
                parsed = urlparse(location)
                mirror_host = urlparse(mirror).hostname
                if not parsed.hostname:  # 相对跳转：以当前镜像为基准拼接
                    location = urljoin(mirror, location)
                    parsed = urlparse(location)
                allowed_redirects = {host.casefold() for host in artifact.redirect_hosts}
                if (
                    parsed.scheme != "https"
                    or parsed.hostname is None
                    or (
                        # 同主机的相对/绝对跳转仍属同一信任域，无需另行声明
                        parsed.hostname.casefold() != (mirror_host or "").casefold()
                        and (
                            parsed.hostname.casefold() not in allowed_redirects
                            or parsed.hostname.casefold() not in self._allowed_hosts
                        )
                    )
                ):
                    raise DownloadError("Model download redirect was rejected.")
                self._download_mirror(
                    location,
                    artifact,
                    part,
                    etag_path,
                    on_progress,
                    should_pause,
                    redirect_count + 1,
                )
                return
            if response.status_code not in {200, 206}:
                raise DownloadError(f"Model server returned HTTP {response.status_code}.")
            if response.status_code == 206:
                expected_prefix = f"bytes {offset}-"
                if not response.headers.get("Content-Range", "").startswith(expected_prefix):
                    raise DownloadError("Model server returned an invalid resume range.")
                mode = "ab"
            else:
                offset = 0
                mode = "wb"
            etag = response.headers.get("ETag")
            if etag:
                etag_path.write_text(etag, encoding="utf-8")
            downloaded = offset
            if on_progress:
                on_progress(downloaded, artifact.size_bytes)
            with part.open(mode) as output:
                for block in response.iter_bytes(self._chunk_size):
                    if should_pause and should_pause():
                        raise DownloadPaused("Model download was paused.")
                    output.write(block)
                    downloaded += len(block)
                    if downloaded > artifact.size_bytes:
                        raise DownloadError("Model download exceeded its declared size.")
                    if on_progress:
                        on_progress(downloaded, artifact.size_bytes)
        if downloaded != artifact.size_bytes:
            raise DownloadError("Model download size did not match the trusted catalog.")

    def _validate_mirror(self, mirror: str) -> None:
        parsed = urlparse(mirror)
        if (
            parsed.scheme != "https"
            or parsed.hostname is None
            or parsed.hostname.casefold() not in self._allowed_hosts
        ):
            raise DownloadError("Model URL is not present in the trusted catalog allowlist.")

    @staticmethod
    def _is_valid(path: Path, artifact: CatalogFile) -> bool:
        if path.stat().st_size != artifact.size_bytes:
            return False
        digest = hashlib.sha256()
        with path.open("rb") as source:
            while block := source.read(1024 * 1024):
                digest.update(block)
        return digest.hexdigest() == artifact.sha256
