"""Structural composition checks kept separate from A2UI schema validation."""
from typing import Any, Dict, List

from ..planners.layout_planner import requested_chart_count


def _descendants(root_id: str, components: Dict[str, Dict[str, Any]]) -> List[Dict[str, Any]]:
    result: List[Dict[str, Any]] = []
    pending = [root_id]
    visited = set()
    while pending:
        node_id = pending.pop()
        if node_id in visited:
            continue
        visited.add(node_id)
        node = components.get(node_id)
        if not node:
            continue
        result.append(node)
        pending.extend(
            child for child in node.get("children", [])
            if isinstance(child, str)
        )
    return result


def assess_design_quality(message: Dict[str, Any], prompt: str) -> List[str]:
    """Return actionable composition issues without mutating valid A2UI."""
    surface = message.get("createSurface")
    if not isinstance(surface, dict) or not isinstance(surface.get("components"), list):
        return []

    nodes = {
        node["id"]: node
        for node in surface["components"]
        if isinstance(node, dict) and isinstance(node.get("id"), str)
    }
    root = nodes.get("root")
    if not root:
        return []

    root_children = [
        child for child in root.get("children", [])
        if isinstance(child, str) and child in nodes
    ]
    page_nodes = _descendants("root", nodes)
    issues: List[str] = []

    for section_id in root_children:
        section = nodes[section_id]
        if section.get("component") != "Container":
            continue
        props = section.get("props") or {}
        class_name = str(props.get("className") or "")
        has_vertical_rhythm = any(token.startswith(("py-", "pt-", "pb-")) for token in class_name.split())
        # A section may use a named structural padding prop plus a class-based
        # vertical rhythm; paddingX alone is horizontal and is not sufficient.
        if not has_vertical_rhythm:
            issues.append(f"Give top-level section '{section_id}' intentional vertical spacing.")

    section_layouts: Dict[tuple, List[str]] = {}
    section_spacing_prefixes = (
        "p-", "px-", "py-", "pt-", "pr-", "pb-", "pl-", "m-", "mx-", "my-",
        "mt-", "mr-", "mb-", "ml-", "gap-", "space-x-", "space-y-", "max-w-",
    )
    for section_id in root_children:
        section = nodes[section_id]
        props = section.get("props") or {}
        class_name = props.get("className")
        class_tokens = class_name.split() if isinstance(class_name, str) else []
        class_layout = tuple(sorted(
            token.split(":")[-1]
            for token in class_tokens
            if token.split(":")[-1].startswith(section_spacing_prefixes)
        ))
        signature = (
            class_layout,
            props.get("maxWidth"),
            props.get("paddingX"),
        )
        if class_layout or props.get("maxWidth") or props.get("paddingX"):
            section_layouts.setdefault(signature, []).append(section_id)

    for section_ids in section_layouts.values():
        if len(section_ids) >= 3:
            issues.append(
                "Avoid repeating the same spacing and width settings across page sections "
                f"{section_ids}; use role-specific section rhythm."
            )

    for node in page_nodes:
        if node.get("component") != "Grid":
            continue
        children = [
            child for child in node.get("children", [])
            if isinstance(child, str) and child in nodes
        ]
        columns = (node.get("props") or {}).get("cols", 3)
        if len(children) >= 3 and columns == 1:
            issues.append(f"Use a responsive multi-column Grid for '{node.get('id')}'.")

    issues.extend(assess_required_feature_issues(message, prompt))
    return issues


def assess_required_feature_issues(message: Dict[str, Any], prompt: str) -> List[str]:
    """Check explicitly requested charts are present and data-bound."""
    surface = message.get("createSurface")
    if not isinstance(surface, dict) or not isinstance(surface.get("components"), list):
        return []
    nodes = {
        node["id"]: node
        for node in surface["components"]
        if isinstance(node, dict) and isinstance(node.get("id"), str)
    }
    issues: List[str] = []

    required_count = requested_chart_count(prompt)
    if not required_count:
        return issues

    visible_nodes = _descendants("root", nodes) if "root" in nodes else []
    chart_nodes = [
        node for node in visible_nodes
        if isinstance(node, dict) and node.get("component") == "Chart"
    ]
    if len(chart_nodes) < required_count:
        issues.append(
            f"The brief requests {required_count} chart(s), but the A2UI output contains "
            f"{len(chart_nodes)} Chart component(s). Add the missing real, data-bound Chart component(s)."
        )
    chart_labels = " ".join(
        " ".join(str((node.get("props") or {}).get(key, "")) for key in ("title", "dataPath", "id"))
        for node in chart_nodes
    ).lower()
    lowered_prompt = prompt.lower()
    if any(term in lowered_prompt for term in ("theo tuần", "weekly", "per week")) and not any(
        term in chart_labels for term in ("tuần", "weekly", "week")
    ):
        issues.append("Include a clearly labeled weekly chart because the brief requests weekly trends.")
    if any(term in lowered_prompt for term in ("phân bổ", "distribution", "by status")) and not any(
        term in chart_labels for term in ("trạng thái", "status", "distribution", "phân bổ")
    ):
        issues.append("Include a clearly labeled status-distribution chart because the brief requests it.")
    return issues
