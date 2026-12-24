import asyncio
import json
import sys

from backend.app.agent.model_adapters.openrouter_adapter import (
    OpenRouterAdapter,
    _request_decision_tool,
)
from backend.app.agent.prompts.apple_designer import AppleDesignerPrompt
from backend.app.agent.research.astryx_cli import AstryxCLIProvider
from backend.app.agent.research.decision import (
    REQUEST_DECISION_ARGUMENT_SCHEMA,
    REQUEST_DECISION_GUIDANCE,
)
from backend.app.agent.research.openverse_images import OpenverseImageSearchProvider
from backend.app.agent.validators.a2ui_validator import A2UIValidator


def _cli_root(tmp_path, version="0.7.20", pinned_version="0.7.20"):
    (tmp_path / "package.json").write_text(
        json.dumps({"devDependencies": {"@astryxdesign/cli": pinned_version}}),
        encoding="utf-8",
    )
    package_dir = tmp_path / "node_modules" / "@astryxdesign" / "cli"
    package_dir.mkdir(parents=True)
    entry = package_dir / "clients" / "cli" / "bin" / "astryx.mjs"
    entry.parent.mkdir(parents=True)
    entry.write_text("", encoding="utf-8")
    (package_dir / "package.json").write_text(
        json.dumps({
            "version": version,
            "bin": {"astryx": "./clients/cli/bin/astryx.mjs"},
        }),
        encoding="utf-8",
    )
    return tmp_path


def _envelope(response_type="search", data=None, version="0.7.20"):
    return {
        "apiVersion": 1,
        "type": response_type,
        "data": data if data is not None else {"results": [{"name": "Button"}]},
        "meta": {"answeredBy": {"cli": version, "core": None, "copy": "project"}},
    }


def test_agent_prompt_tool_schema_and_backend_share_one_decision_contract():
    decision_tool = _request_decision_tool()["function"]

    assert decision_tool["description"] == REQUEST_DECISION_GUIDANCE
    assert decision_tool["parameters"] == REQUEST_DECISION_ARGUMENT_SCHEMA
    assert decision_tool["parameters"]["required"] == ["in_scope", "required", "reason"]
    assert REQUEST_DECISION_GUIDANCE in AppleDesignerPrompt.system()
    assert "follow the shared scope and Astryx research policy above" in AppleDesignerPrompt.one_turn_system()


def test_astryx_provider_validates_cli_version_and_caches_success(tmp_path, monkeypatch):
    root = _cli_root(tmp_path)
    monkeypatch.setattr("backend.app.agent.research.astryx_cli.shutil.which", lambda _: "node")
    calls = []

    async def runner(command, cwd, timeout, output_limit):
        calls.append((command, cwd, timeout, output_limit))
        return 0, json.dumps(_envelope()).encode(), b""

    provider = AstryxCLIProvider(repo_root=root, command_runner=runner)
    args = {"query": "pricing page", "type": "template", "limit": 3}
    first = asyncio.run(provider.execute("astryx_search", args))
    second = asyncio.run(provider.execute("astryx_search", args))

    assert first["status"] == "success"
    assert first["response"]["data"]["results"][0]["name"] == "Button"
    assert second["cached"] is True
    assert len(calls) == 1
    assert calls[0][0][-7:] == [
        "search", "pricing page", "--type", "template", "--limit", "3", "--json"
    ]


def test_astryx_provider_does_not_apply_a_cli_timeout_by_default(tmp_path, monkeypatch):
    root = _cli_root(tmp_path)
    monkeypatch.setattr("backend.app.agent.research.astryx_cli.shutil.which", lambda _: "node")
    received_timeouts = []

    async def runner(_command, _cwd, timeout, _output_limit):
        received_timeouts.append(timeout)
        return 0, json.dumps(_envelope("docs.tokens")).encode(), b""

    provider = AstryxCLIProvider(repo_root=root, command_runner=runner)
    result = asyncio.run(provider.execute("astryx_docs", {
        "topic": "tokens",
        "detail": "brief",
    }))

    assert result["status"] == "success"
    assert received_timeouts == [None]


