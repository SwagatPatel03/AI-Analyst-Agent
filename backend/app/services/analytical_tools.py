"""Validated, allow-listed analytical tools executed by the backend.

The model may select a tool and identify data paths, but it never supplies the
operands used in a calculation and it never supplies executable code.
"""
from __future__ import annotations

import json
import math
import statistics
from typing import Annotated, Any, Dict, List, Literal, Optional, Union

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, model_validator


DataPath = Annotated[
    str,
    Field(
        min_length=1,
        max_length=256,
        pattern=r"^[A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+)*$",
    ),
]
FieldPath = Annotated[
    str,
    Field(
        min_length=1,
        max_length=128,
        pattern=r"^[A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+)*$",
    ),
]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class CalculateRatioArguments(StrictModel):
    numerator_path: DataPath
    denominator_path: DataPath
    as_percentage: bool = False
    precision: int = Field(default=2, ge=0, le=6)


class ComparePeriodsArguments(StrictModel):
    current_path: DataPath
    previous_path: DataPath
    metric_name: str = Field(min_length=1, max_length=100)
    precision: int = Field(default=2, ge=0, le=6)


class DetectOutliersArguments(StrictModel):
    collection_path: DataPath
    value_field: Optional[FieldPath] = None
    label_field: Optional[FieldPath] = None
    method: Literal["iqr", "zscore"] = "iqr"
    threshold: float = Field(default=1.5, gt=0, le=10)


class RankSegmentsArguments(StrictModel):
    collection_path: DataPath
    value_field: FieldPath
    label_field: FieldPath
    order: Literal["ascending", "descending"] = "descending"
    limit: int = Field(default=5, ge=1, le=50)


class CreateChartArguments(StrictModel):
    collection_path: DataPath
    category_field: FieldPath
    value_fields: List[FieldPath] = Field(min_length=1, max_length=6)
    chart_type: Literal["bar", "line", "pie", "scatter", "area"]
    title: str = Field(min_length=1, max_length=140)
    max_items: int = Field(default=25, ge=1, le=100)

    @model_validator(mode="after")
    def validate_pie_series(self) -> "CreateChartArguments":
        if self.chart_type == "pie" and len(self.value_fields) != 1:
            raise ValueError("pie charts require exactly one value field")
        return self


class SummarizeTrendsArguments(StrictModel):
    series_path: DataPath
    value_field: Optional[FieldPath] = None
    label_field: Optional[FieldPath] = None
    metric_name: str = Field(min_length=1, max_length=100)
    precision: int = Field(default=2, ge=0, le=6)


class CalculateRatioCall(StrictModel):
    name: Literal["calculate_ratio"]
    arguments: CalculateRatioArguments


class ComparePeriodsCall(StrictModel):
    name: Literal["compare_periods"]
    arguments: ComparePeriodsArguments


class DetectOutliersCall(StrictModel):
    name: Literal["detect_outliers"]
    arguments: DetectOutliersArguments


class RankSegmentsCall(StrictModel):
    name: Literal["rank_segments"]
    arguments: RankSegmentsArguments


class CreateChartCall(StrictModel):
    name: Literal["create_chart"]
    arguments: CreateChartArguments


class SummarizeTrendsCall(StrictModel):
    name: Literal["summarize_trends"]
    arguments: SummarizeTrendsArguments


AnalyticalToolCall = Annotated[
    Union[
        CalculateRatioCall,
        ComparePeriodsCall,
        DetectOutliersCall,
        RankSegmentsCall,
        CreateChartCall,
        SummarizeTrendsCall,
    ],
    Field(discriminator="name"),
]

TOOL_CALL_ADAPTER = TypeAdapter(AnalyticalToolCall)
ALLOWED_TOOL_NAMES = frozenset(
    {
        "calculate_ratio",
        "compare_periods",
        "detect_outliers",
        "rank_segments",
        "create_chart",
        "summarize_trends",
    }
)


def parse_tool_call(raw_response: Union[str, Dict[str, Any]]) -> AnalyticalToolCall:
    """Parse and strictly validate a model-selected analytical tool call."""
    if isinstance(raw_response, str):
        content = raw_response.strip()
        if content.startswith("```"):
            content = content.removeprefix("```json").removeprefix("```")
            content = content.removesuffix("```").strip()
        start, end = content.find("{"), content.rfind("}")
        if start < 0 or end < start:
            raise ValueError("model response did not contain a JSON object")
        payload = json.loads(content[start : end + 1])
    else:
        payload = raw_response
    return TOOL_CALL_ADAPTER.validate_python(payload)


