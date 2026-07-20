"""
Analysis routes
"""
from fastapi import APIRouter, Depends, HTTPException, BackgroundTasks, status
from fastapi.responses import RedirectResponse, StreamingResponse
from starlette.background import BackgroundTask
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified
from typing import List
from tempfile import SpooledTemporaryFile
from pathlib import Path
from tempfile import TemporaryDirectory

from app.database import get_db
from app.services import auth_service
from app.routes.auth import oauth2_scheme
from app.services.visualization_service import VisualizationService
from app.schemas.analysis_schema import AnalysisResponse, AnalysisCreate
from app.models.report import Report
from app.models.analysis import Analysis
from app.models.artifact import Artifact
from app.config import settings
from app.services.artifact_service import (
    FINANCIALS_XLSX,
    SOURCE_PDF,
    artifact_download_filename,
    find_artifact,
    get_artifact_store,
    materialize_artifact,
    upload_report_artifact,
)

router = APIRouter(prefix="/analysis", tags=["Analysis"])
artifact_router = APIRouter(tags=["Artifacts"])


def _artifact_url(artifact: Artifact) -> str:
    """Return the API URL without exposing the server-side file path."""
    return f"/artifacts/{artifact.id}"


def _sync_visualization_artifacts(db: Session, analysis: Analysis) -> List[str]:
    """Upload newly generated charts and return durable authenticated URLs."""
    visualization_paths = list(analysis.visualizations or [])
    prefix = f"visualization:{analysis.analysis_type}:"
    existing = db.query(Artifact).filter(
        Artifact.report_id == analysis.report_id,
        Artifact.user_id == analysis.user_id,
        Artifact.artifact_type.like(f"{prefix}%"),
    ).all()
    existing_by_type = {artifact.artifact_type: artifact for artifact in existing}
    ordered_artifacts = []
    for index, file_path in enumerate(visualization_paths):
        artifact_type = f"{prefix}{index}"
        artifact = existing_by_type.get(artifact_type)
        if Path(file_path).is_file():
            safe_name = Path(file_path).name
            storage_key = (
                f"users/{analysis.user_id}/reports/{analysis.report_id}/"
                f"visualizations/{analysis.analysis_type}/{index}-{safe_name}"
            )
            artifact = upload_report_artifact(
                db,
                analysis.report_id,
                analysis.user_id,
                artifact_type,
                file_path,
                storage_key=storage_key,
                content_type="text/html; charset=utf-8",
            )
        if artifact:
            ordered_artifacts.append(artifact)

    keep_types = {artifact.artifact_type for artifact in ordered_artifacts}
    store = get_artifact_store()
    for artifact in existing:
        if artifact.artifact_type not in keep_types:
            store.delete(artifact.storage_key)
            db.delete(artifact)

    db.flush()
    analysis.visualizations = [str(artifact.id) for artifact in ordered_artifacts]
    return [_artifact_url(artifact) for artifact in ordered_artifacts]


@router.post("/extract/{report_id}", response_model=AnalysisResponse)
async def extract_data(
    report_id: int,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    token: str = Depends(oauth2_scheme)
):
    """
    Extract financial data from a report
    """
    # Authenticate user
    current_user = auth_service.get_current_user(db, token)
    if not current_user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid authentication"
        )
    
    # Get report
    report = db.query(Report).filter(
        Report.id == report_id,
        Report.user_id == current_user.id
    ).first()
    
    if not report:
        raise HTTPException(status_code=404, detail="Report not found")

    if not find_artifact(db, report.id, current_user.id, SOURCE_PDF):
        raise HTTPException(status_code=404, detail="Source report artifact not found")
    
    # Create analysis record
    analysis = Analysis(
        user_id=current_user.id,
        report_id=report_id,
        analysis_type="extraction"
    )
    db.add(analysis)
    db.commit()
    db.refresh(analysis)
    
    return analysis


@router.post("/visualize/{analysis_id}", response_model=AnalysisResponse)
async def generate_visualizations(
    analysis_id: int,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    token: str = Depends(oauth2_scheme)
):
    """
    Generate visualizations from extracted data
    """
    # Authenticate user
    current_user = auth_service.get_current_user(db, token)
    if not current_user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid authentication"
        )
    
    analysis = db.query(Analysis).filter(
        Analysis.id == analysis_id,
        Analysis.user_id == current_user.id
    ).first()
    
    if not analysis:
        raise HTTPException(status_code=404, detail="Analysis not found")
    
    if not analysis.extracted_data:
        raise HTTPException(status_code=400, detail="No extracted data available")
    
    # Add background task for visualization
    background_tasks.add_task(
        VisualizationService.generate_charts,
        analysis.extracted_data,
        analysis.id,
        db
    )
    
    return analysis


