"""Long-polling SQS worker for report processing jobs."""

from __future__ import annotations

import json
import logging
import threading
from time import perf_counter
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from app.config import settings
from app.database import SessionLocal
from app.models.processing_job import ProcessingJob
from app.observability import configure_logging, log_context
from app.services.job_queue import get_sqs_client
from app.services.report_processing import RetryableProcessingError, process_report


logger = logging.getLogger(__name__)


@contextmanager
def visibility_heartbeat(client: Any, receipt_handle: str) -> Iterator[None]:
    """Keep an in-flight message hidden while its report is processing."""
    stop_event = threading.Event()

    def extend_visibility() -> None:
        while not stop_event.wait(settings.SQS_VISIBILITY_HEARTBEAT_SECONDS):
            try:
                client.change_message_visibility(
                    QueueUrl=settings.AWS_SQS_QUEUE_URL,
                    ReceiptHandle=receipt_handle,
                    VisibilityTimeout=settings.SQS_VISIBILITY_TIMEOUT,
                )
            except Exception:
                logger.exception(
                    "Could not extend visibility for report message %s",
                    receipt_handle,
                )

    heartbeat_thread = threading.Thread(
        target=extend_visibility,
        name="report-message-visibility-heartbeat",
        daemon=True,
    )
    heartbeat_thread.start()
    try:
        yield
    finally:
        stop_event.set()
        heartbeat_thread.join()


def handle_message(client, message: dict) -> None:
    started = perf_counter()
    receipt_handle = message["ReceiptHandle"]
    try:
        payload = json.loads(message["Body"])
        job_id = payload["job_id"]
        if not isinstance(job_id, str) or not job_id:
            raise ValueError("job_id must be a non-empty string")
    except (KeyError, TypeError, ValueError, json.JSONDecodeError):
        logger.exception("Discarding an invalid report-processing message")
        client.delete_message(
            QueueUrl=settings.AWS_SQS_QUEUE_URL,
            ReceiptHandle=receipt_handle,
        )
        return

    db = SessionLocal()
    try:
        job = db.query(ProcessingJob).filter(ProcessingJob.id == job_id).first()
        if job is None or job.status in {"completed", "failed"}:
            client.delete_message(
                QueueUrl=settings.AWS_SQS_QUEUE_URL,
                ReceiptHandle=receipt_handle,
            )
            return
        report_id = job.report_id
    except Exception:
        logger.exception("Could not resolve report job %s", job_id)
        client.change_message_visibility(
            QueueUrl=settings.AWS_SQS_QUEUE_URL,
            ReceiptHandle=receipt_handle,
            VisibilityTimeout=settings.SQS_VISIBILITY_TIMEOUT,
        )
        return
    finally:
        db.close()

    try:
        with log_context(job_id=job_id, report_id=report_id, stage="processing"):
            with visibility_heartbeat(client, receipt_handle):
                process_report(job_id, report_id)
    except RetryableProcessingError:
        logger.exception(
            "Report job %s will be retried",
            job_id,
            extra={
                "event": "worker_job_retry",
                "job_id": job_id,
                "report_id": report_id,
                "stage": "retrying",
                "duration_ms": round((perf_counter() - started) * 1000, 2),
            },
        )
        client.change_message_visibility(
            QueueUrl=settings.AWS_SQS_QUEUE_URL,
            ReceiptHandle=receipt_handle,
            VisibilityTimeout=settings.SQS_VISIBILITY_TIMEOUT,
        )
        return
    except Exception:
        logger.exception(
            "Unexpected worker failure for report job %s",
            job_id,
            extra={
                "event": "worker_job_failed",
                "job_id": job_id,
                "report_id": report_id,
                "stage": "failed",
                "duration_ms": round((perf_counter() - started) * 1000, 2),
            },
        )
        client.change_message_visibility(
            QueueUrl=settings.AWS_SQS_QUEUE_URL,
            ReceiptHandle=receipt_handle,
            VisibilityTimeout=settings.SQS_VISIBILITY_TIMEOUT,
        )
        return

    client.delete_message(
        QueueUrl=settings.AWS_SQS_QUEUE_URL,
        ReceiptHandle=receipt_handle,
    )
    logger.info(
        "Report job completed",
        extra={
            "event": "worker_job_completed",
            "job_id": job_id,
            "report_id": report_id,
            "stage": "completed",
            "duration_ms": round((perf_counter() - started) * 1000, 2),
        },
    )


def run_forever() -> None:
    if not settings.AWS_SQS_QUEUE_URL:
        raise RuntimeError("AWS_SQS_QUEUE_URL is not configured")
    client = get_sqs_client()
    logger.info("Report worker is polling %s", settings.AWS_SQS_QUEUE_URL)
    while True:
        response = client.receive_message(
            QueueUrl=settings.AWS_SQS_QUEUE_URL,
            MaxNumberOfMessages=1,
            WaitTimeSeconds=settings.SQS_WAIT_TIME_SECONDS,
            VisibilityTimeout=settings.SQS_VISIBILITY_TIMEOUT,
            AttributeNames=["ApproximateReceiveCount"],
        )
        for message in response.get("Messages", []):
            handle_message(client, message)


if __name__ == "__main__":
    configure_logging()
    run_forever()