def test_astryx_command_uses_blocking_fallback_when_asyncio_subprocess_is_unsupported(
    tmp_path,
    monkeypatch,
):
    async def unsupported_subprocess(*_args, **_kwargs):
        raise NotImplementedError

    monkeypatch.setattr(asyncio, "create_subprocess_exec", unsupported_subprocess)
    result = asyncio.run(AstryxCLIProvider._run_command(
        [sys.executable, "-c", "import sys; print('stdout'); print('stderr', file=sys.stderr)"],
        tmp_path,
        None,
        1024,
    ))

    assert result[0] == 0
    assert result[1].decode().splitlines() == ["stdout"]
    assert result[2].decode().splitlines() == ["stderr"]


def test_astryx_blocking_fallback_enforces_output_limit(tmp_path, monkeypatch):
    async def unsupported_subprocess(*_args, **_kwargs):
        raise NotImplementedError

    monkeypatch.setattr(asyncio, "create_subprocess_exec", unsupported_subprocess)
    try:
        asyncio.run(AstryxCLIProvider._run_command(
            [sys.executable, "-c", "print('x' * 10000)"],
            tmp_path,
            None,
            100,
        ))
    except RuntimeError as exc:
        assert str(exc) == "Astryx CLI output exceeded its limit"
    else:
        raise AssertionError("Oversized CLI output should fail")


def test_astryx_search_falls_back_to_unfiltered_partial_results_when_core_is_missing(tmp_path, monkeypatch):
    root = _cli_root(tmp_path)
    monkeypatch.setattr("backend.app.agent.research.astryx_cli.shutil.which", lambda _: "node")
    commands = []

    async def runner(command, _cwd, _timeout, _limit):
        commands.append(command)
        if "--type" in command:
            error = {
                "apiVersion": 1,
                "error": "Could not find @astryxdesign/core package",
                "code": "ERR_CORE_NOT_FOUND",
            }
            return 1, json.dumps(error).encode(), b""
        fallback = _envelope(data={
            "query": "premium landing",
            "results": [{"domain": "doc", "name": "principles"}],
        })
        fallback["meta"]["partial"] = {
            "skipped": ["component", "hook", "template"],
            "reason": "Could not find @astryxdesign/core package",
        }
        return 0, json.dumps(fallback).encode(), b""

    provider = AstryxCLIProvider(repo_root=root, command_runner=runner)
    result = asyncio.run(provider.execute("astryx_search", {
        "query": "premium landing",
        "type": "template",
        "limit": 3,
    }))

    assert result["status"] == "partial"
    assert result["fallback"]["requested_type"] == "template"
    assert result["fallback"]["used_type"] is None
    assert result["response"]["data"]["results"][0]["name"] == "principles"
    assert commands[0][-7:] == [
        "search", "premium landing", "--type", "template", "--limit", "3", "--json",
    ]
    assert commands[1][-5:] == [
        "search", "premium landing", "--limit", "3", "--json",
    ]


def test_astryx_provider_rejects_an_installed_version_that_differs_from_pin(tmp_path, monkeypatch):
    root = _cli_root(tmp_path, version="0.7.19", pinned_version="0.7.20")
    monkeypatch.setattr("backend.app.agent.research.astryx_cli.shutil.which", lambda _: "node")
    provider = AstryxCLIProvider(repo_root=root, command_runner=lambda *_args: None)

    result = asyncio.run(provider.execute(
        "astryx_docs",
        {"topic": "tokens", "detail": "brief"},
    ))

    assert result["status"] == "failed"
    assert "does not match pinned" in result["error"]


