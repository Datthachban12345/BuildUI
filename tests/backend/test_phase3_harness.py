import asyncio
import json
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import pytest

from backend.app.agent.model_adapters.base import LLMResult, make_trimmed_context
from backend.app.agent.model_adapters.registry import get_adapter, configured_provider
from backend.app.agent.model_adapters.native_adapters import GeminiAdapter, OpenAIAdapter
from backend.app.agent.model_adapters.openrouter_adapter import (
    OpenRouterAdapter,
    _extract_completion_content,
    _normalize_create_surface,
    _flatten_nested_create_surface,
    _has_visible_content,
    _build_repair_messages,
)
from backend.app.agent.prompts.apple_designer import AppleDesignerPrompt
from backend.app.agent.design.layout_patterns import select_pattern, build_design_prior
from backend.app.agent.planners.layout_planner import build_layout_plan
from backend.app.agent.design_memory import DesignMemory, DesignMemoryStore
from backend.app.agent.generators.polish import polish_create_surface
from backend.app.agent.validators.a2ui_validator import (
    A2UIValidator,
    MAX_COMPONENTS_PER_SURFACE,
    ValidationIssue,
    contains_dangerous_content,
)
from backend.app.agent.validators.design_validator import assess_design_quality
from backend.app.agent.harness.orchestrator import AgentOrchestrator
from backend.app.agent.planners.ui_planner import UIPlanner
from backend.app.agent.sanitizers import sanitize_message


def test_normalize_create_surface_preserves_top_level_align():
    message = {
        "version": "1.0",
        "createSurface": {
            "surfaceId": "page-main",
            "components": [
                {"id": "root", "component": "Container", "children": ["booking"]},
                {"id": "booking", "component": "Container", "children": ["heading"]},
                {"id": "heading", "type": "Heading", "align": "center", "props": {"text": "Booking"}},
            ],
        },
    }

    normalized = _normalize_create_surface(message)
    heading = next(
        node for node in normalized["createSurface"]["components"]
        if node["id"] == "heading"
    )

    assert heading["props"]["align"] == "center"
    assert A2UIValidator.validate_message(normalized) == (True, None)


class FakeResearchDecisionResponse:
    status_code = 200

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return None

    async def aread(self):
        return b""

    async def aiter_lines(self):
        tool_call = {
            "index": 0,
            "id": "research-decision",
            "type": "function",
            "function": {
                "name": "buildui_request_decision",
                "arguments": json.dumps({
                    "in_scope": True,
                    "required": True,
                    "reason": "Automatically match the requested UI components against Astryx.",
                }),
            },
        }
        yield f'data: {json.dumps({"choices": [{"delta": {"tool_calls": [tool_call]}}]})}'
        yield "data: [DONE]"


class FakeAstryxProvider:
    @staticmethod
    def tool_definitions():
        return [{"type": "function", "function": {"name": "astryx_search"}}]

    async def execute(self, *_args):
        return {
            "status": "success",
            "response": {
                "apiVersion": 1,
                "type": "search",
                "data": {"results": [{"name": "Button"}]},
                "meta": {"answeredBy": {"cli": "0.7.20"}},
            },
        }


def test_layout_prior_is_advisory_and_unknown_brief_stays_creative():
    pattern, score = select_pattern("website cho một bảo tàng thiên nhiên")
    assert pattern.name == "creative"
    assert score == 0
    prompt = AppleDesignerPrompt.generation_user_prompt("website cho một bảo tàng thiên nhiên")
    assert "not a template" in prompt
    assert "invent new" in prompt


def test_layout_prior_selects_domain_knowledge_without_fixing_sections():
    pattern, score = select_pattern("cửa hàng bán hoa và giỏ hàng online")
    assert pattern.name == "commerce"
    assert score >= 2
    prior = build_design_prior("cửa hàng bán hoa và giỏ hàng online")
    assert "editorial hero" in prior
    assert "NOT a fixed template" in prior


def test_layout_planner_gives_dashboard_hierarchy_without_forcing_other_pages():
    dashboard_plan = build_layout_plan("Dashboard dự án có biểu đồ tiến độ theo tuần")
    assert "root Container" in dashboard_plan
    assert "sidebar Container" in dashboard_plan
    assert "data-bound Chart" in dashboard_plan

    landing_plan = build_layout_plan("Landing page cho studio ảnh tối giản")
    assert "choose the hierarchy" in landing_plan
    assert "sidebar Container" not in landing_plan


def test_prompt_catalog_is_generated_from_shared_manifest():
    system_prompt = AppleDesignerPrompt.system()
    assert "{{ASTRYX_CATALOG}}" not in system_prompt
    assert "{{CATALOG_ID}}" not in system_prompt
    for component in ("Column", "Chart", "Progress", "Avatar"):
        assert f"- {component} {{" in system_prompt
    assert "- Text.props.size: xs | sm | base | lg | xl | 2xl | 3xl | 4xl | 5xl | 6xl" in system_prompt
    assert "- Button.props.size: sm | md | lg" in system_prompt
    assert "A className utility value does not make that value valid for a semantic prop enum." in system_prompt


def test_dashboard_normalizer_preserves_authored_shell_and_renderer_props():
    surface = {
        "version": "1.0",
        "createSurface": {
            "surfaceId": "page-main",
            "components": [
                {"id": "root", "component": "Container", "children": ["sidebar", "main-layout"]},
                {"id": "sidebar", "component": "Container", "children": ["sidebar-nav"]},
                {"id": "sidebar-nav", "component": "Column", "children": ["nav-projects"]},
                {"id": "nav-projects", "component": "Button", "props": {"label": "Dự án"}},
                {
                    "id": "main-layout",
                    "component": "Container",
                    "children": ["dashboard-header", "metrics-grid"],
                },
                {
                    "id": "dashboard-header",
                    "component": "Heading",
                    "props": {"level": 1, "text": "Dự án", "scale": "display", "tone": "default"},
                },
                {
                    "id": "metrics-grid",
                    "component": "Grid",
                    "props": {"cols": {"base": 1, "lg": 3}},
                },
            ],
        },
    }
    normalized = _flatten_nested_create_surface(surface)
    nodes = {node["id"]: node for node in normalized["createSurface"]["components"]}
    assert nodes["root"]["children"] == ["sidebar", "main-layout"]
    assert nodes["main-layout"]["children"] == ["dashboard-header", "metrics-grid"]
    assert nodes["dashboard-header"]["props"]["scale"] == "display"
    assert nodes["metrics-grid"]["props"]["cols"] == {"base": 1, "lg": 3}
    assert A2UIValidator.validate_message(normalized) == (True, None)


def test_normalizer_places_custom_sections_before_footer_and_keeps_navbar_first():
    message = {
        "version": "1.0",
        "createSurface": {
            "surfaceId": "page-main",
            "components": [
                {
                    "id": "root",
                    "component": "Container",
                    "children": ["footer", "hero", "categories", "navbar"],
                },
                {"id": "footer", "component": "Container"},
                {"id": "hero", "component": "Container"},
                {"id": "categories", "component": "Container"},
                {"id": "navbar", "component": "Container"},
            ],
        },
    }

    normalized = _flatten_nested_create_surface(message)
    nodes = {
        component["id"]: component
        for component in normalized["createSurface"]["components"]
    }

    assert nodes["root"]["children"] == ["navbar", "hero", "categories", "footer"]
    assert A2UIValidator.validate_message(normalized) == (True, None)


def test_design_memory_stores_lessons_not_low_quality_surfaces():
    store = DesignMemoryStore(limit=2)
    store.add(DesignMemory("commerce", "editorial feature", "clear focal point", 6.9))
    assert store.retrieve("commerce") == []
    store.add(DesignMemory("commerce", "editorial feature", "clear focal point", 8.4))
    assert "do not copy" in store.inspiration("commerce").lower()


def test_trimmed_context_keeps_ids_not_dom():
    summary = {
        "surfaceId": "page-main",
        "title": "Test",
        "component_ids": ["root", "hero-title", "cta-primary"],
        "component_props": {
            "hero-title": {"component": "Heading", "props": {"text": "Old"}, "children": []},
            "root": {"component": "Container", "props": {}, "children": ["hero-title", "cta-primary"]},
        },
    }
    ctx = make_trimmed_context("page-main", summary)
    assert ctx["component_ids"] == ["root", "hero-title", "cta-primary"]
    assert ctx["component_props"]["hero-title"]["props"]["text"] == "Old"
    assert ctx["component_props"]["root"]["children"] == ["hero-title", "cta-primary"]
    # No full DOM/HTML tree is sent to providers.
    assert "html" not in json.dumps(ctx).lower()


def test_registry_defaults_to_deterministic_without_keys(monkeypatch):
    for var in (
        "OPENROUTER_API_KEY",
        "GEMINI_API_KEY",
        "OPENAI_API_KEY",
        "LLM_PROVIDER",
    ):
        monkeypatch.delenv(var, raising=False)
    adapter = get_adapter()
    assert adapter.name == "deterministic"
    assert configured_provider() == "deterministic"


