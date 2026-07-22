"""Deterministic financial arithmetic, scoring, and ranking.

Language models may extract raw observations and explain these results, but they
must never be the source of arithmetic, forecast gates, scores, or ordering.
"""

from __future__ import annotations

from copy import deepcopy
from math import isfinite
from typing import Any, Dict, Iterable, List, Optional, Sequence


CALCULATION_ENGINE = "python-v1"
DERIVED_METRIC_KEYS = frozenset(
    {
        "revenue_growth_yoy",
        "gross_profit",
        "operating_profit",
        "net_profit",
        "gross_margin",
        "operating_margin",
        "net_profit_margin",
        "profit_margin",
        "roi",
        "roe",
        "roa",
        "debt_to_equity",
        "current_ratio",
        "free_cash_flow",
    }
)


def _number(value: Any) -> Optional[float]:
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if isfinite(number) else None


def _first_number(values: Iterable[Any]) -> Optional[float]:
    for value in values:
        number = _number(value)
        if number is not None:
            return number
    return None


def _nested(data: Dict[str, Any], *path: str) -> Dict[str, Any]:
    value: Any = data
    for key in path:
        if not isinstance(value, dict):
            return {}
        value = value.get(key)
    return value if isinstance(value, dict) else {}


def percentage_change(previous: Any, current: Any, precision: int = 2) -> Optional[float]:
    """Return conventional percent change; zero has no defined growth rate."""
    previous_number, current_number = _number(previous), _number(current)
    if previous_number is None or current_number is None or previous_number == 0:
        return None
    return round(((current_number - previous_number) / abs(previous_number)) * 100, precision)


def profit_margin(profit: Any, revenue: Any, precision: int = 2) -> Optional[float]:
    profit_number, revenue_number = _number(profit), _number(revenue)
    if profit_number is None or revenue_number is None or revenue_number == 0:
        return None
    return round((profit_number / revenue_number) * 100, precision)


def calculate_roi(
    investment_cost: Any,
    *,
    total_return: Any = None,
    net_gain: Any = None,
    precision: int = 2,
) -> Optional[float]:
    """Calculate ROI from either total return or an explicitly supplied net gain."""
    cost = _number(investment_cost)
    if cost is None or cost == 0:
        return None
    gain = _number(net_gain)
    if gain is None:
        returned = _number(total_return)
        if returned is None:
            return None
        gain = returned - cost
    return round((gain / abs(cost)) * 100, precision)


