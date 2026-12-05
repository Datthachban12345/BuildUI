from typing import Any, Dict, Optional

from .base import LLMResult, ModelAdapter, ProgressCallback


class DeterministicAdapter(ModelAdapter):
    """Offline deterministic provider used when OpenRouter is absent/fails."""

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
        )

