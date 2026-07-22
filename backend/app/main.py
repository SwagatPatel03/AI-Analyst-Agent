"""
Main FastAPI application entry point
"""
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from app.config import settings
from app.routes import auth, upload, analysis, artifacts, chatbot, report, leads, department_leads, health, jobs
from app.observability import configure_logging, request_logging_middleware

configure_logging()

# Initialize FastAPI app
app = FastAPI(
    title=settings.APP_NAME,
    description="AI-powered financial analyst agent",
    version="1.0.0"
)
app.middleware("http")(request_logging_middleware)

# Configure CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Register all routes
app.include_router(auth.router, prefix=settings.API_PREFIX)
app.include_router(upload.router, prefix=settings.API_PREFIX)
app.include_router(analysis.router, prefix=settings.API_PREFIX)
app.include_router(artifacts.router, prefix=settings.API_PREFIX)
app.include_router(chatbot.router, prefix=settings.API_PREFIX)
app.include_router(report.router, prefix=settings.API_PREFIX)
app.include_router(leads.router, prefix=settings.API_PREFIX)
app.include_router(department_leads.router, prefix=settings.API_PREFIX)
app.include_router(jobs.router, prefix=settings.API_PREFIX)
app.include_router(health.router, prefix=settings.API_PREFIX)

@app.get("/")
async def root():
    return {
        "message": "AI Analyst Agent API",
        "version": "1.0.0",
        "status": "operational",
        "endpoints": {
            "auth": "/auth",
            "upload": "/upload",
            "analysis": "/analysis",
            "chatbot": "/chatbot",
            "report": "/report",
            "jobs": "/jobs",
            "leads": "/leads"
        }
    }

@app.get("/health")
async def health_check():
    """Compatibility alias for the liveness endpoint."""
    return {"status": "live"}


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(
        "app.main:app",
        host="0.0.0.0",
        port=8000,
        reload=settings.DEBUG
    )
