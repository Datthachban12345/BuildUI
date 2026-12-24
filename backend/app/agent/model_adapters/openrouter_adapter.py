import os
import json
import asyncio
import httpx
import re
import time
import logging
from typing import Any, Dict, List, Optional

from .base import LLMResult, ModelAdapter, ProgressCallback
from ..prompts.apple_designer import AppleDesignerPrompt
from ..sanitizers import normalize_component_class_name, sanitize_message
from ..validators.a2ui_validator import ASTRYX_ALLOWED_COMPONENTS, A2UIValidator, ValidationIssue
from ..validators.a2ui_report import validate_and_report
from ..generators.polish import polish_create_surface
from ..research.astryx_cli import AstryxCLIProvider, get_astryx_cli_provider
from ..research.openverse_images import (
    OpenverseImageSearchProvider,
    hydrate_missing_image_sources,
)
from ..research.decision import (
    REQUEST_DECISION_ARGUMENT_SCHEMA,
    REQUEST_DECISION_GUIDANCE,
    normalize_request_decision_arguments,
)
# Happy path executes once; on validation/parse error, run bounded self-repair retries.
_MAX_ATTEMPTS = 3
_MAX_TOOL_ROUNDS = 3
_MAX_TOOL_CALLS = 5
_MAX_RESEARCH_CONTEXT_CHARS = 24_000
_ACTION_KEYS = ("createSurface", "updateComponents", "updateDataModel")
_OUT_OF_SCOPE_RESPONSE = (
    "Tôi chỉ hỗ trợ thiết kế, chỉnh sửa và tư vấn giao diện website trên canvas BuildUI. "
    "Nếu bạn cần hỗ trợ về giao diện website, hãy mô tả yêu cầu nhé."
)
_SCOPE_REFUSAL_PREFIX = (
    "Tôi chỉ hỗ trợ thiết kế, chỉnh sửa và tư vấn giao diện website trên canvas BuildUI"
)

logger = logging.getLogger("buildui.agent.usage")

_COMPONENT_ALIASES = {
    "div": "Container",
    "section": "Container",
    "main": "Container",
    "header": "Container",
    "footer": "Container",
    "nav": "Container",
    "article": "Container",
    "aside": "Container",
    "form": "Container",
    "h1": "Heading",
    "h2": "Heading",
    "h3": "Heading",
    "h4": "Heading",
    "h5": "Heading",
    "h6": "Heading",
    "title": "Heading",
    "p": "Text",
    "span": "Text",
    "paragraph": "Text",
    "label": "Text",
    "img": "Image",
    "picture": "Image",
    "photo": "Image",
    "productcard": "Card",
    "featurecard": "Card",
    "pricingcard": "Card",
    "testimonialcard": "Card",
    "productgrid": "Grid",
    "buttongroup": "Row",
    "cta": "Button",
    "searchinput": "Input",
    "textfield": "Input",
    "barchart": "Chart",
    "donutchart": "Chart",
    "progressbar": "Progress",
    "useravatar": "Avatar",
}


def _resolve_component_type(component: Any, props: Dict[str, Any]) -> Optional[str]:
    if not isinstance(component, str):
        if any(key in props for key in ("src", "image", "imageUrl", "url")):
            return "Image"
        if "placeholder" in props:
            return "Input"
        if "title" in props or "name" in props:
            return "Card"
        if "level" in props and ("text" in props or "content" in props):
            return "Heading"
        if "text" in props or "content" in props:
            return "Text"
        if "children" in props:
            return "Container"
        return None
    if component in ASTRYX_ALLOWED_COMPONENTS:
        return component

    normalized = "".join(character for character in component.lower() if character.isalnum())
    alias = _COMPONENT_ALIASES.get(normalized)
    if alias:
        return alias

    for allowed in ASTRYX_ALLOWED_COMPONENTS:
        if allowed.lower() == normalized:
            return allowed

    if any(word in normalized for word in ("image", "photo", "picture", "media")):
        return "Image"
    if any(word in normalized for word in ("product", "feature", "pricing", "testimonial")):
        return "Card"
    if any(word in normalized for word in ("heading", "title", "headline")):
        return "Heading"
    if any(word in normalized for word in ("text", "paragraph", "caption", "description")):
        return "Text"
    if any(word in normalized for word in ("button", "cta", "link")):
        return "Button"
    if any(word in normalized for word in ("grid", "list")):
        return "Grid"
    if "chart" in normalized:
        return "Chart"
    if "progress" in normalized:
        return "Progress"
    if "avatar" in normalized or "member" in normalized:
        return "Avatar"
    if any(word in normalized for word in ("container", "layout", "section", "wrapper")):
        return "Container"

    if any(key in props for key in ("src", "image", "imageUrl")):
        return "Image"
    if "placeholder" in props:
        return "Input"
    if "title" in props or "name" in props:
        return "Card"
    if "text" in props or "content" in props:
        return "Text"
    return None


def _has_visible_content(message: Dict[str, Any]) -> bool:
    """True when a createSurface has at least one leaf node below root."""
    surface = message.get("createSurface")
    if not isinstance(surface, dict) or not isinstance(surface.get("components"), list):
        return False
    by_id = {c.get("id"): c for c in surface["components"]
             if isinstance(c, dict) and isinstance(c.get("id"), str)}
    leaves = {
        "Heading", "Text", "Button", "Card", "Badge", "Input",
        "DataTable", "MetricsCard", "Image", "Chart", "Progress", "Avatar",
    }
    pending, visited = ["root"], set()
    while pending:
        node_id = pending.pop()
        if node_id in visited:
            continue
        visited.add(node_id)
        node = by_id.get(node_id)
        if not node:
            continue
        if node.get("component") in leaves:
            return True
        for child in node.get("children") or []:
            if isinstance(child, str):
                pending.append(child)
    return False


def _is_a2ui_envelope(obj: Any) -> bool:
    if not isinstance(obj, dict) or obj.get("version") != "1.0":
        return False
    present = [k for k in _ACTION_KEYS if k in obj]
    return len(present) == 1


def _merge_tool_call_delta(
    calls: Dict[int, Dict[str, Any]],
    delta_calls: Any,
) -> None:
    if not isinstance(delta_calls, list):
        return
    for item in delta_calls:
        if not isinstance(item, dict):
            continue
        index = item.get("index")
        if not isinstance(index, int):
            continue
        call = calls.setdefault(index, {"id": "", "name": "", "arguments": ""})
        if isinstance(item.get("id"), str):
            call["id"] = item["id"]
        function = item.get("function")
        if not isinstance(function, dict):
            continue
        if isinstance(function.get("name"), str):
            call["name"] += function["name"]
        if isinstance(function.get("arguments"), str):
            call["arguments"] += function["arguments"]


def _empty_usage_totals() -> Dict[str, int]:
    return {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}


def _merge_usage(total: Dict[str, int], usage: Optional[Dict[str, Any]]) -> None:
    if not usage:
        return
    for key in ("prompt_tokens", "completion_tokens", "total_tokens"):
        value = usage.get(key)
        if isinstance(value, int):
            total[key] = total.get(key, 0) + value


