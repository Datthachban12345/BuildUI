"""Content-aware Grid fit checks for the A2UI surface contract."""
import math
import re
from typing import Any, Dict, Iterable, List, Optional, Tuple

from ..catalog import DESIGN_CONSTRAINTS

_LAYOUT = DESIGN_CONSTRAINTS["responsive"]["layoutFit"]
_BREAKPOINTS = ("base", "sm", "md", "lg")
_UTILITY_MAX_WIDTHS = _LAYOUT["utilityContainerMaxWidthsPx"]
_UTILITY_MAX_CLASS = re.compile(r"^(?:(sm|md|lg):)?(max-w-[\w-]+)$")
_UTILITY_PADDING_CLASS = re.compile(r"^(?:(sm|md|lg):)?px-(\d+)$")
_BREAKPOINT_MIN_WIDTHS = _LAYOUT["breakpointMinWidthsPx"]
_SEMANTIC_PADDING_CLASS = {"none": 0, "sm": 16, "md": 16, "lg": 16}
_SEMANTIC_WIDE_PADDING_CLASS = {"none": 0, "sm": 16, "md": 24, "lg": 32}


def _utility_value_at_width(
    class_name: str,
    pattern: re.Pattern,
    width: int,
    initial: Any,
    parse_value,
) -> Any:
    selected = initial
    selected_level = 0
    for token in class_name.split():
        match = pattern.match(token)
        if not match:
            continue
        prefix = match.group(1)
        level = {"sm": 1, "md": 2, "lg": 3}.get(prefix, 0)
        if (
            _BREAKPOINT_MIN_WIDTHS.get(prefix or "base", 0) <= width
            and (level > selected_level or selected_level == 0)
        ):
            parsed = parse_value(match)
            if parsed is not None:
                selected = parsed
                selected_level = level
    return selected


def _container_max_width(node: Dict[str, Any], width: int) -> Optional[int]:
    props = node.get("props") or {}
    semantic = _LAYOUT["semanticContainerMaxWidthsPx"]
    max_width = semantic.get(props.get("maxWidth"))
    class_name = props.get("className", "")

    def parse_class(match):
        return _UTILITY_MAX_WIDTHS.get(match.group(2))

    class_width = _utility_value_at_width(
        class_name,
        _UTILITY_MAX_CLASS,
        width,
        None,
        parse_class,
    )
    return class_width if class_width is not None else max_width


def _container_padding(node: Dict[str, Any], width: int) -> int:
    props = node.get("props") or {}
    padding_x = props.get("paddingX")
    if padding_x in _SEMANTIC_PADDING_CLASS:
        base = _SEMANTIC_PADDING_CLASS[padding_x]
        if width >= _BREAKPOINT_MIN_WIDTHS["md"]:
            return _SEMANTIC_WIDE_PADDING_CLASS.get(padding_x, 0)
        if width >= _BREAKPOINT_MIN_WIDTHS["sm"] and padding_x in {"md", "lg"}:
            return 24
        return base

    class_name = props.get("className", "")

    def parse_class(match):
        return int(match.group(2)) * 4

    return _utility_value_at_width(
        class_name,
        _UTILITY_PADDING_CLASS,
        width,
        0,
        parse_class,
    )


def _card_padding(node: Dict[str, Any], width: int) -> int:
    if width < _BREAKPOINT_MIN_WIDTHS["sm"]:
        return int(_LAYOUT["cardPaddingXPx"]["mobile"])
    variant = (node.get("props") or {}).get("variant", "default")
    key = "compactWide" if variant in {"soft", "outline"} else "wide"
    return int(_LAYOUT["cardPaddingXPx"][key])


def _descendants(
    node_id: str,
    nodes: Dict[str, Dict[str, Any]],
    visited: Optional[set] = None,
) -> List[Dict[str, Any]]:
    visited = visited or set()
    if node_id in visited or node_id not in nodes:
        return []
    visited.add(node_id)
    node = nodes[node_id]
    result = [node]
    for child_id in node.get("children", []):
        if isinstance(child_id, str):
            result.extend(_descendants(child_id, nodes, visited))
    return result


def _information_count(nodes: Iterable[Dict[str, Any]]) -> Tuple[int, int]:
    count = 0
    longest_text = 0
    for node in nodes:
        component = node.get("component")
        props = node.get("props") or {}
        visible_keys = {
            "Card": ("title", "description"),
            "Heading": ("text",),
            "Text": ("text",),
            "Image": ("alt",),
            "Button": ("label",),
            "Badge": ("label",),
            "MetricsCard": ("label", "value", "change"),
            "Chart": ("title",),
            "DataTable": ("columns",),
            "Progress": ("label",),
            "Avatar": ("name",),
        }.get(component, ())
        for key in visible_keys:
            value = props.get(key)
            if isinstance(value, str) and value.strip():
                count += 1
                longest_text = max(longest_text, len(value))
            elif key == "columns" and isinstance(value, list) and value:
                count += len(value)
    return count, longest_text


