from typing import Any, Dict, Optional

from .base import LLMResult, ModelAdapter, ProgressCallback


class DeterministicAdapter(ModelAdapter):
    """Offline adapter used when no remote provider is selected or configured."""

    name = "deterministic"

    async def available(self) -> bool:
        return True

    async def handle(
        self,
        prompt: str,
        trimmed_context: Optional[Dict[str, Any]] = None,
        progress_callback: Optional[ProgressCallback] = None,
    ) -> LLMResult:
        return LLMResult(
            text="Provider model chưa khả dụng ở chế độ offline; không tự đoán loại giao diện để tránh tạo sai yêu cầu.",
            a2ui=None,
            provider=self.name,
            ok=True,
            error="Offline mode does not make semantic UI decisions",
            research={
                "status": "skipped",
                "required": None,
                "attempted": False,
                "successful_calls": 0,
                "failed_calls": 0,
                "fallback_used": True,
                "reason": "Offline mode cannot make tool calls.",
                "calls": [],
            },
        )

