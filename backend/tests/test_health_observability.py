import asyncio
from io import StringIO
import json
import logging
import os

import pytest
from fastapi import HTTPException

os.environ.setdefault("APP_NAME", "Finalyst Test")
os.environ.setdefault("SECRET_KEY", "test-secret")
os.environ.setdefault("DATABASE_URL", "sqlite:///:memory:")
os.environ.setdefault("GROQ_API_KEY", "not-configured")
os.environ.setdefault("CORS_ORIGINS", "http://localhost:5173")

from app.observability import JsonFormatter, log_context
from app.routes import health


class WorkingConnection:
    def __enter__(self):
        return self

    def __exit__(self, *args):
        return None

    def execute(self, statement):
        assert str(statement) == "SELECT 1"


class WorkingEngine:
    def connect(self):
        return WorkingConnection()


class FailingEngine:
    def connect(self):
        raise RuntimeError("database offline")


def test_liveness_does_not_depend_on_external_services():
    assert asyncio.run(health.liveness()) == {"status": "live"}


def test_readiness_executes_database_probe(monkeypatch):
    monkeypatch.setattr(health, "engine", WorkingEngine())
    assert asyncio.run(health.readiness()) == {
        "status": "ready",
        "checks": {"postgresql": "ok"},
    }


def test_readiness_returns_503_without_leaking_database_error(monkeypatch):
    monkeypatch.setattr(health, "engine", FailingEngine())
    with pytest.raises(HTTPException) as exc_info:
        asyncio.run(health.readiness())
    assert exc_info.value.status_code == 503
    assert exc_info.value.detail == "database unavailable"


def test_json_logs_always_include_cloud_correlation_fields():
    stream = StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(JsonFormatter())
    logger = logging.getLogger("test.cloud.logs")
    logger.handlers = [handler]
    logger.propagate = False
    logger.setLevel(logging.INFO)

    with log_context(
        request_id="request-1",
        report_id=42,
        job_id="job-1",
        stage="extracting",
    ):
        logger.info("stage complete", extra={"duration_ms": 12.5})

    record = json.loads(stream.getvalue())
    assert record["request_id"] == "request-1"
    assert record["report_id"] == 42
    assert record["job_id"] == "job-1"
    assert record["stage"] == "extracting"
    assert record["duration_ms"] == 12.5
