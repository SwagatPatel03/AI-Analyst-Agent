"""Database-aware operations for report artifacts."""

from __future__ import annotations

from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Iterator, Optional

from sqlalchemy.orm import Session

from app.config import settings
from app.models.artifact import Artifact
from app.services.artifact_store import (
    ArtifactStore,
    LocalArtifactStore,
    S3ArtifactStore,
    UploadSource,
)
from app.services.artifact_types import (
    CONTENT_TYPES,
    EXTRACTED_JSON,
    FILENAMES,
    FINANCIALS_XLSX,
    ML_DATA_JSON,
    REPORT_HTML,
    REPORT_MARKDOWN,
    REPORT_PDF,
    SOURCE_PDF,
    report_artifact_key,
)


def artifact_download_filename(artifact: Artifact) -> str:
    """Return a safe filename derived from trusted artifact metadata."""
    if artifact.artifact_type.startswith("visualization:"):
        name = Path(artifact.storage_key).name
        return name if name else "visualization.html"
    return FILENAMES.get(artifact.artifact_type, "artifact.bin")


@lru_cache(maxsize=1)
def get_artifact_store() -> ArtifactStore:
    backend = settings.ARTIFACT_STORE.strip().lower()
    if backend == "local":
        return LocalArtifactStore(settings.ARTIFACT_LOCAL_ROOT)
    if backend == "s3":
        return S3ArtifactStore(
            bucket=settings.AWS_S3_BUCKET or "",
            region=settings.AWS_S3_REGION,
            endpoint_url=settings.AWS_S3_ENDPOINT_URL,
            server_side_encryption=settings.AWS_S3_SERVER_SIDE_ENCRYPTION,
            kms_key_id=settings.AWS_S3_KMS_KEY_ID,
        )
    raise ValueError("ARTIFACT_STORE must be either 'local' or 's3'")


def find_artifact(
    db: Session,
    report_id: int,
    user_id: int,
    artifact_type: str,
) -> Optional[Artifact]:
    return db.query(Artifact).filter(
        Artifact.report_id == report_id,
        Artifact.user_id == user_id,
        Artifact.artifact_type == artifact_type,
    ).first()


def upload_report_artifact(
    db: Session,
    report_id: int,
    user_id: int,
    artifact_type: str,
    source: UploadSource,
    *,
    storage_key: Optional[str] = None,
    content_type: Optional[str] = None,
) -> Artifact:
    key = storage_key or report_artifact_key(user_id, report_id, artifact_type)
    media_type = content_type or CONTENT_TYPES.get(artifact_type, "application/octet-stream")
    stored = get_artifact_store().upload(key, source, media_type)
    artifact = find_artifact(db, report_id, user_id, artifact_type)
    if artifact is None:
        artifact = Artifact(
            report_id=report_id,
            user_id=user_id,
            artifact_type=artifact_type,
        )
        db.add(artifact)
    artifact.storage_key = stored.storage_key
    artifact.content_type = stored.content_type
    artifact.size = stored.size
    artifact.checksum = stored.checksum
    db.flush()
    return artifact


def delete_report_artifacts(db: Session, report_id: int, user_id: int) -> None:
    artifacts = db.query(Artifact).filter(
        Artifact.report_id == report_id,
        Artifact.user_id == user_id,
    ).all()
    store = get_artifact_store()
    for artifact in artifacts:
        store.delete(artifact.storage_key)
        db.delete(artifact)


@contextmanager
def materialize_artifact(
    db: Session,
    report_id: int,
    user_id: int,
    artifact_type: str,
    suffix: str = "",
) -> Iterator[str]:
    artifact = find_artifact(db, report_id, user_id, artifact_type)
    if artifact is None:
        raise FileNotFoundError(f"Artifact {artifact_type} was not found")
    temporary = NamedTemporaryFile(prefix="finalyst-", suffix=suffix, delete=False)
    path = Path(temporary.name)
    try:
        with temporary:
            get_artifact_store().download(artifact.storage_key, temporary)
        yield str(path)
    finally:
        path.unlink(missing_ok=True)
