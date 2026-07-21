"""LLM-directed financial analysis using backend-owned analytical tools."""
from __future__ import annotations

import json
from typing import Any, Dict

from pydantic import ValidationError

from app.services.analytical_tools import (
    AnalyticalToolCall,
    analytical_tool_executor,
    describe_data_paths,
    parse_tool_call,
    tool_call_json_schema,
)
from app.utils.groq_client import groq_client


class AgenticAnalyst:
    """Select one validated tool with an LLM, then execute it in the backend."""

    def __init__(self) -> None:
        self.max_attempts = 2

    def analyze(
        self,
        user_query: str,
        excel_path: str,
        financial_data: Dict[str, Any],
    ) -> Dict[str, Any]:
        """Run one allow-listed analytical operation for a natural-language query.

        ``excel_path`` remains in the signature for API compatibility. The
        analytical executor reads only the already-extracted JSON data.
        """
        del excel_path
        try:
            tool_call, attempts = self._select_tool(user_query, financial_data)
            result = analytical_tool_executor.execute(tool_call, financial_data)
            return {
                "success": True,
                "query": user_query,
                "tool_call": tool_call.model_dump(mode="json"),
                "result": result,
                "explanation": self._explain(tool_call.name, result),
                "attempts": attempts,
            }
        except Exception as exc:
            return {
                "success": False,
                "query": user_query,
                "tool_call": None,
                "result": None,
                "error": str(exc),
                "explanation": f"Analysis could not be completed: {exc}",
                "attempts": self.max_attempts,
            }

    def _select_tool(
        self, user_query: str, financial_data: Dict[str, Any]
    ) -> tuple[AnalyticalToolCall, int]:
        schema = json.dumps(tool_call_json_schema(), separators=(",", ":"))
        paths = "\n".join(f"- {entry}" for entry in describe_data_paths(financial_data))
        base_prompt = f"""Select exactly one analytical tool for the user's request.

Return one JSON object matching the supplied schema. Return no prose, markdown,
Python, formulas, calculated values, or additional keys. Arguments must refer to
the available data paths; the backend will resolve values and perform all math.

User request:
{user_query}

Available data paths (types only; values are intentionally omitted):
{paths}

Tool-call JSON schema:
{schema}
"""
        messages = [
            {
                "role": "system",
                "content": (
                    "You route financial questions to validated analytical tools. "
                    "Never generate code and never calculate an answer yourself."
                ),
            },
            {"role": "user", "content": base_prompt},
        ]

        last_error: Exception | None = None
        for attempt in range(1, self.max_attempts + 1):
            raw_response = groq_client.structured_completion(messages, max_tokens=800)
            try:
                return parse_tool_call(raw_response), attempt
            except (ValidationError, ValueError, json.JSONDecodeError) as exc:
                last_error = exc
                messages.extend(
                    [
                        {"role": "assistant", "content": raw_response[:2000]},
                        {
                            "role": "user",
                            "content": (
                                "That tool call failed validation. Return a corrected JSON "
                                f"object only. Validation error: {exc}"
                            ),
                        },
                    ]
                )

        raise ValueError(f"model did not return a valid analytical tool call: {last_error}")

    @staticmethod
    def _explain(tool_name: str, result: Dict[str, Any]) -> str:
        """Build a deterministic explanation from backend-calculated results."""
        if tool_name == "calculate_ratio":
            suffix = "%" if result["unit"] == "percent" else ""
            return f"The calculated ratio is {result['ratio']}{suffix}."
        if tool_name == "compare_periods":
            pct = result.get("percent_change")
            pct_text = "undefined from a zero prior value" if pct is None else f"{pct}%"
            return (
                f"{result['metric']} moved {result['direction']} by "
                f"{result['absolute_change']} ({pct_text})."
            )
        if tool_name == "detect_outliers":
            return (
                f"The {result['method']} method found {result['outlier_count']} outlier(s) "
                f"across {result['observations']} observations."
            )
        if tool_name == "rank_segments":
            rankings = result.get("rankings", [])
            top = rankings[0]["label"] if rankings else "none"
            return f"Segments were ranked {result['order']}; the first-ranked segment is {top}."
        if tool_name == "create_chart":
            return (
                f"Created a backend-validated {result['chart_type']} chart specification "
                f"with {len(result['labels'])} categories."
            )
        if tool_name == "summarize_trends":
            pct = result.get("percent_change")
            change = "undefined" if pct is None else f"{pct}%"
            return (
                f"{result['metric']} trended {result['direction']} across "
                f"{result['observations']} observations, changing {change} overall."
            )
        raise ValueError(f"unsupported analytical tool: {tool_name}")


agentic_analyst = AgenticAnalyst()
