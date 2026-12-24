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


def _assess_card_grid_symmetry(
    grid_id: str,
    child_nodes: List[Dict[str, Any]],
    nodes: Dict[str, Dict[str, Any]],
) -> List[str]:
    """Check that sibling Cards in the same Grid keep matching baselines and density."""
    cards = [node for node in child_nodes if node.get("component") == "Card"]
    if len(cards) < 2:
        return []

    issues: List[str] = []
    compact_variants = {"soft", "outline"}
    has_compact = any(
        ((card.get("props") or {}).get("variant") or "default") in compact_variants
        for card in cards
    )
    has_standard = any(
        ((card.get("props") or {}).get("variant") or "default") not in compact_variants
        for card in cards
    )
    if has_compact and has_standard:
        issues.append(
            f"Keep sibling Cards in Grid '{grid_id}' on variants with matching padding "
            "(avoid mixing soft/outline with default/elevated)."
        )

    desc_lengths = [
        len(str((card.get("props") or {}).get("description") or "").strip())
        for card in cards
    ]
    min_desc, max_desc = min(desc_lengths), max(desc_lengths)
    if (min_desc == 0 and max_desc >= 25) or (
        min_desc > 0 and max_desc - min_desc >= 35 and max_desc >= min_desc * 2
    ):
        issues.append(
            f"Balance description lengths across sibling Cards in Grid '{grid_id}' "
            "so card headers wrap to the same height."
        )

    card_children = [
        [
            nodes[cid]
            for cid in card.get("children", [])
            if isinstance(cid, str) and cid in nodes
        ]
        for card in cards
    ]
    if any(card_children):
        trailing_buttons = {
            bool(children) and children[-1].get("component") == "Button"
            for children in card_children
        }
        if len(trailing_buttons) > 1:
            issues.append(
                f"Give all sibling Cards in Grid '{grid_id}' a consistent trailing Button "
                "slot so card bottoms align."
            )

        for slot_type in ("Badge", "Image"):
            has_slot = {
                any(child.get("component") == slot_type for child in children)
                for children in card_children
            }
            if len(has_slot) > 1:
                issues.append(
                    f"Keep direct {slot_type} child slots consistent across sibling Cards "
                    f"in Grid '{grid_id}' so card body baselines stay aligned."
                )

        child_counts = [len(children) for children in card_children]
        min_count, max_count = min(child_counts), max(child_counts)
        if max_count >= 4 and max_count - min_count >= 3:
            issues.append(
                f"Balance child item counts across sibling Cards in Grid '{grid_id}' "
                f"({min_count} vs {max_count} items) to keep sibling cards symmetrical."
            )

    return issues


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
        issues.extend(
            _assess_card_grid_symmetry(
                str(node.get("id") or ""),
                [nodes[child] for child in children],
                nodes,
            )
        )

    issues.extend(assess_required_feature_issues(message, prompt))
    return issues


def assess_content_integrity_issues(message: Dict[str, Any]) -> List[str]:
    """Find empty cards and top-level sections that render as blank space."""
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

    visible_props = {
        "Heading": ("text",),
        "Text": ("text",),
        "Button": ("label",),
        "Badge": ("label",),
        "Image": ("src",),
        "Input": ("placeholder", "value"),
        "Avatar": ("name", "initials"),
        "Progress": ("label",),
        "Chart": ("title",),
        "DataTable": ("columns",),
    }

    def has_content(node_id: str, visiting: set[str]) -> bool:
        if node_id in visiting:
            return False
        node = nodes.get(node_id)
        if not node:
            return False
        visiting.add(node_id)
        component_type = node.get("component")
        props = node.get("props") or {}
        if component_type == "Card" and any(
            isinstance(props.get(key), str) and props[key].strip()
            for key in ("title", "description")
        ):
            return True
        if any(
            (isinstance(props.get(key), str) and props[key].strip())
            or (key in props and not isinstance(props.get(key), str) and bool(props[key]))
            for key in visible_props.get(component_type, ())
        ):
            return True
        return any(
            has_content(child_id, visiting)
            for child_id in node.get("children", [])
            if isinstance(child_id, str)
        )

    issues: List[str] = []
    for node in nodes.values():
        if node.get("component") != "Card":
            continue
        if not has_content(node["id"], set()):
            issues.append(
                f"Card '{node['id']}' has no visible title, description, or content. "
                "Add visible card content instead of returning an empty card."
            )

    for section_id in root.get("children", []):
        section = nodes.get(section_id) if isinstance(section_id, str) else None
        if section and section.get("component") == "Container" and not has_content(section_id, set()):
            issues.append(
                f"Top-level section '{section_id}' has no visible content. "
                "Populate the section or remove it from root.children."
            )
    return issues


def assess_required_feature_issues(message: Dict[str, Any], prompt: str) -> List[str]:
    """Check explicitly requested content sections and charts are present."""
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
    visible_nodes = _descendants("root", nodes) if "root" in nodes else []
    chart_nodes = [
        node for node in visible_nodes
        if isinstance(node, dict) and node.get("component") == "Chart"
    ]
    if required_count and len(chart_nodes) < required_count:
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

    searchable_content = [str(node.get("id", "")) for node in visible_nodes]
    for node in visible_nodes:
        props = node.get("props") or {}
        searchable_content.extend(
            str(props[key])
            for key in ("text", "title", "description", "label", "alt")
            if isinstance(props.get(key), str)
        )
    content = " ".join(searchable_content).casefold()
    required_sections = (
        (
            "best-selling products",
            ("sản phẩm bán chạy", "khu vực sản phẩm", "sản phẩm gồm", "best-selling", "featured products"),
            ("best-selling", "bestseller", "featured product", "product-grid", "products", "sản phẩm bán chạy", "sản phẩm nổi bật"),
        ),
        (
            "promotions",
            ("khuyến mãi", "chương trình khuyến mãi", "promotion", "discount"),
            ("khuyến mãi", "ưu đãi", "promotion", "discount", "sale"),
        ),
        (
            "customer reviews",
            ("đánh giá của khách hàng", "đánh giá khách hàng", "customer reviews", "testimonials"),
            ("đánh giá", "review", "testimonial", "khách hàng nói"),
        ),
        (
            "footer contact information",
            ("cuối trang", "thông tin liên hệ", "địa chỉ", "mạng xã hội", "các liên kết hữu ích", "footer"),
            ("footer", "contact", "liên hệ", "địa chỉ", "mạng xã hội", "social links"),
        ),
    )
    for feature, request_terms, evidence_terms in required_sections:
        if any(term in lowered_prompt for term in request_terms) and not any(
            term in content for term in evidence_terms
        ):
            issues.append(
                f"The brief requests a {feature} section, but no matching visible content "
                "is present in the A2UI tree."
            )
    return issues
