"""Poster storage clients supporting Cloud Storage, Google Drive, and local folders."""

from __future__ import annotations

import io
import mimetypes
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any, Protocol

import google.auth
from google.api_core.exceptions import GoogleAPICallError, NotFound
from google.cloud import storage
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from googleapiclient.http import MediaIoBaseDownload

from posterpilot.exceptions import PosterNotFoundError, StorageError

DRIVE_READONLY_SCOPES = ("https://www.googleapis.com/auth/drive.readonly",)


@dataclass(frozen=True)
class PosterAsset:
    """Downloaded poster binary payload and attachment metadata."""

    object_name: str
    filename: str
    content: bytes
    content_type: str

    @property
    def size_bytes(self) -> int:
        """Return size of the poster payload in bytes."""
        return len(self.content)


class PosterStorageReader(Protocol):
    """Contract for retrieving poster files from object storage."""

    def fetch_poster(self, poster_filename: str) -> PosterAsset:
        """Download a poster file and return its bytes and MIME type."""


def resolve_object_name(poster_filename: str, prefix: str = "") -> str:
    """Normalize a poster filename with an optional bucket prefix."""
    cleaned_name = poster_filename.strip().lstrip("/")
    if not cleaned_name:
        raise PosterNotFoundError("Poster filename cannot be empty.")

    cleaned_prefix = prefix.strip().strip("/")
    if not cleaned_prefix:
        return cleaned_name

    prefix_with_slash = f"{cleaned_prefix}/"
    if cleaned_name.startswith(prefix_with_slash):
        return cleaned_name
    return f"{prefix_with_slash}{cleaned_name}"


def infer_content_type(filename: str, blob_content_type: str | None) -> str:
    """Choose the best MIME type from GCS metadata or filename extension."""
    if blob_content_type and blob_content_type != "application/octet-stream":
        return blob_content_type
    guessed, _ = mimetypes.guess_type(filename)
    return guessed or "application/octet-stream"


class GCSPosterStorageClient:
    """Downloads poster images from a Google Cloud Storage bucket."""

    def __init__(
        self,
        *,
        project_id: str,
        bucket_name: str,
        prefix: str = "",
        client: Any | None = None,
    ) -> None:
        self._bucket_name = bucket_name
        self._prefix = prefix
        self._client = (
            client if client is not None else storage.Client(project=project_id)
        )

    def fetch_poster(self, poster_filename: str) -> PosterAsset:
        """Download the poster object from GCS and validate non-empty content."""
        object_name = resolve_object_name(poster_filename, self._prefix)
        bucket = self._client.bucket(self._bucket_name)
        blob = bucket.blob(object_name)

        try:
            content = blob.download_as_bytes()
        except NotFound as exc:
            raise PosterNotFoundError(
                f"Poster gs://{self._bucket_name}/{object_name} was not found."
            ) from exc
        except GoogleAPICallError as exc:
            raise StorageError(
                f"Failed to download gs://{self._bucket_name}/{object_name}: {exc}"
            ) from exc

        if not content:
            raise StorageError(
                f"Poster gs://{self._bucket_name}/{object_name} is empty (0 bytes)."
            )

        attachment_filename = PurePosixPath(object_name).name
        content_type = infer_content_type(
            attachment_filename,
            getattr(blob, "content_type", None),
        )
        return PosterAsset(
            object_name=object_name,
            filename=attachment_filename,
            content=content,
            content_type=content_type,
        )


class LocalPosterStorageClient:
    """Reads poster images from a local directory (for GitHub Actions or local runs)."""

    def __init__(self, *, base_dir: str | Path) -> None:
        self._base_dir = Path(base_dir).resolve()

    def fetch_poster(self, poster_filename: str) -> PosterAsset:
        """Read a poster file from the local directory safely."""
        cleaned_name = poster_filename.strip().lstrip("/\\")
        if not cleaned_name:
            raise PosterNotFoundError("Poster filename cannot be empty.")

        candidate = (self._base_dir / cleaned_name).resolve()
        if not candidate.is_relative_to(self._base_dir):
            raise StorageError(
                f"Invalid poster path {poster_filename!r}: escapes base directory."
            )

        if not candidate.is_file():
            raise PosterNotFoundError(
                f"Local poster file was not found: {candidate}"
            )

        try:
            content = candidate.read_bytes()
        except OSError as exc:
            raise StorageError(f"Failed to read local poster {candidate}: {exc}") from exc

        if not content:
            raise StorageError(f"Local poster {candidate} is empty (0 bytes).")

        return PosterAsset(
            object_name=str(candidate),
            filename=candidate.name,
            content=content,
            content_type=infer_content_type(candidate.name, None),
        )


class GoogleDrivePosterStorageClient:
    """Downloads poster images from a Google Drive folder using the Drive v3 API."""

    def __init__(
        self,
        *,
        folder_id: str,
        service: Any | None = None,
    ) -> None:
        self._folder_id = folder_id.strip()
        self._service = service

    def _get_service(self) -> Any:
        if self._service is None:
            credentials, _ = google.auth.default(scopes=list(DRIVE_READONLY_SCOPES))
            self._service = build(
                "drive",
                "v3",
                credentials=credentials,
                cache_discovery=False,
            )
        return self._service

    def fetch_poster(self, poster_filename: str) -> PosterAsset:
        """Find poster_filename inside the configured Drive folder and download its bytes."""
        cleaned_name = PurePosixPath(poster_filename.strip().lstrip("/")).name
        if not cleaned_name:
            raise PosterNotFoundError("Poster filename cannot be empty.")

        escaped_name = cleaned_name.replace("\\", "\\\\").replace("'", "\\'")
        query = (
            f"name = '{escaped_name}' and '{self._folder_id}' in parents "
            "and trashed = false"
        )

        try:
            service = self._get_service()
            listing = (
                service.files()
                .list(
                    q=query,
                    fields="files(id, name, mimeType)",
                    pageSize=2,
                    supportsAllDrives=True,
                    includeItemsFromAllDrives=True,
                )
                .execute()
            )
            files = listing.get("files", [])
            if not files:
                raise PosterNotFoundError(
                    f"Poster {cleaned_name!r} was not found in Google Drive folder {self._folder_id!r}."
                )
            if len(files) > 1:
                raise StorageError(
                    f"Multiple files named {cleaned_name!r} were found in Google Drive "
                    f"folder {self._folder_id!r}. Keep poster filenames unique."
                )

            target = files[0]
            file_id = target["id"]
            request = service.files().get_media(fileId=file_id, supportsAllDrives=True)
            buffer = io.BytesIO()
            downloader = MediaIoBaseDownload(buffer, request)
            done = False
            while not done:
                _, done = downloader.next_chunk()
            content = buffer.getvalue()
        except PosterNotFoundError:
            raise
        except HttpError as exc:
            raise StorageError(
                f"Google Drive API error downloading {cleaned_name!r}: {exc}"
            ) from exc
        except Exception as exc:
            raise StorageError(
                f"Failed to download {cleaned_name!r} from Google Drive: {exc}"
            ) from exc

        if not content:
            raise StorageError(
                f"Google Drive poster {cleaned_name!r} (id={file_id}) is empty (0 bytes)."
            )

        content_type = infer_content_type(cleaned_name, target.get("mimeType"))
        return PosterAsset(
            object_name=f"gdrive://{self._folder_id}/{cleaned_name}",
            filename=cleaned_name,
            content=content,
            content_type=content_type,
        )
