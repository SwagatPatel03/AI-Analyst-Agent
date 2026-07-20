"""Object storage backends for persistent report artifacts."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path, PurePosixPath
from typing import BinaryIO, Optional, Union


UploadSource = Union[bytes, bytearray, BinaryIO, str, Path]


@dataclass(frozen=True)
class StoredObject:
    """Metadata calculated while an object is uploaded."""

    storage_key: str
    content_type: str
    size: int
    checksum: str


class ArtifactStore(ABC):
    """Storage interface used by the API and background workers."""

    @abstractmethod
    def upload(
        self,
        storage_key: str,
        source: UploadSource,
        content_type: str = "application/octet-stream",
    ) -> StoredObject:
        """Upload an object and return its persisted metadata."""

    @abstractmethod
    def download(self, storage_key: str, destination: BinaryIO) -> None:
        """Download an object into a writable binary file-like object."""

    @abstractmethod
    def delete(self, storage_key: str) -> None:
        """Delete an object. Implementations must tolerate a missing object."""

    @abstractmethod
    def create_download_url(
        self,
        storage_key: str,
        expires_in: int = 300,
        filename: Optional[str] = None,
    ) -> Optional[str]:
        """Create an expiring direct URL, or None when the backend is API-proxied."""


def _normalise_key(storage_key: str) -> str:
    """Validate that an object key is relative and cannot escape a local root."""
    key = storage_key.replace("\\", "/")
    if not key or key.startswith("/"):
        raise ValueError("Invalid artifact storage key")
    segments = key.split("/")
    if any(segment in ("", ".", "..") for segment in segments):
        raise ValueError("Invalid artifact storage key")
    path = PurePosixPath(key)
    return str(path)


def _copy_source(source: UploadSource, destination: BinaryIO) -> tuple[int, str]:
    digest = sha256()
    size = 0

    def write_chunks(stream: BinaryIO) -> None:
        nonlocal size
        while True:
            chunk = stream.read(1024 * 1024)
            if not chunk:
                break
            destination.write(chunk)
            digest.update(chunk)
            size += len(chunk)

    if isinstance(source, (bytes, bytearray)):
        data = bytes(source)
        destination.write(data)
        digest.update(data)
        size = len(data)
    elif isinstance(source, (str, Path)):
        with Path(source).open("rb") as stream:
            write_chunks(stream)
    else:
        write_chunks(source)

    return size, digest.hexdigest()


class LocalArtifactStore(ArtifactStore):
    """Filesystem-backed storage for development and single-machine deployments."""

    def __init__(self, root: Union[str, Path]):
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def _path(self, storage_key: str) -> Path:
        key = _normalise_key(storage_key)
        path = (self.root / Path(*PurePosixPath(key).parts)).resolve()
        if self.root != path and self.root not in path.parents:
            raise ValueError("Artifact key escapes the configured local root")
        return path

    def upload(
        self,
        storage_key: str,
        source: UploadSource,
        content_type: str = "application/octet-stream",
    ) -> StoredObject:
        key = _normalise_key(storage_key)
        destination_path = self._path(key)
        destination_path.parent.mkdir(parents=True, exist_ok=True)
        temporary_path = destination_path.with_name(f".{destination_path.name}.uploading")
        try:
            with temporary_path.open("wb") as destination:
                size, checksum = _copy_source(source, destination)
            temporary_path.replace(destination_path)
        finally:
            temporary_path.unlink(missing_ok=True)
        return StoredObject(key, content_type, size, checksum)

    def download(self, storage_key: str, destination: BinaryIO) -> None:
        with self._path(storage_key).open("rb") as source:
            while True:
                chunk = source.read(1024 * 1024)
                if not chunk:
                    break
                destination.write(chunk)
        destination.seek(0)

    def delete(self, storage_key: str) -> None:
        self._path(storage_key).unlink(missing_ok=True)

    def create_download_url(
        self,
        storage_key: str,
        expires_in: int = 300,
        filename: Optional[str] = None,
    ) -> Optional[str]:
        # Local files remain private and are streamed by the authenticated API.
        _normalise_key(storage_key)
        return None


class S3ArtifactStore(ArtifactStore):
    """Private, encrypted S3 object storage for production."""

    def __init__(
        self,
        bucket: str,
        region: Optional[str] = None,
        endpoint_url: Optional[str] = None,
        server_side_encryption: str = "AES256",
        kms_key_id: Optional[str] = None,
        client=None,
    ):
        if not bucket:
            raise ValueError("S3 bucket is required")
        if client is None:
            import boto3

            client = boto3.client("s3", region_name=region, endpoint_url=endpoint_url)
        self.client = client
        self.bucket = bucket
        self.server_side_encryption = server_side_encryption
        self.kms_key_id = kms_key_id

    def upload(
        self,
        storage_key: str,
        source: UploadSource,
        content_type: str = "application/octet-stream",
    ) -> StoredObject:
        from tempfile import SpooledTemporaryFile

        key = _normalise_key(storage_key)
        with SpooledTemporaryFile(max_size=8 * 1024 * 1024, mode="w+b") as staged:
            size, checksum = _copy_source(source, staged)
            staged.seek(0)
            extra_args = {
                "ContentType": content_type,
                "ServerSideEncryption": self.server_side_encryption,
                "Metadata": {"sha256": checksum},
            }
            if self.server_side_encryption == "aws:kms" and self.kms_key_id:
                extra_args["SSEKMSKeyId"] = self.kms_key_id
            self.client.upload_fileobj(staged, self.bucket, key, ExtraArgs=extra_args)
        return StoredObject(key, content_type, size, checksum)

    def download(self, storage_key: str, destination: BinaryIO) -> None:
        self.client.download_fileobj(self.bucket, _normalise_key(storage_key), destination)
        destination.seek(0)

    def delete(self, storage_key: str) -> None:
        self.client.delete_object(Bucket=self.bucket, Key=_normalise_key(storage_key))

    def create_download_url(
        self,
        storage_key: str,
        expires_in: int = 300,
        filename: Optional[str] = None,
    ) -> Optional[str]:
        params = {"Bucket": self.bucket, "Key": _normalise_key(storage_key)}
        if filename:
            safe_filename = filename.replace('"', "").replace("\r", "").replace("\n", "")
            params["ResponseContentDisposition"] = f'attachment; filename="{safe_filename}"'
        return self.client.generate_presigned_url(
            "get_object",
            Params=params,
            ExpiresIn=expires_in,
        )
