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
- **Agentic Analyst**: Automated deep-dive analysis, SWOT, and executive summaries using NVIDIA NIM.
- **Evidence-Gated Forecasting**: Revenue extrapolations are labeled as forecasts only when sufficient history is available and a tested method beats a naive baseline in walk-forward validation; otherwise the product shows conditional scenarios without probabilities or confidence claims.
- **Deterministic Financial Math**: Python calculates revenue growth, profit and margins, ROI, lead scores/ranks, forecast inputs, and validation gates. NIM only explains the calculated results.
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
- **Data Extraction**: Custom logic + NVIDIA NIM
- **Forecasting/AI**: Baseline-tested statistical forecasting, conditional scenario projections, and NVIDIA NIM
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

### Cloud-ready local stack

The API and worker use the same image and different commands. Start the full
local topology (API, worker, PostgreSQL, S3, and SQS) with:

```bash
docker compose up --build
```

Copy `backend/.env.example` to `backend/.env` first; Compose loads the NIM key
and other optional application settings from that file.

Use `GET /health/live` for process liveness and `GET /health/ready` for a
PostgreSQL-backed readiness probe. Application logs are one-line JSON records
with request, report, job, stage, and duration fields.

### AWS deployment

`ops/infra/cloud-ready-foundation.yaml` provisions the EC2 runtime role and
instance, encrypted/versioned artifact and frontend buckets, SQS queue and DLQ,
ECR repository, CloudWatch log groups, and the CloudFront distribution. Its
credit-conscious defaults are `t3.small`, 30-day artifacts, 7-day logs, a 20 GB
root volume, and `PriceClass_100`; each can be overridden at deployment.
The `Deploy cloud` workflow builds and pushes the shared backend image, publishes
the frontend, stores runtime secrets as encrypted SSM parameters, and rolls out
API and worker containers through Systems Manager without SSH.

Bootstrap the GitHub roles once from an administrator-authenticated shell. Pass
the exact OIDC subject used by the repository; for this workflow it is normally
`repo:OWNER/REPOSITORY:environment:production`:

```bash
aws cloudformation deploy \
  --stack-name finalyst-github-oidc-bootstrap \
  --template-file ops/infra/github-oidc-bootstrap.yaml \
  --capabilities CAPABILITY_NAMED_IAM \
  --parameter-overrides \
    EnvironmentName=finalyst-production \
    GitHubOidcSubject=repo:OWNER/REPOSITORY:environment:production
```

If the AWS account already has GitHub's OIDC provider, also pass
`CreateGitHubOidcProvider=false` and `ExistingGitHubOidcProviderArn=...`.
Repositories using GitHub's immutable OIDC subjects must pass the exact subject
containing the owner and repository IDs instead of the legacy example above.
Then configure a GitHub `production` environment with:

- `AWS_DEPLOY_ROLE_ARN`: the bootstrap stack's `GitHubDeploymentRoleArn` output.
- `AWS_CLOUDFORMATION_ROLE_ARN`: its `CloudFormationServiceRoleArn` output.
- `NIM_API_KEY`, `POSTGRES_PASSWORD`, and `APPLICATION_SECRET_KEY` secrets.
- Workflow inputs for an existing VPC and public subnet with internet routing.

CloudFront serves the frontend and forwards `/api/*` to EC2 over the AWS-managed
CloudFront origin network. The browser therefore uses one HTTPS origin and avoids
mixed-content requests.
- `app/services/`: Extraction, ML, report generation, email
- `app/models/`: SQLAlchemy models (User, Report, Analysis)
- `app/utils/`: Helpers (NVIDIA NIM client, PDF, Excel)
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
- **LLM Summaries**: Executive summary, SWOT, and recommendations via NVIDIA NIM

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
- `NIM_API_KEY`: NVIDIA API key for hosted NIM, or the credential expected by a self-hosted endpoint
- `NIM_BASE_URL`: OpenAI-compatible base URL (defaults to `https://integrate.api.nvidia.com/v1`)
- `NIM_MODEL`: served model ID (defaults to `nvidia/nemotron-3-super-120b-a12b`)
- `NIM_FALLBACK_MODEL`: fallback model used after the primary fails (defaults to `nvidia/nemotron-3-nano-30b-a3b`)
- `NIM_REQUEST_TIMEOUT_SECONDS`: per-request timeout for either NIM model (defaults to `60`)
- `NIM_FINANCIAL_TEMPERATURE`: low sampling temperature for financial output (defaults to `0.1`)
- `SECRET_KEY`: JWT secret key
- `MAILGUN_API_KEY`/`SMTP_*`: Email service config

### Frontend (.env)
- `VITE_API_URL`: Backend API URL
- `VITE_API_BASE_URL`: Backend API base URL used by authenticated API services

## Development & Contribution
- Use feature branches and pull requests
- Write clear commit messages
- Add/maintain docstrings and comments
- Run tests before pushing
- Sensitive files and outputs are gitignored

## License
MIT License
