from app.services.honest_forecasting import HonestForecaster


def test_two_annual_periods_return_scenario_contract():
    result = HonestForecaster().project(
        {"revenue_history": [100, 110], "fiscal_year": 2025}, report_id=7
    )

    assert {
        key: result[key]
        for key in (
            "analysis_mode",
            "data_points",
            "data_frequency",
            "sufficient_for_forecast",
        )
    } == {
        "analysis_mode": "scenario_projection",
        "data_points": 2,
        "data_frequency": "annual",
        "sufficient_for_forecast": False,
    }
    assert len(result["scenarios"]) == 3
    assert result["assumptions"]
    assert result["warnings"]
    assert "forecast" not in result


def test_seven_quarters_are_scenario_only():
    result = HonestForecaster().project(
        {
            "data_frequency": "quarterly",
            "revenue_history": [100, 105, 103, 109, 112, 115, 119],
        },
        report_id=8,
    )

    assert result["data_frequency"] == "quarterly"
    assert result["data_points"] == 7
    assert result["analysis_mode"] == "scenario_projection"
    assert result["sufficient_for_forecast"] is False


def test_eight_quarters_are_validated_before_forecasting():
    result = HonestForecaster().project(
        {
            "data_frequency": "quarterly",
            "revenue_history": [100, 105, 110, 115, 120, 125, 130, 135],
        },
        report_id=11,
    )

    assert result["data_points"] == 8
    assert result["analysis_mode"] == "forecast"
    assert result["selected_model"] == "drift"
    assert all(row["walk_forward_folds"] == 4 for row in result["validation"])


def test_drift_must_beat_naive_before_result_is_a_forecast():
    result = HonestForecaster().project(
        {"revenue_history": [100, 110, 120, 130, 140], "fiscal_year": 2025},
        report_id=9,
    )

    assert result["analysis_mode"] == "forecast"
    assert result["sufficient_for_forecast"] is True
    assert result["selected_model"] == "drift"
    assert {row["model"] for row in result["validation"]} == {
        "naive",
        "drift",
        "exponential_smoothing",
    }
    assert all("mae" in row and "mape" in row for row in result["validation"])
    assert len(result["forecast"]) == 3


def test_enough_history_stays_scenario_only_when_naive_is_not_beaten():
    result = HonestForecaster().project(
        {"revenue_history": [100, 100, 100, 100, 100]}, report_id=10
    )

    assert result["analysis_mode"] == "scenario_projection"
    assert result["sufficient_for_forecast"] is False
    assert "forecast" not in result
    assert any("naive baseline" in warning for warning in result["warnings"])
