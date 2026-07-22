"""Contract tests for values that CloudFormation validates during deployment."""

import re
from pathlib import Path


TEMPLATE_PATH = (
    Path(__file__).resolve().parents[2] / "ops" / "infra" / "cloud-ready-foundation.yaml"
)
VALID_ORIGIN_REQUEST_HEADER_BEHAVIORS = {
    "none",
    "whitelist",
    "allViewer",
    "allViewerAndWhitelistCloudFront",
    "allExcept",
}


def _resource_block(template: str, logical_id: str) -> str:
    match = re.search(
        rf"(?ms)^  {re.escape(logical_id)}:\n(?P<body>.*?)(?=^  \S|\Z)",
        template,
    )
    assert match is not None, f"CloudFormation resource {logical_id} is missing"
    return match.group("body")


def test_api_origin_request_policy_excludes_viewer_host_header():
    template = TEMPLATE_PATH.read_text(encoding="utf-8")
    policy = _resource_block(template, "ApiOriginRequestPolicy")

    behaviors = re.findall(r"(?m)^\s+HeaderBehavior:\s+(\S+)\s*$", policy)
    assert behaviors == ["allExcept"]
    assert set(behaviors) <= VALID_ORIGIN_REQUEST_HEADER_BEHAVIORS
    assert re.search(r"(?m)^\s+Headers:\s*\n\s+- Host\s*$", policy)
