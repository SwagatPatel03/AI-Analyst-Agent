import asyncio
from io import BytesIO
import json
import os
from pathlib import Path
import sys
import threading
from types import SimpleNamespace
from types import ModuleType

import pytest
from fastapi import HTTPException, UploadFile
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from starlette.datastructures import Headers

os.environ.setdefault("APP_NAME", "Finalyst Test")
os.environ.setdefault("SECRET_KEY", "test-secret")
os.environ.setdefault("DATABASE_URL", "sqlite:///:memory:")
os.environ.setdefault("GROQ_API_KEY", "not-configured")
os.environ.setdefault("CORS_ORIGINS", "http://localhost:5173")

from app.config import settings
from app.database import Base
from app.models import Artifact, ProcessingJob, Report

fake_auth_route = ModuleType("app.routes.auth")
fake_auth_route.oauth2_scheme = lambda: None
fake_auth_service = ModuleType("app.services.auth_service")
fake_auth_service.get_current_user = lambda session, token: None
sys.modules.setdefault("app.routes.auth", fake_auth_route)
sys.modules.setdefault("app.services.auth_service", fake_auth_service)

from app.routes import jobs as jobs_route
from app.routes import upload as upload_route
from app.services import artifact_service, job_queue, report_processing
from app.services.artifact_service import SOURCE_PDF, upload_report_artifact
from app.services.artifact_store import LocalArtifactStore
from app.services.report_processing import RetryableProcessingError, process_report
from app.workers import report_worker


class FakeExtractor:
    def extract_from_pdf(self, source_path, company_name):
        assert Path(source_path).read_bytes() == b"source-pdf"
        return {
            "financial_data": {"company_name": company_name, "revenue": 100},
            "ml_ready_data": {"features": [1, 2, 3]},
        }

    def save_extracted_data(self, data, output_path):
        Path(output_path).write_text(json.dumps(data), encoding="utf-8")


class FailingExtractor(FakeExtractor):
    def extract_from_pdf(self, source_path, company_name):
        raise RuntimeError("temporary extraction failure")


class FakeValidator:
    def validate_and_clean(self, data):
        return {**data, "validated": True}


class FakeExcelGenerator:
    def generate_excel(self, data, output_path):
        Path(output_path).write_bytes(b"generated-workbook")


class FakeSqsClient:
    def __init__(self):
        self.sent = None
        self.deleted = []
        self.visibility_changes = []

    def send_message(self, **kwargs):
        self.sent = kwargs
        return {"MessageId": "message-1"}

    def delete_message(self, **kwargs):
        self.deleted.append(kwargs)

    def change_message_visibility(self, **kwargs):
        self.visibility_changes.append(kwargs)


def create_job_database(tmp_path, monkeypatch):
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine)
    db = session_factory()
    store = LocalArtifactStore(tmp_path)
    monkeypatch.setattr(artifact_service, "get_artifact_store", lambda: store)
    monkeypatch.setattr(report_processing, "SessionLocal", session_factory)
    monkeypatch.setattr(report_worker, "SessionLocal", session_factory)

    report = Report(
        user_id=7,
        company_name="Example Co",
        filename="annual-report.pdf",
        file_type="pdf",
        status="queued",
    )
    db.add(report)
    db.flush()
    source = upload_report_artifact(
        db,
        report.id,
        report.user_id,
        SOURCE_PDF,
        b"source-pdf",
        content_type="application/pdf",
    )
    report.file_path = source.storage_key
    job = ProcessingJob(report_id=report.id, status="queued", stage="queued")
    db.add(job)
    db.commit()
    result = (session_factory, report.id, job.id)
    db.close()
    return result


def create_empty_database(tmp_path, monkeypatch):
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine)
    store = LocalArtifactStore(tmp_path)
    monkeypatch.setattr(artifact_service, "get_artifact_store", lambda: store)
    return session_factory


def make_upload_file():
    return UploadFile(
        filename="annual-report.pdf",
        file=BytesIO(b"source-pdf"),
        headers=Headers({"content-type": "application/pdf"}),
    )


def test_processing_job_model_contains_the_requested_fields():
    assert set(ProcessingJob.__table__.columns.keys()) == {
        "id",
        "report_id",
        "status",
        "stage",
        "progress",
        "attempts",
        "error_code",
        "error_message",
        "started_at",
        "finished_at",
    }