@router.post("/predict/{analysis_id}", response_model=AnalysisResponse)
async def predict_growth(
    analysis_id: int,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    token: str = Depends(oauth2_scheme)
):
    """
    Generate ML predictions for growth/sales
    """
    # Authenticate user
    current_user = auth_service.get_current_user(db, token)
    if not current_user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid authentication"
        )
    
    analysis = db.query(Analysis).filter(
        Analysis.id == analysis_id,
        Analysis.user_id == current_user.id
    ).first()
    
    if not analysis:
        raise HTTPException(status_code=404, detail="Analysis not found")
    
    if not analysis.extracted_data:
        raise HTTPException(status_code=400, detail="No extracted data available")
    
    # Add background task for enhanced prediction
    from app.services.ml_predictor_enhanced import predict_metrics
    background_tasks.add_task(
        predict_metrics,
        analysis.extracted_data,
        analysis.id,
        db
    )
    
    return analysis


@router.get("/{analysis_id}", response_model=AnalysisResponse)
async def get_analysis(
    analysis_id: int,
    db: Session = Depends(get_db),
    token: str = Depends(oauth2_scheme)
):
    """
    Get analysis by ID
    """
    # Authenticate user
    current_user = auth_service.get_current_user(db, token)
    if not current_user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid authentication"
        )
    
    analysis = db.query(Analysis).filter(
        Analysis.id == analysis_id,
        Analysis.user_id == current_user.id
    ).first()
    
    if not analysis:
        raise HTTPException(status_code=404, detail="Analysis not found")
    
    return analysis


@router.get("/report/{report_id}", response_model=List[AnalysisResponse])
async def list_analyses(
    report_id: int,
    db: Session = Depends(get_db),
    token: str = Depends(oauth2_scheme)
):
    """
    List all analyses for a report
    """
    # Authenticate user
    current_user = auth_service.get_current_user(db, token)
    if not current_user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid authentication"
        )
    
    analyses = db.query(Analysis).filter(
        Analysis.report_id == report_id,
        Analysis.user_id == current_user.id
    ).all()
    
    return analyses


# ==================== NEW VISUALIZATION ENDPOINTS ====================

# Internal helper function (defined first)
async def generate_report_visualizations_internal(
    report_id: int,
    token: str,
    db: Session
):
    """
    Internal function: Generate all visualizations for a report (uses new VisualizationService)
    """
    # Authenticate user
    user = auth_service.get_current_user(db, token)
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid authentication"
        )
    
    # Get report
    report = db.query(Report).filter(
        Report.id == report_id,
        Report.user_id == user.id
    ).first()
    
    if not report:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Report not found"
        )
    
    if report.status != "completed":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Report processing not completed"
        )
    
    if not find_artifact(db, report.id, user.id, FINANCIALS_XLSX):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Excel file not found. Please ensure the report has been processed."
        )
    
    try:
        # Generate visualizations from Excel file
        from app.services.visualization_service import VisualizationService
        output_workspace = TemporaryDirectory(prefix="finalyst-viz-")
        with materialize_artifact(
            db, report.id, user.id, FINANCIALS_XLSX, suffix=".xlsx"
        ) as excel_path:
            viz_service = VisualizationService(output_dir=output_workspace.name)
            visualization_paths = viz_service.generate_all_visualizations_from_excel(
                excel_path, report_id
            )
        
        # Convert dict to list of paths (frontend expects array)
        viz_list = list(visualization_paths.values()) if isinstance(visualization_paths, dict) else visualization_paths
        
        # Create or update analysis record
        analysis = db.query(Analysis).filter(
            Analysis.report_id == report_id,
            Analysis.user_id == user.id,
            Analysis.analysis_type == "visualization"
        ).first()
        
        if analysis:
            # Update existing analysis
            analysis.visualizations = viz_list
        else:
            # Create new analysis
            analysis = Analysis(
                report_id=report_id,
                user_id=user.id,
                analysis_type="visualization",
                visualizations=viz_list
            )
            db.add(analysis)
        
        db.flush()
        artifact_urls = _sync_visualization_artifacts(db, analysis)
        output_workspace.cleanup()
        db.commit()
        db.refresh(analysis)
        
        return {
            "message": "Visualizations generated successfully",
            "analysis_id": analysis.id,
            "visualization_count": len(viz_list),
            "visualizations": artifact_urls
        }
        
    except Exception as e:
        db.rollback()
        print(f"❌ Error generating visualizations: {str(e)}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Error generating visualizations: {str(e)}"
        )


