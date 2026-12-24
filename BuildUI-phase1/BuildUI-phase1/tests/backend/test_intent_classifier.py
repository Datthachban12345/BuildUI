"""Tests for the single-turn agent contract.

Semantic routing is performed by the model. The host only validates and safely
applies the operation envelope returned by that model.
"""
import asyncio
from typing import Any, Dict, Optional

from backend.app.agent.generators.a2ui_generator import A2UIGenerator
from backend.app.agent.model_adapters.base import LLMResult, ModelAdapter
from backend.app.agent.validators.a2ui_validator import A2UIValidator


class FakeAgent(ModelAdapter):
    name = "fake-agent"

    def __init__(self, response: LLMResult):
        self.response = response
        self.calls = []

    async def available(self) -> bool:
        return True

    async def handle(
        self,
        prompt: str,
        trimmed_context: Optional[Dict[str, Any]] = None,
        progress_callback=None,
    ) -> LLMResult:
        self.calls.append((prompt, trimmed_context))
        return self.response


def surface_message():
    return {
        "version": "1.0",
        "createSurface": {
            "surfaceId": "page-main",
            "catalogId": "astryx-web-v1",
            "title": "Tech store",
            "components": [
                {"id": "root", "component": "Container", "children": ["hero"]},
                {"id": "hero", "component": "Container", "children": ["title"]},
                {"id": "title", "component": "Heading", "props": {"level": 1, "text": "Công nghệ"}},
            ],
        },
    }


def test_single_turn_preserves_full_prompt_and_applies_model_create_surface():
    adapter = FakeAgent(LLMResult(text=None, a2ui=surface_message(), provider="fake-agent"))
    prompt = (
        "Tạo website bán đồ công nghệ hiện đại gồm laptop, điện thoại, tai nghe, "
        "phụ kiện, giỏ hàng và responsive."
    )

    result = asyncio.run(A2UIGenerator.handle(prompt, adapter=adapter))

    assert result.ok
    assert result.a2ui is not None
    assert result.a2ui["createSurface"]["surfaceId"] == "page-main"
    assert result.a2ui["createSurface"]["components"][-1]["props"]["text"] == "Công nghệ"
    assert len(adapter.calls) == 1
    assert adapter.calls[0][0] == prompt
    assert A2UIValidator.validate_message(result.a2ui) == (True, None)


def test_single_turn_applies_model_edit_only_with_existing_surface():
    delta = {
        "version": "1.0",
        "updateComponents": {
            "surfaceId": "page-main",
            "components": [{
                "id": "title",
                "component": "Heading",
                "props": {"level": 1, "text": "Công nghệ cho mọi hành trình"},
            }],
        },
    }
    adapter = FakeAgent(LLMResult(text=None, a2ui=delta, provider="fake-agent"))

    result = asyncio.run(A2UIGenerator.handle(
        "Đổi tiêu đề hiện tại",
        current_surface_id="page-main",
        current_surface_summary={"component_ids": ["root", "title"]},
        adapter=adapter,
    ))

    assert result.ok
    assert result.a2ui == delta
    assert len(adapter.calls) == 1


def test_single_turn_rejects_model_delta_without_canvas():
    delta = {
        "version": "1.0",
        "updateDataModel": {
            "surfaceId": "page-main",
            "path": "/theme",
            "value": {"mode": "dark"},
        },
    }
    adapter = FakeAgent(LLMResult(text=None, a2ui=delta, provider="fake-agent"))

    result = asyncio.run(A2UIGenerator.handle("Đổi theme", adapter=adapter))

    assert result.ok
    assert result.a2ui is None
    assert "tạo hoặc mở" in (result.text or "")


def test_single_turn_keeps_canvas_safe_when_model_returns_invalid_json_result():
    adapter = FakeAgent(LLMResult(
        text=None,
        a2ui={"version": "1.0", "createSurface": {"surfaceId": "page-main", "components": []}},
        provider="fake-agent",
    ))

    result = asyncio.run(A2UIGenerator.handle("Tạo trang", adapter=adapter))

    assert not result.ok
    assert result.a2ui is None
    assert "Canvas được giữ nguyên" in (result.text or "")
    assert "sau các lần tự sửa" in (result.text or "")
