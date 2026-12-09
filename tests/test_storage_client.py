"""Unit tests for GCSPosterStorageClient."""

from __future__ import annotations

import io
from pathlib import Path
from typing import Any

import pytest
from google.api_core.exceptions import NotFound, ServiceUnavailable

from posterpilot.clients.storage_client import (
    GCSPosterStorageClient,
    GoogleDrivePosterStorageClient,
    LocalPosterStorageClient,
    infer_content_type,
    resolve_object_name,
)
from posterpilot.exceptions import PosterNotFoundError, StorageError


class _FakeBlob:
    def __init__(
        self,
        *,
        data: bytes | Exception,
        content_type: str | None = None,
    ) -> None:
        self._data = data
        self.content_type = content_type

    def download_as_bytes(self) -> bytes:
        if isinstance(self._data, Exception):
            raise self._data
        return self._data


class _FakeBucket:
    def __init__(self, blobs: dict[str, _FakeBlob]) -> None:
        self._blobs = blobs

    def blob(self, object_name: str) -> _FakeBlob:
        if object_name not in self._blobs:
            return _FakeBlob(data=NotFound(f"{object_name} not found"))
        return self._blobs[object_name]


class _FakeStorageClient:
    def __init__(self, buckets: dict[str, _FakeBucket]) -> None:
        self._buckets = buckets

    def bucket(self, name: str) -> _FakeBucket:
        return self._buckets[name]


def test_resolve_object_name_handles_prefix_and_slashes() -> None:
    assert resolve_object_name("diwali.png", "") == "diwali.png"
    assert resolve_object_name("/diwali.png", "posters/") == "posters/diwali.png"
    assert resolve_object_name("posters/diwali.png", "posters/") == "posters/diwali.png"

    with pytest.raises(PosterNotFoundError):
        resolve_object_name("   ", "posters/")


def test_infer_content_type_prefers_specific_metadata_or_extension() -> None:
    assert infer_content_type("diwali.png", "image/png") == "image/png"
    assert infer_content_type("diwali.jpg", "application/octet-stream") == "image/jpeg"
    assert infer_content_type("diwali.png", None) == "image/png"
    assert infer_content_type("poster.unknownext", None) == "application/octet-stream"


def test_fetch_poster_downloads_bytes_and_metadata() -> None:
    bucket = _FakeBucket(
        {
            "posters/diwali.png": _FakeBlob(
                data=b"\x89PNG\r\n\x1a\nfake-png-bytes",
                content_type="image/png",
            )
        }
    )
    client = GCSPosterStorageClient(
        project_id="test-proj",
        bucket_name="my-posters",
        prefix="posters/",
        client=_FakeStorageClient({"my-posters": bucket}),
    )

    asset = client.fetch_poster("diwali.png")
    assert asset.object_name == "posters/diwali.png"
    assert asset.filename == "diwali.png"
    assert asset.content_type == "image/png"
    assert asset.size_bytes > 0


def test_fetch_poster_raises_poster_not_found_when_missing() -> None:
    bucket = _FakeBucket({})
    client = GCSPosterStorageClient(
        project_id="test-proj",
        bucket_name="my-posters",
        client=_FakeStorageClient({"my-posters": bucket}),
    )

    with pytest.raises(PosterNotFoundError, match="was not found"):
        client.fetch_poster("missing.png")


def test_fetch_poster_raises_storage_error_for_empty_file_or_gcs_error() -> None:
    bucket = _FakeBucket(
        {
            "empty.png": _FakeBlob(data=b""),
            "broken.png": _FakeBlob(data=ServiceUnavailable("GCS error")),
        }
    )
    client = GCSPosterStorageClient(
        project_id="test-proj",
        bucket_name="my-posters",
        client=_FakeStorageClient({"my-posters": bucket}),
    )

    with pytest.raises(StorageError, match="empty"):
        client.fetch_poster("empty.png")
    with pytest.raises(StorageError, match="GCS error"):
        client.fetch_poster("broken.png")


def test_local_poster_storage_reads_file_and_blocks_traversal(tmp_path: Path) -> None:
    poster = tmp_path / "dec 11.png"
    poster.write_bytes(b"\x89PNG\r\n\x1a\nmountain")

    client = LocalPosterStorageClient(base_dir=tmp_path)
    asset = client.fetch_poster("dec 11.png")
    assert asset.filename == "dec 11.png"
    assert asset.content_type == "image/png"
    assert asset.size_bytes > 0

    with pytest.raises(PosterNotFoundError):
        client.fetch_poster("missing.png")
    with pytest.raises(StorageError, match="escapes base directory"):
        client.fetch_poster("../outside.png")


class _FakeDriveListReq:
    def __init__(self, files: list[dict[str, str]]) -> None:
        self._files = files

    def execute(self) -> dict[str, Any]:
        return {"files": self._files}


class _FakeDriveFilesResource:
    def __init__(self, files_by_name: dict[str, bytes]) -> None:
        self._files_by_name = files_by_name
        self.last_query: str = ""

    def list(self, **kwargs: Any) -> _FakeDriveListReq:
        self.last_query = kwargs["q"]
        for name in self._files_by_name:
            if f"name = '{name}'" in self.last_query:
                return _FakeDriveListReq([{"id": f"id-{name}", "name": name, "mimeType": "image/png"}])
        return _FakeDriveListReq([])

    def get_media(self, *, fileId: str, supportsAllDrives: bool = True) -> Any:
        _ = supportsAllDrives
        name = fileId.removeprefix("id-")
        return io.BytesIO(self._files_by_name[name])


class _FakeDriveService:
    def __init__(self, files_by_name: dict[str, bytes]) -> None:
        self.files_resource = _FakeDriveFilesResource(files_by_name)

    def files(self) -> _FakeDriveFilesResource:
        return self.files_resource


def test_google_drive_poster_storage_lists_and_downloads(monkeypatch: pytest.MonkeyPatch) -> None:
    class _FakeDownloader:
        def __init__(self, buffer: io.BytesIO, request: io.BytesIO) -> None:
            self._buffer = buffer
            self._request = request

        def next_chunk(self) -> tuple[None, bool]:
            self._buffer.write(self._request.getvalue())
            return None, True

    monkeypatch.setattr(
        "posterpilot.clients.storage_client.MediaIoBaseDownload",
        _FakeDownloader,
    )

    service = _FakeDriveService({"dec 11.png": b"\x89PNG\r\n\x1a\ndrive-bytes"})
    client = GoogleDrivePosterStorageClient(folder_id="folder-xyz", service=service)

    asset = client.fetch_poster("dec 11.png")
    assert asset.filename == "dec 11.png"
    assert asset.object_name == "gdrive://folder-xyz/dec 11.png"
    assert asset.content_type == "image/png"
    assert asset.content == b"\x89PNG\r\n\x1a\ndrive-bytes"

    with pytest.raises(PosterNotFoundError, match="Google Drive folder"):
        client.fetch_poster("not_found.png")