# Public route endpoint (uses internal function)
@router.post("/visualize/report/{report_id}")
async def generate_visualizations_by_report(
    report_id: int,
    token: str = Depends(oauth2_scheme),
    db: Session = Depends(get_db)
):
    """
    Generate all visualizations for a report (primary endpoint for frontend)
    """
    return await generate_report_visualizations_internal(report_id, token, db)


@router.get("/visualizations/{report_id}")
async def get_report_visualizations(
    report_id: int,
    token: str = Depends(oauth2_scheme),
    db: Session = Depends(get_db)
):
    """
    Get all visualizations for a report
    """
    user = auth_service.get_current_user(db, token)
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid authentication"
        )
    
    # Verify report exists and belongs to user
    report = db.query(Report).filter(
        Report.id == report_id,
        Report.user_id == user.id
    ).first()
    
    if not report:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Report not found"
        )
    
    # Get analysis record
    analysis = db.query(Analysis).filter(
        Analysis.report_id == report_id,
        Analysis.user_id == user.id,
        Analysis.analysis_type == "visualization"
    ).first()
    
    if not analysis or not analysis.visualizations:
        # Return empty list instead of error - let frontend handle generation
        return {
            "report_id": report_id,
            "analysis_id": None,
            "visualizations": []
        }
    
    artifact_urls = _sync_visualization_artifacts(db, analysis)
    db.commit()

    return {
        "report_id": report_id,
        "analysis_id": analysis.id,
        "visualizations": artifact_urls
    }


@artifact_router.get("/artifacts/{artifact_id}")
async def serve_artifact(
    artifact_id: str,
    token: str = Depends(oauth2_scheme),
    db: Session = Depends(get_db)
):
    """
    Serve a database-backed artifact owned by the authenticated user.
    """
    user = auth_service.get_current_user(db, token)
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid authentication"
        )
    
    artifact = db.query(Artifact).join(
        Report, Artifact.report_id == Report.id
    ).filter(
        Artifact.id == artifact_id,
        Artifact.user_id == user.id,
        Report.user_id == user.id,
    ).first()

    # Use 404 for missing and unowned IDs to avoid disclosing artifact existence.
    if not artifact:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Artifact not found"
        )

    filename = artifact_download_filename(artifact)
    store = get_artifact_store()
    download_url = store.create_download_url(
        artifact.storage_key,
        expires_in=settings.ARTIFACT_URL_EXPIRE_SECONDS,
        filename=filename,
    )
    if download_url:
        return RedirectResponse(download_url, status_code=status.HTTP_307_TEMPORARY_REDIRECT)

    # Local development remains private: stream only after the ownership check.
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


@router.get("/excel/{report_id}")
async def download_excel_report(
    report_id: int,
    token: str = Depends(oauth2_scheme),
    db: Session = Depends(get_db)
):
    """
    Download generated Excel file for a report
    """
    user = auth_service.get_current_user(db, token)
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid authentication"
        )
    
    report = db.query(Report).filter(
        Report.id == report_id,
        Report.user_id == user.id
    ).first()
    
    if not report:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Report not found"
        )
    
    artifact = find_artifact(db, report.id, user.id, FINANCIALS_XLSX)
    if not artifact:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Excel file not found"
        )
    
    return RedirectResponse(
        url=f"/artifacts/{artifact.id}",
        status_code=status.HTTP_307_TEMPORARY_REDIRECT,
    )


# ============================================================================
# CUSTOM VISUALIZATION ENDPOINTS - Let users create their own charts!
# ============================================================================

