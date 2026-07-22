from sqlalchemy import Column, Integer, String, DateTime, ForeignKey, Text, JSON
from sqlalchemy.orm import relationship
from datetime import datetime
from app.database import Base

class Report(Base):
    __tablename__ = "reports"
    
    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    company_name = Column(String, nullable=False)
    report_year = Column(Integer)
    filename = Column(String, nullable=False)
    # Deprecated compatibility columns. Values are object keys, never local paths.
    file_path = Column(String, nullable=True)
    file_type = Column(String)
    extracted_data_path = Column(String, nullable=True)
    ml_data_path = Column(String, nullable=True)
    excel_path = Column(String, nullable=True)
    status = Column(String, default="uploaded")  # uploaded, processing, completed, failed
    created_at = Column(DateTime, default=datetime.utcnow)
    
    # Relationships
    owner = relationship("User", back_populates="reports")
    analyses = relationship("Analysis", back_populates="report")
    artifacts = relationship("Artifact", back_populates="report", cascade="all, delete-orphan")
    processing_jobs = relationship(
        "ProcessingJob",
        back_populates="report",
        cascade="all, delete-orphan",
        order_by="ProcessingJob.started_at",
    )
