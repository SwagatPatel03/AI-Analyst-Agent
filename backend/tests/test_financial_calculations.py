from app.services.financial_calculations import (
    calculate_financial_metrics,
    calculate_lead_assessment,
    calculate_roi,
    enrich_with_deterministic_metrics,
    percentage_change,
    profit_margin,
    rank_leads,
)


RAW_FINANCIAL_DATA = {
    "financial_statements": {
        "income_statement": {
            "current_year": {
                "revenue": 125,
                "cost_of_revenue": 75,
                "total_operating_expenses": 25,
                "net_income": 15,
            },
            "previous_year": {"revenue": 100},
        },
        "balance_sheet": {
            "current_year": {
                "total_assets": 150,
                "total_liabilities": 50,
                "total_shareholders_equity": 50,
            }
        },
    },
    "investment": {"cost": 80, "total_return": 100},
}


def test_revenue_profit_margin_and_roi_are_calculated_in_python():
    result = calculate_financial_metrics(RAW_FINANCIAL_DATA)

    assert result["calculation_engine"] == "python-v1"
    assert result["metrics"] == {
        "revenue_growth_yoy": 25.0,
        "gross_profit": 50.0,
        "operating_profit": 25.0,
        "net_profit": 15.0,
        "gross_margin": 40.0,
        "operating_margin": 20.0,
        "net_profit_margin": 12.0,
        "roi": 25.0,
        "roe": 30.0,
        "roa": 10.0,
        "debt_to_equity": 1.0,
        "current_ratio": None,
        "free_cash_flow": None,
    }


def test_undefined_denominators_do_not_create_fake_zero_metrics():
    assert percentage_change(0, 100) is None
    assert profit_margin(10, 0) is None
    assert calculate_roi(0, total_return=100) is None


def test_model_supplied_derived_values_are_replaced_not_trusted():
    data = {
        **RAW_FINANCIAL_DATA,
        "financial_ratios": {
            "revenue_growth_yoy": 999,
            "gross_margin": -42,
        },
        "key_metrics": {"profit_margin": 88, "roe": -100},
    }

    enriched = enrich_with_deterministic_metrics(data)

    assert enriched["financial_ratios"]["revenue_growth_yoy"] == 25.0
    assert enriched["financial_ratios"]["gross_margin"] == 40.0
    assert enriched["key_metrics"]["roe"] == 30.0
    assert "profit_margin" not in enriched["key_metrics"]
    assert data["financial_ratios"]["gross_margin"] == -42


def test_lead_score_and_rating_use_only_deterministic_signals():
    assessment = calculate_lead_assessment(
        {
            **RAW_FINANCIAL_DATA,
            "key_metrics": {"revenue_growth_yoy": -90, "roi": -90},
        }
    )

    assert assessment["investment_score"] == 85
    assert assessment["rating"] == "Strong Buy"
    assert assessment["confidence"] == "High"
    assert [row["signal"] for row in assessment["contributions"]] == [
        "revenue_growth",
        "net_profit_margin",
        "roi",
        "debt_to_equity",
    ]


def test_lead_ranking_is_numeric_stable_and_overwrites_model_order():
    ranked = rank_leads(
        [
            {
                "title": "Medium but near term",
                "potential": "Medium",
                "timeframe": "Short-term",
                "evidence": "Documented",
                "score": 1000,
                "rank": 1,
            },
            {
                "title": "High long term",
                "potential": "High",
                "timeframe": "Long-term",
                "evidence": "Documented",
                "score": -1,
                "rank": 9,
            },
            {
                "title": "Second equal high",
                "potential": "High",
                "timeframe": "Long-term",
                "evidence": "Documented",
            },
        ],
        "opportunity",
    )

    assert [row["title"] for row in ranked] == [
        "High long term",
        "Second equal high",
        "Medium but near term",
    ]
    assert [row["score"] for row in ranked] == [75, 75, 70]
    assert [row["rank"] for row in ranked] == [1, 2, 3]


def test_chatbot_context_exposes_python_metrics_and_forbids_model_math():
    from app.services.chatbot_service import ChatbotService

    service = ChatbotService()
    context = service._prepare_context(RAW_FINANCIAL_DATA)
    messages = service._build_messages(context, "What is revenue growth?", [])

    assert "Revenue Growth: 25.00%" in context
    assert "Never calculate, recompute, estimate, score, or rank" in messages[0]["content"]