def _usage_event(
    *,
    provider: str,
    model: str,
    phase: str,
    attempt: int,
    tool_round: int,
    usage: Optional[Dict[str, Any]],
    research_context_chars: int,
    status: int,
    error: Optional[str] = None,
) -> Dict[str, Any]:
    """One request-level usage record. Contains counts only, never content."""
    return {
        "provider": provider,
        "model": model,
        "phase": phase,
        "attempt": attempt,
        "tool_round": tool_round,
        "status": status,
        "prompt_tokens": (usage or {}).get("prompt_tokens"),
        "completion_tokens": (usage or {}).get("completion_tokens"),
        "total_tokens": (usage or {}).get("total_tokens"),
        "usage_reported": bool(usage),
        "research_context_chars": research_context_chars,
        "error": error,
    }


def _log_usage_event(event: Dict[str, Any]) -> None:
    logger.info(
        "usage phase=%s attempt=%s tool_round=%s status=%s input=%s output=%s total=%s "
        "research_chars=%s reported=%s error=%s",
        event.get("phase"),
        event.get("attempt"),
        event.get("tool_round"),
        event.get("status"),
        event.get("prompt_tokens"),
        event.get("completion_tokens"),
        event.get("total_tokens"),
        event.get("research_context_chars"),
        event.get("usage_reported"),
        (event.get("error") or "-")[:120],
    )


