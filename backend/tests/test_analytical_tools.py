import unittest

from pydantic import ValidationError

from app.services.analytical_tools import (
    ALLOWED_TOOL_NAMES,
    analytical_tool_executor,
    describe_data_paths,
    parse_tool_call,
)


SAMPLE_DATA = {
    "financial_statements": {
        "income_statement": {
            "current_year": {"revenue": 120.0, "net_income": 24.0},
            "previous_year": {"revenue": 100.0, "net_income": 15.0},
        }
    },
    "segments": [
        {"name": "Core", "revenue": 70.0},
        {"name": "Cloud", "revenue": 45.0},
        {"name": "Other", "revenue": 5.0},
    ],
    "history": [80.0, 90.0, 100.0, 120.0],
    "observations": [10.0, 11.0, 10.5, 12.0, 100.0],
}


class AnalyticalToolTests(unittest.TestCase):
    def execute(self, payload):
        return analytical_tool_executor.execute(parse_tool_call(payload), SAMPLE_DATA)

    def test_allow_list_is_exact(self):
        self.assertEqual(
            ALLOWED_TOOL_NAMES,
            {
                "calculate_ratio",
                "compare_periods",
                "detect_outliers",
                "rank_segments",
                "create_chart",
                "summarize_trends",
            },
        )

    def test_model_path_inventory_omits_financial_values(self):
        inventory = "\n".join(describe_data_paths(SAMPLE_DATA))
        self.assertIn("current_year.revenue: number", inventory)
        self.assertNotIn("120.0", inventory)

    def test_unknown_tool_is_rejected(self):
        with self.assertRaises(ValidationError):
            parse_tool_call({"name": "execute_python", "arguments": {"code": "1+1"}})

    def test_extra_arguments_are_rejected(self):
        with self.assertRaises(ValidationError):
            parse_tool_call(
                {
                    "name": "calculate_ratio",
                    "arguments": {
                        "numerator_path": "history",
                        "denominator_path": "history",
                        "code": "print('not allowed')",
                    },
                }
            )

    def test_argument_types_are_strict(self):
        with self.assertRaises(ValidationError):
            parse_tool_call(
                {
                    "name": "compare_periods",
                    "arguments": {
                        "current_path": "financial_statements.income_statement.current_year.revenue",
                        "previous_path": "financial_statements.income_statement.previous_year.revenue",
                        "metric_name": "Revenue",
                        "precision": "2",
                    },
                }
            )

    def test_calculate_ratio_resolves_backend_values(self):
        result = self.execute(
            {
                "name": "calculate_ratio",
                "arguments": {
                    "numerator_path": "financial_statements.income_statement.current_year.net_income",
                    "denominator_path": "financial_statements.income_statement.current_year.revenue",
                    "as_percentage": True,
                },
            }
        )
        self.assertEqual(result["ratio"], 20.0)

    def test_compare_periods_calculates_change(self):
        result = self.execute(
            {
                "name": "compare_periods",
                "arguments": {
                    "current_path": "financial_statements.income_statement.current_year.revenue",
                    "previous_path": "financial_statements.income_statement.previous_year.revenue",
                    "metric_name": "Revenue",
                },
            }
        )
        self.assertEqual(result["absolute_change"], 20.0)
        self.assertEqual(result["percent_change"], 20.0)

    def test_detect_outliers_uses_backend_series(self):
        result = self.execute(
            {
                "name": "detect_outliers",
                "arguments": {"collection_path": "observations", "method": "iqr"},
            }
        )
        self.assertEqual(result["outlier_count"], 1)
        self.assertEqual(result["outliers"][0]["value"], 100.0)

    def test_rank_segments(self):
        result = self.execute(
            {
                "name": "rank_segments",
                "arguments": {
                    "collection_path": "segments",
                    "value_field": "revenue",
                    "label_field": "name",
                    "limit": 2,
                },
            }
        )
        self.assertEqual([row["label"] for row in result["rankings"]], ["Core", "Cloud"])

    def test_create_chart_returns_chart_data_not_code(self):
        result = self.execute(
            {
                "name": "create_chart",
                "arguments": {
                    "collection_path": "segments",
                    "category_field": "name",
                    "value_fields": ["revenue"],
                    "chart_type": "bar",
                    "title": "Segment revenue",
                },
            }
        )
        self.assertEqual(result["labels"], ["Core", "Cloud", "Other"])
        self.assertEqual(result["datasets"][0]["values"], [70.0, 45.0, 5.0])

    def test_summarize_trends(self):
        result = self.execute(
            {
                "name": "summarize_trends",
                "arguments": {
                    "series_path": "history",
                    "metric_name": "Revenue",
                },
            }
        )
        self.assertEqual(result["direction"], "up")
        self.assertEqual(result["percent_change"], 50.0)


if __name__ == "__main__":
    unittest.main()