def test_astryx_provider_never_scaffolds_and_strips_template_source(tmp_path, monkeypatch):
    root = _cli_root(tmp_path)
    monkeypatch.setattr("backend.app.agent.research.astryx_cli.shutil.which", lambda _: "node")
    commands = []

    async def runner(command, _cwd, _timeout, _limit):
        commands.append(command)
        return 0, json.dumps(_envelope(
            "template.show",
            {"template": "dashboard", "source": "import React from 'react';", "description": "A dashboard"},
        )).encode(), b""

    provider = AstryxCLIProvider(repo_root=root, command_runner=runner)
    result = asyncio.run(provider.execute("astryx_template", {"name": "dashboard"}))

    assert result["status"] == "success"
    assert "source" not in result["response"]["data"]
    assert commands[0][-3:] == ["template", "dashboard", "--json"]
    assert not any(arg in {"--overwrite", "--skeleton"} for arg in commands[0])


def test_astryx_build_supports_workflow_and_template_references_without_source(tmp_path, monkeypatch):
    root = _cli_root(tmp_path)
    monkeypatch.setattr("backend.app.agent.research.astryx_cli.shutil.which", lambda _: "node")
    commands = []

    async def runner(command, _cwd, _timeout, _limit):
        commands.append(command)
        if "dashboard" in command:
            response = _envelope(
                "build.kit",
                {"template": "dashboard", "source": "import React from 'react';"},
            )
        else:
            response = _envelope("build.help", {"steps": ["Choose a template", "Map its layout"]})
        return 0, json.dumps(response).encode(), b""

    provider = AstryxCLIProvider(repo_root=root, command_runner=runner)
    kit = asyncio.run(provider.execute("astryx_build", {
        "query": "dashboard",
        "type": "template",
        "limit": 3,
    }))
    workflow = asyncio.run(provider.execute("astryx_build", {
        "query": None,
        "type": None,
        "limit": 3,
    }))

    assert kit["status"] == "success"
    assert kit["response"]["data"]["template"] == "dashboard"
    assert "source" not in kit["response"]["data"]
    assert workflow["status"] == "success"
    assert commands[0][-7:] == [
        "build", "dashboard", "--type", "template", "--limit", "3", "--json",
    ]
    assert commands[1][-2:] == ["build", "--json"]


def test_astryx_provider_rejects_untrusted_arguments_and_invalid_build_calls(tmp_path, monkeypatch):
    root = _cli_root(tmp_path)
    monkeypatch.setattr("backend.app.agent.research.astryx_cli.shutil.which", lambda _: "node")
    calls = []

    async def runner(*_args):
        calls.append(True)
        return 0, b"{}", b""

    provider = AstryxCLIProvider(repo_root=root, command_runner=runner)
    traversal = asyncio.run(provider.execute("astryx_template", {"name": "../write-here"}))
    build = asyncio.run(provider.execute("astryx_build", {"query": "pricing"}))

    assert traversal["status"] == "failed"
    assert build["status"] == "failed"
    assert "Tool arguments do not match" in build["error"]
    assert calls == []


def test_astryx_provider_reports_timeout_invalid_json_and_cli_errors(tmp_path, monkeypatch):
    root = _cli_root(tmp_path)
    monkeypatch.setattr("backend.app.agent.research.astryx_cli.shutil.which", lambda _: "node")
    state = {"mode": "timeout"}

    async def runner(*_args):
        if state["mode"] == "timeout":
            raise asyncio.TimeoutError()
        if state["mode"] == "invalid":
            return 0, b"not-json", b""
        error = {"apiVersion": 1, "error": "Core required", "code": "ERR_CORE_NOT_FOUND"}
        return 1, json.dumps(error).encode(), b""

    provider = AstryxCLIProvider(repo_root=root, command_runner=runner)
    args = {"name": "Button", "detail": "full"}

    assert asyncio.run(provider.execute("astryx_component", args))["status"] == "timeout"
    state["mode"] = "invalid"
    assert asyncio.run(provider.execute("astryx_component", args))["status"] == "invalid_json"
    state["mode"] = "error"
    result = asyncio.run(provider.execute("astryx_component", args))
    assert result["status"] == "failed"
    assert result["code"] == "ERR_CORE_NOT_FOUND"