def _usage_summary(
    events: List[Dict[str, Any]],
    total_usage: Dict[str, int],
    research_calls: List[Dict[str, Any]],
    research_context_chars: int,
) -> Dict[str, Any]:
    """Aggregate usage by phase so one turn can be explained at a glance."""
    by_phase: Dict[str, Dict[str, int]] = {}
    for event in events:
        phase = str(event.get("phase") or "unknown")
        bucket = by_phase.setdefault(
            phase,
            {"requests": 0, "prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0, "unreported": 0},
        )
        bucket["requests"] += 1
        for key in ("prompt_tokens", "completion_tokens", "total_tokens"):
            value = event.get(key)
            if isinstance(value, int):
                bucket[key] += value
        if not event.get("usage_reported"):
            bucket["unreported"] += 1
    research_chars = sum(
        call.get("context_chars", 0) for call in research_calls
        if isinstance(call.get("context_chars"), int)
    )
    return {
        "requests": len(events),
        "prompt_tokens": total_usage.get("prompt_tokens", 0),
        "completion_tokens": total_usage.get("completion_tokens", 0),
        "total_tokens": total_usage.get("total_tokens", 0),
        "by_phase": by_phase,
        "events": events,
        "research": {
            "calls": len(research_calls),
            "context_chars": research_chars,
            "total_research_context_chars": research_context_chars,
        },
    }


def _log_usage_summary(summary: Dict[str, Any]) -> None:
    for phase, bucket in sorted(summary.get("by_phase", {}).items()):
        logger.info(
            "usage_summary phase=%s requests=%s input=%s output=%s total=%s unreported=%s",
            phase,
            bucket.get("requests"),
            bucket.get("prompt_tokens"),
            bucket.get("completion_tokens"),
            bucket.get("total_tokens"),
            bucket.get("unreported"),
        )
    research = summary.get("research", {})
    logger.info(
        "usage_summary total requests=%s input=%s output=%s total=%s research_calls=%s research_chars=%s",
        summary.get("requests"),
        summary.get("prompt_tokens"),
        summary.get("completion_tokens"),
        summary.get("total_tokens"),
        research.get("calls"),
        research.get("context_chars"),
    )


def _research_summary(
    required: Optional[bool],
    calls: List[Dict[str, Any]],
    *,
    required_but_missing: bool = False,
    reason: Optional[str] = None,
) -> Dict[str, Any]:
    successes = sum(1 for call in calls if call.get("status") == "success")
    partials = sum(1 for call in calls if call.get("status") == "partial")
    failures = len(calls) - successes - partials
    has_research_data = successes > 0 or partials > 0
    if (required_but_missing and partials == 0) or (required is True and not has_research_data):
        status = "required_but_missing"
    elif required is False and not calls:
        status = "not_required"
    elif partials or (successes and failures):
        status = "partial"
    elif successes:
        status = "success"
    elif required is None:
        status = "skipped"
    else:
        status = "failed"
    return {
        "status": status,
        "required": required,
        "attempted": bool(calls),
        "successful_calls": successes,
        "partial_calls": partials,
        "failed_calls": failures,
        "fallback_used": status in {"partial", "failed", "required_but_missing", "skipped"},
        "reason": reason,
        "calls": calls,
    }


def _request_decision_tool() -> Dict[str, Any]:
    return {
        "type": "function",
        "function": {
            "name": "buildui_request_decision",
            "description": REQUEST_DECISION_GUIDANCE,
            "parameters": REQUEST_DECISION_ARGUMENT_SCHEMA,
        },
    }


def _has_research_data(calls: List[Dict[str, Any]]) -> bool:
    return any(call.get("status") in {"success", "partial"} for call in calls)


def _normalize_create_surface(message: Dict[str, Any]) -> Dict[str, Any]:
    """Flatten nested model components into A2UI nodes and ID references.

    Recognized components without IDs receive deterministic IDs so their
    visible content is not silently discarded during normalization.
    """
    surface = message.get("createSurface")
    if not isinstance(surface, dict) or not isinstance(surface.get("components"), list):
        return message

    reserved_ids: set[str] = set()
    scanned_objects: set[int] = set()

    def reserve_existing_ids(component: Any) -> None:
        if not isinstance(component, dict) or id(component) in scanned_objects:
            return
        scanned_objects.add(id(component))
        node_id = component.get("id")
        if isinstance(node_id, str) and node_id:
            reserved_ids.add(node_id)
        raw_children = component.get("children")
        if not isinstance(raw_children, list):
            props = component.get("props")
            raw_children = props.get("children") if isinstance(props, dict) else None
        if isinstance(raw_children, list):
            for child in raw_children:
                reserve_existing_ids(child)

    for component in surface["components"]:
        reserve_existing_ids(component)

    nodes: "Dict[str, Any]" = {}
    order: List[str] = []
    valid_ids: set[str] = set()
    generated_ids_by_object: Dict[int, str] = {}
    generated_ids: set[str] = set()

    def generated_id(parent_id: Optional[str], node_type: str, index: int) -> str:
        type_slug = re.sub(r"[^a-z0-9]+", "-", node_type.lower()).strip("-")
        base = f"{parent_id or 'node'}-{type_slug}-{index + 1}"
        candidate = base
        suffix = 2
        while candidate in reserved_ids or candidate in generated_ids:
            candidate = f"{base}-{suffix}"
            suffix += 1
        generated_ids.add(candidate)
        return candidate

    def walk(component: Any, parent_id: Optional[str] = None, sibling_index: int = 0) -> None:
        if not isinstance(component, dict):
            return
        node_id = component.get("id")
        raw_props = component.get("props")
        props = dict(raw_props) if isinstance(raw_props, dict) else {}
        # Free-form providers often emit schema fields beside `props`. Fold
        # those fields into the canonical props object before resolving the
        # catalog component, so placeholders become Inputs and Heading.level
        # remains visible to downstream validators.
        for key in (
            "level", "placeholder", "dataPath", "label", "text",
            "title", "description", "variant", "chartType", "labelKey",
            "valueKey", "value", "initials", "name", "action",
            "actionPayload", "size", "tone", "align",
        ):
            if key in component and key not in props:
                props[key] = component[key]
        raw_type = component.get("component") or component.get("type") or component.get("name")
        node_type = _resolve_component_type(raw_type, props)
        if ("placeholder" in component or "dataPath" in component) and node_type == "Text":
            node_type = "Input"
        if node_type is None and node_id == "root":
            node_type = "Container"
        if not isinstance(node_id, str) or not node_id:
            if node_type is not None:
                node_id = generated_ids_by_object.get(id(component))
                if node_id is None:
                    node_id = generated_id(parent_id, node_type, sibling_index)
                    generated_ids_by_object[id(component)] = node_id
        raw_children = component.get("children")
        if not isinstance(raw_children, list):
            raw_children = props.get("children")
            if isinstance(raw_children, str):
                raw_children = [raw_children]
        children = raw_children if isinstance(raw_children, list) else []
        props.pop("children", None)
        broken = (
            not isinstance(node_id, str) or not node_id
            or node_type is None
        )
        if not broken:
            normalized = {**component, "component": node_type, "props": props}
            normalize_component_class_name(normalized)
            props = normalized["props"]
            if isinstance(raw_children, list):
                normalized["children"] = raw_children
            if node_type in ("Heading", "Text"):
                text = props.get("text") or component.get("text") or component.get("content") or component.get("label")
                if text is not None:
                    props["text"] = text
            elif node_type == "Image":
                props.setdefault("src", component.get("src") or component.get("imageUrl") or component.get("url") or component.get("image") or "")
                props.setdefault("alt", component.get("alt") or component.get("title") or "")
            elif node_type == "Card":
                title = (
                    component.get("title") or component.get("name")
                    or component.get("label") or component.get("productName")
                    or props.get("name")
                )
                if title is not None:
                    props.setdefault("title", title)
                props.pop("name", None)
                props.setdefault(
                    "description",
                    component.get("description") or component.get("text")
                    or component.get("content") or props.get("description") or "",
                )
            elif node_type == "Button":
                props.setdefault("label", component.get("label") or component.get("text") or component.get("title") or "Xem thêm")
            if node_id not in nodes:
                nodes[node_id] = normalized
                order.append(node_id)
            valid_ids.add(node_id)
        for child_index, child in enumerate(children):
            walk(
                child,
                parent_id=node_id if isinstance(node_id, str) else parent_id,
                sibling_index=child_index,
            )

    for component_index, component in enumerate(surface["components"]):
        walk(component, sibling_index=component_index)

    # Pass 2: emit the flat list, pruning each node's child refs to valid ids.
    # If an invalid nested node is dropped, promote its valid descendants to
    # the nearest valid ancestor rather than leaving them disconnected.
    def resolve_child(child: Any) -> List[str]:
        if isinstance(child, str):
            return [child] if child in valid_ids else []
        if not isinstance(child, dict):
            return []

        child_id = child.get("id")
        if not isinstance(child_id, str) or not child_id:
            child_id = generated_ids_by_object.get(id(child))
        child_props = child.get("props")
        child_props = child_props if isinstance(child_props, dict) else {}
        child_type = _resolve_component_type(
            child.get("component") or child.get("type") or child.get("name"),
            child_props,
        )
        if (
            isinstance(child_id, str)
            and child_id in valid_ids
            and child_type is not None
        ):
            return [child_id]

        nested = child.get("children")
        if not isinstance(nested, list):
            return []
        return [ref for nested_child in nested for ref in resolve_child(nested_child)]

    components: List[Dict[str, Any]] = []
    for node_id in order:
        original = nodes[node_id]
        raw_children = original.get("children")
        refs: List[str] = []
        if isinstance(raw_children, list):
            for child in raw_children:
                for ref in resolve_child(child):
                    if ref not in refs and ref != node_id:
                        refs.append(ref)
        node = {k: v for k, v in original.items() if k not in ("id", "component", "children")}
        node["id"] = node_id
        node["component"] = original.get("component")
        if refs:
            node["children"] = refs
        components.append(node)

    # Repair a common free-model failure: it emits every node as a root child
    # and leaves all ``children`` arrays empty. Rebuild the intended hierarchy
    # from section prefixes and nested node-id prefixes instead of rendering a
    # visually flat list.
    component_by_id = {component["id"]: component for component in components}
    canonical_sections = ("navbar", "hero", "main-content", "pricing", "footer")
    section_prefixes: Dict[str, tuple] = {
        "navbar": ("navbar-",),
        "hero": ("hero-",),
        "main-content": ("main-content-", "main-"),
        "pricing": ("pricing-",),
        "footer": ("footer-",),
    }
    # Canonical anchors are preferred, but they are not the only legal page
    # sections. Preserve novel Container sections so the model can create a
    # composition that the library did not anticipate.
    canonical_ids = [s for s in canonical_sections if s in component_by_id]
    novel_ids = [component["id"] for component in components
                 if component["id"] not in canonical_ids
                 and component["id"] not in ("root", "page-main")
                 and component.get("component") == "Container"]
    section_ids = canonical_ids + [s for s in novel_ids if s not in canonical_ids]
    for section in novel_ids:
        section_prefixes.setdefault(section, (section + "-",))

    def parent_of(node_id: str) -> Optional[str]:
        """Nested grouping wins: a node id that extends another node id
        (booking-form inputs under the booking card) belongs to that node,
        using the longest match. Numeric suffixes are stripped so
        "feature-1" still groups under a "feature" node.
        """
        candidates = {other for other in component_by_id
                      if other not in ("root", node_id)}
        for suffix_match in list(candidates):
            base = re.sub(r"-\d+$", "", suffix_match)
            if base != suffix_match and node_id.startswith(base + "-"):
                candidates.add(suffix_match)
        best: Optional[str] = None
        for other in candidates:
            if node_id.startswith(other + "-"):
                if best is None or len(other) > len(best):
                    best = other
        if best:
            return best
        for section in section_ids:
            if node_id != section and any(
                node_id.startswith(prefix) for prefix in section_prefixes[section]
            ):
                return section
        return None

    for node in components:
        node_id = node["id"]
        if node_id == "root" or node_id in section_ids:
            continue
        parent = parent_of(node_id)
        if parent in component_by_id:
            siblings = component_by_id[parent].setdefault("children", [])
            if node_id not in siblings:
                siblings.append(node_id)

    # Recover common layout groups that are semantically expressed in ids but
    # not always wired by free models. These are conservative: only add an
    # edge when the group exists and is currently empty/under-specified.
    authored_root_children = list(
        (component_by_id.get("root") or {}).get("children") or []
    )
    group_rules = {
        "-inner": lambda node_id: [candidate for candidate in component_by_id
            if candidate.startswith(node_id.rsplit("-inner", 1)[0] + "-")
            and candidate != node_id and not candidate.endswith("-inner")],
        "-links": lambda node_id: [candidate for candidate in component_by_id
            if candidate.startswith(node_id + "-")],
        "-grid": lambda node_id: {
            "booking-grid": ["booking-form-card", "booking-info-card"],
        }.get(node_id, []),
        "-form-card": lambda node_id: [candidate for candidate in component_by_id
            if candidate.startswith(node_id.rsplit("-form-card", 1)[0] + "-")
            and candidate not in (node_id, node_id.replace("-form-card", "-info-card"))
            and component_by_id[candidate].get("component") == "Input"],
    }
    for node_id, node in component_by_id.items():
        if node_id == "root":
            continue
        existing = list(node.get("children") or [])
        for suffix, candidates_for in group_rules.items():
            if node_id.endswith(suffix):
                inferred = [child for child in candidates_for(node_id)
                            if child in component_by_id and child not in existing]
                if inferred:
                    node["children"] = existing + inferred
                break

    # Drop the model's accidental empty page-main wrapper (it reuses the
    # surface id as a container); its content was re-parented above.
    components = [component for component in components
                  if component["id"] != "page-main" or "page-main" in section_ids]
    component_by_id = {component["id"]: component for component in components}

    top_level_ids = [node_id for node_id in section_ids if node_id in component_by_id]

    def order_page_sections(section_ids: List[str]) -> List[str]:
        ordered = list(dict.fromkeys(section_ids))
        if "navbar" in ordered:
            ordered.remove("navbar")
            ordered.insert(0, "navbar")
        if "footer" in ordered and len(ordered) > 1:
            ordered.remove("footer")
            ordered.append("footer")
        return ordered

    top_level_ids = order_page_sections(top_level_ids)
    if "root" not in nodes:
        root: Dict[str, Any] = {"id": "root", "component": "Container",
                                "props": {"maxWidth": "xl"}}
        if top_level_ids:
            root["children"] = top_level_ids
        components.insert(0, root)
    else:
        authored = [
            node_id for node_id in authored_root_children
            if node_id in component_by_id and node_id != "root"
        ]
        if authored:
            top_level_ids = [node_id for node_id in authored if parent_of(node_id) is None]
        else:
            top_level_ids = [
                node_id for node_id in top_level_ids
                if parent_of(node_id) is None
            ]
        component_by_id["root"]["children"] = order_page_sections(top_level_ids)

    # `children` is the canonical tree edge. If a model also listed every node
    # under root, prefer the more specific nested parent and remove duplicate
    # edges/cycles before schema validation.
    by_id = {component["id"]: component for component in components}
    root_node = by_id["root"]
    parent_by_child: Dict[str, str] = {}
    for parent in components:
        for child_id in parent.get("children") or []:
            if child_id not in by_id or child_id == "root":
                continue
            current_parent = parent_by_child.get(child_id)
            if current_parent is None or (
                current_parent == "root" and parent["id"] != "root"
            ) or (
                current_parent != "root"
                and parent["id"] != "root"
                and len(parent["id"]) > len(current_parent)
            ):
                parent_by_child[child_id] = parent["id"]

    visited: set[str] = set()

    def normalize_branch(parent_id: str) -> None:
        if parent_id in visited:
            return
        visited.add(parent_id)
        node = by_id[parent_id]
        normalized_children: List[str] = []
        for child_id in node.get("children") or []:
            if (
                child_id not in by_id
                or child_id == parent_id
                or child_id in visited
                or parent_by_child.get(child_id) != parent_id
            ):
                continue
            normalized_children.append(child_id)
            normalize_branch(child_id)
        node["children"] = normalized_children

    normalize_branch("root")
    for node in components:
        node_id = node["id"]
        if node_id in visited:
            continue
        root_children = root_node.setdefault("children", [])
        if node_id not in root_children:
            root_children.append(node_id)
        parent_by_child[node_id] = "root"
        normalize_branch(node_id)

    surface_id = surface.get("surfaceId")
    if not isinstance(surface_id, str) or not surface_id:
        surface_id = "page-main"

    normalized_surface = {
        "surfaceId": surface_id,
        "catalogId": surface.get("catalogId") or "astryx-web-v1",
        "title": surface.get("title") or "Generated Page",
        "components": components,
        "dataModel": surface.get("dataModel") or {},
    }
    if "styles" in surface:
        normalized_surface["styles"] = surface["styles"]
    return {**message, "version": message.get("version") or "1.0", "createSurface": normalized_surface}


# Backwards-compatible alias.
def _flatten_nested_create_surface(message: Dict[str, Any]) -> Dict[str, Any]:
    return _normalize_create_surface(message)


DEFAULT_BASE_URL = "https://openrouter.ai/api/v1"
DEFAULT_MODEL = "openrouter/free"
def _configured_timeout(env_name: str = "OPENROUTER_TIMEOUT") -> Optional[float]:
    """Read a provider timeout; blank, `none`, `unlimited` or `0` means no limit.

    The free model pool can take several minutes to finish a completion, so a
    short cap (the old 45s default) makes most requests die mid-stream. The
    default is therefore unlimited; set a number of seconds to re-enable a cap.
    """
    raw = os.getenv(env_name, "").strip()
    if raw.lower() in ("", "none", "unlimited", "0"):
        return None
    return float(raw)


DEFAULT_TIMEOUT: Optional[float] = _configured_timeout()


def _extract_completion_content(payload: Any) -> Optional[str]:
    """Pull the model's text out of a chat-completion payload.

    Some upstream providers return a null `content` and put the answer in
    `reasoning` instead (seen on the free model pool), so fall back to it.
    """
    if not isinstance(payload, dict):
        return None
    choices = payload.get("choices")
    if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
        return None
    message = choices[0].get("message")
    if not isinstance(message, dict):
        return None
    for field in ("content", "reasoning"):
        value = message.get(field)
        if isinstance(value, str) and value.strip():
            return value
    return None


A2UI_SYSTEM_PROMPT = AppleDesignerPrompt.system()


def _strip_code_fences(raw: str) -> str:
    raw = raw.strip()
    if raw.startswith("```"):
        raw = raw.lstrip("`")
        raw = raw[raw.find("\n") + 1 :] if "\n" in raw else raw
        if raw.endswith("```"):
            raw = raw[: -3]
    return raw.strip()


def _extract_complete_component_objects(raw: str) -> List[Dict[str, Any]]:
    """Extract complete top-level component objects from a partial JSON stream."""
    surface_match = re.search(r'"createSurface"\s*:\s*\{', raw)
    if not surface_match:
        return []
    components_match = re.search(r'"components"\s*:\s*\[', raw[surface_match.end():])
    if not components_match:
        return []

    start = surface_match.end() + components_match.end()
    objects: List[Dict[str, Any]] = []
    object_start: Optional[int] = None
    object_depth = 0
    in_string = False
    escaped = False

    for index in range(start, len(raw)):
        char = raw[index]
        if in_string:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_string = False
            continue

        if char == '"':
            in_string = True
        elif char == "{":
            if object_depth == 0:
                object_start = index
            object_depth += 1
        elif char == "}":
            object_depth -= 1
            if object_depth == 0 and object_start is not None:
                try:
                    value = json.loads(raw[object_start:index + 1])
                except json.JSONDecodeError:
                    object_start = None
                    continue
                if isinstance(value, dict):
                    objects.append(value)
                object_start = None
        elif char == "]" and object_depth == 0:
            break
    return objects


def _partial_surface_string(raw: str, field: str, default: str) -> str:
    surface_match = re.search(r'"createSurface"\s*:\s*\{', raw)
    if not surface_match:
        return default
    match = re.search(
        rf'"{re.escape(field)}"\s*:\s*("(?:\\.|[^"\\])*")',
        raw[surface_match.end():],
    )
    if not match:
        return default
    try:
        value = json.loads(match.group(1))
    except json.JSONDecodeError:
        return default
    return value if isinstance(value, str) and value else default


def _partial_create_surface(
    raw: str,
    parsed_components: List[Dict[str, Any]],
) -> Dict[str, Any]:
    known_ids: set[str] = set()
    referenced_ids: set[str] = set()

    def collect(node: Any) -> None:
        if not isinstance(node, dict):
            return
        node_id = node.get("id")
        if isinstance(node_id, str) and node_id:
            known_ids.add(node_id)
        children = node.get("children")
        if isinstance(children, list):
            for child in children:
                if isinstance(child, str):
                    referenced_ids.add(child)
                elif isinstance(child, dict):
                    collect(child)

    for component in parsed_components:
        collect(component)

    placeholders = [
        {"id": node_id, "component": "Container", "props": {}}
        for node_id in sorted(referenced_ids - known_ids)
    ]
    return sanitize_message(_normalize_create_surface({
        "version": "1.0",
        "createSurface": {
            "surfaceId": _partial_surface_string(raw, "surfaceId", "page-main"),
            "catalogId": _partial_surface_string(raw, "catalogId", "astryx-web-v1"),
            "title": _partial_surface_string(raw, "title", "Generating page"),
            "components": parsed_components + placeholders,
            "dataModel": {},
        },
    }))


class OpenRouterAdapter(ModelAdapter):
    """OpenAI-compatible streaming adapter with provider-specific configuration.

    Provider subclasses reuse the same A2UI, Astryx-tool and repair flow while
    changing only endpoint, model, key and timeout settings.
    """

    name = "openrouter"
    provider_label = "OpenRouter"
    api_key_env = "OPENROUTER_API_KEY"
    model_env = "OPENROUTER_MODEL"
    default_model = DEFAULT_MODEL
    base_url_env = "OPENROUTER_BASE_URL"
    default_base_url = DEFAULT_BASE_URL
    timeout_env = "OPENROUTER_TIMEOUT"

    def __init__(
        self,
        astryx_provider: Optional[AstryxCLIProvider] = None,
        image_search_provider: Optional[OpenverseImageSearchProvider] = None,
    ) -> None:
        self.api_key = os.getenv(self.api_key_env)
        self.model = os.getenv(self.model_env, self.default_model)
        self.base_url = os.getenv(self.base_url_env, self.default_base_url).rstrip("/")
        self.timeout = _configured_timeout(self.timeout_env)
        self.astryx_provider = astryx_provider or get_astryx_cli_provider()
        self.image_search_provider = image_search_provider or OpenverseImageSearchProvider()

    async def available(self) -> bool:
        return bool(self.api_key)

    async def handle(
        self,
        prompt: str,
        trimmed_context: Optional[Dict[str, Any]] = None,
        progress_callback: Optional[ProgressCallback] = None,
    ) -> LLMResult:
        if not await self.available():
            return LLMResult(
                text=None,
                a2ui=None,
                provider=self.name,
                ok=False,
                error=f"{self.api_key_env} missing",
                research={
                    "status": "skipped",
                    "required": None,
                    "attempted": False,
                    "successful_calls": 0,
                    "failed_calls": 0,
                    "fallback_used": True,
                    "reason": f"{self.provider_label} is unavailable; no model could choose Astryx research.",
                    "calls": [],
                },
            )

        system_prompt = AppleDesignerPrompt.one_turn_system()
        user_payload = AppleDesignerPrompt.one_turn_user_prompt(
            prompt,
            json.dumps(trimmed_context or {}, ensure_ascii=False),
        )
        history: List[Dict[str, Any]] = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_payload},
        ]
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        if self.name == "openrouter":
            headers.update({
                "HTTP-Referer": "http://localhost:5173",
                "X-Title": "BuildUI Agent Harness",
            })
        last_error = "unknown"
        total_usage: Dict[str, int] = {}
        attempt = 0
        tool_rounds = 0
        request_in_scope: Optional[bool] = None
        research_required: Optional[bool] = None
        research_reason: Optional[str] = None
        research_calls: List[Dict[str, Any]] = []
        research_context_chars = 0
        scope_refusal_retried = False
        required_but_missing = False
        usage_events: List[Dict[str, Any]] = []
        usage_logged = False

        def usage_payload() -> Dict[str, Any]:
            nonlocal usage_logged
            summary = _usage_summary(
                usage_events,
                total_usage,
                research_calls,
                research_context_chars,
            )
            if not usage_logged:
                _log_usage_summary(summary)
                usage_logged = True
            return summary

        while attempt < _MAX_ATTEMPTS:
            decision_required = request_in_scope is None
            body: Dict[str, Any] = {
                "model": self.model,
                "messages": list(history),
                "temperature": 0.4,
                "stream": True,
                "stream_options": {"include_usage": True},
                "tools": [
                    *([_request_decision_tool()] if decision_required else []),
                    *self.astryx_provider.tool_definitions(),
                ],
                "tool_choice": (
                    {
                        "type": "function",
                        "function": {"name": "buildui_request_decision"},
                    }
                    if decision_required
                    else "auto"
                ),
            }
            if research_required is not None and not decision_required:
                body["response_format"] = {"type": "json_object"}
            try:
                streamed_raw = ""
                streamed_reasoning = ""
                streamed_tool_calls: Dict[int, Dict[str, Any]] = {}
                parsed_components: List[Dict[str, Any]] = []
                previous_nodes: Dict[str, Dict[str, Any]] = {}
                progress_started = False
                attempt_usage: Optional[Dict[str, int]] = None
                completion_finish_reason: Optional[str] = None
                async with httpx.AsyncClient(timeout=self.timeout) as client:
                    async with client.stream(
                        "POST",
                        f"{self.base_url}/chat/completions",
                        headers=headers,
                        json=body,
                    ) as res:
                        if res.status_code != 200:
                            response_body = (await res.aread()).decode("utf-8", errors="replace")
                        else:
                            response_body = ""
                            async for line in res.aiter_lines():
                                if not line.startswith("data:"):
                                    if not streamed_raw and line.lstrip().startswith("{"):
                                        try:
                                            non_stream_payload = json.loads(line)
                                        except json.JSONDecodeError:
                                            continue
                                        non_stream_content = _extract_completion_content(non_stream_payload)
                                        if non_stream_content:
                                            streamed_raw = non_stream_content
                                        choices = non_stream_payload.get("choices")
                                        if isinstance(choices, list) and choices and isinstance(choices[0], dict):
                                            finish_reason = choices[0].get("finish_reason")
                                            if isinstance(finish_reason, str):
                                                completion_finish_reason = finish_reason
                                    continue
                                data = line[5:].strip()
                                if data == "[DONE]":
                                    break
                                try:
                                    chunk = json.loads(data)
                                except json.JSONDecodeError:
                                    continue
                                raw_usage = chunk.get("usage")
                                if isinstance(raw_usage, dict):
                                    attempt_usage = {
                                        key: value
                                        for key in ("prompt_tokens", "completion_tokens", "total_tokens")
                                        if isinstance((value := raw_usage.get(key)), int)
                                    }
                                choices = chunk.get("choices")
                                if not isinstance(choices, list) or not choices:
                                    continue
                                choice = choices[0]
                                finish_reason = choice.get("finish_reason") if isinstance(choice, dict) else None
                                if isinstance(finish_reason, str):
                                    completion_finish_reason = finish_reason
                                delta = choice.get("delta") if isinstance(choice, dict) else None
                                if not isinstance(delta, dict) and isinstance(choice, dict):
                                    message = choice.get("message")
                                    content = _extract_completion_content({"choices": [{"message": message}]})
                                    if content:
                                        streamed_raw += content
                                    continue
                                if not isinstance(delta, dict):
                                    continue
                                _merge_tool_call_delta(
                                    streamed_tool_calls,
                                    delta.get("tool_calls"),
                                )
                                content = delta.get("content")
                                if isinstance(content, str) and content:
                                    streamed_raw += content
                                    research_ready = (
                                        research_required is False
                                        or (research_required is True and bool(research_calls))
                                    )
                                    if progress_callback and attempt == 0 and research_ready:
                                        completed = _extract_complete_component_objects(streamed_raw)
                                        if len(completed) > len(parsed_components):
                                            parsed_components = completed
                                            partial = _partial_create_surface(streamed_raw, parsed_components)
                                            partial_components = partial["createSurface"]["components"]
                                            current_nodes = {
                                                component["id"]: component
                                                for component in partial_components
                                            }
                                            if "root" in current_nodes:
                                                if not progress_started:
                                                    await progress_callback({
                                                        "type": "a2ui",
                                                        "payload": partial,
                                                    })
                                                    progress_started = True
                                                else:
                                                    changed = [
                                                        component for node_id, component in current_nodes.items()
                                                        if previous_nodes.get(node_id) != component
                                                    ]
                                                    if changed:
                                                        await progress_callback({
                                                            "type": "a2ui",
                                                            "payload": {
                                                                "version": "1.0",
                                                                "updateComponents": {
                                                                    "surfaceId": partial["createSurface"]["surfaceId"],
                                                                    "components": changed,
                                                                },
                                                            },
                                                        })
                                            previous_nodes = current_nodes
                                reasoning = delta.get("reasoning")
                                if isinstance(reasoning, str):
                                    streamed_reasoning += reasoning
                if attempt_usage:
                    _merge_usage(total_usage, attempt_usage)
                request_phase = (
                    "research" if decision_required or tool_rounds > 0
                    else "generation" if attempt == 0
                    else "repair"
                )
                usage_event = _usage_event(
                    provider=self.name,
                    model=self.model,
                    phase=request_phase,
                    attempt=attempt + 1,
                    tool_round=tool_rounds,
                    usage=attempt_usage,
                    research_context_chars=research_context_chars,
                    status=res.status_code,
                )
                usage_events.append(usage_event)
                _log_usage_event(usage_event)
            except httpx.HTTPError as exc:
                last_error = f"network error: {exc}"
                return LLMResult(
                    text=None,
                    a2ui=None,
                    provider=self.name,
                    ok=False,
                    error=last_error,
                    usage=total_usage or None,
                    usage_breakdown=usage_payload(),
                    research=_research_summary(research_required, research_calls, required_but_missing=required_but_missing, reason=research_reason),
                )

            if res.status_code == 429 or res.status_code >= 500:
                last_error = f"HTTP {res.status_code}: {response_body[:200]}"
                return LLMResult(
                    text=None,
                    a2ui=None,
                    provider=self.name,
                    ok=False,
                    error=last_error,
                    usage=total_usage or None,
                    usage_breakdown=usage_payload(),
                    research=_research_summary(research_required, research_calls, required_but_missing=required_but_missing, reason=research_reason),
                )
            if res.status_code != 200:
                return LLMResult(
                    text=None,
                    a2ui=None,
                    provider=self.name,
                    ok=False,
                    error=f"HTTP {res.status_code}: {response_body[:200]}",
                    usage=total_usage or None,
                    usage_breakdown=usage_payload(),
                    research=_research_summary(research_required, research_calls, required_but_missing=required_but_missing, reason=research_reason),
                )

            if completion_finish_reason == "length":
                return LLMResult(
                    text=None,
                    a2ui=None,
                    provider=self.name,
                    ok=False,
                    error=(
                        "Model response was truncated by provider token limit; the existing canvas was left unchanged. "
                        "Retry with a shorter request."
                    ),
                    usage=total_usage or None,
                    usage_breakdown=usage_payload(),
                    research=_research_summary(
                        research_required,
                        research_calls,
                        required_but_missing=required_but_missing,
                        reason=research_reason,
                    ),
                )

            ordered_tool_calls = [
                streamed_tool_calls[index]
                for index in sorted(streamed_tool_calls)
            ]
            if ordered_tool_calls:
                if tool_rounds >= _MAX_TOOL_ROUNDS:
                    required_but_missing = (
                        research_required is True
                        and not _has_research_data(research_calls)
                    )
                    last_error = "Tool-call round limit reached"
                    break

                assistant_tool_calls = []
                tool_messages = []
                for index, call in enumerate(ordered_tool_calls):
                    tool_call_id = call["id"] or f"buildui-tool-{tool_rounds}-{index}"
                    assistant_tool_calls.append({
                        "id": tool_call_id,
                        "type": "function",
                        "function": {
                            "name": call["name"],
                            "arguments": call["arguments"],
                        },
                    })
                    try:
                        arguments = json.loads(call["arguments"])
                    except (TypeError, json.JSONDecodeError):
                        arguments = None

                    if call["name"] == "buildui_request_decision":
                        if request_in_scope is not None:
                            tool_result = {
                                "status": "already_decided",
                                "in_scope": request_in_scope,
                                "required": research_required,
                                "reason": research_reason,
                            }
                        else:
                            (
                                request_in_scope,
                                decision_required_value,
                                research_reason,
                                decision_recovered,
                            ) = (
                                normalize_request_decision_arguments(arguments, prompt)
                            )
                            research_required = decision_required_value
                            required_but_missing = False
                            if not request_in_scope:
                                tool_result = {
                                    "status": "out_of_scope",
                                    "in_scope": False,
                                    "required": False,
                                    "reason": research_reason,
                                }
                                if decision_recovered:
                                    tool_result["decision_recovered"] = True
                            elif not research_required:
                                tool_result = {
                                    "status": "not_required",
                                    "in_scope": True,
                                    "reason": research_reason,
                                }
                                if decision_recovered:
                                    tool_result["decision_recovered"] = True
                            else:
                                lookup_name = "astryx_search"
                                lookup_query = " ".join(
                                    (research_reason or prompt).split()
                                )[:160]
                                tool_started = time.perf_counter()
                                try:
                                    lookup_result = await self.astryx_provider.execute(
                                        lookup_name,
                                        {"query": lookup_query, "type": None, "limit": 3},
                                    )
                                except (OSError, RuntimeError, asyncio.TimeoutError, ValueError) as exc:
                                    lookup_result = {
                                        "status": "failed",
                                        "error": f"Astryx provider failed: {type(exc).__name__}",
                                    }
                                if not isinstance(lookup_result, dict):
                                    lookup_result = {
                                        "status": "failed",
                                        "error": "Astryx provider returned an invalid result.",
                                    }
                                lookup_status = lookup_result.get("status", "failed")
                                lookup_context_chars = len(json.dumps(lookup_result, ensure_ascii=False))
                                research_calls.append({
                                    "tool": lookup_name,
                                    "status": lookup_status,
                                    "code": lookup_result.get("code"),
                                    "error_type": lookup_result.get("error_type"),
                                    "cli_version": lookup_result.get("cli_version"),
                                    "duration_ms": round((time.perf_counter() - tool_started) * 1000, 1),
                                    "result_chars": lookup_context_chars,
                                    "context_chars": lookup_context_chars,
                                })
                                required_but_missing = lookup_status not in {"success", "partial"}
                                tool_result = {
                                    "status": "required",
                                    "in_scope": True,
                                    "reason": research_reason,
                                    "lookup": {
                                        "tool": lookup_name,
                                        "result": lookup_result,
                                    },
                                }
                                if decision_recovered:
                                    tool_result["decision_recovered"] = True
                                if progress_callback:
                                    await progress_callback({
                                        "type": "console",
                                        "payload": {
                                            "level": "warning" if decision_recovered or lookup_status in {"failed", "timeout", "unavailable"} else "info",
                                            "message": (
                                                f"{lookup_name}: {lookup_status}"
                                                + (" (decision arguments normalized)" if decision_recovered else "")
                                            ),
                                            "data": {
                                                "code": lookup_result.get("code"),
                                                "error_type": lookup_result.get("error_type"),
                                                "cli_version": lookup_result.get("cli_version"),
                                            },
                                        },
                                    })
                    elif call["name"] in {
                        "astryx_search",
                        "astryx_component",
                        "astryx_docs",
                        "astryx_template",
                        "astryx_build",
                    }:
                        if request_in_scope is not True:
                            tool_result = {
                                "status": "failed",
                                "error": "The request must be classified in scope before Astryx research.",
                            }
                        else:
                            if research_required is not True:
                                research_required = True
                                research_reason = research_reason or (
                                    "The model selected a relevant Astryx lookup while designing the UI."
                                )
                            if len(research_calls) >= _MAX_TOOL_CALLS:
                                required_but_missing = not _has_research_data(research_calls)
                                research_calls.append({
                                    "tool": call["name"],
                                    "status": "failed",
                                    "code": "tool_call_limit",
                                })
                                tool_result = {
                                    "status": "failed",
                                    "error": "Per-request Astryx tool-call limit reached.",
                                }
                            else:
                                tool_started = time.perf_counter()
                                try:
                                    tool_result = await self.astryx_provider.execute(call["name"], arguments)
                                except (OSError, RuntimeError, asyncio.TimeoutError, ValueError) as exc:
                                    tool_result = {
                                        "status": "failed",
                                        "error": f"Astryx provider failed: {type(exc).__name__}",
                                    }
                                if not isinstance(tool_result, dict):
                                    tool_result = {
                                        "status": "failed",
                                        "error": "Astryx provider returned an invalid result.",
                                    }
                                call_status = tool_result.get("status", "failed")
                                tool_context_chars = len(json.dumps(tool_result, ensure_ascii=False))
                                research_calls.append({
                                    "tool": call["name"],
                                    "status": call_status,
                                    "code": tool_result.get("code"),
                                    "error_type": tool_result.get("error_type"),
                                    "cli_version": tool_result.get("cli_version"),
                                    "duration_ms": round((time.perf_counter() - tool_started) * 1000, 1),
                                    "result_chars": tool_context_chars,
                                    "context_chars": tool_context_chars,
                                })
                                if call_status in {"success", "partial"}:
                                    required_but_missing = False
                    else:
                        tool_result = {
                            "status": "failed",
                            "error": "Tool is not allowlisted.",
                        }

                    tool_content = json.dumps(tool_result, ensure_ascii=False)
                    decision_lookup = (
                        tool_result.get("lookup")
                        if call["name"] == "buildui_request_decision"
                        and isinstance(tool_result, dict)
                        else None
                    )
                    decision_lookup_name = (
                        decision_lookup.get("tool")
                        if isinstance(decision_lookup, dict)
                        and isinstance(decision_lookup.get("tool"), str)
                        else None
                    )
                    is_research_result = call["name"].startswith("astryx_") or decision_lookup_name is not None
                    if (
                        is_research_result
                        and research_context_chars + len(tool_content) > _MAX_RESEARCH_CONTEXT_CHARS
                    ):
                        required_but_missing = not _has_research_data(research_calls)
                        tool_result = {
                            "status": "failed",
                            "error": "Per-request Astryx research context limit reached.",
                        }
                        tool_content = json.dumps(tool_result, ensure_ascii=False)
                        if research_calls and research_calls[-1].get("tool") in {
                            call["name"],
                            decision_lookup_name,
                        }:
                            research_calls[-1]["status"] = "failed"
                            research_calls[-1]["code"] = "research_context_limit"
                    if is_research_result:
                        research_context_chars += len(tool_content)

                    tool_messages.append({
                        "role": "tool",
                        "tool_call_id": tool_call_id,
                        "content": tool_content,
                    })
                    if progress_callback:
                        await progress_callback({
                            "type": "console",
                            "payload": {
                                "level": "info" if tool_result.get("status") in {"success", "required", "not_required", "out_of_scope"} else "warning",
                                "message": f"{call['name']}: {tool_result.get('status', 'failed')}",
                                "data": {
                                    "code": tool_result.get("code"),
                                    "error_type": tool_result.get("error_type"),
                                    "cli_version": tool_result.get("cli_version"),
                                    "in_scope": tool_result.get("in_scope"),
                                },
                            },
                        })
                    if call["name"] == "buildui_request_decision" and not request_in_scope:
                        return LLMResult(
                            text=_OUT_OF_SCOPE_RESPONSE,
                            a2ui=None,
                            provider=self.name,
                            usage=total_usage or None,
                            usage_breakdown=usage_payload(),
                            research=_research_summary(
                                False,
                                [],
                                reason=research_reason,
                            ),
                        )
                history.append({
                    "role": "assistant",
                    "content": None,
                    "tool_calls": assistant_tool_calls,
                })
                history.extend(tool_messages)
                tool_rounds += 1
                continue

            raw = streamed_raw or streamed_reasoning or None
            if raw is None:
                last_error = f"{self.provider_label} returned no text or tool call"
                return LLMResult(
                    text=None,
                    a2ui=None,
                    provider=self.name,
                    ok=False,
                    error=last_error,
                    usage=total_usage or None,
                    research=_research_summary(research_required, research_calls, required_but_missing=required_but_missing, reason=research_reason),
                )

            attempt += 1
            repair_error: Optional[str] = None
            repair_issue: Optional[ValidationIssue] = None
            repair_previous_output: Optional[str] = None
            research_repair = False
            try:
                parsed = json.loads(_strip_code_fences(raw))
            except json.JSONDecodeError as exc:
                repair_error = f"Invalid JSON from model: {exc}"
            else:
                if isinstance(parsed, dict) and isinstance(parsed.get("answer"), str):
                    if research_required is True and not research_calls:
                        repair_error = (
                            "Research was marked required but no Astryx lookup was attempted. "
                            "Use an appropriate Astryx tool before answering."
                        )
                        required_but_missing = True
                        research_repair = True
                    elif (
                        parsed["answer"].strip().startswith(_SCOPE_REFUSAL_PREFIX)
                        and not scope_refusal_retried
                    ):
                        scope_refusal_retried = True
                        repair_error = (
                            "The previous answer applied the scope refusal. Re-evaluate the USER REQUEST "
                            "only: refuse only if it explicitly asks to explain, debug, or review source code, "
                            "or requests a wholly unrelated task. A2UI/JSON examples, canvas context, and "
                            "research results are not source-code requests. If the USER REQUEST asks to "
                            "create or edit website UI, return that A2UI result now."
                        )
                        repair_previous_output = _strip_code_fences(raw)
                    elif parsed["answer"].strip().startswith(_SCOPE_REFUSAL_PREFIX):
                        repair_error = (
                            "The model repeated the scope refusal after it was explicitly instructed to "
                            "re-evaluate the USER REQUEST. Do not repeat that answer. Since this is a "
                            "website UI request, return valid BuildUI A2UI createSurface or updateComponents "
                            "instead of plain text."
                        )
                        repair_previous_output = _strip_code_fences(raw)
                    else:
                        return LLMResult(
                            text=parsed["answer"].strip(),
                            a2ui=None,
                            provider=self.name,
                            usage=total_usage or None,
                            usage_breakdown=usage_payload(),
                            research=_research_summary(
                                research_required,
                                research_calls,
                                required_but_missing=required_but_missing,
                                reason=research_reason,
                            ),
                        )

                elif _is_a2ui_envelope(parsed):
                    if research_required is None:
                        repair_error = (
                            "Before returning A2UI, call buildui_request_decision and state whether "
                            "the request is in scope and Astryx research is required."
                        )
                        required_but_missing = True
                        research_reason = "Model did not invoke the required request decision tool."
                        research_repair = True
                    elif research_required and not research_calls:
                        repair_error = (
                            "Astryx research was marked required but no lookup was attempted. "
                            "Use the relevant Astryx search, component, docs, template, or build tool."
                        )
                        required_but_missing = True
                        research_repair = True
                    elif research_required and not _has_research_data(research_calls):
                        required_but_missing = True
                    if repair_error is None and "createSurface" in parsed:
                        parsed = _normalize_create_surface(parsed)
                        if not _has_visible_content(parsed):
                            repair_error = "createSurface has no visible content"
                    if repair_error is None:
                        candidate = sanitize_message(parsed)
                        if "createSurface" in candidate:
                            candidate = polish_create_surface(candidate)
                        image_warnings = await hydrate_missing_image_sources(
                            candidate,
                            self.image_search_provider,
                        )
                        if image_warnings and progress_callback:
                            await progress_callback({
                                "type": "console",
                                "payload": {
                                    "level": "warning",
                                    "message": "Some image assets could not be retrieved and were omitted.",
                                    "data": image_warnings,
                                },
                            })
                        report = validate_and_report(candidate, prompt)
                        if report.valid:
                            return LLMResult(
                                text=None,
                                a2ui=report.candidate,
                                validation_findings=[finding.as_dict() for finding in report.findings],
                                normalizations=[record.as_dict() for record in report.normalizations],
                                provider=self.name,
                                usage=total_usage or None,
                                validated=True,
                                usage_breakdown=usage_payload(),
                        research=_research_summary(
                                    research_required,
                                    research_calls,
                                    required_but_missing=required_but_missing,
                                    reason=research_reason,
                                ),
                            )
                        hard_errors = report.hard_errors
                        repair_issue = None
                        repair_error = "A2UI validation failed:\n" + json.dumps(hard_errors, ensure_ascii=False)
                        repair_previous_output = _strip_code_fences(raw)
                else:
                    repair_error = "Model output is not a valid A2UI v1.0 envelope"

            last_error = repair_error or "Unknown model output error"
            if attempt < _MAX_ATTEMPTS:
                if progress_callback:
                    await progress_callback({
                        "type": "console",
                        "payload": {
                            "level": "warning",
                            "message": f"Phát hiện lỗi phản hồi ({last_error}); đang yêu cầu model tự sửa (lần {attempt}/{_MAX_ATTEMPTS - 1})...",
                            "data": {
                                "error": last_error,
                                "model_output": _strip_code_fences(raw)[:8_000],
                            },
                        },
                    })
                if research_repair:
                    history.extend([
                        {"role": "assistant", "content": _strip_code_fences(raw)[:6000]},
                        {
                            "role": "user",
                            "content": (
                                f"{last_error}\n"
                                "Use the available research decision and Astryx tools before returning "
                                "another UI result. Tool results are reference data; return only valid "
                                "BuildUI A2UI or a plain answer."
                            ),
                        },
                    ])
                else:
                    history.extend(_build_repair_messages(
                        last_error,
                        raw,
                        issue=repair_issue,
                        previous_output=repair_previous_output,
                    ))
                continue
            return LLMResult(
                text=None,
                a2ui=None,
                provider=self.name,
                ok=False,
                error=last_error,
                usage=total_usage or None,
                research=_research_summary(
                    research_required,
                    research_calls,
                    required_but_missing=required_but_missing,
                    reason=research_reason,
                ),
            )

        return LLMResult(
            text=None,
            a2ui=None,
            provider=self.name,
            ok=False,
            error=last_error,
            usage=total_usage or None,
            research=_research_summary(
                research_required,
                research_calls,
                required_but_missing=required_but_missing,
                reason=research_reason,
            ),
        )


