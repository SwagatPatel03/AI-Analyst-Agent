import os
import sys
from types import ModuleType


os.environ.setdefault("APP_NAME", "Finalyst Test")
os.environ.setdefault("SECRET_KEY", "test-secret")
os.environ.setdefault("DATABASE_URL", "sqlite:///:memory:")
os.environ.setdefault("GROQ_API_KEY", "not-configured")
os.environ.setdefault("CORS_ORIGINS", "http://localhost:5173")


class _SendGridPlaceholder:
    def __init__(self, *args, **kwargs):
        pass


fake_sendgrid = ModuleType("sendgrid")
fake_sendgrid.SendGridAPIClient = _SendGridPlaceholder
fake_sendgrid_mail = ModuleType("sendgrid.helpers.mail")
for name in (
    "Mail",
    "Attachment",
    "FileContent",
    "FileName",
    "FileType",
    "Disposition",
):
    setattr(fake_sendgrid_mail, name, _SendGridPlaceholder)
sys.modules.setdefault("sendgrid", fake_sendgrid)
sys.modules.setdefault("sendgrid.helpers", ModuleType("sendgrid.helpers"))
sys.modules.setdefault("sendgrid.helpers.mail", fake_sendgrid_mail)

fake_groq_client = ModuleType("app.utils.groq_client")
fake_groq_client.GroqClient = type("GroqClient", (), {})
sys.modules.setdefault("app.utils.groq_client", fake_groq_client)

fake_genai = ModuleType("google.generativeai")
fake_genai.configure = lambda **kwargs: None
fake_genai.GenerativeModel = _SendGridPlaceholder
fake_google = sys.modules.setdefault("google", ModuleType("google"))
fake_google.generativeai = fake_genai
sys.modules.setdefault("google.generativeai", fake_genai)

from app.services.email_service import EmailService
from app.services.honest_forecasting import HonestForecaster
from app.services.lead_generator_service import LeadGeneratorService
from app.utils.gemini_client import GeminiClient


def scenario_projection():
    result = HonestForecaster().project(
        {"revenue_history": [100, 110], "fiscal_year": 2025}, report_id=17
    )
    assert result["analysis_mode"] == "scenario_projection"
    assert "growth_rate" not in result
    return result


def test_report_generation_consumes_scenario_projection_contract():
    client = GeminiClient.__new__(GeminiClient)
    projections = scenario_projection()
    report = client._generate_fallback_report(
        "Example Co",
        {"revenue": 110, "net_income": 11},
        projections,
    )
    prompt = client._build_report_prompt(
        "Example Co", {"revenue": 110}, projections, []
    )

    assert "## Forecasting Assessment" in report
    assert "do not support labeling the result as a forecast" in report
    assert "conditional illustrations" in report
    assert "Downside path" in report
    assert "Projected Growth Rate:" not in report
    assert "Monte Carlo" not in report
    assert "ML-powered analysis projects" not in report
    assert '"analysis_mode": "scenario_projection"' in prompt
    assert "Do not invent confidence intervals" in prompt
    assert "Never calculate, recompute, estimate, rank" in prompt
    assert "'calculation_engine': 'python-v1'" in prompt


def test_email_generation_consumes_scenario_projection_contract():
    html = EmailService.__new__(EmailService)._generate_email_html(
        "Example Co",
        {"revenue": 110, "revenue_history": [100]},
        scenario_projection(),
    )

    assert "Revenue Scenario Projection" in html
    assert "Downside" in html
    assert "conditional illustrations" in html
    assert "Predicted Growth Rate" not in html
    assert "Confidence Interval" not in html


def test_lead_generation_consumes_scenario_without_scoring_assumed_growth():
    projections = scenario_projection()
    evidence = LeadGeneratorService.__new__(LeadGeneratorService)._prepare_evidence_text(
        "Example Co",
        2025,
        {"revenue": {"current": 110, "previous": 100}},
        projections,
    )
    lead_analysis = EmailService.__new__(EmailService).generate_potential_leads(
        {"key_metrics": {}}, projections
    )

    assert "[Forecasting Assessment]" in evidence
    assert "Mode: scenario_projection" in evidence
    assert "Downside path" in evidence
    assert "Predicted Growth Rate" not in evidence
    assert lead_analysis["investment_score"] == 50
    assert lead_analysis["key_strengths"] == []
    assert any("scenario-only" in risk for risk in lead_analysis["risk_factors"])
