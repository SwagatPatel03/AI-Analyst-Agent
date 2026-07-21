# Finalyst: AI Analyst Agent

Finalyst is a full-stack, AI-powered financial analyst platform that automates the extraction, analysis, and reporting of company financials from annual reports. It combines advanced document processing, machine learning, and natural language interfaces to deliver actionable insights for finance professionals, investors, and business leaders.

## Table of Contents
- [Features](#features)
- [Architecture Overview](#architecture-overview)
- [Backend](#backend)
- [Frontend](#frontend)
- [Machine Learning & AI](#machine-learning--ai)
- [Data Flow](#data-flow)
- [Setup & Installation](#setup--installation)
- [Environment Variables](#environment-variables)
- [Development & Contribution](#development--contribution)
- [License](#license)

## Features
- **Document Upload & Parsing**: Upload annual reports (PDF/DOCX). Extracts tables, text, and financial statements using AI and OCR.
- **Financial Data Extraction**: Structured extraction of income statement, balance sheet, cash flow, segment, and geographic data.
- **Excel & JSON Export**: Generates Excel and JSON files for downstream analysis.
- **Data Visualization**: Interactive charts and graphs for key metrics, trends, and segment breakdowns.
- **AI Chatbot**: Conversational interface to query financials, ratios, and trends using natural language.
- **Agentic Analyst**: Automated deep-dive analysis, SWOT, and executive summaries using LLMs (Groq, Gemini).
- **Evidence-Gated Forecasting**: Revenue extrapolations are labeled as forecasts only when sufficient history is available and a tested method beats a naive baseline in walk-forward validation; otherwise the product shows conditional scenarios without probabilities or confidence claims.
- **Comprehensive Report Generation**: Produces professional PDF/HTML/Markdown reports with executive summary, analysis, and recommendations.
- **Email Automation**: Sends reports and alerts via email (Mailgun/SMTP).
- **User Authentication**: Secure login, JWT-based auth, and user-specific report management.

## Architecture Overview
```
ai-analyst-agent/
├── backend/          # FastAPI backend (APIs, ML, extraction)
├── frontend/         # React TypeScript frontend (UI, chatbot)
├── outputs/          # Generated reports, JSON, Excel
├── uploads/          # Uploaded annual reports
├── ml_models/        # Trained ML models (not in git)
├── .gitignore
└── README.md
```

## Backend
- **Framework**: FastAPI (Python 3.10+)
- **Database**: PostgreSQL (SQLAlchemy ORM)
- **Document Processing**: PyPDF2, pdfplumber, python-docx
- **Data Extraction**: Custom logic + LLMs (Groq, Gemini)
- **Forecasting/AI**: Baseline-tested statistical forecasting, conditional scenario projections, and Gemini/Groq APIs
- **Email**: SMTP/Mailgun integration
- **Auth**: JWT, OAuth2
- **Testing**: Pytest

### Key Backend Modules
- `app/main.py`: FastAPI entrypoint
- `app/routes/`: API endpoints (upload, report, auth, chatbot)

### Artifact storage

Local development uses `ARTIFACT_STORE=local` and writes durable objects below
`ARTIFACT_LOCAL_ROOT`. Production should set `ARTIFACT_STORE=s3`,
`AWS_S3_BUCKET`, and `AWS_S3_REGION`. Report object keys and metadata live in
PostgreSQL; request handlers use temporary files only when a processing library
requires a filesystem path.

Apply the Alembic migration before starting the updated API:

```bash
cd backend
alembic upgrade head
```

The private, encrypted, versioned bucket and lifecycle cleanup policy can be
created from `backend/infra/artifact-bucket.yaml`. The API role needs
`s3:GetObject`, `s3:PutObject`, and `s3:DeleteObject` for the bucket's `users/*`
prefix. Install test tooling with `pip install -r requirements-dev.txt`.

### Async report worker

Report uploads persist the source artifact, create a queued processing job, and
publish its ID to SQS before returning `202 Accepted`. Configure
`AWS_SQS_QUEUE_URL`, deploy `backend/infra/report-processing-queue.yaml`, and
run the worker separately from the API:

```bash
cd backend
python -m app.workers.report_worker
```

Clients poll `GET /jobs/{job_id}` for stage, progress, retry, and terminal
status. The API role needs `sqs:SendMessage`; the worker role needs
`sqs:ReceiveMessage`, `sqs:DeleteMessage`, and `sqs:ChangeMessageVisibility`.
- `app/services/`: Extraction, ML, report generation, email
- `app/models/`: SQLAlchemy models (User, Report, Analysis)
- `app/utils/`: Helpers (Gemini client, PDF, Excel)
- `outputs/`: Generated files (PDF, HTML, JSON, Excel)

## Frontend
- **Framework**: React.js (TypeScript)
- **Build Tool**: Vite
- **UI**: Custom + Tailwind CSS
- **State Management**: Context API
- **Auth**: JWT, protected routes
- **Features**: File upload, report dashboard, chatbot, download, user profile

### Key Frontend Modules
- `src/components/`: UI components (Header, Footer, Dashboard, Chatbot)
- `src/pages/`: Main pages (Landing, Overview, Login, Register)
- `src/services/`: API calls (reportService, authService)
- `src/context/`: Auth and global state

## Machine Learning & AI
- **Extraction**: LLM-powered parsing of tables, text, and financials
- **Forecasting**: Evidence-gated revenue forecasts that must beat a naive baseline in walk-forward validation
- **Scenario Analysis**: Data-derived low/base/high projections when the evidence does not support a forecast
- **LLM Summaries**: Executive summary, SWOT, and recommendations via Gemini/Groq

## Data Flow
1. **User uploads annual report** (PDF/DOCX)
2. **Backend extracts data** (tables, text, financials)
3. **Forecasting service evaluates the evidence** (validated forecast or scenario projection)
4. **Reports generated** (PDF, HTML, Excel, JSON)
5. **User interacts via dashboard and chatbot**
6. **Reports/alerts sent via email**

## Setup & Installation

### Backend
```bash
cd backend
python -m venv venv
source venv/bin/activate  # On Windows: venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env
# Configure your environment variables
alembic upgrade head  # Run DB migrations
python -m uvicorn app.main:app --reload
```

### Frontend
```bash
cd frontend
npm install
cp .env.example .env
# Configure your environment variables
npm run dev
```

## Environment Variables

### Backend (.env)
- `DATABASE_URL`: PostgreSQL connection string
- `GROQ_API_KEY`: Groq AI API key
- `GEMINI_API_KEY`: Google Gemini API key
- `SECRET_KEY`: JWT secret key
- `MAILGUN_API_KEY`/`SMTP_*`: Email service config

### Frontend (.env)
- `VITE_API_URL`: Backend API URL

## Development & Contribution
- Use feature branches and pull requests
- Write clear commit messages
- Add/maintain docstrings and comments
- Run tests before pushing
- Sensitive files and outputs are gitignored

## License
MIT License