def test_get_job_returns_owned_job_and_hides_unowned_job(tmp_path, monkeypatch):
    session_factory = create_empty_database(tmp_path, monkeypatch)
    db = session_factory()
    report = Report(
        user_id=7,
        company_name="Example Co",
        filename="annual-report.pdf",
        file_type="pdf",
        status="queued",
    )
    db.add(report)
    db.flush()
    job = ProcessingJob(report_id=report.id, status="queued", stage="queued")
    db.add(job)
    db.commit()

    monkeypatch.setattr(
        jobs_route.auth_service,
        "get_current_user",
        lambda session, token: SimpleNamespace(id=7),
    )
    response = asyncio.run(jobs_route.get_job(job.id, token="token", db=db))
    assert response["id"] == job.id
    assert response["report_id"] == report.id
    assert response["status"] == "queued"

    monkeypatch.setattr(
        jobs_route.auth_service,
        "get_current_user",
        lambda session, token: SimpleNamespace(id=8),
    )
    with pytest.raises(HTTPException) as exc_info:
        asyncio.run(jobs_route.get_job(job.id, token="token", db=db))
    assert exc_info.value.status_code == 404
    db.close()


def test_upload_stores_source_creates_job_enqueues_and_returns_202_payload(
    tmp_path, monkeypatch
):
    session_factory = create_empty_database(tmp_path, monkeypatch)
    db = session_factory()
    queued = []
    monkeypatch.setattr(
        upload_route.auth_service,
        "get_current_user",
        lambda session, token: SimpleNamespace(id=7),
    )
    monkeypatch.setattr(
        upload_route, "enqueue_processing_job", lambda job_id: queued.append(job_id)
    )

    response = asyncio.run(
        upload_route.upload_report(
            file=make_upload_file(),
            company_name="Example Co",
            report_year=2025,
            token="token",
            db=db,
        )
    )

    job = db.query(ProcessingJob).one()
    report = db.query(Report).one()
    assert response["job_id"] == job.id
    assert response["report_id"] == report.id
    assert response["status"] == "queued"
    assert queued == [job.id]
    assert report.status == "queued"
    assert {artifact.artifact_type for artifact in report.artifacts} == {"source_pdf"}
    db.close()


def test_upload_marks_job_failed_when_queue_publication_fails(tmp_path, monkeypatch):
    session_factory = create_empty_database(tmp_path, monkeypatch)
    db = session_factory()
    monkeypatch.setattr(
        upload_route.auth_service,
        "get_current_user",
        lambda session, token: SimpleNamespace(id=7),
    )

    def fail_to_enqueue(job_id):
        raise RuntimeError("SQS unavailable")

    monkeypatch.setattr(upload_route, "enqueue_processing_job", fail_to_enqueue)

    with pytest.raises(HTTPException) as exc_info:
        asyncio.run(
            upload_route.upload_report(
                file=make_upload_file(),
                company_name="Example Co",
                report_year=2025,
                token="token",
                db=db,
            )
        )

    db.expire_all()
    job = db.query(ProcessingJob).one()
    report = db.query(Report).one()
    assert exc_info.value.status_code == 503
    assert job.status == "failed"
    assert job.error_code == "QUEUE_PUBLISH_FAILED"
    assert report.status == "failed"
    db.close()


def test_process_report_materializes_source_and_completes(tmp_path, monkeypatch):
    session_factory, report_id, job_id = create_job_database(tmp_path, monkeypatch)
    monkeypatch.setattr(
        report_processing,
        "get_processing_services",
        lambda: (FakeExtractor(), FakeValidator(), FakeExcelGenerator()),
    )

    process_report(job_id, report_id)

    db = session_factory()
    job = db.query(ProcessingJob).filter(ProcessingJob.id == job_id).one()
    report = db.query(Report).filter(Report.id == report_id).one()
    artifact_types = {
        row.artifact_type
        for row in db.query(Artifact).filter(Artifact.report_id == report_id).all()
    }
    assert job.status == "completed"
    assert job.stage == "completed"
    assert job.progress == 100
    assert job.attempts == 1
    assert job.started_at is not None
    assert job.finished_at is not None
    assert report.status == "completed"
    assert artifact_types == {
        "source_pdf",
        "extracted_json",
        "ml_data_json",
        "financials_xlsx",
    }
    db.close()

    process_report(job_id, report_id)
    db = session_factory()
    assert db.query(ProcessingJob).filter(ProcessingJob.id == job_id).one().attempts == 1
    db.close()


