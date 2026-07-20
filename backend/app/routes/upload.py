"""Report upload routes backed by the configured ArtifactStore."""

from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.models.report import Report
from app.routes.auth import oauth2_scheme
from app.services import auth_service
from app.services.artifact_service import (
    EXTRACTED_JSON,
    FINANCIALS_XLSX,
    ML_DATA_JSON,
    SOURCE_PDF,
    delete_report_artifacts,
    materialize_artifact,
    upload_report_artifact,
)
from app.services.data_extractor import data_extractor
from app.services.data_validator import data_validator
from app.services.excel_generator_v2 import excel_generator_v2


router = APIRouter(prefix="/upload", tags=["Upload"])


@router.post("/report")
async def upload_report(
    file: UploadFile = File(...),
    company_name: str = Form(...),
    report_year: Optional[int] = Form(None),
    token: str = Depends(oauth2_scheme),
    db: Session = Depends(get_db),
):
    """Upload a report, process it in temporary files, and persist artifacts."""
    user = auth_service.get_current_user(db, token)
    if not user:
        raise HTTPException(status_code=401, detail="Invalid authentication")

    original_filename = file.filename or "source.pdf"
    file_ext = Path(original_filename).suffix.lstrip(".").lower()
    if file_ext not in settings.allowed_extensions_list:
        raise HTTPException(
            status_code=400,
            detail=f"File type not allowed. Allowed: {settings.ALLOWED_EXTENSIONS}",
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
        status="processing",
    )
    db.add(report)
    db.commit()
    db.refresh(report)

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
        db.commit()

        with materialize_artifact(
            db, report.id, user.id, SOURCE_PDF, suffix=".pdf"
        ) as source_path, TemporaryDirectory(prefix="finalyst-output-") as output_dir:
            extracted_data = data_extractor.extract_from_pdf(source_path, company_name)
            cleaned_data = data_validator.validate_and_clean(extracted_data["financial_data"])

            json_path = Path(output_dir) / "extracted.json"
            ml_data_path = Path(output_dir) / "ml-data.json"
            excel_path = Path(output_dir) / "financials.xlsx"
            data_extractor.save_extracted_data(cleaned_data, str(json_path))
            ml_ready_data = extracted_data.get("ml_ready_data")
            if ml_ready_data:
                data_extractor.save_extracted_data(ml_ready_data, str(ml_data_path))
            excel_generator_v2.generate_excel(cleaned_data, str(excel_path))

            extracted_artifact = upload_report_artifact(
                db, report.id, user.id, EXTRACTED_JSON, json_path
            )
            financials_artifact = upload_report_artifact(
                db, report.id, user.id, FINANCIALS_XLSX, excel_path
            )
            ml_data_artifact = (
                upload_report_artifact(
                    db, report.id, user.id, ML_DATA_JSON, ml_data_path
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
        db.commit()

        return {
            "message": "Report processed successfully",
            "report_id": report.id,
            "company_name": company_name,
            "artifacts": {
                SOURCE_PDF: source_artifact.id,
                EXTRACTED_JSON: extracted_artifact.id,
                FINANCIALS_XLSX: financials_artifact.id,
                **(
                    {ML_DATA_JSON: ml_data_artifact.id}
                    if ml_data_artifact
                    else {}
                ),
            },
            "status": "completed",
        }
    except Exception as exc:
        db.rollback()
        failed_report = db.query(Report).filter(Report.id == report.id).first()
        if failed_report:
            failed_report.status = "failed"
            db.commit()
        raise HTTPException(status_code=500, detail=f"Error processing report: {exc}")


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
