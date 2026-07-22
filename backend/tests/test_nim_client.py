import os

import httpx
import pytest
from pydantic import BaseModel, ConfigDict, TypeAdapter

os.environ.setdefault("APP_NAME", "Finalyst Test")
os.environ.setdefault("SECRET_KEY", "test-secret")
os.environ.setdefault("DATABASE_URL", "sqlite:///:memory:")
os.environ.setdefault("CORS_ORIGINS", "http://localhost:5173")

from app.utils.nim_client import NIMClient, NIMModelsFailedError


PRIMARY_MODEL = "nvidia/nemotron-3-super-120b-a12b"
FALLBACK_MODEL = "nvidia/nemotron-3-nano-30b-a3b"


class StrictFinancialOutput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    company: str
    rating: str


FINANCIAL_SCHEMA = TypeAdapter(StrictFinancialOutput)


class FakeResponse:
    def __init__(self, content="NIM answer"):
        self.content = content

    def raise_for_status(self):
        return None

    def json(self):
        return {"choices": [{"message": {"content": self.content}}]}


class FakeHttpClient:
    def __init__(self, actions=None):
        self.actions = list(actions or [FakeResponse()])
        self.requests = []

    @property
    def request(self):
        return self.requests[-1]

    def post(self, url, **kwargs):
        self.requests.append({"url": url, **kwargs})
        action = self.actions.pop(0)
        if isinstance(action, Exception):
            raise action
        return action


def make_client(http_client, **kwargs):
    return NIMClient(
        api_key="nvapi-test",
        base_url="https://nim.example/v1/",
        model=PRIMARY_MODEL,
        fallback_model=FALLBACK_MODEL,
        http_client=http_client,
        **kwargs,
    )


def test_nim_client_uses_openai_compatible_chat_endpoint():
    http_client = FakeHttpClient()
    client = make_client(http_client, request_timeout=17)

    result = client.chat_completion(
        [{"role": "user", "content": "Analyze this report"}],
        temperature=0.2,
        max_tokens=1024,
    )

    assert result == "NIM answer"
    assert http_client.request["url"] == "https://nim.example/v1/chat/completions"
    assert http_client.request["headers"]["Authorization"] == "Bearer nvapi-test"
    assert http_client.request["timeout"] == 17
    assert http_client.request["json"] == {
        "model": PRIMARY_MODEL,
        "messages": [{"role": "user", "content": "Analyze this report"}],
        "temperature": 0.2,
        "top_p": 0.7,
        "max_tokens": 1024,
        "stream": False,
    }


def test_generation_adapter_uses_low_financial_temperature_by_default():
    http_client = FakeHttpClient()
    client = make_client(http_client, financial_temperature=0.1)

    response = client.generation_model.generate_content(
        "Analyze financial performance",
        generation_config={"max_output_tokens": 2048},
    )

    assert response.text == "NIM answer"
    assert http_client.request["json"]["temperature"] == 0.1
    assert http_client.request["json"]["max_tokens"] == 2048


def test_structured_completion_retries_malformed_json_once():
    http_client = FakeHttpClient(
        [
            FakeResponse("```json\n{not-json}\n```"),
            FakeResponse('{"company":"Finalyst","rating":"Buy"}'),
        ]
    )
    client = make_client(http_client)

    result = client.structured_completion(
        [{"role": "user", "content": "Return an assessment"}],
        schema=FINANCIAL_SCHEMA,
    )

    assert result == StrictFinancialOutput(company="Finalyst", rating="Buy")
    assert [request["json"]["model"] for request in http_client.requests] == [
        PRIMARY_MODEL,
        PRIMARY_MODEL,
    ]
    assert all(
        request["json"]["response_format"] == {"type": "json_object"}
        for request in http_client.requests
    )


def test_structured_completion_rejects_schema_mismatch_then_uses_nano():
    http_client = FakeHttpClient(
        [
            FakeResponse('{"company":"Finalyst","rating":7}'),
            FakeResponse('{"company":"Finalyst","rating":7}'),
            FakeResponse('{"company":"Finalyst","rating":"Hold"}'),
        ]
    )
    client = make_client(http_client)

    result = client.structured_completion(
        [{"role": "user", "content": "Return an assessment"}],
        schema=FINANCIAL_SCHEMA,
    )

    assert result.rating == "Hold"
    assert [request["json"]["model"] for request in http_client.requests] == [
        PRIMARY_MODEL,
        PRIMARY_MODEL,
        FALLBACK_MODEL,
    ]


def test_timeout_uses_nano_fallback_with_configured_timeout():
    http_client = FakeHttpClient(
        [
            httpx.ReadTimeout("primary timed out"),
            FakeResponse("Fallback answer"),
        ]
    )
    client = make_client(http_client, request_timeout=9.5)

    result = client.chat_completion([{"role": "user", "content": "Analyze"}])

    assert result == "Fallback answer"
    assert [request["json"]["model"] for request in http_client.requests] == [
        PRIMARY_MODEL,
        FALLBACK_MODEL,
    ]
    assert [request["timeout"] for request in http_client.requests] == [9.5, 9.5]


def test_clear_error_when_primary_and_fallback_both_fail():
    http_client = FakeHttpClient(
        [httpx.ReadTimeout("primary timed out"), httpx.ReadTimeout("nano timed out")]
    )
    client = make_client(http_client)

    with pytest.raises(NIMModelsFailedError) as exc_info:
        client.chat_completion([{"role": "user", "content": "Analyze"}])

    message = str(exc_info.value)
    assert "primary and fallback models failed" in message
    assert PRIMARY_MODEL in message
    assert FALLBACK_MODEL in message
    assert message.count("request timed out") == 2


def test_non_positive_timeout_is_rejected():
    with pytest.raises(ValueError, match="timeout must be greater than zero"):
        make_client(FakeHttpClient(), request_timeout=0)
