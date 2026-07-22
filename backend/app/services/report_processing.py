"""Idempotent report processing pipeline executed by background workers."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
import logging

from sqlalchemy.orm import Session

from app.config import settings
from app.database import SessionLocal
from app.models.processing_job import ProcessingJob
from app.models.report import Report
from app.observability import log_context
from app.services.artifact_service import (
    EXTRACTED_JSON,
    FINANCIALS_XLSX,
    ML_DATA_JSON,
    SOURCE_PDF,
    materialize_artifact,
    upload_report_artifact,
)
TERMINAL_STATUSES = {"completed", "failed"}
logger = logging.getLogger(__name__)


class RetryableProcessingError(RuntimeError):
    """Raised so the SQS delivery can be retried after state is persisted."""


def get_processing_services():
    """Load the extraction stack only inside worker processes that need it."""
    from app.services.data_extractor import data_extractor
    from app.services.data_validator import data_validator
    from app.services.excel_generator_v2 import excel_generator_v2

    return data_extractor, data_validator, excel_generator_v2


def _set_progress(
    db: Session,
    job: ProcessingJob,
    *,
    stage: str,
    progress: int,
    status: str = "processing",
) -> None:
    started = perf_counter()
    job.status = status
    job.stage = stage
    job.progress = max(0, min(progress, 100))
    db.commit()
    logger.info(
        "Report processing stage persisted",
        extra={
            "event": "report_stage_changed",
            "job_id": job.id,
            "report_id": job.report_id,
            "stage": stage,
            "duration_ms": round((perf_counter() - started) * 1000, 2),
        },
    )


def process_report(job_id: str, report_id: int) -> None:
    """Extract, validate, generate, and upload every artifact for one report."""
    db = SessionLocal()
    try:
        job = db.query(ProcessingJob).filter(
            ProcessingJob.id == job_id,
            ProcessingJob.report_id == report_id,
        ).first()
        if job is None:
            raise LookupError(f"Processing job {job_id} was not found")
        if job.status in TERMINAL_STATUSES:
            return

        report = db.query(Report).filter(Report.id == report_id).first()
        if report is None:
            job.status = "failed"
            job.stage = "failed"
            job.error_code = "REPORT_NOT_FOUND"
            job.error_message = f"Report {report_id} was not found"
            job.finished_at = datetime.utcnow()
            db.commit()
            return

        with log_context(job_id=job_id, report_id=report_id):
            job.attempts += 1
            job.started_at = job.started_at or datetime.utcnow()
            job.finished_at = None
            job.error_code = None
            job.error_message = None
            report.status = "processing"
            _set_progress(db, job, stage="downloading", progress=10)
            extractor, validator, excel_generator = get_processing_services()

            with materialize_artifact(
                db, report.id, report.user_id, SOURCE_PDF, suffix=".pdf"
            ) as source_path, TemporaryDirectory(prefix="finalyst-output-") as output_dir:
                _set_progress(db, job, stage="extracting", progress=25)
                extracted_data = extractor.extract_from_pdf(
                    source_path, report.company_name
                )

                _set_progress(db, job, stage="validating", progress=50)
                cleaned_data = validator.validate_and_clean(
                    extracted_data["financial_data"]
                )

                _set_progress(db, job, stage="generating", progress=65)
                json_path = Path(output_dir) / "extracted.json"
                ml_data_path = Path(output_dir) / "ml-data.json"
                excel_path = Path(output_dir) / "financials.xlsx"
                extractor.save_extracted_data(cleaned_data, str(json_path))
                ml_ready_data = extracted_data.get("ml_ready_data")
                if ml_ready_data:
                    extractor.save_extracted_data(ml_ready_data, str(ml_data_path))
                excel_generator.generate_excel(cleaned_data, str(excel_path))

                _set_progress(db, job, stage="uploading", progress=80)
                extracted_artifact = upload_report_artifact(
                    db, report.id, report.user_id, EXTRACTED_JSON, json_path
                )
                financials_artifact = upload_report_artifact(
                    db, report.id, report.user_id, FINANCIALS_XLSX, excel_path
                )
                ml_data_artifact = (
                    upload_report_artifact(
                        db, report.id, report.user_id, ML_DATA_JSON, ml_data_path
                    )
                    if ml_ready_data
                    else None
                )

        report.extracted_data_path = extracted_artifact.storage_key
        report.ml_data_path = (
            ml_data_artifact.storage_key if ml_data_artifact else None
        )
        report.excel_path = financials_artifact.storage_key
        report.status = "completed"
        job.status = "completed"
        job.stage = "completed"
        job.progress = 100
        job.error_code = None
        job.error_message = None
        job.finished_at = datetime.utcnow()
        db.commit()
    except Exception as exc:
        db.rollback()
        job = db.query(ProcessingJob).filter(
            ProcessingJob.id == job_id,
            ProcessingJob.report_id == report_id,
        ).first()
        if job is None:
            raise

        report = db.query(Report).filter(Report.id == report_id).first()
        job.error_code = "PROCESSING_FAILED"
        job.error_message = str(exc)[:4000]
        if job.attempts >= settings.SQS_MAX_ATTEMPTS:
            job.status = "failed"
            job.stage = "failed"
            job.finished_at = datetime.utcnow()
            if report:
                report.status = "failed"
            db.commit()
            return

        job.status = "queued"
        job.stage = "retrying"
        job.finished_at = None
        if report:
            report.status = "processing"
        db.commit()
        raise RetryableProcessingError(str(exc)) from exc
    finally:
        db.close()
