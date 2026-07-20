from hashlib import sha256
from io import BytesIO
import os

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

os.environ.setdefault("APP_NAME", "Finalyst Test")
os.environ.setdefault("SECRET_KEY", "test-secret")
os.environ.setdefault("DATABASE_URL", "sqlite:///:memory:")
os.environ.setdefault("GROQ_API_KEY", "not-configured")
os.environ.setdefault("CORS_ORIGINS", "http://localhost:5173")

from app.database import Base
from app.models import Artifact, Report
from app.services import artifact_service
from app.services.artifact_service import (
    delete_report_artifacts,
    materialize_artifact,
    upload_report_artifact,
)
from app.services.artifact_store import LocalArtifactStore, S3ArtifactStore
from app.services.artifact_types import EXTRACTED_JSON, ML_DATA_JSON, report_artifact_key


class FakeS3Client:
    def __init__(self):
        self.objects = {}
        self.upload = None
        self.deleted = None
        self.presign = None

    def upload_fileobj(self, source, bucket, key, ExtraArgs):
        payload = source.read()
        self.objects[(bucket, key)] = payload
        self.upload = {
            "bucket": bucket,
            "key": key,
            "extra_args": ExtraArgs,
        }

    def download_fileobj(self, bucket, key, destination):
        destination.write(self.objects[(bucket, key)])

    def delete_object(self, *, Bucket, Key):
        self.objects.pop((Bucket, Key), None)
        self.deleted = {"bucket": Bucket, "key": Key}

    def generate_presigned_url(self, operation, *, Params, ExpiresIn):
        self.presign = {
            "operation": operation,
            "params": Params,
            "expires_in": ExpiresIn,
        }
        return "https://artifacts.example/download"


def test_local_store_round_trip_and_metadata(tmp_path):
    payload = b"durable report bytes"
    store = LocalArtifactStore(tmp_path)

    stored = store.upload("users/7/reports/42/source.pdf", payload, "application/pdf")

    assert stored.storage_key == "users/7/reports/42/source.pdf"
    assert stored.content_type == "application/pdf"
    assert stored.size == len(payload)
    assert stored.checksum == sha256(payload).hexdigest()

    destination = BytesIO()
    store.download(stored.storage_key, destination)
    assert destination.read() == payload

    store.delete(stored.storage_key)
    store.delete(stored.storage_key)
    assert not (tmp_path / "users" / "7" / "reports" / "42" / "source.pdf").exists()


@pytest.mark.parametrize(
    "storage_key",
    ["", "/", "../secret", "users/7/../secret", "users//report.pdf"],
)
def test_local_store_rejects_unsafe_keys(tmp_path, storage_key):
    store = LocalArtifactStore(tmp_path)

    with pytest.raises(ValueError, match="Invalid artifact storage key"):
        store.upload(storage_key, b"payload")


def test_s3_store_encrypts_uploads_and_returns_presigned_downloads():
    payload = b"generated workbook"
    client = FakeS3Client()
    store = S3ArtifactStore(
        bucket="private-artifacts",
        region="ap-south-1",
        server_side_encryption="aws:kms",
        kms_key_id="alias/finalyst",
        client=client,
    )

    stored = store.upload(
        "users/7/reports/42/financials.xlsx",
        BytesIO(payload),
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )

    assert stored.size == len(payload)
    assert stored.checksum == sha256(payload).hexdigest()
    assert client.upload["extra_args"] == {
        "ContentType": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        "ServerSideEncryption": "aws:kms",
        "Metadata": {"sha256": stored.checksum},
        "SSEKMSKeyId": "alias/finalyst",
    }

    destination = BytesIO()
    store.download(stored.storage_key, destination)
    assert destination.read() == payload

    url = store.create_download_url(
        stored.storage_key,
        expires_in=120,
        filename='financials\r\n".xlsx',
    )
    assert url == "https://artifacts.example/download"
    assert client.presign == {
        "operation": "get_object",
        "params": {
            "Bucket": "private-artifacts",
            "Key": "users/7/reports/42/financials.xlsx",
            "ResponseContentDisposition": 'attachment; filename="financials.xlsx"',
        },
        "expires_in": 120,
    }

    store.delete(stored.storage_key)
    assert client.deleted == {
        "bucket": "private-artifacts",
        "key": "users/7/reports/42/financials.xlsx",
    }


def test_report_artifact_keys_are_canonical():
    assert (
        report_artifact_key(7, 42, EXTRACTED_JSON)
        == "users/7/reports/42/extracted.json"
    )
    assert report_artifact_key(7, 42, ML_DATA_JSON) == (
        "users/7/reports/42/ml-data.json"
    )


def test_artifact_service_registers_replaces_materializes_and_deletes(
    tmp_path, monkeypatch
):
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine)()
    store = LocalArtifactStore(tmp_path)
    monkeypatch.setattr(artifact_service, "get_artifact_store", lambda: store)

    report = Report(
        user_id=7,
        company_name="Example Co",
        filename="annual-report.pdf",
        file_type="pdf",
    )
    db.add(report)
    db.flush()

    artifact = upload_report_artifact(
        db,
        report.id,
        report.user_id,
        EXTRACTED_JSON,
        b'{"revenue": 100}',
    )
    artifact_id = artifact.id
    db.commit()

    assert db.query(Artifact).one().storage_key == (
        f"users/{report.user_id}/reports/{report.id}/extracted.json"
    )
    with materialize_artifact(
        db, report.id, report.user_id, EXTRACTED_JSON, suffix=".json"
    ) as path:
        with open(path, "rb") as materialized:
            assert materialized.read() == b'{"revenue": 100}'

    replacement = upload_report_artifact(
        db,
        report.id,
        report.user_id,
        EXTRACTED_JSON,
        b'{"revenue": 125}',
    )
    db.commit()
    assert replacement.id == artifact_id

    delete_report_artifacts(db, report.id, report.user_id)
    db.commit()
    assert db.query(Artifact).count() == 0
    assert not (
        tmp_path
        / "users"
        / str(report.user_id)
        / "reports"
        / str(report.id)
        / "extracted.json"
    ).exists()

    db.close()
