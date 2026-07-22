"""End-to-end contract for the cloud report-processing path."""

import json
import os
from pathlib import Path
import sys
from types import ModuleType

import boto3
from fastapi import FastAPI
from fastapi.testclient import TestClient
from moto import mock_aws
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

os.environ.setdefault("APP_NAME", "Finalyst Test")
os.environ.setdefault("SECRET_KEY", "test-secret")
os.environ.setdefault("DATABASE_URL", "sqlite:///:memory:")
os.environ.setdefault("GROQ_API_KEY", "not-configured")
os.environ.setdefault("CORS_ORIGINS", "http://localhost:5173")
os.environ.setdefault("AWS_ACCESS_KEY_ID", "test")
os.environ.setdefault("AWS_SECRET_ACCESS_KEY", "test")

# Keep this infrastructure test independent of password/JWT dependencies. The
# route-level ownership checks still execute against a deterministic user.
fake_auth_route = ModuleType("app.routes.auth")
fake_auth_route.oauth2_scheme = lambda: None
fake_auth_service = ModuleType("app.services.auth_service")
fake_auth_service.get_current_user = lambda session, token: None
sys.modules.setdefault("app.routes.auth", fake_auth_route)
sys.modules.setdefault("app.services.auth_service", fake_auth_service)

from app.config import settings
from app.database import Base, get_db
from app.models import Artifact, User
from app.routes import artifacts, jobs, upload
from app.services import artifact_service, job_queue, report_processing
from app.services.artifact_store import LocalArtifactStore
from app.workers import report_worker


class EndToEndExtractor:
    def extract_from_pdf(self, source_path, company_name):
        assert Path(source_path).read_bytes() == b"%PDF-1.4 cloud-ready-test"
        return {
            "financial_data": {"company_name": company_name, "revenue": 100},
            "ml_ready_data": {"features": [1, 2, 3]},
        }

    def save_extracted_data(self, data, output_path):
        Path(output_path).write_text(json.dumps(data), encoding="utf-8")


class EndToEndValidator:
    def validate_and_clean(self, data):
        return {**data, "validated": True}


class EndToEndExcelGenerator:
    def generate_excel(self, data, output_path):
        Path(output_path).write_bytes(b"cloud-ready-workbook")


def test_upload_sqs_worker_completion_and_artifact_download(tmp_path, monkeypatch):
    """Exercise every boundary from HTTP upload through authenticated download."""
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine)
    db = session_factory()
    db.add(
        User(
            id=7,
            email="cloud@example.com",
            username="cloud-user",
            hashed_password="unused",
        )
    )
    db.commit()
    db.close()

    store = LocalArtifactStore(tmp_path / "artifacts")
    monkeypatch.setattr(artifact_service, "get_artifact_store", lambda: store)
    monkeypatch.setattr(artifacts, "get_artifact_store", lambda: store)
    monkeypatch.setattr(report_processing, "SessionLocal", session_factory)
    monkeypatch.setattr(report_worker, "SessionLocal", session_factory)
    monkeypatch.setattr(
        report_processing,
        "get_processing_services",
        lambda: (
            EndToEndExtractor(),
            EndToEndValidator(),
            EndToEndExcelGenerator(),
        ),
    )
    authenticated_user = type("AuthenticatedUser", (), {"id": 7})()
    for route_module in (upload, jobs, artifacts):
        monkeypatch.setattr(
            route_module.auth_service,
            "get_current_user",
            lambda db, token: authenticated_user,
        )

    app = FastAPI()
    app.include_router(upload.router)
    app.include_router(jobs.router)
    app.include_router(artifacts.router)

    def override_database():
        session = session_factory()
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides[get_db] = override_database

    with mock_aws():
        sqs = boto3.client("sqs", region_name="ap-south-1")
        queue_url = sqs.create_queue(QueueName="finalyst-report-jobs")["QueueUrl"]
        monkeypatch.setattr(settings, "AWS_S3_REGION", "ap-south-1")
        monkeypatch.setattr(settings, "AWS_SQS_QUEUE_URL", queue_url)
        monkeypatch.setattr(settings, "AWS_SQS_ENDPOINT_URL", None)
        monkeypatch.setattr(settings, "SQS_VISIBILITY_HEARTBEAT_SECONDS", 60)
        job_queue.get_sqs_client.cache_clear()

        client = TestClient(app)
        headers = {"Authorization": "Bearer integration-token"}
        upload_response = client.post(
            "/upload/report",
            headers=headers,
            data={"company_name": "Cloud Ready Co", "report_year": "2025"},
            files={"file": ("annual-report.pdf", b"%PDF-1.4 cloud-ready-test", "application/pdf")},
        )
        assert upload_response.status_code == 202
        queued = upload_response.json()

        received = sqs.receive_message(
            QueueUrl=queue_url,
            MaxNumberOfMessages=1,
            WaitTimeSeconds=1,
        )["Messages"]
        assert len(received) == 1
        assert json.loads(received[0]["Body"]) == {"job_id": queued["job_id"]}

        report_worker.handle_message(sqs, received[0])

        job_response = client.get(f"/jobs/{queued['job_id']}", headers=headers)
        assert job_response.status_code == 200
        assert job_response.json()["status"] == "completed"
        assert job_response.json()["stage"] == "completed"

        completed_db = session_factory()
        workbook = completed_db.query(Artifact).filter(
            Artifact.report_id == queued["report_id"],
            Artifact.artifact_type == "financials_xlsx",
        ).one()
        artifact_id = workbook.id
        completed_db.close()

        download_response = client.get(f"/artifacts/{artifact_id}", headers=headers)
        assert download_response.status_code == 200
        assert download_response.content == b"cloud-ready-workbook"
        assert "financials.xlsx" in download_response.headers["content-disposition"]

        assert "Messages" not in sqs.receive_message(
            QueueUrl=queue_url,
            MaxNumberOfMessages=1,
            WaitTimeSeconds=1,
        )

    job_queue.get_sqs_client.cache_clear()
    engine.dispose()
