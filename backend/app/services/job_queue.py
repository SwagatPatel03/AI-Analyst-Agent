"""SQS publisher for asynchronous report jobs."""

from __future__ import annotations

import json
from functools import lru_cache

from app.config import settings


@lru_cache(maxsize=1)
def get_sqs_client():
    import boto3

    return boto3.client(
        "sqs",
        region_name=settings.AWS_S3_REGION,
        endpoint_url=settings.AWS_SQS_ENDPOINT_URL,
    )


def enqueue_processing_job(job_id: str) -> str:
    """Publish only the durable job ID; the worker resolves report state from DB."""
    if not settings.AWS_SQS_QUEUE_URL:
        raise RuntimeError("AWS_SQS_QUEUE_URL is not configured")
    response = get_sqs_client().send_message(
        QueueUrl=settings.AWS_SQS_QUEUE_URL,
        MessageBody=json.dumps({"job_id": job_id}),
    )
    return response["MessageId"]
