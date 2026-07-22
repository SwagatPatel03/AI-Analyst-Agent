"""Evidence-gated revenue forecasting and scenario projection service."""

from __future__ import annotations

from datetime import datetime
from math import isfinite
from statistics import fmean, median, stdev
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple


ANNUAL_MIN_PERIODS = 5
QUARTERLY_MIN_PERIODS = 8
MIN_VALIDATION_IMPROVEMENT_PCT = 5.0


class HonestForecaster:
    """Only label an extrapolation a forecast when it beats a naive baseline."""

    def project(self, financial_data: Dict[str, Any], report_id: int) -> Dict[str, Any]:
        frequency = self._detect_frequency(financial_data)
        values, labels = self._extract_history(financial_data, frequency)
        minimum = QUARTERLY_MIN_PERIODS if frequency == "quarterly" else ANNUAL_MIN_PERIODS
        horizon = 4 if frequency == "quarterly" else 3
        result: Dict[str, Any] = {
            "analysis_mode": "scenario_projection",
            "data_points": len(values),
            "data_frequency": frequency,
            "sufficient_for_forecast": False,
            "scenarios": [],
            "assumptions": [],
            "warnings": [],
            "success": bool(values),
            "report_id": report_id,
            "timestamp": datetime.now().isoformat(),
            "forecast_inputs": {
                "calculation_engine": "python-v1",
                "frequency": frequency,
                "minimum_periods": minimum,
                "horizon": horizon,
                "observations": [round(value, 2) for value in values],
            },
            "confidence_gate": {
                "calculation_engine": "python-v1",
                "passed": False,
                "history_gate_passed": len(values) >= minimum,
                "validation_gate_passed": False,
                "minimum_validation_improvement_pct": MIN_VALIDATION_IMPROVEMENT_PCT,
            },
        }

        if not values:
            result["error"] = "No usable revenue history was found."
            result["warnings"].append(
                "Revenue history must contain finite numeric observations in chronological order."
            )
            return result

        result["observed_periods"] = [
            {"period": label, "value": round(value, 2)}
            for label, value in zip(labels, values)
        ]
        if len(values) < minimum:
            result["scenarios"] = self._build_scenarios(values, labels, frequency)
            result["assumptions"] = self._scenario_assumptions(frequency)
            result["warnings"].append(
                f"Only {len(values)} {frequency} periods are available; at least {minimum} are required to evaluate a forecast."
            )
            result["warnings"].append(
                "These are conditional scenario projections, not predictions or confidence intervals."
            )
            return result

        validation = self._walk_forward_validation(values, frequency)
        result["validation"] = validation
        gate = self._evaluate_confidence_gate(validation, len(values), minimum)
        result["confidence_gate"] = gate

        if not gate["passed"]:
            result["scenarios"] = self._build_scenarios(values, labels, frequency)
            result["assumptions"] = self._scenario_assumptions(frequency)
            result["warnings"].append(
                "No tested method cleared the deterministic validation gate against the naive baseline, so the output remains scenario-only."
            )
            return result

        best = next(
            row for row in validation if row["model"] == gate["selected_model"]
        )
        predictions = self._forecast(values, best["model"], horizon)
        future_labels = self._future_labels(labels, frequency, horizon)
        metadata = financial_data.get("metadata")
        metadata = metadata if isinstance(metadata, dict) else {}
        currency = financial_data.get("currency") or metadata.get("currency")

        result.update(
            {
                "analysis_mode": "forecast",
                "sufficient_for_forecast": True,
                "selected_model": best["model"],
                "forecast": [
                    {
                        "period": label,
                        "value": round(value, 2),
                        "growth_rate": self._growth_rate(previous, value),
                        **({"currency": currency} if currency else {}),
                    }
                    for label, previous, value in zip(
                        future_labels, [values[-1], *predictions[:-1]], predictions
                    )
                ],
                "assumptions": [
                    "Historical revenue observations are ordered from oldest to newest.",
                    "Walk-forward validation uses only observations available before each test period.",
                    f"The {best['model'].replace('_', ' ')} method is used because its validation MAE is lower than naive MAE.",
                ],
            }
        )
        if any(row["mape"] is None for row in validation):
            result["warnings"].append(
                "MAPE is unavailable where all validation actuals are zero; MAE remains the selection metric."
            )
        return result

    def _evaluate_confidence_gate(
        self,
        validation: Sequence[Dict[str, Any]],
        data_points: int,
        minimum_periods: int,
    ) -> Dict[str, Any]:
        """Apply an explicit deterministic gate; this is not an LLM confidence claim."""
        naive_mae = self._metric(validation, "naive", "mae")
        challengers = [row for row in validation if row["model"] != "naive"]
        best = min(challengers, key=lambda row: (row["mae"], row["model"]))
        improvement = (
            0.0
            if naive_mae == 0
            else round(((naive_mae - float(best["mae"])) / naive_mae) * 100, 2)
        )
        history_passed = data_points >= minimum_periods
        validation_passed = (
            float(best["mae"]) < naive_mae
            and improvement >= MIN_VALIDATION_IMPROVEMENT_PCT
        )
        return {
            "calculation_engine": "python-v1",
            "passed": history_passed and validation_passed,
            "history_gate_passed": history_passed,
            "validation_gate_passed": validation_passed,
            "minimum_periods": minimum_periods,
            "data_points": data_points,
            "baseline_model": "naive",
            "baseline_mae": naive_mae,
            "selected_model": best["model"],
            "selected_model_mae": float(best["mae"]),
            "validation_improvement_pct": improvement,
            "minimum_validation_improvement_pct": MIN_VALIDATION_IMPROVEMENT_PCT,
        }

    def _detect_frequency(self, data: Dict[str, Any]) -> str:
        metadata = data.get("metadata") if isinstance(data.get("metadata"), dict) else {}
        explicit = str(
            data.get("data_frequency")
            or data.get("frequency")
            or metadata.get("data_frequency")
            or metadata.get("reporting_frequency")
            or ""
        ).lower()
        if "quarter" in explicit:
            return "quarterly"
        if any(key in data for key in ("quarterly_revenue_history", "revenue_quarterly_history")):
            return "quarterly"
        return "annual"

    def _extract_history(
        self, data: Dict[str, Any], frequency: str
    ) -> Tuple[List[float], List[Any]]:
        keys = (
            ("quarterly_revenue_history", "revenue_quarterly_history", "revenue_history")
            if frequency == "quarterly"
            else ("revenue_history", "annual_revenue_history")
        )
        raw: Any = []
        for key in keys:
            if isinstance(data.get(key), list) and data[key]:
                raw = data[key]
                break
        if not raw and data.get("revenue") is not None:
            raw = [data["revenue"]]

        values: List[float] = []
        provided_labels: List[Any] = []
        has_explicit_labels = True
        for item in raw:
            value: Any = item
            label: Any = None
            if isinstance(item, dict):
                value = next(
                    (item[key] for key in ("revenue", "value", "amount") if item.get(key) is not None),
                    None,
                )
                label = next(
                    (item[key] for key in ("period", "year", "quarter", "label") if item.get(key) is not None),
                    None,
                )
            try:
                number = float(value)
            except (TypeError, ValueError):
                continue
            if not isfinite(number):
                continue
            values.append(number)
            provided_labels.append(label)
            has_explicit_labels = has_explicit_labels and label is not None

        if values and has_explicit_labels:
            return values, provided_labels
        return values, self._historical_labels(data, frequency, len(values))

    def _historical_labels(self, data: Dict[str, Any], frequency: str, count: int) -> List[Any]:
        metadata = data.get("metadata") if isinstance(data.get("metadata"), dict) else {}
        fiscal_year = data.get("fiscal_year") or metadata.get("fiscal_year")
        try:
            end_year = int(fiscal_year)
        except (TypeError, ValueError):
            end_year = datetime.now().year
        if frequency == "annual":
            return list(range(end_year - count + 1, end_year + 1))
        return [f"Period {index}" for index in range(1, count + 1)]

    def _walk_forward_validation(
        self, values: Sequence[float], frequency: str
    ) -> List[Dict[str, Any]]:
        start = 4 if frequency == "quarterly" else 2
        predictors: Dict[str, Callable[[Sequence[float]], float]] = {
            "naive": self._naive,
            "drift": self._drift,
            "exponential_smoothing": self._exponential_smoothing,
        }
        rows: List[Dict[str, Any]] = []
        for name, predictor in predictors.items():
            actuals: List[float] = []
            predictions: List[float] = []
            for test_index in range(start, len(values)):
                train = values[:test_index]
                actuals.append(values[test_index])
                predictions.append(predictor(train))
            rows.append(
                {
                    "model": name,
                    "mae": round(fmean(abs(a - p) for a, p in zip(actuals, predictions)), 4),
                    "mape": self._mape(actuals, predictions),
                    "walk_forward_folds": len(actuals),
                }
            )
        return rows

    @staticmethod
    def _naive(values: Sequence[float]) -> float:
        return values[-1]

    @staticmethod
    def _drift(values: Sequence[float]) -> float:
        if len(values) < 2:
            return values[-1]
        return values[-1] + (values[-1] - values[0]) / (len(values) - 1)

    def _exponential_smoothing(self, values: Sequence[float]) -> float:
        if len(values) < 2:
            return values[-1]
        alphas = [step / 10 for step in range(1, 10)]
        alpha = min(alphas, key=lambda candidate: self._smoothing_fit_mae(values, candidate))
        level = values[0]
        for value in values[1:]:
            level = alpha * value + (1 - alpha) * level
        return level

    @staticmethod
    def _smoothing_fit_mae(values: Sequence[float], alpha: float) -> float:
        level = values[0]
        errors: List[float] = []
        for value in values[1:]:
            errors.append(abs(value - level))
            level = alpha * value + (1 - alpha) * level
        return fmean(errors)

    def _forecast(self, values: Sequence[float], model: str, horizon: int) -> List[float]:
        if model == "drift":
            step = (values[-1] - values[0]) / (len(values) - 1)
            return [values[-1] + step * offset for offset in range(1, horizon + 1)]
        if model == "exponential_smoothing":
            level = self._exponential_smoothing(values)
            return [level] * horizon
        return [values[-1]] * horizon

    def _build_scenarios(
        self, values: Sequence[float], labels: Sequence[Any], frequency: str
    ) -> List[Dict[str, Any]]:
        horizon = 4 if frequency == "quarterly" else 3
        future_labels = self._future_labels(labels, frequency, horizon)
        growth_rates = [
            (current / previous) - 1
            for previous, current in zip(values, values[1:])
            if previous != 0
        ]
        base_rate = median(growth_rates) if growth_rates else 0.0
        spread = stdev(growth_rates) if len(growth_rates) >= 2 else abs(base_rate)
        rates = (
            ("downside", base_rate - spread),
            ("base", base_rate),
            ("upside", base_rate + spread),
        )
        scenarios: List[Dict[str, Any]] = []
        for name, rate in rates:
            projections: List[Dict[str, Any]] = []
            value = values[-1]
            for label in future_labels:
                value *= 1 + rate
                projections.append({"period": label, "value": round(value, 2)})
            scenarios.append(
                {
                    "name": name,
                    "growth_rate": round(rate * 100, 2),
                    "projections": projections,
                    "description": "Conditional path derived from the observed revenue trend and variability.",
                }
            )
        return scenarios

    @staticmethod
    def _scenario_assumptions(frequency: str) -> List[str]:
        period_name = "quarter" if frequency == "quarterly" else "year"
        return [
            "Historical revenue observations are ordered from oldest to newest.",
            f"Each projection step represents one {period_name}.",
            "Scenario growth rates use only the observed revenue history; no industry average is applied.",
            "Scenarios are conditional illustrations and have no assigned probability.",
        ]

    @staticmethod
    def _future_labels(labels: Sequence[Any], frequency: str, horizon: int) -> List[Any]:
        if frequency == "annual":
            try:
                last = int(labels[-1])
                return [last + offset for offset in range(1, horizon + 1)]
            except (TypeError, ValueError):
                pass
        period_name = "quarter" if frequency == "quarterly" else "year"
        return [f"Next {period_name} {offset}" for offset in range(1, horizon + 1)]

    @staticmethod
    def _growth_rate(previous: float, current: float) -> Optional[float]:
        if previous == 0:
            return None
        return round(((current / previous) - 1) * 100, 2)

    @staticmethod
    def _mape(actuals: Sequence[float], predictions: Sequence[float]) -> Optional[float]:
        errors = [
            abs((actual - predicted) / actual) * 100
            for actual, predicted in zip(actuals, predictions)
            if actual != 0
        ]
        return round(fmean(errors), 4) if errors else None

    @staticmethod
    def _metric(rows: Sequence[Dict[str, Any]], model: str, metric: str) -> float:
        return next(float(row[metric]) for row in rows if row["model"] == model)


honest_forecaster = HonestForecaster()