@router.get("/excel-structure/{report_id}")
async def get_excel_data_structure(
    report_id: int,
    db: Session = Depends(get_db),
    token: str = Depends(oauth2_scheme)
):
    """
    Get available data structure from Excel file for custom visualization builder
    
    Returns sheets, columns, and preview data so user can choose what to visualize
    """
    # Authenticate user
    user = auth_service.get_current_user(db, token)
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid authentication"
        )
    
    # Get report
    report = db.query(Report).filter(
        Report.id == report_id,
        Report.user_id == user.id
    ).first()
    
    if not report:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Report not found"
        )
    
    if not find_artifact(db, report.id, user.id, FINANCIALS_XLSX):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Excel file not found. Generate visualizations first."
        )
    
    try:
        from app.services.custom_visualization_service import custom_viz_service
        with materialize_artifact(
            db, report.id, user.id, FINANCIALS_XLSX, suffix=".xlsx"
        ) as excel_path:
            structure = custom_viz_service.get_excel_data_structure(excel_path)
        return structure
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to read Excel structure: {str(e)}"
        )


@router.post("/custom-visualization/{report_id}")
async def create_custom_visualization(
    report_id: int,
    chart_config: dict,
    db: Session = Depends(get_db),
    token: str = Depends(oauth2_scheme)
):
    """
    Create a custom visualization based on user configuration
    
    Request body example:
    {
        "sheet_name": "Income Statement",
        "chart_type": "bar",  // bar, line, pie, scatter, area
        "x_column": "Metric",
        "y_columns": ["2023", "2024"],
        "title": "Revenue Comparison",
        "filter": {"column": "Metric", "contains": "Revenue"}  // optional
    }
    """
    # Authenticate user
    user = auth_service.get_current_user(db, token)
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid authentication"
        )
    
    # Get report
    report = db.query(Report).filter(
        Report.id == report_id,
        Report.user_id == user.id
    ).first()
    
    if not report:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Report not found"
        )
    
    if not find_artifact(db, report.id, user.id, FINANCIALS_XLSX):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Excel file not found. Generate visualizations first."
        )
    
    try:
        from app.services.custom_visualization_service import custom_viz_service
        output_workspace = TemporaryDirectory(prefix="finalyst-custom-viz-")
        with materialize_artifact(
            db, report.id, user.id, FINANCIALS_XLSX, suffix=".xlsx"
        ) as excel_path:
            chart_path = custom_viz_service.create_custom_chart(
                excel_path,
                report_id,
                chart_config,
                output_dir=output_workspace.name,
            )
        
        # Get or create custom visualization analysis record
        analysis = db.query(Analysis).filter(
            Analysis.report_id == report_id,
            Analysis.user_id == user.id,
            Analysis.analysis_type == "custom_visualization"
        ).first()
        
        if analysis:
            # Add new chart to existing list
            # Important: Create a new list to trigger SQLAlchemy change detection
            custom_charts = list(analysis.visualizations or [])
            custom_charts.append(chart_path)
            analysis.visualizations = custom_charts
            # Explicitly mark the field as modified for PostgreSQL
            flag_modified(analysis, 'visualizations')
            print(f"✅ Added custom chart to existing analysis. Total charts: {len(custom_charts)}")
        else:
            # Create new analysis record for custom charts
            analysis = Analysis(
                report_id=report_id,
                user_id=user.id,
                analysis_type="custom_visualization",
                visualizations=[chart_path]
            )
            db.add(analysis)
            print(f"✅ Created new custom visualization analysis record")
        
        db.flush()
        artifact_urls = _sync_visualization_artifacts(db, analysis)
        output_workspace.cleanup()
        db.commit()
        db.refresh(analysis)
        
        return {
            "success": True,
            "artifact_url": artifact_urls[-1],
            "all_custom_charts": artifact_urls,
            "message": "Custom visualization created successfully!"
        }
    except Exception as e:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to create visualization: {str(e)}"
        )


@router.get("/custom-visualizations/{report_id}")
async def get_custom_visualizations(
    report_id: int,
    db: Session = Depends(get_db),
    token: str = Depends(oauth2_scheme)
):
    """
    Get all custom visualizations created by user for a report
    """
    # Authenticate user
    user = auth_service.get_current_user(db, token)
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid authentication"
        )
    
    # Get report
    report = db.query(Report).filter(
        Report.id == report_id,
        Report.user_id == user.id
    ).first()
    
    if not report:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Report not found"
        )
    
    # Get custom visualizations
    analysis = db.query(Analysis).filter(
        Analysis.report_id == report_id,
        Analysis.user_id == user.id,
        Analysis.analysis_type == "custom_visualization"
    ).first()
    
    artifact_urls = _sync_visualization_artifacts(db, analysis) if analysis else []
    if analysis:
        db.commit()

    return {
        "custom_visualizations": artifact_urls,
        "count": len(artifact_urls)
    }