def _build_repair_messages(
    error: str,
    raw: str,
    *,
    issue: Optional[ValidationIssue] = None,
    previous_output: Optional[str] = None,
) -> List[Dict[str, str]]:
    """Build targeted feedback messages so the model repairs only on error."""
    snippet = previous_output if previous_output is not None else _strip_code_fences(raw)[:6000]
    if issue is not None and issue.code == "component_quota":
        count = issue.count if issue.count is not None else "the reported"
        limit = issue.limit if issue.limit is not None else "the configured"
        quota_instruction = (
            f"The response contains {count} components, but this surface may contain at most {limit}. "
            "Reduce the component count without discarding requested visible content. Use the surface "
            "dataModel for repeated records/items instead of creating one A2UI node per repeated item; "
            "keep the root, every retained node's id, and all explicit children relationships valid. "
            "Return one complete corrected envelope, never a root-only placeholder."
        )
    else:
        quota_instruction = ""
    instruction = (
        f"Your previous response failed host validation with this exact error:\n"
        f"{error}\n\n"
        f"{quota_instruction}\n"
        "Repair the JSON to fix ONLY this error and any other listed hard errors while preserving all valid ids, existing components, and requested user content. "
        "Do not delete components, children, data, styles, or requested features. Preserve all other valid ids and values. Follow the Astryx A2UI v1.0 contract strictly "
        "(e.g., version='1.0', exactly one of createSurface/updateComponents/updateDataModel "
        "or {\"answer\":\"...\"}, DataTable.props.columns must contain {\"key\": str, \"title\": str} "
        "objects, createSurface must contain visible leaf components). "
        "Return ONLY the corrected JSON object with no prose or markdown fences."
    )
    return [
        {"role": "assistant", "content": snippet},
        {"role": "user", "content": instruction},
    ]