def test_astryx_provider_preserves_type_when_cli_exception_has_no_message(tmp_path, monkeypatch):
    root = _cli_root(tmp_path)
    monkeypatch.setattr("backend.app.agent.research.astryx_cli.shutil.which", lambda _: "node")

    async def runner(*_args):
        raise RuntimeError()

    provider = AstryxCLIProvider(repo_root=root, command_runner=runner)
    result = asyncio.run(provider.execute(
        "astryx_docs",
        {"topic": "tokens", "detail": "brief"},
    ))

    assert result["status"] == "failed"
    assert result["code"] == "ERR_CLI_INVOCATION"
    assert result["error_type"] == "RuntimeError"


class _FakeStreamResponse:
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
            yield f"data: {json.dumps(chunk)}"
        yield "data: [DONE]"


def _tool_chunk(call_id, name, arguments, index=0):
    return {
        "choices": [{
            "delta": {
                "tool_calls": [{
                    "index": index,
                    "id": call_id,
                    "type": "function",
                    "function": {"name": name, "arguments": json.dumps(arguments)},
                }],
            },
        }],
    }


def _a2ui_chunk():
    message = {
        "version": "1.0",
        "createSurface": {
            "surfaceId": "page-main",
            "catalogId": "astryx-web-v1",
            "title": "Pricing",
            "components": [
                {"id": "root", "component": "Container", "children": ["hero-title"]},
                {"id": "hero-title", "component": "Heading", "props": {"level": 1, "text": "Pricing"}},
            ],
            "dataModel": {},
        },
    }
    return {"choices": [{"delta": {"content": json.dumps(message)}}]}


