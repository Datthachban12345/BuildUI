from typing import Any, Dict, Optional

from ..model_adapters.base import LLMResult, ModelAdapter, ProgressCallback, make_trimmed_context
from ..model_adapters.registry import get_adapter
from ..validators.a2ui_validator import A2UIValidator
from ..sanitizers import sanitize_message
from .polish import polish_create_surface


class A2UIGenerator:
    """Compatibility facade over provider adapters and deterministic fixtures."""

    @classmethod
    async def handle(
        cls,
        prompt: str,
        current_surface_id: Optional[str] = None,
        current_surface_summary: Optional[Dict[str, Any]] = None,
        adapter: Optional[ModelAdapter] = None,
        progress_callback: Optional[ProgressCallback] = None,
    ) -> LLMResult:
        context = make_trimmed_context(current_surface_id, current_surface_summary)
        adapter = adapter or get_adapter()
        if progress_callback is None:
            result = await adapter.handle(prompt, context)
        else:
            result = await adapter.handle(prompt, context, progress_callback)

        # A delta can only be applied to an existing canvas. The agent may
        # choose a text clarification instead when no canvas is available.
        if result.ok and result.a2ui is not None and (
            "updateComponents" in result.a2ui or "updateDataModel" in result.a2ui
        ) and not current_surface_id:
            result = LLMResult(
                text="Để chỉnh sửa hoặc đổi dữ liệu giao diện, trước tiên hãy tạo hoặc mở một website trong canvas.",
                a2ui=None,
                provider=result.provider,
                ok=True,
                research=result.research,
            )

        # --- Sanitize + Validate LLM output ---
        if result.ok and result.a2ui is not None and not result.validated:
            if isinstance(result.a2ui, dict) and "createSurface" in result.a2ui:
                # Design-system polish: fill missing Apple spacing/type tokens
                # on unstyled nodes only; already-styled surfaces pass through
                # untouched.
                result.a2ui = polish_create_surface(result.a2ui)
            result.a2ui = sanitize_message(result.a2ui)
            valid, error = A2UIValidator.validate_message(result.a2ui)
            if not valid:
                result.ok = False
                result.error = f"A2UI validation failed: {error}"
            else:
                result.validated = True
        if result.ok:
            return result

        return LLMResult(
            text="Model chưa tạo được phản hồi A2UI hợp lệ sau các lần tự sửa. Canvas được giữ nguyên; hãy thử lại hoặc điều chỉnh yêu cầu.",
            a2ui=None,
            provider=result.provider,
            ok=False,
            error=result.error or "Provider returned an unusable result",
            fallback_reason=result.error or "Provider returned an unusable result",
            research=result.research,
        )

    @classmethod
    async def generate_from_llm(cls, prompt: str) -> Optional[Dict[str, Any]]:
        result = await cls.handle(prompt)
        return result.a2ui if result.ok else None
