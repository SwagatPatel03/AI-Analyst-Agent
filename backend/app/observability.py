"""Structured logging and correlation context for APIs and workers."""

from __future__ import annotations

import json
import logging
import sys
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone
from time import perf_counter
from typing import Iterator, Optional
from uuid import uuid4

from fastapi import Request

from app.config import settings


request_id_context: ContextVar[Optional[str]] = ContextVar("request_id", default=None)
report_id_context: ContextVar[Optional[object]] = ContextVar("report_id", default=None)
job_id_context: ContextVar[Optional[str]] = ContextVar("job_id", default=None)
stage_context: ContextVar[Optional[str]] = ContextVar("stage", default=None)


class JsonFormatter(logging.Formatter):
    """One-line JSON records suitable for stdout log collectors."""

    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            "request_id": getattr(record, "request_id", None) or request_id_context.get(),
            "report_id": getattr(record, "report_id", None) or report_id_context.get(),
            "job_id": getattr(record, "job_id", None) or job_id_context.get(),
            "stage": getattr(record, "stage", None) or stage_context.get(),
            "duration_ms": getattr(record, "duration_ms", None),
        }
        event = getattr(record, "event", None)
        if event:
            payload["event"] = event
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload, default=str, separators=(",", ":"))


def configure_logging() -> None:
    """Configure application and server logs as single-line JSON on stdout."""
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.handlers.clear()
    root.addHandler(handler)
    root.setLevel(settings.LOG_LEVEL.upper())
    for logger_name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        server_logger = logging.getLogger(logger_name)
        server_logger.handlers.clear()
        server_logger.propagate = True


@contextmanager
def log_context(
    *,
    request_id: Optional[str] = None,
    report_id: Optional[object] = None,
    job_id: Optional[str] = None,
    stage: Optional[str] = None,
) -> Iterator[None]:
    """Bind correlation fields for logs emitted inside a unit of work."""
    values = (
        (request_id_context, request_id),
        (report_id_context, report_id),
        (job_id_context, job_id),
        (stage_context, stage),
    )
    tokens = [(context, context.set(value)) for context, value in values if value is not None]
    try:
        yield
    finally:
        for context, token in reversed(tokens):
            context.reset(token)


async def request_logging_middleware(request: Request, call_next):
    """Correlate each request and report its status and elapsed time."""
    supplied_request_id = request.headers.get("x-request-id", "").strip()
    request_id = supplied_request_id[:128] if supplied_request_id else str(uuid4())
    started = perf_counter()
    token = request_id_context.set(request_id)
    response = None
    try:
        response = await call_next(request)
        return response
    finally:
        duration_ms = round((perf_counter() - started) * 1000, 2)
        logging.getLogger("finalyst.http").info(
            "%s %s",
            request.method,
            request.url.path,
            extra={
                "event": "http_request_completed",
                "stage": "request",
                "duration_ms": duration_ms,
                "request_id": request_id,
            },
        )
        if response is not None:
            response.headers["X-Request-ID"] = request_id
        request_id_context.reset(token)
