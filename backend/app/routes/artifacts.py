"""Authenticated artifact download endpoints."""

from tempfile import SpooledTemporaryFile

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import RedirectResponse, StreamingResponse
from sqlalchemy.orm import Session
from starlette.background import BackgroundTask

from app.config import settings
from app.database import get_db
from app.models.artifact import Artifact
from app.models.report import Report
from app.routes.auth import oauth2_scheme
from app.services import auth_service
from app.services.artifact_service import artifact_download_filename, get_artifact_store


router = APIRouter(tags=["Artifacts"])


@router.get("/artifacts/{artifact_id}")
async def serve_artifact(
    artifact_id: str,
    token: str = Depends(oauth2_scheme),
    db: Session = Depends(get_db),
):
    """Download an artifact only when it belongs to the authenticated user."""
    user = auth_service.get_current_user(db, token)
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid authentication",
        )

    artifact = db.query(Artifact).join(
        Report, Artifact.report_id == Report.id
    ).filter(
        Artifact.id == artifact_id,
        Artifact.user_id == user.id,
        Report.user_id == user.id,
    ).first()
    if not artifact:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Artifact not found",
        )

    filename = artifact_download_filename(artifact)
    store = get_artifact_store()
    download_url = (
        None
        if settings.AWS_S3_ENDPOINT_URL
        else store.create_download_url(
            artifact.storage_key,
            expires_in=settings.ARTIFACT_URL_EXPIRE_SECONDS,
            filename=filename,
        )
    )
    if download_url:
        return RedirectResponse(
            download_url,
            status_code=status.HTTP_307_TEMPORARY_REDIRECT,
        )

    temporary = SpooledTemporaryFile(max_size=8 * 1024 * 1024, mode="w+b")
    try:
        store.download(artifact.storage_key, temporary)
    except FileNotFoundError:
        temporary.close()
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Artifact file not found",
        )
    return StreamingResponse(
        temporary,
        media_type=artifact.content_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        background=BackgroundTask(temporary.close),
    )
