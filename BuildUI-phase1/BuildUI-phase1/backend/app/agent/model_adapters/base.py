"""
Model adapter boundary.

A provider adapter turns a UI task (generate / edit / theme / inquiry)
into either an A2UI v1.0 message (or plain text for inquiries). The
orchestrator talks to this boundary only. Compatible providers reuse the
shared chat-completions adapter; provider selection stays in the registry.
"""
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any, Awaitable, Callable, Dict, List, Optional


ProgressCallback = Callable[[Dict[str, Any]], Awaitable[None]]


@dataclass
class LLMResult:
    """Result of one provider turn.

    text-only responses (chat_inquiry) carry `text` and `a2ui=None`;
    UI-producing responses carry a validated `a2ui` message (plus an
    optional short user-facing `text` note).
    """
    text: Optional[str]
    a2ui: Optional[Dict[str, Any]]
    provider: str
    ok: bool = True
    error: Optional[str] = None
    fallback_reason: Optional[str] = None
    quality_warnings: Optional[List[str]] = None
    validation_findings: Optional[List[Dict[str, Any]]] = None
    normalizations: Optional[List[Dict[str, Any]]] = None
    usage: Optional[Dict[str, Any]] = None
    research: Optional[Dict[str, Any]] = None
    validated: bool = False
    usage_breakdown: Optional[Dict[str, Any]] = None


class ModelAdapter(ABC):
    """Common contract for all provider adapters."""

    name: str = "base"

    @abstractmethod
    async def available(self) -> bool:
        """Whether this adapter can serve requests in the current environment."""

    @abstractmethod
    async def handle(
        self,
        prompt: str,
        trimmed_context: Optional[Dict[str, Any]] = None,
        progress_callback: Optional[ProgressCallback] = None,
    ) -> LLMResult:
        """Let the provider choose the response operation from the whole request."""


def make_trimmed_context(
    surface_id: Optional[str],
    surface_summary: Optional[Dict[str, Any]],
) -> Optional[Dict[str, Any]]:
    """Context Trimmer: preserve ids, shallow props, and parent-child links.

    Only the ids and shallow props of the relevant nodes travel to the LLM -
    never the full DOM/HTML tree. Child links let edits insert nodes without
    rebuilding the existing surface.
    """
    if not surface_summary:
        return {
            "surface_id": surface_id,
            "component_ids": [],
            "component_props": {},
        }

    component_ids: List[str] = list(surface_summary.get("component_ids", []))
    # Component-level props if the client provided them (it currently does not,
    # so the map stays empty rather than inventing state).
    component_props: Dict[str, Any] = dict(surface_summary.get("component_props", {}))

    context = {
        "surface_id": surface_id or surface_summary.get("surfaceId"),
        "title": surface_summary.get("title"),
        "component_count": surface_summary.get("component_count", len(component_ids)),
        "component_ids": component_ids,
        "component_props": component_props,
    }
    styles = surface_summary.get("styles")
    if isinstance(styles, str) and styles:
        context["styles"] = styles
    visual_quality = surface_summary.get("visual_quality")
    if isinstance(visual_quality, dict):
        categories = visual_quality.get("categories")
        if isinstance(categories, list):
            context["visual_quality"] = {
                "overall": visual_quality.get("overall"),
                "viewport": visual_quality.get("viewport"),
                "categories": [
                    {
                        "name": category.get("name"),
                        "score": category.get("score"),
                        "finding": category.get("finding"),
                    }
                    for category in categories
                    if isinstance(category, dict)
                ],
            }
    return context