def calculate_financial_metrics(data: Dict[str, Any]) -> Dict[str, Any]:
    """Calculate trusted metrics from raw statement observations and inputs."""
    statements = data.get("financial_statements")
    statements = statements if isinstance(statements, dict) else {}
    income_current = _nested(statements, "income_statement", "current_year")
    income_previous = _nested(statements, "income_statement", "previous_year")
    balance_current = _nested(statements, "balance_sheet", "current_year")
    cash_flow_current = _nested(statements, "cash_flow", "current_year")

    revenue_value = data.get("revenue")
    revenue_dict = revenue_value if isinstance(revenue_value, dict) else {}
    net_income_value = data.get("net_income")
    net_income_dict = net_income_value if isinstance(net_income_value, dict) else {}

    current_revenue = _first_number(
        (
            income_current.get("revenue"),
            revenue_dict.get("current"),
            revenue_dict.get("current_year"),
            revenue_value if not isinstance(revenue_value, dict) else None,
            data.get("current_revenue"),
        )
    )
    previous_revenue = _first_number(
        (
            income_previous.get("revenue"),
            revenue_dict.get("previous"),
            revenue_dict.get("previous_year"),
            data.get("previous_revenue"),
            (data.get("revenue_history") or [None, None])[-2]
            if isinstance(data.get("revenue_history"), list)
            and len(data["revenue_history"]) >= 2
            else None,
        )
    )
    cost_of_revenue = _first_number(
        (income_current.get("cost_of_revenue"), data.get("cost_of_revenue"))
    )
    reported_gross_profit = _first_number(
        (income_current.get("gross_profit"), data.get("gross_profit"))
    )
    gross_profit = (
        current_revenue - cost_of_revenue
        if current_revenue is not None and cost_of_revenue is not None
        else reported_gross_profit
    )
    operating_expenses = _first_number(
        (
            income_current.get("total_operating_expenses"),
            data.get("total_operating_expenses"),
        )
    )
    reported_operating_profit = _first_number(
        (
            income_current.get("operating_income"),
            data.get("operating_income"),
            data.get("operating_profit"),
        )
    )
    operating_profit = (
        gross_profit - operating_expenses
        if gross_profit is not None and operating_expenses is not None
        else reported_operating_profit
    )
    net_profit = _first_number(
        (
            income_current.get("net_income"),
            net_income_dict.get("current"),
            net_income_dict.get("current_year"),
            net_income_value if not isinstance(net_income_value, dict) else None,
        )
    )
    total_assets = _first_number(
        (balance_current.get("total_assets"), data.get("total_assets"))
    )
    total_liabilities = _first_number(
        (balance_current.get("total_liabilities"), data.get("total_liabilities"))
    )
    equity = _first_number(
        (
            balance_current.get("total_shareholders_equity"),
            data.get("shareholders_equity"),
            data.get("total_shareholders_equity"),
        )
    )
    current_assets = _first_number(
        (balance_current.get("total_current_assets"), data.get("total_current_assets"))
    )
    current_liabilities = _first_number(
        (
            balance_current.get("total_current_liabilities"),
            data.get("total_current_liabilities"),
        )
    )
    operating_cash_flow = _first_number(
        (
            cash_flow_current.get("net_cash_from_operating_activities"),
            data.get("operating_cash_flow"),
        )
    )
    capital_expenditures = _first_number(
        (cash_flow_current.get("capital_expenditures"), data.get("capital_expenditures"))
    )

    investment = data.get("investment")
    investment = investment if isinstance(investment, dict) else {}
    investment_cost = _first_number(
        (
            investment.get("cost"),
            investment.get("initial_investment"),
            data.get("investment_cost"),
            data.get("initial_investment"),
        )
    )
    total_return = _first_number(
        (
            investment.get("total_return"),
            investment.get("final_value"),
            data.get("total_return"),
            data.get("final_value"),
        )
    )
    net_gain = _first_number((investment.get("net_gain"), data.get("net_gain")))

    metrics = {
        "revenue_growth_yoy": percentage_change(previous_revenue, current_revenue),
        "gross_profit": None if gross_profit is None else round(gross_profit, 2),
        "operating_profit": None if operating_profit is None else round(operating_profit, 2),
        "net_profit": None if net_profit is None else round(net_profit, 2),
        "gross_margin": profit_margin(gross_profit, current_revenue),
        "operating_margin": profit_margin(operating_profit, current_revenue),
        "net_profit_margin": profit_margin(net_profit, current_revenue),
        "roi": calculate_roi(
            investment_cost,
            total_return=total_return,
            net_gain=net_gain,
        ),
        "roe": profit_margin(net_profit, equity),
        "roa": profit_margin(net_profit, total_assets),
        "debt_to_equity": (
            None
            if total_liabilities is None or equity in (None, 0)
            else round(total_liabilities / equity, 2)
        ),
        "current_ratio": (
            None
            if current_assets is None or current_liabilities in (None, 0)
            else round(current_assets / current_liabilities, 2)
        ),
        "free_cash_flow": (
            None
            if operating_cash_flow is None or capital_expenditures is None
            else round(operating_cash_flow - abs(capital_expenditures), 2)
        ),
    }
    return {
        "calculation_engine": CALCULATION_ENGINE,
        "inputs": {
            "current_revenue": current_revenue,
            "previous_revenue": previous_revenue,
            "cost_of_revenue": cost_of_revenue,
            "operating_expenses": operating_expenses,
            "net_income": net_profit,
            "total_assets": total_assets,
            "total_liabilities": total_liabilities,
            "shareholders_equity": equity,
            "current_assets": current_assets,
            "current_liabilities": current_liabilities,
            "operating_cash_flow": operating_cash_flow,
            "capital_expenditures": capital_expenditures,
            "investment_cost": investment_cost,
            "total_return": total_return,
            "net_gain": net_gain,
        },
        "metrics": metrics,
    }


def enrich_with_deterministic_metrics(data: Dict[str, Any]) -> Dict[str, Any]:
    """Return a copy where supported derived metrics come only from Python."""
    enriched = deepcopy(data)
    calculation = calculate_financial_metrics(enriched)
    enriched["deterministic_calculations"] = calculation
    available = {
        key: value for key, value in calculation["metrics"].items() if value is not None
    }
    ratios = enriched.get("financial_ratios")
    ratios = dict(ratios) if isinstance(ratios, dict) else {}
    for key in DERIVED_METRIC_KEYS:
        ratios.pop(key, None)
    ratios.update(available)
    enriched["financial_ratios"] = ratios
    key_metrics = enriched.get("key_metrics")
    key_metrics = dict(key_metrics) if isinstance(key_metrics, dict) else {}
    for key in DERIVED_METRIC_KEYS:
        key_metrics.pop(key, None)
    key_metrics.update(available)
    enriched["key_metrics"] = key_metrics
    return enriched