def test_process_report_retries_then_marks_terminal_failure(tmp_path, monkeypatch):
    session_factory, report_id, job_id = create_job_database(tmp_path, monkeypatch)
    monkeypatch.setattr(
        report_processing,
        "get_processing_services",
        lambda: (FailingExtractor(), FakeValidator(), FakeExcelGenerator()),
    )
    monkeypatch.setattr(settings, "SQS_MAX_ATTEMPTS", 2)

    with pytest.raises(RetryableProcessingError):
        process_report(job_id, report_id)

    db = session_factory()
    first_attempt = db.query(ProcessingJob).filter(ProcessingJob.id == job_id).one()
    assert first_attempt.status == "queued"
    assert first_attempt.stage == "retrying"
    assert first_attempt.attempts == 1
    db.close()

    process_report(job_id, report_id)

    db = session_factory()
    failed_job = db.query(ProcessingJob).filter(ProcessingJob.id == job_id).one()
    failed_report = db.query(Report).filter(Report.id == report_id).one()
    assert failed_job.status == "failed"
    assert failed_job.stage == "failed"
    assert failed_job.attempts == 2
    assert failed_job.error_code == "PROCESSING_FAILED"
    assert failed_job.finished_at is not None
    assert failed_report.status == "failed"
    db.close()


def test_queue_message_contains_only_the_durable_job_id(monkeypatch):
    client = FakeSqsClient()
    monkeypatch.setattr(settings, "AWS_SQS_QUEUE_URL", "https://sqs.example/jobs")
    monkeypatch.setattr(job_queue, "get_sqs_client", lambda: client)

    message_id = job_queue.enqueue_processing_job("job-123")

    assert message_id == "message-1"
    assert client.sent == {
        "QueueUrl": "https://sqs.example/jobs",
        "MessageBody": '{"job_id": "job-123"}',
    }


def test_worker_deletes_message_after_success(tmp_path, monkeypatch):
    _, _, job_id = create_job_database(tmp_path, monkeypatch)
    client = FakeSqsClient()
    calls = []
    monkeypatch.setattr(settings, "AWS_SQS_QUEUE_URL", "https://sqs.example/jobs")
    monkeypatch.setattr(
        report_worker,
        "process_report",
        lambda queued_job_id, report_id: calls.append((queued_job_id, report_id)),
    )

    report_worker.handle_message(
        client,
        {"Body": json.dumps({"job_id": job_id}), "ReceiptHandle": "receipt-1"},
    )

    assert calls and calls[0][0] == job_id
    assert client.deleted == [
        {"QueueUrl": "https://sqs.example/jobs", "ReceiptHandle": "receipt-1"}
    ]
    assert client.visibility_changes == []


def test_worker_extends_visibility_during_long_running_processing(
    tmp_path, monkeypatch
):
    _, _, job_id = create_job_database(tmp_path, monkeypatch)
    client = FakeSqsClient()
    visibility_extended = threading.Event()
    original_change_visibility = client.change_message_visibility
    monkeypatch.setattr(settings, "AWS_SQS_QUEUE_URL", "https://sqs.example/jobs")
    monkeypatch.setattr(settings, "SQS_VISIBILITY_TIMEOUT", 900)
    monkeypatch.setattr(settings, "SQS_VISIBILITY_HEARTBEAT_SECONDS", 0.01)

    def record_visibility_change(**kwargs):
        original_change_visibility(**kwargs)
        visibility_extended.set()

    def process_long_running_report(queued_job_id, report_id):
        assert queued_job_id == job_id
        assert visibility_extended.wait(timeout=1)

    monkeypatch.setattr(client, "change_message_visibility", record_visibility_change)
    monkeypatch.setattr(
        report_worker, "process_report", process_long_running_report
    )

    report_worker.handle_message(
        client,
        {"Body": json.dumps({"job_id": job_id}), "ReceiptHandle": "receipt-long"},
    )

    assert client.visibility_changes
    assert client.visibility_changes[0] == {
        "QueueUrl": "https://sqs.example/jobs",
        "ReceiptHandle": "receipt-long",
        "VisibilityTimeout": 900,
    }
    assert client.deleted == [
        {"QueueUrl": "https://sqs.example/jobs", "ReceiptHandle": "receipt-long"}
    ]


def test_worker_keeps_message_for_retry(tmp_path, monkeypatch):
    _, _, job_id = create_job_database(tmp_path, monkeypatch)
    client = FakeSqsClient()
    monkeypatch.setattr(settings, "AWS_SQS_QUEUE_URL", "https://sqs.example/jobs")
    monkeypatch.setattr(settings, "SQS_VISIBILITY_TIMEOUT", 120)

    def fail_once(queued_job_id, report_id):
        raise RetryableProcessingError("retry")

    monkeypatch.setattr(report_worker, "process_report", fail_once)
    report_worker.handle_message(
        client,
        {"Body": json.dumps({"job_id": job_id}), "ReceiptHandle": "receipt-2"},
    )

    assert client.deleted == []
    assert client.visibility_changes == [
        {
            "QueueUrl": "https://sqs.example/jobs",
            "ReceiptHandle": "receipt-2",
            "VisibilityTimeout": 120,
        }
    ]
