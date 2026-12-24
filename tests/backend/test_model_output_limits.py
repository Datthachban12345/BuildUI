import asyncio
import json as json_module

from backend.app.agent.model_adapters.openrouter_adapter import (
    OpenRouterAdapter,
)


class FakeAstryxProvider:
    @staticmethod
    def tool_definitions():
        return []

    async def execute(self, *_args):
        raise AssertionError("Research is not required in this test.")


class FakeStreamResponse:
    status_code = 200

    def __init__(self, chunks):
        self.chunks = chunks

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_args):
        return None

    async def aread(self):
        return b""

    async def aiter_lines(self):
        for chunk in self.chunks:
            yield f"data: {json_module.dumps(chunk)}"
        yield "data: [DONE]"


def _decision_chunk():
    tool_call = {
        "index": 0,
        "id": "decision",
        "type": "function",
        "function": {
            "name": "buildui_request_decision",
            "arguments": json_module.dumps({
                "in_scope": True,
                "required": False,
                "reason": "No external design research is needed.",
            }),
        },
    }
    return {"choices": [{"delta": {"tool_calls": [tool_call]}, "finish_reason": "tool_calls"}]}


def test_truncated_provider_response_is_reported_without_json_repair(monkeypatch):
    class FakeAsyncClient:
        requests = []

        def __init__(self, **_kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        def stream(self, _method, _url, headers, json):
            self.requests.append(json)
            if len(self.requests) == 1:
                chunks = [_decision_chunk()]
            else:
                chunks = [{
                    "choices": [{
                        "delta": {"content": '{"version":"1.0","createSurface":'},
                        "finish_reason": "length",
                    }],
                }]
            return FakeStreamResponse(chunks)

    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
    monkeypatch.setattr(
        "backend.app.agent.model_adapters.openrouter_adapter.httpx.AsyncClient",
        FakeAsyncClient,
    )

    result = asyncio.run(
        OpenRouterAdapter(astryx_provider=FakeAstryxProvider()).handle("Create a website")
    )

    assert not result.ok
    assert "truncated by provider token limit" in result.error
    assert "existing canvas was left unchanged" in result.error
    assert len(FakeAsyncClient.requests) == 2
    assert "max_tokens" not in FakeAsyncClient.requests[-1]


def test_streamed_completion_over_100000_characters_is_accepted(monkeypatch):
    class FakeAsyncClient:
        requests = []

        def __init__(self, **_kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        def stream(self, _method, _url, headers, json):
            self.requests.append(json)
            if len(self.requests) == 1:
                chunks = [_decision_chunk()]
            else:
                content = json_module.dumps({
                    "version": "1.0",
                    "createSurface": {
                        "surfaceId": "large-response",
                        "catalogId": "astryx-web-v1",
                        "components": [
                            {"id": "root", "component": "Container", "children": ["title"]},
                            {"id": "title", "component": "Heading", "props": {"text": "Hello"}},
                        ],
                    },
                }) + (" " * 100_001)
                chunks = [{
                    "choices": [{
                        "delta": {"content": content},
                        "finish_reason": "stop",
                    }],
                }]
            return FakeStreamResponse(chunks)

    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
    monkeypatch.setattr(
        "backend.app.agent.model_adapters.openrouter_adapter.httpx.AsyncClient",
        FakeAsyncClient,
    )

    result = asyncio.run(
        OpenRouterAdapter(astryx_provider=FakeAstryxProvider()).handle("Create a website")
    )

    assert result.ok
    assert result.a2ui["createSurface"]["surfaceId"] == "large-response"
    assert len(FakeAsyncClient.requests) == 2