def _forecast_growth(predictions: Dict[str, Any]) -> Optional[float]:
    gate = predictions.get("confidence_gate")
    if predictions.get("analysis_mode") != "forecast":
        return None
    if isinstance(gate, dict) and not gate.get("passed"):
        return None
    forecast = predictions.get("forecast")
    if not isinstance(forecast, list) or not forecast:
        return None
    return _number(forecast[0].get("growth_rate"))


def calculate_lead_assessment(
    financial_data: Dict[str, Any], predictions: Optional[Dict[str, Any]] = None
) -> Dict[str, Any]:
    """Calculate a transparent investment lead score from trusted metrics."""
    enriched = enrich_with_deterministic_metrics(financial_data)
    metrics = enriched["deterministic_calculations"]["metrics"]
    predictions = predictions or {}
    contributions: List[Dict[str, Any]] = []
    score = 50

    growth = _forecast_growth(predictions)
    growth_source = "validated_forecast"
    if growth is None:
        growth = metrics.get("revenue_growth_yoy")
        growth_source = "reported_history"
    if growth is not None:
        if growth > 15:
            points = 20
        elif growth > 10:
            points = 15
        elif growth > 5:
            points = 10
        elif growth < 0:
            points = -15
        else:
            points = 0
        score += points
        contributions.append(
            {
                "signal": "revenue_growth",
                "value": growth,
                "source": growth_source,
                "points": points,
            }
        )

    net_margin = metrics.get("net_profit_margin")
    if net_margin is not None:
        points = 10 if net_margin > 20 else 5 if net_margin > 10 else 0
        if net_margin < 0:
            points = -15
        score += points
        contributions.append(
            {"signal": "net_profit_margin", "value": net_margin, "points": points}
        )

    roi = metrics.get("roi")
    if roi is not None:
        points = 10 if roi > 15 else 5 if roi > 5 else 0
        if roi < 0:
            points = -10
        score += points
        contributions.append({"signal": "roi", "value": roi, "points": points})

    debt_to_equity = metrics.get("debt_to_equity")
    if debt_to_equity is not None:
        points = 10 if debt_to_equity < 0.5 else 0
        if debt_to_equity > 1.5:
            points = -10
        score += points
        contributions.append({"signal": "debt_to_equity", "value": debt_to_equity, "points": points})

    score = max(0, min(100, score))
    signal_count = len(contributions)
    confidence = "High" if signal_count >= 4 else "Medium" if signal_count >= 2 else "Low"
    if score >= 80:
        rating = "Strong Buy"
    elif score >= 70:
        rating = "Buy"
    elif score >= 60:
        rating = "Hold"
    elif score >= 50:
        rating = "Cautious"
    else:
        rating = "Avoid"
    return {
        "calculation_engine": CALCULATION_ENGINE,
        "investment_score": score,
        "rating": rating,
        "confidence": confidence,
        "contributions": contributions,
    }


def rank_leads(items: Sequence[Dict[str, Any]], kind: str) -> List[Dict[str, Any]]:
    """Score and stably rank qualitative leads using fixed, inspectable weights."""
    category_field = {"opportunity": "potential", "risk": "severity", "catalyst": "impact"}[kind]
    category_weight = {"high": 60, "medium": 40, "low": 20}
    timeframe_weight = {"short-term": 20, "medium-term": 12, "long-term": 5}
    scored: List[tuple[int, int, Dict[str, Any]]] = []
    for index, item in enumerate(items):
        row = dict(item)
        score = category_weight.get(str(row.get(category_field, "")).lower(), 0)
        if kind == "opportunity":
            score += timeframe_weight.get(str(row.get("timeframe", "")).lower(), 0)
        if str(row.get("evidence", "")).strip():
            score += 10
        if kind == "risk" and str(row.get("mitigation", "")).strip():
            score += 5
        scored.append((score, index, row))
    scored.sort(key=lambda entry: (-entry[0], entry[1]))
    return [
        {**row, "score": score, "rank": rank}
        for rank, (score, _index, row) in enumerate(scored, start=1)
    ]