def test_openrouter_research_tools_feed_model_before_high_end_landing_page(monkeypatch):
    class FakeAsyncClient:
        requests = []
        responses = [
            [_tool_chunk("decision-1", "buildui_request_decision", {
                "in_scope": True,
                "required": True,
                "reason": "premium landing page design pattern for hero, pricing, and booking form",
            })],
            [_a2ui_chunk()],
        ]

        def __init__(self, **_kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        def stream(self, _method, _url, **kwargs):
            self.requests.append(kwargs["json"])
            return _FakeStreamResponse(self.responses.pop(0))

    class FakeAstryxProvider:
        @staticmethod
        def tool_definitions():
            return [{"type": "function", "function": {"name": "astryx_search"}}]

        async def execute(self, name, arguments):
            assert name == "astryx_search"
            assert arguments["query"] == (
                "premium landing page design pattern for hero, pricing, and booking form"
            )
            assert arguments["type"] is None
            return {"status": "success", "response": _envelope()}

    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-test-openrouter")
    monkeypatch.setattr(
        "backend.app.agent.model_adapters.openrouter_adapter.httpx.AsyncClient",
        FakeAsyncClient,
    )
    result = asyncio.run(OpenRouterAdapter(astryx_provider=FakeAstryxProvider()).handle(
        "Tạo landing page cao cấp, cần tìm design pattern phù hợp",
    ))

    assert result.ok
    assert result.a2ui is not None
    assert result.research["status"] == "success"
    assert result.research["successful_calls"] == 1
    gate_request = FakeAsyncClient.requests[0]
    assert gate_request["tool_choice"] == {
        "type": "function",
        "function": {"name": "buildui_request_decision"},
    }
    assert "response_format" not in gate_request
    final_messages = FakeAsyncClient.requests[1]["messages"]
    assert any(
        message.get("role") == "tool" and '"status": "success"' in message["content"]
        for message in final_messages
    )


def test_scope_refusal_after_partial_research_is_rechecked_for_ui_requests(monkeypatch):
    refusal = (
        "Tôi chỉ hỗ trợ thiết kế, chỉnh sửa và tư vấn giao diện website trên canvas BuildUI, "
        "không hỗ trợ đọc hiểu hay giải thích mã nguồn. Nếu bạn muốn, hãy mô tả trang web "
        "hoặc phần giao diện bạn cần tạo nhé."
    )

    class FakeAsyncClient:
        requests = []
        responses = [
            [_tool_chunk("decision-1", "buildui_request_decision", {
                "in_scope": True,
                "required": True,
                "reason": "Find design references for a technology storefront.",
            })],
            [{
                "choices": [{
                    "delta": {"content": json.dumps({"answer": refusal}, ensure_ascii=False)},
                }],
            }],
            [_a2ui_chunk()],
        ]

        def __init__(self, **_kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        def stream(self, _method, _url, **kwargs):
            self.requests.append(kwargs["json"])
            return _FakeStreamResponse(self.responses.pop(0))

    class FakeAstryxProvider:
        @staticmethod
        def tool_definitions():
            return [{"type": "function", "function": {"name": "astryx_search"}}]

        async def execute(self, name, arguments):
            assert name == "astryx_search"
            return {"status": "partial", "response": {"results": []}}

    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-test-openrouter")
    monkeypatch.setattr(
        "backend.app.agent.model_adapters.openrouter_adapter.httpx.AsyncClient",
        FakeAsyncClient,
    )
    result = asyncio.run(OpenRouterAdapter(
        astryx_provider=FakeAstryxProvider(),
    ).handle("Tạo website bán đồ công nghệ có sản phẩm và hình ảnh"))

    assert result.ok
    assert result.a2ui is not None
    assert result.text is None
    assert result.research["status"] == "partial"
    repair_messages = FakeAsyncClient.requests[2]["messages"]
    assert any(
        "scope refusal" in message.get("content", "").lower()
        for message in repair_messages
        if isinstance(message.get("content"), str)
    )


def test_repeated_scope_refusal_is_not_returned_as_a_successful_text_answer(monkeypatch):
    refusal = (
        "Tôi chỉ hỗ trợ thiết kế, chỉnh sửa và tư vấn giao diện website trên canvas BuildUI, "
        "không hỗ trợ đọc hiểu hay giải thích mã nguồn. Nếu bạn muốn, hãy mô tả trang web "
        "hoặc phần giao diện bạn cần tạo nhé."
    )

    class FakeAsyncClient:
        requests = []
        responses = [
            [_tool_chunk("decision-1", "buildui_request_decision", {
                "in_scope": True,
                "required": False,
                "reason": "The technology storefront can be built directly from the BuildUI catalog.",
            })],
            [{
                "choices": [{
                    "delta": {"content": json.dumps({"answer": refusal}, ensure_ascii=False)},
                }],
            }],
            [{
                "choices": [{
                    "delta": {"content": json.dumps({"answer": refusal}, ensure_ascii=False)},
                }],
            }],
            [{
                "choices": [{
                    "delta": {"content": json.dumps({"answer": refusal}, ensure_ascii=False)},
                }],
            }],
        ]

        def __init__(self, **_kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        def stream(self, _method, _url, **kwargs):
            self.requests.append(kwargs["json"])
            return _FakeStreamResponse(self.responses.pop(0))

    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-test-openrouter")
    monkeypatch.setattr(
        "backend.app.agent.model_adapters.openrouter_adapter.httpx.AsyncClient",
        FakeAsyncClient,
    )

    result = asyncio.run(OpenRouterAdapter().handle(
        "Tạo website bán đồ công nghệ có laptop, điện thoại và tai nghe"
    ))

    assert result.a2ui is None
    assert result.text is None
    assert result.ok is False
    assert "repeated the scope refusal" in (result.error or "")


def test_openrouter_retrieves_images_after_generation_without_exposing_image_tool(monkeypatch):
    image_url = "https://images.example/retrieved-laptop.jpg"
    image_surface = {
        "version": "1.0",
        "createSurface": {
            "surfaceId": "page-main",
            "catalogId": "astryx-web-v1",
            "components": [
                {"id": "root", "component": "Container", "children": ["product-image"]},
                {
                    "id": "product-image",
                    "component": "Image",
                    "props": {"src": "", "alt": "Laptop on desk", "ratio": "wide"},
                },
            ],
        },
    }

    class FakeAsyncClient:
        requests = []
        responses = [
            [_tool_chunk("decision-1", "buildui_request_decision", {
                "in_scope": True,
                "required": False,
                "reason": "No Astryx design-system research is needed.",
            })],
            [{"choices": [{"delta": {"content": json.dumps(image_surface)}}]}],
        ]

        def __init__(self, **_kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        def stream(self, _method, _url, **kwargs):
            self.requests.append(kwargs["json"])
            return _FakeStreamResponse(self.responses.pop(0))

    class FakeImageSearchProvider:
        async def execute(self, name, arguments):
            assert name == "image_search"
            assert arguments == {"query": "Laptop on desk", "limit": 1}
            return {
                "status": "success",
                "provider": "Openverse",
                "results": [{
                    "url": image_url,
                    "alt": "Laptop on desk",
                    "license": "cc0",
                }],
            }

    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-test-openrouter")
    monkeypatch.setattr(
        "backend.app.agent.model_adapters.openrouter_adapter.httpx.AsyncClient",
        FakeAsyncClient,
    )
    result = asyncio.run(OpenRouterAdapter(
        image_search_provider=FakeImageSearchProvider(),
    ).handle("Create a laptop storefront"))

    assert result.ok
    assert result.a2ui["createSurface"]["components"][1]["props"]["src"] == image_url
    assert all(
        tool["function"]["name"] != "image_search"
        for request in FakeAsyncClient.requests
        for tool in request["tools"]
    )


def test_direct_astryx_search_recovers_after_noncanonical_decision_arguments(monkeypatch):
    class FakeAsyncClient:
        requests = []
        responses = [
            [_tool_chunk("decision-1", "buildui_request_decision", {
                "in_scope": True,
                "required": "true",
                "reason": "Need relevant component patterns.",
                "unexpected": True,
            })],
            [_tool_chunk("search-1", "astryx_search", {
                "query": "studio landing page component patterns",
                "type": "component",
                "limit": 3,
            })],
            [_a2ui_chunk()],
        ]

        def __init__(self, **_kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        def stream(self, _method, _url, **kwargs):
            self.requests.append(kwargs["json"])
            return _FakeStreamResponse(self.responses.pop(0))

    class FakeAstryxProvider:
        @staticmethod
        def tool_definitions():
            return [{"type": "function", "function": {"name": "astryx_search"}}]

        async def execute(self, name, arguments):
            assert name == "astryx_search"
            assert arguments["type"] in {None, "component"}
            return {"status": "success", "response": _envelope()}

    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-test-openrouter")
    monkeypatch.setattr(
        "backend.app.agent.model_adapters.openrouter_adapter.httpx.AsyncClient",
        FakeAsyncClient,
    )
    result = asyncio.run(OpenRouterAdapter(astryx_provider=FakeAstryxProvider()).handle(
        "Tạo landing page studio chụp ảnh",
    ))

    assert result.a2ui is not None
    assert result.research["status"] == "success"
    assert result.research["successful_calls"] == 2
    assert FakeAsyncClient.requests[0]["tool_choice"]["function"]["name"] == "buildui_request_decision"
    assert all(
        tool["function"]["name"] != "buildui_request_decision"
        for tool in FakeAsyncClient.requests[1]["tools"]
    )


def test_missing_research_decision_boolean_recovers_conservatively(monkeypatch):
    class FakeAsyncClient:
        responses = [
            [_tool_chunk("decision-1", "buildui_request_decision", {
                "in_scope": True,
                "reason": "Need relevant design patterns.",
            })],
            [_a2ui_chunk()],
        ]

        def __init__(self, **_kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        def stream(self, *_args, **_kwargs):
            return _FakeStreamResponse(self.responses.pop(0))

    class FakeAstryxProvider:
        @staticmethod
        def tool_definitions():
            return [{"type": "function", "function": {"name": "astryx_search"}}]

        async def execute(self, name, arguments):
            assert name == "astryx_search"
            assert arguments["type"] is None
            assert arguments["query"] == "Need relevant design patterns."
            return {"status": "partial", "response": _envelope()}

    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-test-openrouter")
    monkeypatch.setattr(
        "backend.app.agent.model_adapters.openrouter_adapter.httpx.AsyncClient",
        FakeAsyncClient,
    )
    result = asyncio.run(OpenRouterAdapter(astryx_provider=FakeAstryxProvider()).handle(
        "Tạo landing page",
    ))

    assert result.a2ui is not None
    assert result.research["required"] is True
    assert result.research["status"] == "partial"


def test_simple_component_property_edit_does_not_require_astryx_research(monkeypatch):
    class FakeAsyncClient:
        responses = [
            [_tool_chunk("decision-1", "buildui_request_decision", {
                "in_scope": True,
                "required": False,
                "reason": "The requested A2UI property edit is already specified.",
            })],
            [{
                "choices": [{
                    "delta": {
                        "content": json.dumps({
                            "version": "1.0",
                            "updateComponents": {
                                "surfaceId": "page-main",
                                "components": [{
                                    "id": "welcome-title",
                                    "component": "Heading",
                                    "props": {"text": "Hello"},
                                }],
                            },
                        }),
                    },
                }],
            }],
        ]
        requests = []

        def __init__(self, **_kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        def stream(self, _method, _url, **kwargs):
            self.requests.append(kwargs["json"])
            return _FakeStreamResponse(self.responses.pop(0))

    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-test-openrouter")
    monkeypatch.setattr(
        "backend.app.agent.model_adapters.openrouter_adapter.httpx.AsyncClient",
        FakeAsyncClient,
    )
    result = asyncio.run(OpenRouterAdapter().handle(
        'Đổi tiêu đề "Welcome" thành "Hello"',
    ))

    assert result.a2ui is not None
    assert result.research["status"] == "not_required"
    assert result.research["required"] is False
    assert len(FakeAsyncClient.requests) == 2


def test_failure_before_research_decision_is_reported_as_skipped(monkeypatch):
    class FailedResponse:
        status_code = 503

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        async def aread(self):
            return b"upstream unavailable"

    class FakeAsyncClient:
        def __init__(self, **_kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        def stream(self, *_args, **_kwargs):
            return FailedResponse()

    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-test-openrouter")
    monkeypatch.setattr(
        "backend.app.agent.model_adapters.openrouter_adapter.httpx.AsyncClient",
        FakeAsyncClient,
    )
    result = asyncio.run(OpenRouterAdapter().handle("Tạo giao diện"))

    assert result.a2ui is None
    assert result.research["status"] == "skipped"
    assert result.research["required"] is None
    assert result.research["fallback_used"] is True


def test_model_can_mark_astryx_research_not_required(monkeypatch):
    class FakeAsyncClient:
        responses = [
            [_tool_chunk("decision-1", "buildui_request_decision", {
                "in_scope": True,
                "required": False,
                "reason": "This is a conversational question, not a UI change.",
            })],
            [{
                "choices": [{
                    "delta": {
                        "content": json.dumps({"answer": "Here is the requested explanation."}),
                    },
                }],
            }],
        ]

        def __init__(self, **_kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        def stream(self, *_args, **_kwargs):
            return _FakeStreamResponse(self.responses.pop(0))

    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-test-openrouter")
    monkeypatch.setattr(
        "backend.app.agent.model_adapters.openrouter_adapter.httpx.AsyncClient",
        FakeAsyncClient,
    )
    result = asyncio.run(OpenRouterAdapter().handle("Giải thích cách dùng canvas"))

    assert result.ok
    assert result.research["required"] is False
    assert result.research["status"] == "not_required"


def test_out_of_scope_request_is_refused_without_generation_call(monkeypatch):
    class FakeAsyncClient:
        requests = []
        responses = [
            [_tool_chunk("decision-1", "buildui_request_decision", {
                "in_scope": False,
                "required": False,
                "reason": "The RAG and MCP question is unrelated to website UI.",
            })],
        ]

        def __init__(self, **_kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        def stream(self, _method, _url, **kwargs):
            self.requests.append(kwargs["json"])
            return _FakeStreamResponse(self.responses.pop(0))

    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-test-openrouter")
    monkeypatch.setattr(
        "backend.app.agent.model_adapters.openrouter_adapter.httpx.AsyncClient",
        FakeAsyncClient,
    )
    result = asyncio.run(OpenRouterAdapter().handle("RAG khác MCP ở điểm nào?"))

    assert result.ok
    assert result.a2ui is None
    assert result.text == (
        "Tôi chỉ hỗ trợ thiết kế, chỉnh sửa và tư vấn giao diện website trên canvas BuildUI. "
        "Nếu bạn cần hỗ trợ về giao diện website, hãy mô tả yêu cầu nhé."
    )
    assert result.research["status"] == "not_required"
    assert len(FakeAsyncClient.requests) == 1


def test_missing_scope_decision_fails_closed_without_generation_call(monkeypatch):
    class FakeAsyncClient:
        requests = []
        responses = [
            [_tool_chunk("decision-1", "buildui_request_decision", {
                "required": False,
                "reason": "No external research is needed.",
            })],
        ]

        def __init__(self, **_kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        def stream(self, _method, _url, **kwargs):
            self.requests.append(kwargs["json"])
            return _FakeStreamResponse(self.responses.pop(0))

    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-test-openrouter")
    monkeypatch.setattr(
        "backend.app.agent.model_adapters.openrouter_adapter.httpx.AsyncClient",
        FakeAsyncClient,
    )
    result = asyncio.run(OpenRouterAdapter().handle("Create a new landing page"))

    assert result.ok
    assert result.a2ui is None
    assert "chỉ hỗ trợ thiết kế" in result.text.lower()
    assert len(FakeAsyncClient.requests) == 1


def test_failed_astryx_research_uses_build_ui_catalog_fallback(monkeypatch):
    class FakeAsyncClient:
        responses = [
            [_tool_chunk("decision-1", "buildui_request_decision", {
                "in_scope": True,
                "required": True,
                "reason": "A specific Astryx template is needed.",
            })],
            [_a2ui_chunk()],
        ]

        def __init__(self, **_kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        def stream(self, *_args, **_kwargs):
            return _FakeStreamResponse(self.responses.pop(0))

    class FailedAstryxProvider:
        @staticmethod
        def tool_definitions():
            return [{"type": "function", "function": {"name": "astryx_search"}}]

        async def execute(self, _name, _arguments):
            return {"status": "failed", "code": "ERR_CORE_NOT_FOUND"}

    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-test-openrouter")
    monkeypatch.setattr(
        "backend.app.agent.model_adapters.openrouter_adapter.httpx.AsyncClient",
        FakeAsyncClient,
    )
    result = asyncio.run(OpenRouterAdapter(astryx_provider=FailedAstryxProvider()).handle(
        "Tạo giao diện theo template Astryx",
    ))

    assert result.a2ui is not None
    assert result.research["status"] == "required_but_missing"
    assert result.research["fallback_used"] is True


def test_a2ui_validator_still_rejects_unrenderable_astryx_contracts():
    unsupported_component = {
        "version": "1.0",
        "createSurface": {
            "surfaceId": "page-main",
            "components": [
                {"id": "root", "component": "Container", "children": ["astryx-button"]},
                {"id": "astryx-button", "component": "AstryxSuperButton", "props": {}},
            ],
        },
    }
    unsupported_prop = {
        "version": "1.0",
        "createSurface": {
            "surfaceId": "page-main",
            "components": [
                {"id": "root", "component": "Container", "children": ["button"]},
                {"id": "button", "component": "Button", "props": {"astryxOnlyProp": True}},
            ],
        },
    }

    assert A2UIValidator.validate_message(unsupported_component)[0] is False
    assert A2UIValidator.validate_message(unsupported_prop)[0] is False