def tool_call_json_schema() -> Dict[str, Any]:
    return TOOL_CALL_ADAPTER.json_schema()


def describe_data_paths(data: Dict[str, Any], max_entries: int = 400) -> List[str]:
    """Describe available paths and types without exposing numeric values."""
    entries: List[str] = []

    def walk(value: Any, path: str) -> None:
        if len(entries) >= max_entries:
            return
        if isinstance(value, dict):
            if not value and path:
                entries.append(f"{path}: object (empty)")
            for key, child in value.items():
                child_path = f"{path}.{key}" if path else str(key)
                walk(child, child_path)
        elif isinstance(value, list):
            if not path:
                return
            if not value:
                entries.append(f"{path}: array (empty)")
            elif isinstance(value[0], dict):
                fields = ", ".join(
                    f"{key} ({_type_name(child)})"
                    for key, child in value[0].items()
                )
                entries.append(f"{path}: array of objects with fields [{fields}]")
            else:
                entries.append(f"{path}: array of {_type_name(value[0])}")
        elif path:
            entries.append(f"{path}: {_type_name(value)}")

    walk(data, "")
    return entries


def _type_name(value: Any) -> str:
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, (int, float)):
        return "number"
    if value is None:
        return "null"
    return type(value).__name__


class AnalyticalToolExecutor:
    """Dispatch validated tool calls to fixed backend implementations."""

    def execute(
        self, tool_call: AnalyticalToolCall, financial_data: Dict[str, Any]
    ) -> Dict[str, Any]:
        if tool_call.name not in ALLOWED_TOOL_NAMES:
            raise ValueError(f"tool is not allow-listed: {tool_call.name}")

        dispatch = {
            "calculate_ratio": self._calculate_ratio,
            "compare_periods": self._compare_periods,
            "detect_outliers": self._detect_outliers,
            "rank_segments": self._rank_segments,
            "create_chart": self._create_chart,
            "summarize_trends": self._summarize_trends,
        }
        return dispatch[tool_call.name](tool_call.arguments, financial_data)

    def _calculate_ratio(
        self, args: CalculateRatioArguments, data: Dict[str, Any]
    ) -> Dict[str, Any]:
        numerator = self._number(self._resolve(data, args.numerator_path))
        denominator = self._number(self._resolve(data, args.denominator_path))
        if denominator == 0:
            raise ValueError("cannot calculate a ratio with a zero denominator")
        multiplier = 100 if args.as_percentage else 1
        return {
            "numerator": numerator,
            "denominator": denominator,
            "ratio": round((numerator / denominator) * multiplier, args.precision),
            "unit": "percent" if args.as_percentage else "ratio",
        }

    def _compare_periods(
        self, args: ComparePeriodsArguments, data: Dict[str, Any]
    ) -> Dict[str, Any]:
        current = self._number(self._resolve(data, args.current_path))
        previous = self._number(self._resolve(data, args.previous_path))
        change = current - previous
        percent_change = None if previous == 0 else (change / abs(previous)) * 100
        return {
            "metric": args.metric_name,
            "current": current,
            "previous": previous,
            "absolute_change": round(change, args.precision),
            "percent_change": (
                None if percent_change is None else round(percent_change, args.precision)
            ),
            "direction": "up" if change > 0 else "down" if change < 0 else "flat",
        }

    def _detect_outliers(
        self, args: DetectOutliersArguments, data: Dict[str, Any]
    ) -> Dict[str, Any]:
        rows = self._series(
            self._resolve(data, args.collection_path),
            args.value_field,
            args.label_field,
        )
        if len(rows) < 3:
            raise ValueError("detect_outliers requires at least three numeric observations")
        values = [row["value"] for row in rows]

        if args.method == "iqr":
            q1, q3 = self._percentile(values, 0.25), self._percentile(values, 0.75)
            spread = q3 - q1
            lower, upper = q1 - args.threshold * spread, q3 + args.threshold * spread
            outliers = [row for row in rows if row["value"] < lower or row["value"] > upper]
            bounds: Dict[str, Any] = {"lower": lower, "upper": upper, "q1": q1, "q3": q3}
        else:
            mean = statistics.fmean(values)
            deviation = statistics.pstdev(values)
            outliers = [] if deviation == 0 else [
                {**row, "zscore": (row["value"] - mean) / deviation}
                for row in rows
                if abs((row["value"] - mean) / deviation) > args.threshold
            ]
            bounds = {"mean": mean, "standard_deviation": deviation}

        return {
            "method": args.method,
            "threshold": args.threshold,
            "observations": len(rows),
            "outliers": outliers,
            "outlier_count": len(outliers),
            "statistics": bounds,
        }

    def _rank_segments(
        self, args: RankSegmentsArguments, data: Dict[str, Any]
    ) -> Dict[str, Any]:
        rows = self._series(
            self._resolve(data, args.collection_path),
            args.value_field,
            args.label_field,
        )
        reverse = args.order == "descending"
        ranked = sorted(rows, key=lambda row: row["value"], reverse=reverse)[: args.limit]
        return {
            "value_field": args.value_field,
            "order": args.order,
            "rankings": [dict(rank=index, **row) for index, row in enumerate(ranked, 1)],
        }

    def _create_chart(
        self, args: CreateChartArguments, data: Dict[str, Any]
    ) -> Dict[str, Any]:
        collection = self._resolve(data, args.collection_path)
        if not isinstance(collection, list) or not collection:
            raise ValueError("create_chart requires a non-empty array data path")

        labels: List[str] = []
        datasets = [{"label": field, "values": []} for field in args.value_fields]
        for row in collection[: args.max_items]:
            if not isinstance(row, dict):
                raise ValueError("chart collection must contain objects")
            labels.append(str(self._resolve(row, args.category_field)))
            for dataset, field in zip(datasets, args.value_fields):
                dataset["values"].append(self._number(self._resolve(row, field)))

        return {
            "chart_type": args.chart_type,
            "title": args.title,
            "labels": labels,
            "datasets": datasets,
        }

    def _summarize_trends(
        self, args: SummarizeTrendsArguments, data: Dict[str, Any]
    ) -> Dict[str, Any]:
        rows = self._series(
            self._resolve(data, args.series_path),
            args.value_field,
            args.label_field,
        )
        if len(rows) < 2:
            raise ValueError("summarize_trends requires at least two numeric observations")
        values = [row["value"] for row in rows]
        change = values[-1] - values[0]
        percent_change = None if values[0] == 0 else (change / abs(values[0])) * 100
        period_changes = [right - left for left, right in zip(values, values[1:])]
        return {
            "metric": args.metric_name,
            "observations": len(values),
            "first": values[0],
            "last": values[-1],
            "absolute_change": round(change, args.precision),
            "percent_change": (
                None if percent_change is None else round(percent_change, args.precision)
            ),
            "direction": "up" if change > 0 else "down" if change < 0 else "flat",
            "minimum": min(values),
            "maximum": max(values),
            "mean": round(statistics.fmean(values), args.precision),
            "average_period_change": round(statistics.fmean(period_changes), args.precision),
            "volatility": round(statistics.pstdev(values), args.precision),
            "points": rows,
        }

    @staticmethod
    def _resolve(value: Any, path: str) -> Any:
        current = value
        for segment in path.split("."):
            if segment.startswith("__") or segment.endswith("__"):
                raise ValueError("dunder data paths are not allowed")
            if not isinstance(current, dict) or segment not in current:
                raise ValueError(f"data path does not exist: {path}")
            current = current[segment]
        return current

    def _series(
        self,
        collection: Any,
        value_field: Optional[str],
        label_field: Optional[str],
    ) -> List[Dict[str, Any]]:
        if not isinstance(collection, list):
            raise ValueError("series data path must resolve to an array")
        rows: List[Dict[str, Any]] = []
        for index, item in enumerate(collection):
            try:
                raw_value = self._resolve(item, value_field) if value_field else item
                label = self._resolve(item, label_field) if label_field else index + 1
                rows.append({"label": str(label), "value": self._number(raw_value)})
            except (TypeError, ValueError):
                continue
        if not rows:
            raise ValueError("series contains no numeric observations")
        return rows

    @staticmethod
    def _number(value: Any) -> float:
        if isinstance(value, bool) or value is None:
            raise ValueError("expected a numeric value")
        if isinstance(value, (int, float)):
            number = float(value)
        elif isinstance(value, str):
            cleaned = value.strip().replace(",", "").replace("$", "").replace("%", "")
            if cleaned.startswith("(") and cleaned.endswith(")"):
                cleaned = f"-{cleaned[1:-1]}"
            number = float(cleaned)
        else:
            raise ValueError("expected a numeric value")
        if not math.isfinite(number):
            raise ValueError("numeric value must be finite")
        return number

    @staticmethod
    def _percentile(values: List[float], percentile: float) -> float:
        ordered = sorted(values)
        position = (len(ordered) - 1) * percentile
        lower = math.floor(position)
        upper = math.ceil(position)
        if lower == upper:
            return ordered[lower]
        weight = position - lower
        return ordered[lower] * (1 - weight) + ordered[upper] * weight


analytical_tool_executor = AnalyticalToolExecutor()