def _minimum_item_width(node_id: str, nodes: Dict[str, Dict[str, Any]], width: int) -> int:
    subtree = _descendants(node_id, nodes)
    cards = [node for node in subtree if node.get("component") == "Card"]
    if cards:
        return max(
            _minimum_component_group_width(card, width, _descendants(card["id"], nodes))
            for card in cards
        )
    return _minimum_component_group_width(nodes[node_id], width, subtree)


def _minimum_component_group_width(
    root: Dict[str, Any],
    width: int,
    subtree: List[Dict[str, Any]],
) -> int:
    minimums = _LAYOUT["componentMinimumWidthsPx"]
    component_width = max(
        (
            int(minimums.get(node.get("component"), 0))
            for node in subtree
        ),
        default=0,
    )
    if any(node.get("component") == "Chart" for node in subtree):
        component_width = max(component_width, int(minimums["Chart"]))
    if any(node.get("component") == "DataTable" for node in subtree):
        component_width = max(component_width, int(minimums["DataTable"]))
    count, longest_text = _information_count(subtree)
    content_width = max(int(_LAYOUT["minimumContentWidthPx"]), component_width)
    info_surcharge = min(
        int(_LAYOUT["maxInfoSurchargePx"]),
        max(0, count - 2) * int(_LAYOUT["additionalInfoWidthPx"]),
    )
    if longest_text > int(_LAYOUT["longTextCharacters"]):
        info_surcharge += int(_LAYOUT["longTextWidthPx"])

    card_padding = (
        _card_padding(root, width)
        if any(node.get("component") == "Card" for node in subtree)
        else 0
    )
    if root.get("component") in {"MetricsCard", "Chart", "DataTable"} and not card_padding:
        card_padding = 32 if width < _BREAKPOINT_MIN_WIDTHS["sm"] else 48
    return content_width + info_surcharge + (card_padding * 2)


def _available_grid_width(
    grid_id: str,
    nodes: Dict[str, Dict[str, Any]],
    parents: Dict[str, str],
    surface_width: int,
) -> int:
    ancestors = []
    current = parents.get(grid_id)
    while current:
        ancestors.append(nodes[current])
        current = parents.get(current)
    available = surface_width
    for ancestor in reversed(ancestors):
        component = ancestor.get("component")
        if component == "Container":
            maximum = _container_max_width(ancestor, surface_width)
            if maximum is not None:
                available = min(available, maximum)
            available -= 2 * _container_padding(ancestor, surface_width)
        elif component == "Card":
            available -= 2 * _card_padding(ancestor, surface_width)
        available = max(0, available)
    return available


def validate_grid_content_fit(
    components: List[Dict[str, Any]],
    parents: Dict[str, str],
) -> Optional[str]:
    """Reject configured column counts that cannot fit estimated child content."""
    nodes = {
        node["id"]: node
        for node in components
        if isinstance(node, dict) and isinstance(node.get("id"), str)
    }
    widths = _LAYOUT["referenceSurfaceWidthsPx"]
    gaps = _LAYOUT["gridGapsPx"]

    for grid in components:
        if grid.get("component") != "Grid":
            continue
        children = grid.get("children")
        if not isinstance(children, list) or len(children) < 2:
            continue
        if any(child not in nodes for child in children):
            continue

        props = grid.get("props") or {}
        requested = props.get("cols")
        if isinstance(requested, dict):
            columns = dict(requested)
        elif isinstance(requested, int) and not isinstance(requested, bool):
            columns = {breakpoint: requested for breakpoint in _BREAKPOINTS}
        else:
            columns = {breakpoint: 3 for breakpoint in _BREAKPOINTS}

        gap = int(gaps.get(props.get("gap", "md"), gaps["md"]))
        effective_columns = columns.get("base", 1)
        for breakpoint in _BREAKPOINTS:
            if breakpoint in columns:
                effective_columns = columns[breakpoint]
            surface_width = int(widths[breakpoint])
            container_width = _available_grid_width(
                grid["id"],
                nodes,
                parents,
                surface_width,
            )
            container_width -= 2 * _container_padding(grid, surface_width)
            container_width = max(0, container_width)
            minimum_width = max(
                _minimum_item_width(child, nodes, surface_width)
                for child in children
            )
            item_width = math.floor(
                (container_width - ((effective_columns - 1) * gap)) / effective_columns
            )
            if item_width < minimum_width:
                fit_columns = max(
                    1,
                    math.floor((container_width + gap) / (minimum_width + gap)),
                )
                return (
                    f"Grid '{grid['id']}' at '{breakpoint}' requests {effective_columns} columns, "
                    f"but each cell is about {item_width}px and its content needs at least "
                    f"{minimum_width}px (container {container_width}px, gap {gap}px). "
                    f"Use at most {fit_columns} column(s), simplify the card, or widen its container."
                )
    return None
