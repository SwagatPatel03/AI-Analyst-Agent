"""Artifact type names and canonical report object keys."""

SOURCE_PDF = "source_pdf"
EXTRACTED_JSON = "extracted_json"
ML_DATA_JSON = "ml_data_json"
FINANCIALS_XLSX = "financials_xlsx"
REPORT_PDF = "report_pdf"
REPORT_MARKDOWN = "report_markdown"
REPORT_HTML = "report_html"

CONTENT_TYPES = {
    SOURCE_PDF: "application/pdf",
    EXTRACTED_JSON: "application/json",
    ML_DATA_JSON: "application/json",
    FINANCIALS_XLSX: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    REPORT_PDF: "application/pdf",
    REPORT_MARKDOWN: "text/markdown; charset=utf-8",
    REPORT_HTML: "text/html; charset=utf-8",
}

FILENAMES = {
    SOURCE_PDF: "source.pdf",
    EXTRACTED_JSON: "extracted.json",
    ML_DATA_JSON: "ml-data.json",
    FINANCIALS_XLSX: "financials.xlsx",
    REPORT_PDF: "report.pdf",
    REPORT_MARKDOWN: "summary.md",
    REPORT_HTML: "report.html",
}


def report_artifact_key(user_id: int, report_id: int, artifact_type: str) -> str:
    filename = FILENAMES.get(artifact_type)
    if not filename:
        raise ValueError(f"No canonical filename for artifact type: {artifact_type}")
    return f"users/{user_id}/reports/{report_id}/{filename}"