def test_registry_selects_openrouter_when_key_present(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-test-openrouter")
    monkeypatch.setenv("LLM_PROVIDER", "auto")
    adapter = get_adapter()
    assert isinstance(adapter, OpenRouterAdapter)
    assert adapter.name == "openrouter"


def test_registry_auto_selects_gemini_when_only_gemini_key_is_configured(monkeypatch):
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.setenv("GEMINI_API_KEY", "test-gemini-key")
    monkeypatch.setenv("LLM_PROVIDER", "auto")

    assert isinstance(get_adapter(), GeminiAdapter)


def test_explicit_unconfigured_provider_does_not_silently_switch_to_offline(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.setenv("LLM_PROVIDER", "gemini")

    adapter = get_adapter()

    assert isinstance(adapter, GeminiAdapter)
    assert asyncio.run(adapter.available()) is False


@pytest.mark.parametrize(
    ("provider", "key_name", "adapter_type"),
    [
        ("gemini", "GEMINI_API_KEY", GeminiAdapter),
        ("openai", "OPENAI_API_KEY", OpenAIAdapter),
        ("chatgpt", "OPENAI_API_KEY", OpenAIAdapter),
    ],
)
def test_registry_selects_explicit_provider(provider, key_name, adapter_type, monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", provider)
    monkeypatch.setenv(key_name, "test-key")

    adapter = get_adapter()

    assert isinstance(adapter, adapter_type)
    assert adapter.name in {"gemini", "openai"}


@pytest.mark.parametrize(
    ("adapter_type", "key_name", "base_url", "model_name"),
    [
        (
            GeminiAdapter,
            "GEMINI_API_KEY",
            "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions",
            "gemini-3.5-flash-lite",
        ),
        (
            OpenAIAdapter,
            "OPENAI_API_KEY",
            "https://api.openai.com/v1/chat/completions",
            "gpt-4.1-mini",
        ),
    ],
)
def test_native_provider_uses_compatible_endpoint_and_auth(
    adapter_type,
    key_name,
    base_url,
    model_name,
    monkeypatch,
):
    class FakeResponse:
        status_code = 200

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        async def aread(self):
            return b""

        async def aiter_lines(self):
            content = json.dumps({"answer": "Ready"})
            yield f'data: {json.dumps({"choices": [{"delta": {"content": content}}]})}'
            yield "data: [DONE]"

    class FakeAsyncClient:
        requests = []

        def __init__(self, **_kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        def stream(self, method, url, **kwargs):
            self.requests.append((method, url, kwargs))
            return FakeResponse()

    monkeypatch.setenv(key_name, "test-provider-key")
    monkeypatch.setattr(
        "backend.app.agent.model_adapters.openrouter_adapter.httpx.AsyncClient",
        FakeAsyncClient,
    )

    result = asyncio.run(adapter_type().handle("Hello"))

    assert result.ok
    assert result.text == "Ready"
    method, url, request = FakeAsyncClient.requests[0]
    assert method == "POST"
    assert url == base_url
    assert request["json"]["model"] == model_name
    assert request["headers"]["Authorization"] == "Bearer test-provider-key"
    assert "HTTP-Referer" not in request["headers"]


def test_openrouter_adapter_unavailable_without_key(monkeypatch):
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    adapter = OpenRouterAdapter()
    assert asyncio.run(adapter.available()) is False


def test_openrouter_completion_content_rejects_empty_or_malformed_response():
    assert _extract_completion_content({"choices": [{"message": {"content": " {\"ok\": true} "}}]}) == " {\"ok\": true} "
    assert _extract_completion_content({"choices": []}) is None
    assert _extract_completion_content({"choices": [{"message": {"content": None}}]}) is None


def test_openrouter_chat_inquiry_returns_text_without_a2ui(monkeypatch):
    class FakeResponse:
        status_code = 200

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def aread(self):
            return b""

        async def aiter_lines(self):
            content = json.dumps({"answer": "Xin chào! Mình có thể giúp bạn."})
            yield f'data: {json.dumps({"choices": [{"delta": {"content": content}}]})}'
            yield f'data: {json.dumps({"choices": [], "usage": {"prompt_tokens": 12, "completion_tokens": 7, "total_tokens": 19}})}'
            yield "data: [DONE]"

    class FakeAsyncClient:
        requests = []

        def __init__(self, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        def stream(self, *args, **kwargs):
            self.requests.append(kwargs.get("json", {}))
            return FakeResponse()

    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-test-openrouter")
    monkeypatch.setattr(
        "backend.app.agent.model_adapters.openrouter_adapter.httpx.AsyncClient",
        FakeAsyncClient,
    )

    result = asyncio.run(OpenRouterAdapter().handle("Xin chào"))
    assert result.ok
    assert result.text == "Xin chào! Mình có thể giúp bạn."
    assert result.a2ui is None
    assert result.usage == {"prompt_tokens": 12, "completion_tokens": 7, "total_tokens": 19}
    system_prompt = FakeAsyncClient.requests[0]["messages"][0]["content"]
    assert "one-turn" in system_prompt.lower() or "single-turn" in system_prompt.lower()
    assert FakeAsyncClient.requests[0]["stream_options"] == {"include_usage": True}
    assert "max_tokens" not in FakeAsyncClient.requests[0]


def test_openrouter_edit_uses_update_components_only_contract(monkeypatch):
    class FakeResponse:
        status_code = 200

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def aread(self):
            return b""

        async def aiter_lines(self):
            output = json.dumps({
                "version": "1.0",
                "updateComponents": {
                    "surfaceId": "page-main",
                    "components": [
                        {"id": "root", "component": "Container", "children": ["pricing", "solution-table"]},
                        {"id": "solution-table", "component": "Container", "children": ["solution-table-grid"]},
                        {"id": "solution-table-grid", "component": "DataTable", "props": {
                            "columns": [{"key": "name", "title": "Tên"}],
                            "data": [{"name": "Giải pháp"}],
                        }},
                    ],
                },
            })
            yield f'data: {json.dumps({"choices": [{"delta": {"content": output}}]})}'
            yield "data: [DONE]"

    class FakeAsyncClient:
        requests = []

        def __init__(self, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        def stream(self, *args, **kwargs):
            self.requests.append(kwargs["json"])
            if len(self.requests) == 1:
                return FakeResearchDecisionResponse()
            return FakeResponse()

    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-test-openrouter")
    monkeypatch.setattr(
        "backend.app.agent.model_adapters.openrouter_adapter.httpx.AsyncClient",
        FakeAsyncClient,
    )
    prompt = "Tạo table sau phần giải pháp phù hợp gồm số, tên, giá và nội dung."
    context = {
        "surface_id": "page-main",
        "component_ids": ["root", "pricing"],
        "component_props": {
            "root": {
                "component": "Container",
                "props": {},
                "children": ["pricing"],
            },
        },
    }

    result = asyncio.run(OpenRouterAdapter(astryx_provider=FakeAstryxProvider()).handle(prompt, context))
    request = FakeAsyncClient.requests[1]
    system_prompt = request["messages"][0]["content"]
    user_prompt = request["messages"][1]["content"]

    assert result.ok
    assert "updateComponents" in result.a2ui
    assert "single-turn" in system_prompt.lower()
    assert "createSurface" in system_prompt
    assert "CANVAS CONTEXT" in user_prompt
    assert '"children": ["pricing"]' in user_prompt


def test_nested_create_surface_is_flattened_to_renderable_child_ids():
    nested = {
        "version": "1.0",
        "createSurface": {
            "surfaceId": "store",
            "components": [
                {
                    "id": "root",
                    "component": "Container",
                    "children": [
                        {
                            "id": "title",
                            "component": "Heading",
                            "props": {"text": "TechNova"},
                        }
                    ],
                }
            ],
        },
    }

    normalized = _flatten_nested_create_surface(nested)
    surface = normalized["createSurface"]
    assert [component["id"] for component in surface["components"]] == ["root", "title"]
    assert surface["components"][0]["children"] == ["title"]
    assert A2UIValidator.validate_message(normalized) == (True, None)


def test_nested_components_without_ids_are_preserved_with_stable_ids():
    nested = {
        "version": "1.0",
        "createSurface": {
            "surfaceId": "store",
            "components": [
                {
                    "id": "root",
                    "component": "Container",
                    "children": [
                        {
                            "id": "categories",
                            "component": "Container",
                            "children": [
                                {"type": "Heading", "props": {"text": "Danh mục"}},
                                {
                                    "type": "Grid",
                                    "props": {"cols": {"base": 1, "lg": 2}},
                                    "children": [
                                        {
                                            "type": "Card",
                                            "children": [
                                                {"type": "Text", "props": {"text": "Laptop"}},
                                            ],
                                        },
                                        {
                                            "type": "Card",
                                            "children": [
                                                {"type": "Text", "props": {"text": "Điện thoại"}},
                                            ],
                                        },
                                    ],
                                },
                            ],
                        },
                    ],
                },
            ],
        },
    }

    normalized = _flatten_nested_create_surface(nested)
    components = {
        component["id"]: component
        for component in normalized["createSurface"]["components"]
    }
    cards = [
        component for component in components.values()
        if component["component"] == "Card"
    ]

    assert components["root"]["children"] == ["categories"]
    assert components["categories"]["children"][0].startswith("categories-heading-")
    assert len(cards) == 2
    assert all(len(card["children"]) == 1 for card in cards)
    assert A2UIValidator.validate_message(normalized) == (True, None)


def test_nested_normalizer_prefers_tree_edges_over_flat_root_child_list():
    message = {
        "version": "1.0",
        "createSurface": {
            "surfaceId": "store",
            "components": [
                {
                    "id": "root",
                    "component": "Container",
                    "props": {
                        "children": ["navbar", "hero", "main-content", "footer"],
                    },
                    "children": [
                        "navbar", "hero", "main-content", "footer",
                        "brand", "hero-title", "product-grid", "product-card",
                    ],
                },
                {"id": "navbar", "component": "Container", "children": ["brand"]},
                {"id": "brand", "component": "Heading", "props": {"text": "Store"}},
                {"id": "hero", "component": "Container", "children": ["hero-title"]},
                {"id": "hero-title", "component": "Heading", "props": {"text": "Welcome"}},
                {"id": "main-content", "component": "Container", "children": ["product-grid"]},
                {"id": "product-grid", "component": "Grid", "children": ["product-card"]},
                {"id": "product-card", "component": "Card", "props": {"title": "Product"}},
                {"id": "footer", "component": "Container"},
            ],
        },
    }

    normalized = _flatten_nested_create_surface(message)
    components = {node["id"]: node for node in normalized["createSurface"]["components"]}
    assert components["root"]["children"] == ["navbar", "hero", "main-content", "footer"]
    assert components["navbar"]["children"] == ["brand"]
    assert components["main-content"]["children"] == ["product-grid"]
    assert "children" not in components["root"]["props"]
    assert A2UIValidator.validate_message(normalized) == (True, None)


def test_unknown_component_aliases_are_mapped_to_catalog_components():
    nested = {
        "version": "1.0",
        "createSurface": {
            "surfaceId": "store",
            "components": [{
                "id": "root",
                "component": "div",
                "children": [
                    {"id": "hero-title", "component": "h1", "text": "TechNova"},
                    {
                        "id": "product-card",
                        "component": "ProductCard",
                        "props": {"name": "MacBook Pro M4", "description": "Laptop cao cấp"},
                        "children": [
                            {"id": "product-photo", "component": "img", "src": "/images/macbook.jpg"},
                        ],
                    },
                    {
                        "id": "feature-card",
                        "component": "FeatureCard",
                        "props": {"title": "Giao hàng nhanh", "description": "Toàn quốc"},
                    },
                ],
            }],
        },
    }

    normalized = _flatten_nested_create_surface(nested)
    components = {component["id"]: component for component in normalized["createSurface"]["components"]}
    assert components["root"]["component"] == "Container"
    assert components["hero-title"]["component"] == "Heading"
    assert components["hero-title"]["props"]["text"] == "TechNova"
    assert components["product-card"]["component"] == "Card"
    assert components["product-photo"]["component"] == "Image"
    assert components["product-photo"]["props"]["src"] == "/images/macbook.jpg"
    assert components["feature-card"]["component"] == "Card"
    assert A2UIValidator.validate_message(normalized) == (True, None)


def test_nested_create_surface_drops_broken_nodes_and_repairs_references():
    malformed = {
        "version": "1.0",
        "createSurface": {
            "components": [
                {
                    "id": "page",
                    "component": "Container",
                    "children": [
                        {
                            "id": "missing-component",
                            "children": [
                                {
                                    "id": "salvaged-title",
                                    "component": "Heading",
                                    "props": {"text": "TechNova"},
                                }
                            ],
                        },
                        {"component": "Text", "props": {"text": "drop: no id"}},
                        "missing-reference",
                    ],
                }
            ],
        },
    }

    normalized = _flatten_nested_create_surface(malformed)
    surface = normalized["createSurface"]
    components = {component["id"]: component for component in surface["components"]}

    assert surface["surfaceId"] == "page-main"
    assert components["root"]["children"] == ["page"]
    assert components["page"]["children"] == ["salvaged-title", "page-text-2"]
    assert components["page-text-2"]["props"]["text"] == "drop: no id"
    assert set(components) == {"root", "page", "salvaged-title", "page-text-2"}
    assert A2UIValidator.validate_message(normalized) == (True, None)


def test_root_only_create_surface_is_not_renderable():
    empty_surface = {
        "version": "1.0",
        "createSurface": {
            "surfaceId": "store",
            "components": [
                {"id": "root", "component": "Container", "children": []},
            ],
            "dataModel": {"products": [{"name": "Laptop"}]},
        },
    }
    valid, error = A2UIValidator.validate_message(empty_surface)
    assert valid, error
    assert not _has_visible_content(empty_surface)

    visible_surface = _flatten_nested_create_surface({
        "version": "1.0",
        "createSurface": {
            "surfaceId": "store",
            "components": [
                {
                    "id": "root",
                    "component": "Container",
                    "children": [
                        {"id": "title", "component": "Heading", "props": {"text": "Store"}},
                    ],
                },
            ],
        },
    })
    assert _has_visible_content(visible_surface)


def test_root_only_surface_triggers_corrective_retry_not_template(monkeypatch):
    """A createSurface with no visible content gets a corrective retry asking
    the model to render real sections - no hard-coded template is injected."""
    import backend.app.agent.model_adapters.openrouter_adapter as adapter_mod

    class FakeResponse:
        status_code = 200

        def __init__(self):
            self.content = json.dumps({
                "version": "1.0",
                "createSurface": {
                    "surfaceId": "store",
                    "components": [
                        {"id": "root", "component": "Container"},
                    ],
                    "dataModel": {"products": [{"name": "Laptop"}]},
                },
            })

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def aread(self):
            return b""

        async def aiter_lines(self):
            delta = {"choices": [{"delta": {"content": self.content}}]}
            yield f"data: {json.dumps(delta)}"
            yield "data: [DONE]"

    class FakeAsyncClient:
        requests = []

        def __init__(self, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        def stream(self, method, url, headers, json):
            self.requests.append(json)
            if len(self.requests) == 1:
                return FakeResearchDecisionResponse()
            return FakeResponse()

    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-test-openrouter")
    monkeypatch.setattr("backend.app.agent.model_adapters.openrouter_adapter.httpx.AsyncClient", FakeAsyncClient)

    result = asyncio.run(OpenRouterAdapter(astryx_provider=FakeAstryxProvider()).handle("Tạo cửa hàng công nghệ"))

    # No template injection: the adapter triggers bounded corrective retries on error
    # and reports the failure if all attempts still have no visible content.
    assert result.ok is False
    assert "no visible content" in result.error
    assert adapter_mod._MAX_ATTEMPTS >= 2
    assert len(FakeAsyncClient.requests) == adapter_mod._MAX_ATTEMPTS + 1
    assert len(FakeAsyncClient.requests[0]["messages"]) == 2
    assert "no visible content" in FakeAsyncClient.requests[2]["messages"][-1]["content"]


@pytest.mark.skip(reason="Single-turn agent intentionally does not perform host-side semantic repair")
def test_missing_explicit_charts_get_one_bounded_repair_pass(monkeypatch):
    from backend.app.agent.generators.deterministic_payloads import generate_deterministic

    incomplete = {
        "version": "1.0",
        "createSurface": {
            "surfaceId": "page-main",
            "catalogId": "astryx-web-v1",
            "components": [
                {"id": "root", "component": "Container", "children": ["sidebar", "main-layout"]},
                {"id": "sidebar", "component": "Container", "children": ["nav-label"]},
                {"id": "nav-label", "component": "Text", "props": {"text": "Dự án"}},
                {"id": "main-layout", "component": "Container", "children": ["title"]},
                {"id": "title", "component": "Heading", "props": {"level": 1, "text": "Dashboard"}},
            ],
        },
    }
    complete = generate_deterministic(
        "Dashboard dự án với hai biểu đồ: weekly task progress và status distribution"
    )

    class FakeResponse:
        status_code = 200

        def __init__(self, content):
            self.content = json.dumps(content, ensure_ascii=False)

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def aread(self):
            return b""

        async def aiter_lines(self):
            yield f'data: {json.dumps({"choices": [{"delta": {"content": self.content}}]})}'
            yield "data: [DONE]"

    class FakeAsyncClient:
        requests = []

        def __init__(self, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        def stream(self, method, url, headers, json):
            self.requests.append(json)
            content = incomplete if len(self.requests) == 1 else complete
            return FakeResponse(content)

    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-test-openrouter")
    monkeypatch.setattr(
        "backend.app.agent.model_adapters.openrouter_adapter.httpx.AsyncClient",
        FakeAsyncClient,
    )
    prompt = "Dashboard dự án với hai biểu đồ: weekly task progress và status distribution"
    result = asyncio.run(OpenRouterAdapter().handle(prompt))

    assert result.ok
    assert len(FakeAsyncClient.requests) == 2
    assert "Repair only the listed issues" in FakeAsyncClient.requests[1]["messages"][-1]["content"]
    assert len([
        node for node in result.a2ui["createSurface"]["components"]
        if node["component"] == "Chart"
    ]) == 2


@pytest.mark.parametrize(
    "props",
    [
        {"cols": {"base": 1, "sm": 2, "lg": 3}, "gap": "lg"},
        {"cols": {"base": 1, "sm": 2, "lg": 4}, "gap": "md"},
        {"paddingX": "lg", "maxWidth": "xl"},
        {"variant": "elevated"},
        {"size": "5xl"},
    ],
)
def test_a2ui_validator_accepts_design_contract_props(props):
    component = "Grid"
    if "paddingX" in props:
        component = "Container"
    elif "variant" in props:
        component = "Card"
    elif "size" in props:
        component = "Text"
    message = {
        "version": "1.0",
        "createSurface": {
            "surfaceId": "contract",
            "components": [{"id": "root", "component": component, "props": props}],
        },
    }

    assert A2UIValidator.validate_message(message) == (True, None)


@pytest.mark.parametrize(
    ("component", "props", "expected_error"),
    [
        ("Grid", {"cols": {"base": 1, "tablet": 3}}, "unsupported breakpoints"),
        ("Grid", {"cols": {"base": 5}}, "integers from 1 to 4"),
        ("Grid", {"gap": "xl"}, "Grid.props.gap='xl' is not supported; allowed values: sm, md, lg"),
        ("Card", {"variant": "glass"}, "Card.props.variant='glass' is not supported; allowed values: default, soft, outline, elevated"),
        ("Image", {"fit": "stretch"}, "Image.props.fit='stretch' is not supported; allowed values: cover, contain"),
        ("Text", {"size": "7xl"}, "Text.props.size='7xl' is not supported; allowed values: xs, sm, base, lg, xl, 2xl, 3xl, 4xl, 5xl, 6xl"),
        ("Button", {"size": "xl"}, "Button.props.size='xl' is not supported; allowed values: sm, md, lg"),
        ("Container", {"paddingX": "xl"}, "Container.props.paddingX='xl' is not supported; allowed values: none, sm, md, lg"),
        ("Container", {"maxWidth": "xl", "className": "max-w-6xl py-8"}, "maxWidth with max-w-*"),
        ("Container", {"paddingX": "lg", "className": "px-8 py-8"}, "paddingX with px-*"),
        ("Text", {"className": "px-2.5"}, "4px-based"),
        ("Text", {"className": "mt-[13px]"}, "4px-based"),
    ],
)
def test_a2ui_validator_rejects_out_of_contract_design_props(component, props, expected_error):
    message = {
        "version": "1.0",
        "createSurface": {
            "surfaceId": "contract",
            "components": [{"id": "root", "component": component, "props": props}],
        },
    }

    valid, error = A2UIValidator.validate_message(message)
    assert not valid
    assert expected_error in error


def test_grid_requires_agent_owned_responsive_map_for_multiple_children():
    message = {
        "version": "1.0",
        "createSurface": {
            "surfaceId": "responsive-contract",
            "components": [
                {"id": "root", "component": "Container", "children": ["grid"]},
                {"id": "grid", "component": "Grid", "props": {"cols": 3}, "children": ["a", "b", "c"]},
                {"id": "a", "component": "Card", "props": {"title": "A"}},
                {"id": "b", "component": "Card", "props": {"title": "B"}},
                {"id": "c", "component": "Card", "props": {"title": "C"}},
            ],
        },
    }
    valid, error = A2UIValidator.validate_message(message)
    assert not valid
    assert "responsive map" in error
    assert "mobile intent" in error


def test_grid_accepts_explicit_mobile_first_map():
    message = {
        "version": "1.0",
        "createSurface": {
            "surfaceId": "responsive-contract",
            "components": [
                {"id": "root", "component": "Container", "children": ["grid"]},
                {"id": "grid", "component": "Grid", "props": {"cols": {"base": 1, "sm": 2, "lg": 3}}, "children": ["a", "b", "c"]},
                {"id": "a", "component": "Card", "props": {"title": "A"}},
                {"id": "b", "component": "Card", "props": {"title": "B"}},
                {"id": "c", "component": "Card", "props": {"title": "C"}},
            ],
        },
    }
    assert A2UIValidator.validate_message(message) == (True, None)


@pytest.mark.parametrize(
    ("cols", "expected_error"),
    [
        ({"base": 1, "sm": 2, "md": 2, "lg": 1}, "must not decrease"),
    ],
)
def test_grid_rejects_non_progressive_responsive_maps(cols, expected_error):
    message = {
        "version": "1.0",
        "createSurface": {
            "surfaceId": "responsive-contract",
            "components": [
                {"id": "root", "component": "Container", "children": ["grid"]},
                {"id": "grid", "component": "Grid", "props": {"cols": cols}, "children": ["a", "b"]},
                {"id": "a", "component": "Card", "props": {"title": "A"}},
                {"id": "b", "component": "Card", "props": {"title": "B"}},
            ],
        },
    }
    valid, error = A2UIValidator.validate_message(message)
    assert not valid
    assert expected_error in error


def test_mobile_two_column_category_tiles_pass_content_width_check():
    message = {
        "version": "1.0",
        "createSurface": {
            "surfaceId": "category-grid",
            "components": [
                {
                    "id": "root",
                    "component": "Container",
                    "props": {"maxWidth": "xl", "paddingX": "lg"},
                    "children": ["grid"],
                },
                {
                    "id": "grid",
                    "component": "Grid",
                    "props": {"cols": {"base": 2, "sm": 2, "md": 3, "lg": 4}, "gap": "md"},
                    "children": ["category-a", "category-b", "category-c", "category-d"],
                },
                *[
                    {
                        "id": f"category-{letter}",
                        "component": "Card",
                        "props": {"title": f"Category {letter}"},
                        "children": [f"category-image-{letter}"],
                    }
                    for letter in ("a", "b", "c", "d")
                ],
                *[
                    {
                        "id": f"category-image-{letter}",
                        "component": "Image",
                        "props": {"alt": f"Category {letter}"},
                    }
                    for letter in ("a", "b", "c", "d")
                ],
            ],
        },
    }

    assert A2UIValidator.validate_message(message) == (True, None)


def test_content_aware_grid_fit_rejects_four_detailed_mobile_cards():
    message = {
        "version": "1.0",
        "createSurface": {
            "surfaceId": "dense-product-grid",
            "components": [
                {
                    "id": "root",
                    "component": "Container",
                    "props": {"maxWidth": "xl", "paddingX": "lg"},
                    "children": ["grid"],
                },
                {
                    "id": "grid",
                    "component": "Grid",
                    "props": {"cols": {"base": 4, "sm": 4, "md": 4, "lg": 4}, "gap": "md"},
                    "children": [f"product-{index}" for index in range(4)],
                },
                *[
                    {
                        "id": f"product-{index}",
                        "component": "Card",
                        "props": {
                            "title": f"Camera {index}",
                            "description": "Professional camera with advanced image stabilization and a long product description.",
                        },
                        "children": [
                            f"image-{index}",
                            f"price-{index}",
                            f"buy-{index}",
                        ],
                    }
                    for index in range(4)
                ],
                *[
                    {
                        "id": f"image-{index}",
                        "component": "Image",
                        "props": {"alt": f"Product image {index}"},
                    }
                    for index in range(4)
                ],
                *[
                    {
                        "id": f"price-{index}",
                        "component": "Text",
                        "props": {"text": "$129.00"},
                    }
                    for index in range(4)
                ],
                *[
                    {
                        "id": f"buy-{index}",
                        "component": "Button",
                        "props": {"label": "Add to cart"},
                    }
                    for index in range(4)
                ],
            ],
        },
    }

    valid, error = A2UIValidator.validate_message(message)
    assert not valid
    assert "at 'base' requests 4 columns" in error
    assert "Use at most 1 column(s)" in error


def test_four_detailed_product_cards_fit_a_wide_desktop_container():
    message = {
        "version": "1.0",
        "createSurface": {
            "surfaceId": "desktop-product-grid",
            "components": [
                {
                    "id": "root",
                    "component": "Container",
                    "props": {"maxWidth": "xl", "paddingX": "lg"},
                    "children": ["grid"],
                },
                {
                    "id": "grid",
                    "component": "Grid",
                    "props": {"cols": {"base": 1, "sm": 2, "md": 2, "lg": 4}, "gap": "md"},
                    "children": [f"product-{index}" for index in range(4)],
                },
                *[
                    {
                        "id": f"product-{index}",
                        "component": "Card",
                        "props": {
                            "title": f"Camera {index}",
                            "description": "Professional camera with advanced image stabilization and a detailed feature description.",
                        },
                        "children": [
                            f"image-{index}",
                            f"price-{index}",
                            f"buy-{index}",
                        ],
                    }
                    for index in range(4)
                ],
                *[
                    {
                        "id": f"image-{index}",
                        "component": "Image",
                        "props": {"alt": f"Product image {index}"},
                    }
                    for index in range(4)
                ],
                *[
                    {
                        "id": f"price-{index}",
                        "component": "Text",
                        "props": {"text": "$129.00"},
                    }
                    for index in range(4)
                ],
                *[
                    {
                        "id": f"buy-{index}",
                        "component": "Button",
                        "props": {"label": "Add to cart"},
                    }
                    for index in range(4)
                ],
            ],
        },
    }

    assert A2UIValidator.validate_message(message) == (True, None)


def test_container_max_width_can_make_desktop_four_column_cards_too_narrow():
    message = {
        "version": "1.0",
        "createSurface": {
            "surfaceId": "constrained-product-grid",
            "components": [
                {
                    "id": "root",
                    "component": "Container",
                    "props": {"maxWidth": "md", "paddingX": "lg"},
                    "children": ["grid"],
                },
                {
                    "id": "grid",
                    "component": "Grid",
                    "props": {"cols": {"base": 1, "sm": 2, "md": 3, "lg": 4}, "gap": "md"},
                    "children": ["category-a", "category-b", "category-c", "category-d"],
                },
                *[
                    {
                        "id": f"category-{letter}",
                        "component": "Card",
                        "props": {"title": f"Category {letter}"},
                        "children": [f"image-{letter}"],
                    }
                    for letter in ("a", "b", "c", "d")
                ],
                *[
                    {
                        "id": f"image-{letter}",
                        "component": "Image",
                        "props": {"alt": f"Category {letter}"},
                    }
                    for letter in ("a", "b", "c", "d")
                ],
            ],
        },
    }

    valid, error = A2UIValidator.validate_message(message)
    assert not valid
    assert "at 'lg' requests 4 columns" in error
    assert "container 704px" in error


def test_class_name_is_canonicalized_to_props_and_props_value_wins():
    message = {
        "version": "1.0",
        "createSurface": {
            "surfaceId": "class-contract",
            "components": [
                {"id": "root", "component": "Container", "children": ["navbar"]},
                {
                    "id": "navbar",
                    "component": "Container",
                    "className": "px-8 py-4",
                    "props": {"className": "px-8 py-20"},
                },
            ],
        },
    }

    valid, error = A2UIValidator.validate_message(message)
    assert not valid
    assert "must be inside props" in error

    normalized = _flatten_nested_create_surface(message)
    navbar = next(
        node for node in normalized["createSurface"]["components"]
        if node["id"] == "navbar"
    )
    assert "className" not in navbar
    assert navbar["props"]["className"] == "px-8 py-20"
    assert A2UIValidator.validate_message(normalized) == (True, None)

    legacy_message = {
        "version": "1.0",
        "updateComponents": {
            "surfaceId": "class-contract",
            "components": [
                {"id": "navbar", "component": "Container", "className": "py-4"},
            ],
        },
    }
    sanitized = sanitize_message(legacy_message)
    component = sanitized["updateComponents"]["components"][0]
    assert component["props"]["className"] == "py-4"
    assert "className" not in component


def test_design_validator_flags_repeated_section_spacing():
    components = [
        {"id": "root", "component": "Container", "children": ["navbar", "hero", "main-content", "footer"]},
        *[
            {
                "id": section_id,
                "component": "Container",
                "props": {"className": "px-8 py-20 max-w-6xl mx-auto"},
            }
            for section_id in ("navbar", "hero", "main-content", "footer")
        ],
    ]
    message = {
        "version": "1.0",
        "createSurface": {"surfaceId": "repeat-spacing", "components": components},
    }

    issues = assess_design_quality(message, "Tạo website giới thiệu")
    assert any("same spacing and width settings" in issue for issue in issues)


def test_openrouter_stream_emits_surface_before_completion(monkeypatch):
    class FakeResponse:
        status_code = 200

        def __init__(self):
            self.deltas = [
                '{"version":"1.0","createSurface":{"surfaceId":"page-main","title":"Test",'
                '"components":[{"id":"root","component":"Container","children":["hero","content"]},',
                '{"id":"hero","component":"Heading","props":{"text":"Hello"}},',
                '{"id":"content","component":"Text","props":{"text":"Welcome"}}]}}',
            ]

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def aread(self):
            return b""

        async def aiter_lines(self):
            for content in self.deltas:
                yield f'data: {json.dumps({"choices": [{"delta": {"content": content}}]})}'
            yield "data: [DONE]"

    class FakeAsyncClient:
        requests = []

        def __init__(self, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        def stream(self, method, url, headers, json):
            self.requests.append(json)
            if len(self.requests) == 1:
                return FakeResearchDecisionResponse()
            return FakeResponse()

    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-test-openrouter")
    monkeypatch.setattr(
        "backend.app.agent.model_adapters.openrouter_adapter.httpx.AsyncClient",
        FakeAsyncClient,
    )
    progress = []

    async def report(event):
        progress.append(event)

    result = asyncio.run(OpenRouterAdapter(astryx_provider=FakeAstryxProvider()).handle(
        "Tạo website",
        progress_callback=report,
    ))

    assert result.ok
    assert FakeAsyncClient.requests[1]["stream"] is True
    initial_event = next(event for event in progress if event["type"] == "a2ui")
    assert initial_event["type"] == "a2ui"
    initial = initial_event["payload"]["createSurface"]
    initial_components = {node["id"]: node for node in initial["components"]}
    assert initial_components["root"]["children"] == ["hero", "content"]
    assert initial_components["hero"]["component"] == "Container"
    assert any(event["payload"].get("updateComponents") for event in progress[1:])


def test_design_quality_does_not_infer_commerce_requirements_from_keywords():
    message = {
        "version": "1.0",
        "createSurface": {
            "surfaceId": "page-main",
            "components": [
                {"id": "root", "component": "Container", "children": ["navbar", "hero", "products"]},
                {"id": "navbar", "component": "Container"},
                {"id": "hero", "component": "Container", "children": ["hero-title"]},
                {"id": "hero-title", "component": "Heading", "props": {"level": 1, "text": "Điện thoại"}},
                {"id": "products", "component": "Grid", "children": ["phone-card"]},
                {"id": "phone-card", "component": "Card", "props": {"title": "Phone", "description": "Flagship"}},
            ],
        },
    }

    issues = assess_design_quality(message, "Tạo website thương mại điện tử bán điện thoại")
    assert not any(
        term in issue.lower()
        for issue in issues
        for term in ("commerce", "product", "image", "purchase", "price", "call-to-action")
    )


def test_generation_prompt_builds_domain_specific_design_brief():
    prompt = AppleDesignerPrompt.generation_user_prompt("Tạo shop bán giày thủ công, phong cách tối giản")
    assert "internally turn it into a short design brief" in prompt
    assert "domain-specific art direction" in prompt
    assert "Tạo shop bán giày thủ công" in prompt
    assert "product/purchase Button" in AppleDesignerPrompt.system()


@pytest.mark.skip(reason="Quality warnings are no longer semantic host routing")
def test_openrouter_returns_structurally_weak_design_with_warning_without_retry(monkeypatch):
    weak_surface = {
        "version": "1.0",
        "createSurface": {
            "surfaceId": "page-main",
            "title": "Shop",
            "components": [
                {"id": "root", "component": "Container", "children": ["navbar", "hero", "products"]},
                {"id": "navbar", "component": "Container"},
                {"id": "hero", "component": "Container", "children": ["hero-title"]},
                {"id": "hero-title", "component": "Heading", "props": {"level": 1, "text": "Thiết bị"}},
                {"id": "products", "component": "Grid", "children": ["phone-card"]},
                {"id": "phone-card", "component": "Card", "props": {"title": "Phone", "description": "Flagship"}},
            ],
        },
    }
    improved_surface = json.loads(json.dumps(weak_surface))
    improved_components = improved_surface["createSurface"]["components"]
    improved_components[1]["props"] = {"className": "py-8"}
    improved_components[2]["props"] = {"className": "py-20"}
    improved_components[2]["children"].extend(["hero-copy", "hero-cta"])
    improved_components.extend([
        {"id": "hero-copy", "component": "Text", "props": {"text": "Thiết bị phù hợp mỗi ngày."}},
        {"id": "hero-cta", "component": "Button", "props": {"label": "Khám phá", "variant": "primary"}},
    ])
    improved_components[-1]["children"] = ["phone-image", "phone-price", "phone-buy"]
    improved_components.extend([
        {"id": "phone-image", "component": "Image", "props": {"alt": "Phone", "ratio": "square"}},
        {"id": "phone-price", "component": "Text", "props": {"text": "₫12.000.000"}},
        {"id": "phone-buy", "component": "Button", "props": {"label": "Mua ngay", "variant": "primary"}},
    ])
    outputs = [json.dumps(weak_surface), json.dumps(improved_surface)]

    class FakeResponse:
        status_code = 200

        def __init__(self, content):
            self.content = content

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def aread(self):
            return b""

        async def aiter_lines(self):
            yield f'data: {json.dumps({"choices": [{"delta": {"content": self.content}}]})}'
            yield "data: [DONE]"

    class FakeAsyncClient:
        requests = []

        def __init__(self, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        def stream(self, method, url, headers, json):
            self.requests.append(json)
            return FakeResponse(outputs[len(self.requests) - 1])

    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-test-openrouter")
    monkeypatch.setattr(
        "backend.app.agent.model_adapters.openrouter_adapter.httpx.AsyncClient",
        FakeAsyncClient,
    )
    result = asyncio.run(OpenRouterAdapter().handle(
        "Tạo website thương mại điện tử bán điện thoại",
    ))

    assert result.ok
    assert result.quality_warnings, "weak design is returned once with warnings, not retried"
    assert result.a2ui is not None
    assert len(FakeAsyncClient.requests) == 1
    assert len(FakeAsyncClient.requests[0]["messages"]) == 2


def test_root_only_surface_has_no_visible_content():
    empty_surface = _flatten_nested_create_surface({
        "version": "1.0",
        "createSurface": {
            "surfaceId": "store",
            "components": [{"id": "root", "component": "Container"}],
        },
    })
    assert not _has_visible_content(empty_surface)


def test_polish_fills_missing_spacing_and_typography():
    """The design-system polisher adds Apple tokens only where missing."""
    message = {
        "version": "1.0",
        "createSurface": {
            "surfaceId": "page-main",
            "catalogId": "astryx-web-v1",
            "components": [
                {"id": "root", "component": "Container", "children": ["navbar", "hero", "main-content", "pricing", "footer"]},
                {"id": "navbar", "component": "Row"},
                {"id": "hero", "component": "Container", "children": ["hero-title"]},
                {"id": "hero-title", "component": "Heading", "props": {"level": 1, "text": "X"}},
                {"id": "main-content", "component": "Container"},
                {"id": "pricing", "component": "Grid", "props": {"cols": {"base": 1, "lg": 2}}, "children": []},
                {"id": "footer", "component": "Container"},
            ],
        },
    }
    # An already-styled section that must NOT be touched.
    message["createSurface"]["components"].append(
        {"id": "styled", "component": "Container",
         "props": {"className": "px-4 py-6"}, "children": []})
    polished = polish_create_surface(message)
    by_id = {c["id"]: c for c in polished["createSurface"]["components"]}
    assert by_id["root"]["props"]["className"] == "bg-white"
    # Unstyled top-level sections get the Apple rhythm.
    assert "py-24" in by_id["hero"]["props"]["className"]
    assert "py-4" in by_id["navbar"]["props"]["className"]
    assert "py-16" in by_id["main-content"]["props"]["className"]
    assert "py-20" in by_id["pricing"]["props"]["className"]
    assert "py-12" in by_id["footer"]["props"]["className"]
    assert len({
        by_id[section_id]["props"]["className"]
        for section_id in ("navbar", "hero", "main-content", "pricing", "footer")
    }) == 5
    # Unstyled heading gets the type scale.
    assert "text-5xl" in by_id["hero-title"]["props"]["className"]
    # Already-styled node is untouched.
    assert by_id["styled"]["props"]["className"] == "px-4 py-6"
    valid, _ = A2UIValidator.validate_message(polished)
    assert valid is True


def test_deterministic_site_uses_container_props_and_role_specific_spacing():
    from backend.app.agent.generators.deterministic_payloads import generate_deterministic

    message = generate_deterministic("Tạo landing page studio ảnh")
    components = {
        node["id"]: node
        for node in message["createSurface"]["components"]
    }

    assert components["hero"]["props"]["maxWidth"] == "lg"
    assert components["hero"]["props"]["paddingX"] == "lg"
    spacing = {
        section_id: components[section_id]["props"]["className"]
        for section_id in ("navbar", "hero", "main-content", "pricing", "footer")
    }
    assert len(set(spacing.values())) == len(spacing)
    for section_id in ("hero", "main-content", "pricing", "footer"):
        assert not any(
            token.startswith("max-w-")
            for token in spacing[section_id].split()
        )


def test_validator_rejects_unknown_child_ids():
    message = {
        "version": "1.0",
        "createSurface": {
            "surfaceId": "store",
            "components": [
                {"id": "root", "component": "Container", "children": ["missing"]},
            ],
        },
    }
    valid, error = A2UIValidator.validate_message(message)
    assert valid is False
    assert "unknown children" in error


def test_update_components_accepts_inline_data_table_for_surgical_edit():
    message = {
        "version": "1.0",
        "updateComponents": {
            "surfaceId": "page-main",
            "components": [{
                "id": "solution-table",
                "component": "DataTable",
                "props": {
                    "columns": [
                        {"key": "number", "title": "STT"},
                        {"key": "name", "title": "Tên"},
                        {"key": "price", "title": "Giá"},
                        {"key": "content", "title": "Nội dung"},
                    ],
                    "data": [{
                        "number": 1,
                        "name": "Giải pháp cơ bản",
                        "price": "Liên hệ",
                        "content": "Phù hợp nhu cầu tiêu chuẩn.",
                    }],
                },
            }],
        },
    }

    sanitized = sanitize_message(message)
    assert sanitized["updateComponents"]["components"][0]["props"]["data"] == message["updateComponents"]["components"][0]["props"]["data"]
    assert A2UIValidator.validate_message(sanitized) == (True, None)


def test_deterministic_adapter_never_guesses_semantic_operation():
    from backend.app.agent.model_adapters.deterministic_adapter import DeterministicAdapter

    result = asyncio.run(DeterministicAdapter().handle("Tạo landing page studio ảnh"))
    assert result.ok
    assert result.a2ui is None
    assert "không tự đoán" in result.text


def test_deterministic_ecommerce_fallback_uses_brand_and_products_from_prompt():
    from backend.app.agent.generators.deterministic_payloads import generate_deterministic

    prompt = """Tạo website thương mại điện tử bán thiết bị công nghệ.
Tên thương hiệu: TechNova.
Dữ liệu mẫu:
Tạo ít nhất 2 sản phẩm:
- MacBook Pro M4
- Sony WH-1000XM6
"""
    message = generate_deterministic(prompt)
    surface = message["createSurface"]
    components = {component["id"]: component for component in surface["components"]}
    assert surface["title"] == "TechNova - Thiết bị công nghệ"
    assert components["navbar-brand"]["props"]["text"] == "TechNova"
    assert components["product-1"]["props"]["title"] == "MacBook Pro M4"
    assert components["product-2"]["props"]["title"] == "Sony WH-1000XM6"
    assert "LUMEN" not in json.dumps(message)
    assert A2UIValidator.validate_message(message) == (True, None)


def test_validator_blocks_dangerous_script_payload():
    msg = {
        "version": "1.0",
        "createSurface": {
            "surfaceId": "s1",
            "catalogId": "astryx-web-v1",
            "components": [
                {"id": "root", "component": "Text", "props": {"text": "<script>alert(1)</script>"}}
            ],
        },
    }
    assert contains_dangerous_content(msg) is True
    valid, err = A2UIValidator.validate_message(msg)
    assert valid is False
    assert "forbidden" in err


def test_validator_blocks_disallowed_action():
    msg = {
        "version": "1.0",
        "updateComponents": {
            "surfaceId": "s1",
            "components": [
                {"id": "b1", "component": "Button", "props": {"label": "x", "action": "execute_shell"}}
            ],
        },
    }
    valid, err = A2UIValidator.validate_message(msg)
    assert valid is False
    assert "not in the allowed action set" in err


def test_schema_validator_rejects_duplicate_parents_cycles_and_unsafe_images():
    def create_surface(components):
        return {
            "version": "1.0",
            "createSurface": {"surfaceId": "test", "components": components},
        }

    duplicate_parent = create_surface([
        {"id": "root", "component": "Container", "children": ["left", "right"]},
        {"id": "left", "component": "Container", "children": ["shared"]},
        {"id": "right", "component": "Container", "children": ["shared"]},
        {"id": "shared", "component": "Text", "props": {"text": "x"}},
    ])
    valid, error = A2UIValidator.validate_message(duplicate_parent)
    assert not valid and "multiple parents" in error

    cyclic = create_surface([
        {"id": "root", "component": "Container", "children": ["section"]},
        {"id": "section", "component": "Container", "children": ["root"]},
    ])
    valid, error = A2UIValidator.validate_message(cyclic)
    assert not valid and "cycles" in error

    unsafe_image = create_surface([
        {"id": "root", "component": "Container", "children": ["image"]},
        {"id": "image", "component": "Image", "props": {"src": "data:image/png;base64,abc"}},
    ])
    valid, error = A2UIValidator.validate_message(unsafe_image)
    assert not valid and "relative or HTTP(S)" in error

    remote_image = create_surface([
        {"id": "root", "component": "Container", "children": ["image"]},
        {
            "id": "image",
            "component": "Image",
            "props": {
                "src": "https://images.example/laptop.jpg",
                "alt": "Laptop",
            },
        },
    ])
    assert A2UIValidator.validate_message(remote_image) == (True, None)


def test_validator_blocks_over_quota_components():
    components = [
        {"id": f"c{i}", "component": "Text", "props": {"text": "x"}}
        for i in range(MAX_COMPONENTS_PER_SURFACE + 1)
    ]
    msg = {
        "version": "1.0",
        "createSurface": {"surfaceId": "s1", "catalogId": "astryx-web-v1", "components": components},
    }
    valid, err = A2UIValidator.validate_message(msg)
    assert valid is False
    assert "Resource quota" in err
    assert isinstance(err, ValidationIssue)
    assert err.code == "component_quota"
    assert err.count == MAX_COMPONENTS_PER_SURFACE + 1
    assert err.limit == MAX_COMPONENTS_PER_SURFACE


def test_quota_repair_message_uses_structured_issue_metadata():
    issue = ValidationIssue(
        "Resource quota exceeded: max 200 components per surface",
        code="component_quota",
        count=251,
        limit=200,
    )
    messages = _build_repair_messages(
        f"A2UI validation failed: {issue}",
        '{"version":"1.0","createSurface":{"components":[]}}',
        issue=issue,
    )
    instruction = messages[-1]["content"]
    assert "251 components" in instruction
    assert "at most 200" in instruction
    assert "dataModel" in instruction
    assert "root-only" in instruction


def test_validation_repair_preserves_full_a2ui_and_actionable_enum_error():
    original = json.dumps({
        "version": "1.0",
        "createSurface": {
            "surfaceId": "portfolio",
            "components": [
                {"id": "root", "component": "Container", "children": ["portfolio-grid"]},
                {
                    "id": "portfolio-grid",
                    "component": "Grid",
                    "props": {"gap": "xl", "className": "py-12"},
                    "children": ["card-1"],
                },
                {"id": "card-1", "component": "Card", "props": {"title": "A" * 7000}},
            ],
        },
    }, ensure_ascii=False)
    error = (
        "A2UI validation failed: Component 'portfolio-grid' Grid.props.gap='xl' "
        "is not supported; allowed values: sm, md, lg"
    )
    messages = _build_repair_messages(
        error,
        original[:6000],
        previous_output=original,
    )

    assert messages[0]["content"] == original
    instruction = messages[1]["content"]
    assert error in instruction
    assert "fix ONLY this error" in instruction
    assert "preserving all valid ids" in instruction


def test_agent_validation_retry_receives_complete_a2ui_and_enum_values(monkeypatch):
    invalid_message = {
        "version": "1.0",
        "createSurface": {
            "surfaceId": "portfolio",
            "components": [
                {"id": "root", "component": "Container", "children": ["portfolio-grid"]},
                {
                    "id": "portfolio-grid",
                    "component": "Grid",
                    "props": {"gap": "xl"},
                    "children": ["card-1"],
                },
                {"id": "card-1", "component": "Card", "props": {"title": "A" * 7000}},
            ],
        },
    }
    valid_message = json.loads(json.dumps(invalid_message))
    valid_message["createSurface"]["components"][1]["props"]["gap"] = "md"
    original_json = json.dumps(invalid_message, ensure_ascii=False)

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
                yield f"data: {json.dumps(chunk, ensure_ascii=False)}"
            yield "data: [DONE]"

    decision_tool_chunk = {
        "choices": [{
            "delta": {
                "tool_calls": [{
                    "index": 0,
                    "id": "decision-1",
                    "type": "function",
                    "function": {
                        "name": "buildui_request_decision",
                        "arguments": json.dumps({
                            "in_scope": True,
                            "required": False,
                            "reason": "No external design research is needed.",
                        }),
                    },
                }],
            },
        }],
    }

    class FakeAsyncClient:
        requests = []
        responses = [
            [decision_tool_chunk],
            [{"choices": [{"delta": {"content": json.dumps(invalid_message, ensure_ascii=False)}}]}],
            [{"choices": [{"delta": {"content": json.dumps(valid_message, ensure_ascii=False)}}]}],
        ]

        def __init__(self, **_kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        def stream(self, _method, _url, **kwargs):
            self.requests.append(kwargs["json"])
            return FakeStreamResponse(self.responses.pop(0))

    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-test-openrouter")
    monkeypatch.setattr(
        "backend.app.agent.model_adapters.openrouter_adapter.httpx.AsyncClient",
        FakeAsyncClient,
    )
    result = asyncio.run(OpenRouterAdapter().handle("Create a portfolio page"))

    assert result.ok
    assert result.a2ui is not None
    repair_messages = FakeAsyncClient.requests[2]["messages"]
    assert any(
        item.get("role") == "assistant" and item.get("content") == original_json
        for item in repair_messages
    )
    repair_instruction = next(
        item["content"] for item in reversed(repair_messages)
        if item.get("role") == "user" and "fix ONLY this error" in item.get("content", "")
    )
    assert "Grid.props.gap='xl'" in repair_instruction
    assert "allowed values: sm, md, lg" in repair_instruction


@pytest.mark.skip(reason="Offline provider no longer invents semantic A2UI surfaces")
def test_sse_stream_generate_emits_typed_events(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "deterministic")
    monkeypatch.setenv("LIVE_ASSEMBLY_BLOCK_DELAY", "0")
    events = asyncio.run(collect_stream("Tạo landing page cho studio ảnh", None, None))
    types = [e["type"] for e in events]
    assert "console" in types
    assert "text" in types
    assert "steps" in types
    assert "a2ui" in types
    console_events = [e["payload"] for e in events if e["type"] == "console"]
    assert any(e.get("provider") == "deterministic" for e in console_events)
    assert any(isinstance(e.get("data"), dict) and "createSurface" in e["data"] for e in console_events)


@pytest.mark.skip(reason="Offline provider no longer invents semantic A2UI surfaces")
def test_sse_generate_streams_live_assembly_blocks(monkeypatch):
    """Phase 4: generate_new streams a skeleton then one block per section."""
    monkeypatch.setenv("LLM_PROVIDER", "deterministic")
    monkeypatch.setenv("LIVE_ASSEMBLY_BLOCK_DELAY", "0")
    events = asyncio.run(collect_stream("Tạo landing page cho studio ảnh", None, None))
    a2ui_events = [e for e in events if e["type"] == "a2ui"]
    assert len(a2ui_events) >= 4, "expected skeleton + at least 3 section blocks"

    # Block 0 is the createSurface skeleton (root + empty section containers).
    first = a2ui_events[0]["payload"]
    assert "createSurface" in first
    skeleton_components = {c["id"] for c in first["createSurface"]["components"]}
    assert "root" in skeleton_components
    # every block must validate on its own
    for event in a2ui_events[1:]:
        assert "updateComponents" in event["payload"]
        valid, err = A2UIValidator.validate_message(event["payload"])
        assert valid, err
    valid, err = A2UIValidator.validate_message(first)
    assert valid, err

    # Replaying every block through a runtime-like reducer rebuilds the
    # complete surface (no node lost during assembly).
    from backend.app.agent.generators.deterministic_payloads import generate_deterministic
    complete = generate_deterministic("Tạo landing page cho studio ảnh")
    expected_ids = {c["id"] for c in complete["createSurface"]["components"]}
    seen: set = set()
    for event in a2ui_events:
        payload = event["payload"]
        if "createSurface" in payload:
            seen.update(c["id"] for c in payload["createSurface"]["components"])
        else:
            seen.update(c["id"] for c in payload["updateComponents"]["components"])
    assert expected_ids <= seen


def test_sse_forwards_model_surface_before_completion(monkeypatch):
    from backend.app.agent.model_adapters.base import LLMResult

    final_message = {
        "version": "1.0",
        "createSurface": {
            "surfaceId": "page-main",
            "catalogId": "astryx-web-v1",
            "title": "Streamed",
            "components": [
                {"id": "root", "component": "Container", "children": ["hero", "content"]},
                {"id": "hero", "component": "Heading", "props": {"text": "Hello"}},
                {"id": "content", "component": "Text", "props": {"text": "Welcome"}},
            ],
        },
    }

    class StreamingAdapter:
        name = "openrouter"
        model = "test/streaming"

        async def available(self):
            return True

        async def handle(self, prompt, trimmed_context=None, progress_callback=None):
            if progress_callback:
                await progress_callback({
                "type": "a2ui",
                "payload": {
                    "version": "1.0",
                    "createSurface": {
                        "surfaceId": "page-main",
                        "catalogId": "astryx-web-v1",
                        "title": "Streamed",
                        "components": [
                            {"id": "root", "component": "Container", "children": ["hero", "content"]},
                            {"id": "hero", "component": "Container"},
                            {"id": "content", "component": "Container"},
                        ],
                    },
                },
            })
            await asyncio.sleep(0.08)
            return LLMResult(text=None, a2ui=final_message, provider=self.name)

    monkeypatch.setattr(
        "backend.app.agent.harness.orchestrator.get_adapter",
        lambda: StreamingAdapter(),
    )
    monkeypatch.setenv("LLM_PROVIDER", "deterministic")
    events = asyncio.run(collect_stream("Tạo landing page", None, None))
    a2ui_index = next(i for i, event in enumerate(events) if event["type"] == "a2ui")
    completed_index = next(
        i for i, event in enumerate(events)
        if event["type"] == "console" and event["payload"]["message"] == "Đã nhận kết quả từ openrouter."
    )
    assert a2ui_index < completed_index


@pytest.mark.skip(reason="Offline provider no longer invents semantic A2UI deltas")
def test_sse_stream_edit_emits_update_components(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "deterministic")
    summary = {"surfaceId": "page-main", "component_ids": ["hero-title"], "title": "T"}
    events = asyncio.run(collect_stream("Sua tieu de hero", "page-main", summary))
    a2ui_events = [e for e in events if e["type"] == "a2ui"]
    assert len(a2ui_events) == 1
    assert "updateComponents" in a2ui_events[0]["payload"] or "updateDataModel" in a2ui_events[0]["payload"]


@pytest.mark.skip(reason="Offline provider no longer invents semantic A2UI deltas")
def test_sse_stream_theme_emits_data_model_only(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "deterministic")
    summary = {"surfaceId": "page-main", "component_ids": ["root"], "title": "T"}
    events = asyncio.run(collect_stream("Doi theme sang tim", "page-main", summary))
    a2ui_events = [e for e in events if e["type"] == "a2ui"]
    assert a2ui_events
    assert "updateDataModel" in a2ui_events[0]["payload"]


def test_sse_stream_inquiry_emits_text_only():
    events = asyncio.run(collect_stream("Website nay co nhieu component khong?", "page-main", {"surfaceId": "page-main", "component_ids": ["root"], "title": "T"}))
    a2ui_events = [e for e in events if e["type"] == "a2ui"]
    assert a2ui_events == []
    assert any(e["type"] == "text" for e in events)


def test_sse_stream_completes_when_offline_model_is_unavailable(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "deterministic")
    events = asyncio.run(collect_stream("Tạo landing page", None, None))
    assert any(event["type"] == "text" for event in events)
    assert not any(event["type"] == "a2ui" for event in events)


def test_facade_uses_single_turn_agent():
    from backend.app.agent.generators.a2ui_generator import A2UIGenerator
    assert hasattr(A2UIGenerator, "handle")
    assert not hasattr(A2UIGenerator, "classify_intent")


async def collect_stream(prompt, surface_id, summary):
    events = []
    async for line in AgentOrchestrator.process_chat_stream(prompt, surface_id, summary):
        line = line.strip()
        if not line or not line.startswith("data:"):
            continue
        payload_raw = line[len("data:"):].strip()
        if payload_raw == "[DONE]":
            break
        events.append(json.loads(payload_raw))
    return events


def test_successful_text_answer_does_not_claim_a_candidate_was_validated(monkeypatch):
    class TextAdapter:
        name = "openrouter"
        model = "test/text"

        async def available(self):
            return True

        async def handle(self, *_args, **_kwargs):
            return LLMResult(
                text="Tôi chỉ hỗ trợ giao diện website.",
                a2ui=None,
                provider=self.name,
            )

    monkeypatch.setattr(
        "backend.app.agent.harness.orchestrator.get_adapter",
        lambda: TextAdapter(),
    )
    events = asyncio.run(collect_stream("Tạo website bán đồ công nghệ", None, None))

    assert any(event["type"] == "text" for event in events)
    assert not any(event["type"] == "validation" for event in events)
    assert not any(event["type"] == "a2ui" for event in events)


def test_offline_provider_never_invents_an_a2ui_surface(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "deterministic")
    events = asyncio.run(collect_stream("Xin chào", None, None))
    assert not any(event["type"] == "a2ui" for event in events)
    text = "".join(event["payload"] for event in events if event["type"] == "text")
    assert "provider" in text.lower() or "model" in text.lower()


def test_model_operation_is_reported_without_host_intent(monkeypatch):
    from backend.app.agent.harness import orchestrator as module
    from backend.app.agent.model_adapters.base import LLMResult

    class ModelAdapter:
        name = "fake-agent"
        async def handle(self, prompt, trimmed_context=None, progress_callback=None):
            return LLMResult(text="Đã hiểu yêu cầu.", a2ui=None, provider=self.name)

    monkeypatch.setattr(module, "get_adapter", lambda: ModelAdapter())
    events = asyncio.run(collect_stream("Hãy giúp tôi", None, None))
    assert any("Agent đang đọc" in event["payload"].get("message", "") for event in events if event["type"] == "console")
    assert not any(event["payload"].get("message", "").startswith("Intent:") for event in events if event["type"] == "console")


def test_datatable_columns_shorthand_is_normalized_to_key_title():
    msg = {
        "version": "1.0",
        "updateComponents": {
            "surfaceId": "page-main",
            "components": [
                {
                    "id": "table-data",
                    "component": "DataTable",
                    "props": {
                        "columns": ["Tên", "Giá tiền", "Nội dung"],
                        "rows": [
                            {"name": "Gói Cơ Bản", "price": "199.000đ", "content": "Dành cho cá nhân"},
                        ],
                    },
                },
            ],
        },
    }
    sanitized = sanitize_message(msg)
    table_props = sanitized["updateComponents"]["components"][0]["props"]
    assert table_props["columns"] == [
        {"key": "name", "title": "Tên"},
        {"key": "price", "title": "Giá tiền"},
        {"key": "content", "title": "Nội dung"},
    ]
    assert A2UIValidator.validate_message(sanitized) == (True, None)


def test_openrouter_happy_path_runs_once_without_loop(monkeypatch):
    valid_payload = json.dumps({
        "version": "1.0",
        "updateComponents": {
            "surfaceId": "page-main",
            "components": [
                {
                    "id": "table-data",
                    "component": "DataTable",
                    "props": {
                        "columns": [
                            {"key": "name", "title": "Tên"},
                            {"key": "price", "title": "Giá tiền"},
                            {"key": "content", "title": "Nội dung"},
                        ],
                        "data": [{"name": "Pro", "price": "499k", "content": "Đầy đủ"}],
                    },
                }
            ],
        },
    })

    class FakeResponse:
        status_code = 200
        async def __aenter__(self): return self
        async def __aexit__(self, *args): return None
        async def aread(self): return b""
        async def aiter_lines(self):
            yield f'data: {json.dumps({"choices": [{"delta": {"content": valid_payload}}]})}'
            yield "data: [DONE]"

    class FakeAsyncClient:
        requests = []
        def __init__(self, **kwargs): pass
        async def __aenter__(self): return self
        async def __aexit__(self, *args): return None
        def stream(self, method, url, headers, json):
            self.requests.append(json)
            if len(self.requests) == 1:
                return FakeResearchDecisionResponse()
            return FakeResponse()

    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-test-openrouter")
    monkeypatch.setattr(
        "backend.app.agent.model_adapters.openrouter_adapter.httpx.AsyncClient",
        FakeAsyncClient,
    )

    result = asyncio.run(OpenRouterAdapter(astryx_provider=FakeAstryxProvider()).handle(
        "Tạo table sau #pricing", {"surface_id": "page-main"},
    ))
    assert result.ok
    assert len(FakeAsyncClient.requests) == 2


def test_openrouter_repairs_only_when_validation_error_occurs(monkeypatch):
    broken = json.dumps({
        "version": "1.0",
        "updateComponents": {
            "surfaceId": "page-main",
            "components": [
                {"id": "table-data", "component": "DataTable", "props": {"columns": [123]}},
            ],
        },
    })
    repaired = json.dumps({
        "version": "1.0",
        "updateComponents": {
            "surfaceId": "page-main",
            "components": [
                {
                    "id": "table-data",
                    "component": "DataTable",
                    "props": {
                        "columns": [
                            {"key": "name", "title": "Tên"},
                            {"key": "price", "title": "Giá tiền"},
                            {"key": "content", "title": "Nội dung"},
                        ],
                        "data": [{"name": "Pro", "price": "499k", "content": "Đầy đủ"}],
                    },
                },
            ],
        },
    })
    outputs = [broken, repaired]

    class FakeResponse:
        status_code = 200
        def __init__(self, content): self.content = content
        async def __aenter__(self): return self
        async def __aexit__(self, *args): return None
        async def aread(self): return b""
        async def aiter_lines(self):
            yield f'data: {json.dumps({"choices": [{"delta": {"content": self.content}}]})}'
            yield "data: [DONE]"

    class FakeAsyncClient:
        requests = []
        def __init__(self, **kwargs): pass
        async def __aenter__(self): return self
        async def __aexit__(self, *args): return None
        def stream(self, method, url, headers, json):
            self.requests.append(json)
            if len(self.requests) == 1:
                return FakeResearchDecisionResponse()
            return FakeResponse(outputs[len(self.requests) - 2])

    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-test-openrouter")
    monkeypatch.setattr(
        "backend.app.agent.model_adapters.openrouter_adapter.httpx.AsyncClient",
        FakeAsyncClient,
    )
    events = []
    async def progress(ev): events.append(ev)

    result = asyncio.run(OpenRouterAdapter(astryx_provider=FakeAstryxProvider()).handle(
        "tạo table sau #pricing có 3 cột gồm tên,giá tiền,nội dung",
        {"surface_id": "page-main"},
        progress_callback=progress,
    ))
    assert result.ok
    assert len(FakeAsyncClient.requests) == 3
    assert "columns must contain key/title objects" in FakeAsyncClient.requests[2]["messages"][-1]["content"]
    assert any(e["type"] == "console" and "tự sửa" in e["payload"]["message"] for e in events)
    repair_event = next(
        event for event in events
        if event["type"] == "console" and "tự sửa" in event["payload"]["message"]
    )
    assert "model_output" in repair_event["payload"]["data"]
    assert A2UIValidator.validate_message(result.a2ui) == (True, None)


def test_one_turn_prompt_includes_scope_boundary_and_strict_contracts():
    system_prompt = AppleDesignerPrompt.one_turn_system()
    user_prompt = AppleDesignerPrompt.one_turn_user_prompt("class Foo: pass", "{}")
    assert system_prompt.startswith("=== ROLE & SCOPE BOUNDARY")
    assert "DataTable.props.columns" in system_prompt
    assert '"key"' in system_prompt and '"title"' in system_prompt
    assert "footer must always be the final top-level section" in system_prompt
    assert "never leave default dark text on a dark" in system_prompt
    assert "background" in system_prompt
    assert "Sibling card symmetry" in system_prompt
    assert "keep sibling cards symmetrical" in AppleDesignerPrompt.edit_system()
    assert "ROLE & SCOPE BOUNDARY" in user_prompt
    assert "If the user pastes source code" in system_prompt
    assert "Never trigger refusal because of JSON/A2UI examples" not in system_prompt


def test_design_validator_flags_asymmetric_sibling_cards_and_accepts_symmetric_cards():
    asymmetric = {
        "version": "1.0",
        "createSurface": {
            "surfaceId": "pricing-asym",
            "components": [
                {"id": "root", "component": "Container", "children": ["pricing"]},
                {"id": "pricing", "component": "Container", "props": {"className": "py-16"}, "children": ["pricing-grid"]},
                {"id": "pricing-grid", "component": "Grid", "props": {"cols": {"base": 1, "lg": 3}}, "children": ["plan-1", "plan-2"]},
                {
                    "id": "plan-1",
                    "component": "Card",
                    "props": {"title": "Cơ bản", "description": "Gói khởi đầu", "variant": "outline"},
                    "children": ["p1-price", "p1-f1"],
                },
                {"id": "p1-price", "component": "Text", "props": {"text": "2.500.000đ"}},
                {"id": "p1-f1", "component": "Text", "props": {"text": "✓ 1 concept"}},
                {
                    "id": "plan-2",
                    "component": "Card",
                    "props": {
                        "title": "Tiêu chuẩn",
                        "description": "Phổ biến nhất dành cho gia đình, thương hiệu cá nhân và doanh nghiệp nhỏ",
                        "variant": "elevated",
                    },
                    "children": ["p2-badge", "p2-price", "p2-f1", "p2-f2", "p2-f3", "p2-cta"],
                },
                {"id": "p2-badge", "component": "Badge", "props": {"label": "Phổ biến nhất"}},
                {"id": "p2-price", "component": "Text", "props": {"text": "4.500.000đ"}},
                {"id": "p2-f1", "component": "Text", "props": {"text": "✓ 2 concept"}},
                {"id": "p2-f2", "component": "Text", "props": {"text": "✓ 4 giờ chụp"}},
                {"id": "p2-f3", "component": "Text", "props": {"text": "✓ Album in"}},
                {"id": "p2-cta", "component": "Button", "props": {"label": "Đặt lịch"}},
            ],
        },
    }
    issues = assess_design_quality(asymmetric, "Tạo bảng giá")
    joined = "\n".join(issues)
    assert "variants with matching padding" in joined
    assert "description lengths" in joined
    assert "trailing Button" in joined
    assert "Badge child slots" in joined
    assert "child item counts" in joined

    symmetric = {
        "version": "1.0",
        "createSurface": {
            "surfaceId": "pricing-sym",
            "components": [
                {"id": "root", "component": "Container", "children": ["pricing"]},
                {"id": "pricing", "component": "Container", "props": {"className": "py-16"}, "children": ["pricing-grid"]},
                {"id": "pricing-grid", "component": "Grid", "props": {"cols": {"base": 1, "lg": 2}}, "children": ["plan-1", "plan-2"]},
                {
                    "id": "plan-1",
                    "component": "Card",
                    "props": {"title": "Cơ bản", "description": "Phù hợp cá nhân và cặp đôi", "variant": "default"},
                    "children": ["p1-price", "p1-f1", "p1-f2", "p1-cta"],
                },
                {"id": "p1-price", "component": "Text", "props": {"text": "2.500.000đ"}},
                {"id": "p1-f1", "component": "Text", "props": {"text": "✓ 1 concept"}},
                {"id": "p1-f2", "component": "Text", "props": {"text": "✓ 2 giờ chụp"}},
                {"id": "p1-cta", "component": "Button", "props": {"label": "Đặt lịch", "variant": "outline"}},
                {
                    "id": "plan-2",
                    "component": "Card",
                    "props": {"title": "Tiêu chuẩn", "description": "Phù hợp gia đình và nhóm nhỏ", "variant": "elevated"},
                    "children": ["p2-price", "p2-f1", "p2-f2", "p2-cta"],
                },
                {"id": "p2-price", "component": "Text", "props": {"text": "4.500.000đ"}},
                {"id": "p2-f1", "component": "Text", "props": {"text": "✓ 2 concept"}},
                {"id": "p2-f2", "component": "Text", "props": {"text": "✓ 4 giờ chụp"}},
                {"id": "p2-cta", "component": "Button", "props": {"label": "Đặt lịch", "variant": "primary"}},
            ],
        },
    }
    assert assess_design_quality(symmetric, "Tạo bảng giá") == []


