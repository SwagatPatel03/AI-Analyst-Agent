"""Report upload routes backed by the configured ArtifactStore."""

from datetime import datetime
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.models.processing_job import ProcessingJob
from app.models.report import Report
from app.routes.auth import oauth2_scheme
from app.services import auth_service
from app.services.artifact_service import (
    SOURCE_PDF,
    delete_report_artifacts,
    upload_report_artifact,
)
from app.services.job_queue import enqueue_processing_job


router = APIRouter(prefix="/upload", tags=["Upload"])


@router.post("/report", status_code=status.HTTP_202_ACCEPTED)
async def upload_report(
    file: UploadFile = File(...),
    company_name: str = Form(...),
    report_year: Optional[int] = Form(None),
    token: str = Depends(oauth2_scheme),
    db: Session = Depends(get_db),
):
    """Persist the source artifact and enqueue durable background processing."""
    user = auth_service.get_current_user(db, token)
    if not user:
        raise HTTPException(status_code=401, detail="Invalid authentication")

    original_filename = file.filename or "source.pdf"
    file_ext = Path(original_filename).suffix.lstrip(".").lower()
    if file_ext != "pdf" or file_ext not in settings.allowed_extensions_list:
        raise HTTPException(
            status_code=400,
            detail="Only PDF annual reports are supported",
        )

    file.file.seek(0, 2)
    file_size = file.file.tell()
    file.file.seek(0)
    if file_size > settings.MAX_UPLOAD_SIZE:
        raise HTTPException(status_code=400, detail="File size exceeds maximum allowed size")

    # The database row must exist before canonical keys can include report.id.
    report = Report(
        user_id=user.id,
        company_name=company_name,
        report_year=report_year,
        filename=original_filename,
        file_type=file_ext,
        status="queued",
    )
    db.add(report)
    db.flush()

    try:
        file.file.seek(0)
        source_artifact = upload_report_artifact(
            db,
            report.id,
            user.id,
            SOURCE_PDF,
            file.file,
            content_type=file.content_type or "application/pdf",
        )
        # Compatibility only: legacy columns now hold object keys, not paths.
        report.file_path = source_artifact.storage_key
        job = ProcessingJob(
            report_id=report.id,
            status="queued",
            stage="queued",
            progress=0,
            attempts=0,
        )
        db.add(job)
        db.flush()
        db.commit()
    except Exception as exc:
        db.rollback()
        raise HTTPException(status_code=500, detail=f"Error storing report: {exc}")

    try:
        enqueue_processing_job(job.id)
    except Exception as exc:
        queued_job = db.query(ProcessingJob).filter(ProcessingJob.id == job.id).first()
        failed_report = db.query(Report).filter(Report.id == report.id).first()
        if queued_job:
            queued_job.status = "failed"
            queued_job.stage = "queueing"
            queued_job.error_code = "QUEUE_PUBLISH_FAILED"
            queued_job.error_message = str(exc)[:4000]
            queued_job.finished_at = datetime.utcnow()
        if failed_report:
            failed_report.status = "failed"
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Report was stored but processing could not be queued",
        )

    return {
        "message": "Report queued for processing",
        "report_id": report.id,
        "job_id": job.id,
        "company_name": company_name,
        "artifacts": {SOURCE_PDF: source_artifact.id},
        "status": "queued",
    }


@router.get("/reports")
async def get_user_reports(
    token: str = Depends(oauth2_scheme), db: Session = Depends(get_db)
):
    user = auth_service.get_current_user(db, token)
    if not user:
        raise HTTPException(status_code=401, detail="Invalid authentication")
    reports = db.query(Report).filter(Report.user_id == user.id).all()
    return {
        "reports": [
            {
                "id": report.id,
                "company_name": report.company_name,
                "report_year": report.report_year,
                "filename": report.filename,
                "status": report.status,
                "created_at": report.created_at,
            }
            for report in reports
        ]
    }


@router.get("/report/{report_id}")
async def get_report(
    report_id: int,
    token: str = Depends(oauth2_scheme),
    db: Session = Depends(get_db),
):
    user = auth_service.get_current_user(db, token)
    if not user:
        raise HTTPException(status_code=401, detail="Invalid authentication")
    report = db.query(Report).filter(
        Report.id == report_id, Report.user_id == user.id
    ).first()
    if not report:
        raise HTTPException(status_code=404, detail="Report not found")
    return {
        "id": report.id,
        "company_name": report.company_name,
        "report_year": report.report_year,
        "filename": report.filename,
        "status": report.status,
        "artifacts": {
            artifact.artifact_type: artifact.id for artifact in report.artifacts
        },
        "created_at": report.created_at,
    }


@router.delete("/report/{report_id}")
async def delete_report(
    report_id: int,
    token: str = Depends(oauth2_scheme),
    db: Session = Depends(get_db),
):
    user = auth_service.get_current_user(db, token)
    if not user:
        raise HTTPException(status_code=401, detail="Invalid authentication")
    report = db.query(Report).filter(
        Report.id == report_id, Report.user_id == user.id
    ).first()
    if not report:
        raise HTTPException(status_code=404, detail="Report not found")

    delete_report_artifacts(db, report.id, user.id)
    db.delete(report)
    db.commit()
    return {"message": "Report deleted successfully"}
