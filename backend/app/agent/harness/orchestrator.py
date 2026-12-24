import asyncio
import json
import logging
import os
import time
from typing import AsyncGenerator, Any, Dict, Optional

from ..generators.a2ui_generator import A2UIGenerator
from ..generators.live_assembly import chunk_create_surface, section_label
from ..model_adapters.registry import get_adapter

_DEFAULT_BLOCK_DELAY_SECONDS = 0.35
logger = logging.getLogger(__name__)


def _sse_event(event_type: str, payload: Any) -> str:
    return f"data: {json.dumps({'type': event_type, 'payload': payload}, ensure_ascii=False)}\n\n"


def _done() -> str:
    return "data: [DONE]\n\n"


class AgentOrchestrator:
    """Routes conversational turns separately from UI generation and updates."""

    @classmethod
    async def process_chat_stream(
            cls,
            prompt: str,
            current_surface_id: Optional[str] = None,
            current_surface_summary: Optional[Dict[str, Any]] = None,
    ) -> AsyncGenerator[str, None]:
            started_at = time.perf_counter()
            first_a2ui_ms: Optional[float] = None
            adapter = get_adapter()
            provider_names = {
                "openrouter": "OpenRouter",
                "gemini": "Gemini",
                "openai": "OpenAI",
                "deterministic": "Deterministic (offline)",
            }
            provider_name = provider_names.get(adapter.name, adapter.name)
            yield _sse_event("console", {
                "level": "info",
                "message": f"Bắt đầu xử lý bằng {provider_name}",
                "provider": adapter.name,
                "model": getattr(adapter, "model", None),
            })
            context = current_surface_summary or {}
            if current_surface_id:
                context = {**context, "surfaceId": current_surface_id}
            yield _sse_event("console", {
                "level": "info",
                "message": "Agent đang đọc toàn bộ yêu cầu và canvas context",
            })
            yield _sse_event("text", f'Tôi đã tiếp nhận yêu cầu: "{prompt}". Đang để agent chọn cách xử lý phù hợp... ')
            yield _sse_event("steps", [
                "Đọc toàn bộ yêu cầu và context hiện tại",
                "Agent tự chọn create, edit, theme hoặc trả lời",
                "Kiểm tra envelope A2UI và áp dụng an toàn",
            ])

            streamed_surface = False
            try:
                progress_queue: asyncio.Queue[Dict[str, Any]] = asyncio.Queue()

                async def report_progress(event: Dict[str, Any]) -> None:
                    await progress_queue.put(event)

                task = asyncio.create_task(A2UIGenerator.handle(
                    prompt=prompt,
                    current_surface_id=current_surface_id,
                    current_surface_summary=context,
                    adapter=adapter,
                    progress_callback=report_progress,
                ))
                while not task.done():
                    try:
                        event = await asyncio.wait_for(progress_queue.get(), timeout=0.05)
                    except asyncio.TimeoutError:
                        continue
                    if event["type"] == "a2ui" and first_a2ui_ms is None:
                        first_a2ui_ms = (time.perf_counter() - started_at) * 1000
                        streamed_surface = "createSurface" in event.get("payload", {})
                        yield _sse_event("metrics", {"first_a2ui_ms": round(first_a2ui_ms, 1), "provider": adapter.name})
                    yield _sse_event(event["type"], event["payload"])

                result = await task
                while not progress_queue.empty():
                    event = progress_queue.get_nowait()
                    if event["type"] == "a2ui" and first_a2ui_ms is None:
                        first_a2ui_ms = (time.perf_counter() - started_at) * 1000
                        streamed_surface = "createSurface" in event.get("payload", {})
                        yield _sse_event("metrics", {"first_a2ui_ms": round(first_a2ui_ms, 1), "provider": adapter.name})
                    yield _sse_event(event["type"], event["payload"])
            except Exception as exc:
                logger.exception("Agent stream failed")
                yield _sse_event("console", {
                    "level": "error",
                    "message": f"Backend xử lý lỗi ({type(exc).__name__}). Xem log backend.",
                })
                yield _sse_event("text", "Agent gặp lỗi phía backend; xem console backend để biết chi tiết.")
                yield _done()
                return

            if result.research:
                research_status = result.research.get("status", "unknown")
                if research_status in {"failed", "partial", "required_but_missing", "skipped"}:
                    message = (
                        "Không tra cứu được Astryx; tiếp tục theo catalog BuildUI."
                        if research_status == "required_but_missing"
                        else f"Astryx research {research_status}; tiếp tục theo fallback có giới hạn."
                    )
                    yield _sse_event("console", {
                        "level": "warning",
                        "message": message,
                        "data": result.research,
                    })
                elif research_status == "success":
                    yield _sse_event("console", {
                        "level": "info",
                        "message": "Agent đã tra cứu Astryx cho yêu cầu này.",
                        "data": result.research,
                    })
                elif research_status == "not_required":
                    yield _sse_event("console", {
                        "level": "info",
                        "message": "Yêu cầu này không cần tra cứu Astryx.",
                        "data": result.research,
                    })

            if result.fallback_reason:
                if result.provider != adapter.name:
                    yield _sse_event("console", {
                        "level": "warning",
                        "message": f"Provider gặp lỗi; đã chuyển sang {result.provider}.",
                        "data": result.fallback_reason,
                    })
                else:
                    yield _sse_event("console", {
                        "level": "error",
                        "message": "Model trả về dữ liệu chưa hợp lệ; đã giữ nguyên canvas.",
                        "data": result.fallback_reason,
                    })
            else:
                yield _sse_event("console", {
                    "level": "success" if result.ok else "error",
                    "message": f"Đã nhận kết quả từ {result.provider}.",
                })
            if result.a2ui is not None:
                validation_status = "invalid" if not result.ok else "valid"
                if result.validation_findings:
                    validation_status = "rendered_with_findings"
                if result.normalizations:
                    validation_status = "normalized" if validation_status == "valid" else validation_status
                yield _sse_event("validation", {
                    "status": validation_status,
                    "findings": result.validation_findings or [],
                    "normalizations": result.normalizations or [],
                })
            if result.normalizations:
                yield _sse_event("console", {
                    "level": "info",
                    "message": "Đã normalize một số trường hợp an toàn trước khi render.",
                    "data": result.normalizations,
                })
            if result.validation_findings:
                yield _sse_event("console", {
                    "level": "warning",
                    "message": "Surface đã render nhưng còn một số finding về thiết kế/layout.",
                    "data": result.validation_findings,
                })
            if result.quality_warnings:
                yield _sse_event("console", {
                    "level": "warning",
                    "message": "Model vẫn còn thiếu một số tiêu chí bố cục sau các lần tự sửa.",
                    "data": result.quality_warnings,
                })
            if result.usage or result.usage_breakdown:
                yield _sse_event("metrics", {
                    "provider": result.provider,
                    "usage": result.usage,
                    "usage_breakdown": result.usage_breakdown,
                })
            elif result.a2ui is not None or result.text:
                estimate = len(json.dumps(result.a2ui or result.text, ensure_ascii=False)) // 4
                yield _sse_event("metrics", {
                    "provider": result.provider,
                    "estimated_tokens": estimate,
                })

            response_data = result.text if result.text is not None else result.a2ui
            if response_data is not None:
                yield _sse_event("console", {
                    "level": "info",
                    "message": (
                        "Phản hồi từ model"
                        if result.provider in {"openrouter", "gemini", "openai"}
                        else "Kết quả xử lý"
                    ),
                    "data": response_data,
                })

            if result.text:
                yield _sse_event("text", result.text)

            if result.a2ui is not None:
                operation = next((key for key in ("createSurface", "updateComponents", "updateDataModel") if key in result.a2ui), "a2ui")
                yield _sse_event("console", {"level": "info", "message": f"Agent đã chọn operation: {operation}"})
                if first_a2ui_ms is None:
                    first_a2ui_ms = (time.perf_counter() - started_at) * 1000
                    yield _sse_event("metrics", {"first_a2ui_ms": round(first_a2ui_ms, 1), "provider": result.provider})
                blocks = chunk_create_surface(result.a2ui)
                if streamed_surface:
                    yield _sse_event("a2ui", result.a2ui)
                elif len(blocks) > 1:
                    yield _sse_event("console", {
                        "level": "info",
                        "message": f"Live Assembly: khởi tạo khung sườn ({len(blocks) - 1} khối section)",
                    })
                    yield _sse_event("a2ui", blocks[0])
                    total = len(blocks) - 1
                    for index, block in enumerate(blocks[1:], start=1):
                        delay = float(os.getenv("LIVE_ASSEMBLY_BLOCK_DELAY", str(_DEFAULT_BLOCK_DELAY_SECONDS)))
                        if delay > 0:
                            await asyncio.sleep(delay)
                        first_id = str(block["updateComponents"]["components"][0]["id"])
                        yield _sse_event("console", {
                            "level": "info",
                            "message": f"Lắp ráp khối {index}/{total}: {section_label(first_id)}",
                        })
                        yield _sse_event("a2ui", block)
                else:
                    yield _sse_event("a2ui", result.a2ui)
            elif not result.text:
                yield _sse_event("text", "Không thể áp dụng thay đổi lần này. Hãy thử mô tả cụ thể hơn.")

            yield _done()

