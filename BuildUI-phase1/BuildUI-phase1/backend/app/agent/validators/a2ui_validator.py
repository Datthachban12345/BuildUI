import re
import math
from typing import Dict, Any, List, Tuple, Optional

from ..catalog import COMPONENTS, DESIGN_CONSTRAINTS, COMPONENT_CONSTRAINTS
from .responsive_layout import validate_grid_content_fit
from .surface_css import validate_surface_css

ASTRYX_ALLOWED_COMPONENTS = frozenset(COMPONENTS)

MAX_COMPONENTS_PER_SURFACE = int(DESIGN_CONSTRAINTS["quota"]["maxComponentsPerSurface"])
_FORBIDDEN_PROPS = set(DESIGN_CONSTRAINTS["styling"]["forbiddenProps"])


def _allowed(component_type: str, prop: str, fallback: set) -> set:
    declared = (COMPONENT_CONSTRAINTS.get(component_type, {}).get("props", {}).get(prop))
    return set(declared) if isinstance(declared, list) else fallback


def _enum_error(component_id: str, component_type: str, prop: str, value: Any) -> str:
    declared = COMPONENT_CONSTRAINTS.get(component_type, {}).get("props", {}).get(prop)
    allowed = declared if isinstance(declared, list) else sorted(_allowed(component_type, prop, set()))
    return (
        f"Component '{component_id}' {component_type}.props.{prop}={value!r} is not supported; "
        f"allowed values: {', '.join(str(item) for item in allowed)}"
    )


# A2UI Strict Security Guard: dangerous strings that must never reach the client.
_DANGEROUS_PATTERNS = [
    re.compile(r"<\s*script", re.IGNORECASE),
    re.compile(r"<\s*iframe", re.IGNORECASE),
    re.compile(r"javascript\s*:", re.IGNORECASE),
    re.compile(r"\beval\s*\(", re.IGNORECASE),
    re.compile(r"dangerouslySetInnerHTML", re.IGNORECASE),
]

# Action allowlist (Phase 7) - actions outside this set are rejected.
ALLOWED_ACTIONS = {"navigate", "submit_form", "open_modal", "close_modal", "scroll_to"}


class ValidationIssue(str):
    """String-compatible validation error that also carries repair metadata.

    The validator keeps returning plain strings so existing callers, logs, and
    tests are unaffected, but repair code can now branch on structured fields
    instead of guessing from the human-readable message.
    """

    def __new__(
        cls,
        message: str,
        *,
        code: str,
        count: Optional[int] = None,
        limit: Optional[int] = None,
    ):
        instance = super().__new__(cls, message)
        instance.code = code
        instance.count = count
        instance.limit = limit
        return instance


def _quota_issue(count: int, limit: int) -> ValidationIssue:
    return ValidationIssue(
        f"Resource quota exceeded: max {limit} components per surface",
        code="component_quota",
        count=count,
        limit=limit,
    )

_SPACING_TOKENS = {
    "0", "1", "2", "3", "4", "5", "6", "7", "8", "9", "10",
    "12", "14", "16", "20", "24", "28", "32", "36", "40", "44", "48",
}
_SPACING_CLASS = re.compile(
    r"^-?(?:space-[xy]|px|py|pt|pr|pb|pl|mx|my|mt|mr|mb|ml|gap|p|m)-(.+)$"
)


def _validate_spacing_tokens(component_id: str, class_name: str) -> Optional[str]:
    for token in class_name.split():
        base_class = token.split(":")[-1]
        match = _SPACING_CLASS.match(base_class)
        if match and not (
            match.group(1) in _SPACING_TOKENS
            or (base_class.startswith(("m-", "mx-", "my-")) and match.group(1) == "auto")
        ):
            return (
                f"Component '{component_id}' className uses unsupported spacing "
                f"'{token}'; use 4px-based Tailwind spacing tokens"
            )
    return None


def _validate_component_props(component: Dict[str, Any]) -> Optional[str]:
    component_id = component.get("id", "<unknown>")
    if "className" in component:
        return f"Component '{component_id}' className must be inside props"
    forbidden_component_props = _FORBIDDEN_PROPS.intersection(component)
    if forbidden_component_props:
        prop = sorted(forbidden_component_props)[0]
        return f"Component '{component_id}' uses forbidden prop '{prop}'; use semantic catalog props"

    component_type = component.get("component")
    props = component.get("props", {})
    if not isinstance(props, dict):
        return f"Component '{component_id}' props must be an object"
    if "children" in props:
        return f"Component '{component_id}' must use the top-level children field"
    if "actionPayload" in props and not isinstance(props["actionPayload"], dict):
        return f"Component '{component_id}' actionPayload must be an object"
    forbidden_props = _FORBIDDEN_PROPS.intersection(props)
    if forbidden_props:
        prop = sorted(forbidden_props)[0]
        return f"Component '{component_id}' uses forbidden prop '{prop}'; use semantic catalog props"
    allowed_props = COMPONENT_CONSTRAINTS.get(component_type, {}).get("allowedProps")
    if isinstance(allowed_props, list):
        unknown_props = set(props) - set(allowed_props)
        if unknown_props:
            prop = sorted(unknown_props)[0]
            return f"Component '{component_id}' uses unsupported prop '{prop}'"
    class_name = props.get("className")
    if class_name is not None:
        if not isinstance(class_name, str):
            return f"Component '{component_id}' className must be a string"
        spacing_error = _validate_spacing_tokens(component_id, class_name)
        if spacing_error:
            return spacing_error
        class_tokens = {token.split(":")[-1] for token in class_name.split()}
        if component_type == "Container":
            if props.get("maxWidth") and any(token.startswith("max-w-") for token in class_tokens):
                return f"Component '{component_id}' cannot combine maxWidth with max-w-* in className"
            if props.get("paddingX") and any(token.startswith("px-") for token in class_tokens):
                return f"Component '{component_id}' cannot combine paddingX with px-* in className"

    string_props = {
        "Heading": ("text",),
        "Text": ("text",),
        "Button": ("label", "variant", "size", "action"),
        "Card": ("title", "description", "variant"),
        "Badge": ("label", "variant"),
        "Image": ("src", "alt", "ratio", "fit", "position"),
        "Container": ("maxWidth", "paddingX"),
        "Row": ("justify", "align", "gap"),
        "Column": ("justify", "align", "gap"),
        "MetricsCard": ("label", "value", "change", "trend"),
        "Chart": ("chartType", "dataPath", "labelKey", "valueKey", "title"),
        "Progress": ("label", "tone"),
        "Avatar": ("name", "initials"),
    }
    for prop_name in string_props.get(component_type, ()):
        if prop_name in props and not isinstance(props[prop_name], str):
            return f"Component '{component_id}' prop '{prop_name}' must be a string"

    if component_type == "Heading":
        level = props.get("level")
        if level is not None and (isinstance(level, bool) or not isinstance(level, int) or level not in range(1, 5)):
            return f"Component '{component_id}' level must be an integer from 1 to 4"
        if props.get("scale") is not None and props["scale"] not in _allowed(component_type, "scale", {"sm", "md", "lg", "xl", "display"}):
            return _enum_error(component_id, component_type, "scale", props["scale"])
        if props.get("weight") is not None and props["weight"] not in _allowed(component_type, "weight", {"normal", "medium", "semibold", "bold"}):
            return _enum_error(component_id, component_type, "weight", props["weight"])
        if props.get("tone") is not None and props["tone"] not in _allowed(component_type, "tone", {"default", "muted", "accent", "inverse"}):
            return _enum_error(component_id, component_type, "tone", props["tone"])
        if props.get("align") is not None and props["align"] not in _allowed(component_type, "align", {"left", "center", "right"}):
            return _enum_error(component_id, component_type, "align", props["align"])
    elif component_type == "Text":
        if props.get("size") is not None and props["size"] not in _allowed(component_type, "size", {"xs", "sm", "base", "lg", "xl"}):
            return _enum_error(component_id, component_type, "size", props["size"])
        if props.get("weight") is not None and props["weight"] not in _allowed(component_type, "weight", {"normal", "medium", "semibold"}):
            return _enum_error(component_id, component_type, "weight", props["weight"])
        if props.get("tone") is not None and props["tone"] not in _allowed(component_type, "tone", {"default", "muted", "accent", "inverse"}):
            return _enum_error(component_id, component_type, "tone", props["tone"])
        if props.get("align") is not None and props["align"] not in _allowed(component_type, "align", {"left", "center", "right"}):
            return _enum_error(component_id, component_type, "align", props["align"])
    elif component_type == "Container":
        max_width = props.get("maxWidth")
        if max_width is not None and max_width not in _allowed(component_type, "maxWidth", {"sm", "md", "lg", "xl", "full"}):
            return _enum_error(component_id, component_type, "maxWidth", max_width)
        if props.get("paddingX") is not None and props["paddingX"] not in _allowed(component_type, "paddingX", {"none", "sm", "md", "lg"}):
            return _enum_error(component_id, component_type, "paddingX", props["paddingX"])
    elif component_type == "Row":
        for prop_name in ("justify", "align", "gap"):
            if props.get(prop_name) is not None and props[prop_name] not in _allowed(component_type, prop_name, set()):
                return _enum_error(component_id, component_type, prop_name, props[prop_name])
    elif component_type == "Column":
        for prop_name in ("justify", "align", "gap"):
            if props.get(prop_name) is not None and props[prop_name] not in _allowed(component_type, prop_name, set()):
                return _enum_error(component_id, component_type, prop_name, props[prop_name])
    elif component_type == "Grid":
        cols = props.get("cols")
        children = component.get("children")
        child_count = len(children) if isinstance(children, list) else 0
        if cols is None:
            if child_count >= 2:
                return (
                    f"Component '{component_id}' Grid.props.cols must be a mobile-first responsive map "
                    "when the Grid has 2 or more children; declare base/sm/md/lg intent explicitly"
                )
        elif isinstance(cols, dict):
            if not cols or set(cols) - {"base", "sm", "md", "lg"}:
                return f"Component '{component_id}' cols has unsupported breakpoints"
            if "base" not in cols:
                return f"Component '{component_id}' responsive cols must declare the mobile 'base' value"
            if any(
                isinstance(value, bool) or not isinstance(value, int) or value not in range(1, 5)
                for value in cols.values()
            ):
                return f"Component '{component_id}' responsive cols values must be integers from 1 to 4"
            effective_cols = 1
            for breakpoint in ("base", "sm", "md", "lg"):
                if breakpoint in cols:
                    if breakpoint != "base" and cols[breakpoint] < effective_cols:
                        return (
                            f"Component '{component_id}' responsive cols must not decrease "
                            f"at breakpoint '{breakpoint}'"
                        )
                    effective_cols = cols[breakpoint]
        elif isinstance(cols, bool) or not isinstance(cols, int) or cols not in range(1, 5):
            return f"Component '{component_id}' cols must be an integer from 1 to 4 or a responsive map"
        elif child_count >= 2:
            return (
                f"Component '{component_id}' Grid.props.cols must be a responsive map when the Grid "
                "has 2 or more children; scalar cols do not express mobile intent"
            )
        if props.get("gap") is not None and props["gap"] not in _allowed(component_type, "gap", {"sm", "md", "lg"}):
            return _enum_error(component_id, component_type, "gap", props["gap"])
    elif component_type == "Input":
        data_path = props.get("dataPath")
        if data_path is not None and (not isinstance(data_path, str) or not data_path.strip()):
            return f"Component '{component_id}' dataPath must be a non-empty string"
        input_type = props.get("type")
        if input_type is not None and (not isinstance(input_type, str) or not input_type.strip()):
            return f"Component '{component_id}' type must be a non-empty string"
    elif component_type == "Image":
        src = props.get("src")
        if src is not None and src:
            is_http_url = src.lower().startswith(("https://", "http://"))
            is_relative_path = src.startswith(("/", "./", "../")) and not src.startswith("//")
            if not (is_http_url or is_relative_path):
                return f"Component '{component_id}' src must be a relative or HTTP(S) URL"
        if props.get("ratio") is not None and props["ratio"] not in {"wide", "tall", "square"}:
            return _enum_error(component_id, component_type, "ratio", props["ratio"])
        if props.get("fit") is not None and props["fit"] not in {"cover", "contain"}:
            return _enum_error(component_id, component_type, "fit", props["fit"])
        if props.get("position") is not None and props["position"] not in {"center", "top", "bottom", "left", "right"}:
            return _enum_error(component_id, component_type, "position", props["position"])
    elif component_type == "Button":
        if props.get("variant") is not None and props["variant"] not in {"primary", "secondary", "outline", "ghost"}:
            return _enum_error(component_id, component_type, "variant", props["variant"])
        if props.get("size") is not None and props["size"] not in {"sm", "md", "lg"}:
            return _enum_error(component_id, component_type, "size", props["size"])
    elif component_type == "Card":
        if props.get("variant") is not None and props["variant"] not in {"default", "soft", "outline", "elevated"}:
            return _enum_error(component_id, component_type, "variant", props["variant"])
    elif component_type == "Badge":
        if props.get("variant") is not None and props["variant"] not in {"default", "neutral", "success", "warning", "danger"}:
            return _enum_error(component_id, component_type, "variant", props["variant"])
    elif component_type == "DataTable":
        columns = props.get("columns")
        if columns is not None and (
            not isinstance(columns, list)
            or any(
                not isinstance(column, dict)
                or not isinstance(column.get("key"), str)
                or not isinstance(column.get("title"), str)
                for column in columns
            )
        ):
            return f"Component '{component_id}' columns must contain key/title objects"
        data = props.get("data")
        if data is not None and (
            not isinstance(data, list)
            or any(not isinstance(record, dict) for record in data)
        ):
            return f"Component '{component_id}' inline data must be a list of objects"
    elif component_type == "Chart":
        if props.get("chartType") not in {"bar", "donut"}:
            return _enum_error(component_id, component_type, "chartType", props.get("chartType"))
        for key in ("dataPath", "labelKey", "valueKey"):
            if not isinstance(props.get(key), str) or not props[key]:
                return f"Component '{component_id}' requires a non-empty '{key}'"
    elif component_type == "Progress":
        value = props.get("value")
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 <= value <= 100:
            return f"Component '{component_id}' value must be a number from 0 to 100"
        if props.get("tone") is not None and props["tone"] not in {"default", "accent", "success"}:
            return _enum_error(component_id, component_type, "tone", props["tone"])
    elif component_type == "Avatar":
        if not (isinstance(props.get("name"), str) and props["name"].strip()) and not (
            isinstance(props.get("initials"), str) and props["initials"].strip()
        ):
            return f"Component '{component_id}' requires a non-empty name or initials"
    return None


def _validate_action(component: Dict[str, Any]) -> Optional[str]:
    props = component.get("props")
    if not isinstance(props, dict):
        return None
    action = props.get("action")
    if action is None:
        return None
    component_id = component.get("id", "<unknown>")
    if component.get("component") != "Button":
        return f"Component '{component_id}' actions are only supported on Button"
    if not isinstance(action, str) or action not in ALLOWED_ACTIONS:
        return f"Action '{action}' is not in the allowed action set"
    action_payload = props.get("actionPayload", {})
    if action == "scroll_to" and not (
        isinstance(action_payload.get("targetId"), str) and action_payload["targetId"]
    ):
        return f"Component '{component_id}' scroll_to action requires a targetId"
    if action == "navigate" and not (
        isinstance(action_payload.get("targetId"), str) and action_payload["targetId"]
        or isinstance(action_payload.get("url"), str) and action_payload["url"]
    ):
        return f"Component '{component_id}' navigate action requires a targetId or url"
    return None


def contains_dangerous_content(value: Any) -> bool:
    """Recursively scan strings for dangerous payloads. Returns True if found."""
    if isinstance(value, str):
        return any(p.search(value) for p in _DANGEROUS_PATTERNS)
    if isinstance(value, dict):
        return any(contains_dangerous_content(v) for v in value.values())
    if isinstance(value, list):
        return any(contains_dangerous_content(v) for v in value)
    return False


class A2UIValidator:
    """
    Validates A2UI v1.0 messages before they are persisted or streamed to frontend.
    Enforces protocol integrity, unique IDs, catalog membership, quotas and safety.
    """

    @classmethod
    def validate_message(cls, message: Dict[str, Any]) -> Tuple[bool, Optional[str]]:
        if not isinstance(message, dict):
            return False, "Message must be a JSON object"

        if message.get("version") != "1.0":
            return False, f"Unsupported A2UI version: {message.get('version')}. Expected '1.0'"

        valid_keys = {"createSurface", "updateComponents", "updateDataModel", "deleteSurface", "surfaceAction"}
        matching_keys = [k for k in valid_keys if k in message]

        if len(matching_keys) != 1:
            return False, f"Message must contain exactly one valid action key: {sorted(valid_keys)}"

        action_key = matching_keys[0]
        payload = message[action_key]

        if not isinstance(payload, dict):
            return False, f"Payload for {action_key} must be a JSON object"

        if "surfaceId" not in payload or not isinstance(payload["surfaceId"], str):
            return False, f"Missing or invalid 'surfaceId' in {action_key}"

        if contains_dangerous_content(payload):
            return False, "Rejected: payload contains a forbidden script/iframe/eval string"

        if action_key in {"createSurface", "updateComponents"} and "styles" in payload:
            styles_error = validate_surface_css(payload["styles"])
            if styles_error:
                return False, styles_error

        if action_key == "createSurface":
            return cls._validate_create_surface(payload)
        elif action_key == "updateComponents":
            return cls._validate_update_components(payload)
        elif action_key == "updateDataModel":
            return cls._validate_update_data_model(payload)

        return True, None

    @classmethod
    def _validate_create_surface(cls, payload: Dict[str, Any]) -> Tuple[bool, Optional[str]]:
        components = payload.get("components")
        if not isinstance(components, list) or len(components) == 0:
            return False, "createSurface must include a non-empty list of 'components'"

        if len(components) > MAX_COMPONENTS_PER_SURFACE:
            return False, _quota_issue(len(components), MAX_COMPONENTS_PER_SURFACE)

        seen_ids = set()
        child_references: List[Tuple[str, List[str]]] = []
        parent_by_child: Dict[str, str] = {}
        for comp in components:
            if not isinstance(comp, dict):
                return False, "Each component must be an object"
            cid = comp.get("id")
            ctype = comp.get("component")
            if not cid or not isinstance(cid, str):
                return False, f"Component missing valid 'id': {comp}"
            if cid in seen_ids:
                return False, f"Duplicate component id: '{cid}'"
            seen_ids.add(cid)

            if not ctype or ctype not in ASTRYX_ALLOWED_COMPONENTS:
                return False, f"Component type '{ctype}' is not permitted by Astryx Catalog"
            props_error = _validate_component_props(comp)
            if props_error:
                return False, props_error
            action_error = _validate_action(comp)
            if action_error:
                return False, action_error

            children = comp.get("children")
            if children is not None and not isinstance(children, list):
                return False, f"Component '{cid}' children must be a list of IDs"
            if isinstance(children, list):
                if any(not isinstance(child, str) for child in children):
                    return False, f"Component '{cid}' children must contain only IDs"
                if len(children) != len(set(children)):
                    return False, f"Component '{cid}' has duplicate child references"
                child_references.append((cid, children))

        for cid, children in child_references:
            missing = [child for child in children if child not in seen_ids]
            if missing:
                return False, f"Component '{cid}' references unknown children: {missing}"
            for child in children:
                if child == cid:
                    return False, f"Component '{cid}' cannot be its own child"
                existing_parent = parent_by_child.get(child)
                if existing_parent and existing_parent != cid:
                    return False, f"Component '{child}' has multiple parents"
                parent_by_child[child] = cid

        layout_error = validate_grid_content_fit(components, parent_by_child)
        if layout_error:
            return False, layout_error

        data_model = payload.get("dataModel", {})
        if not isinstance(data_model, dict):
            return False, "createSurface dataModel must be an object"
        for comp in components:
            if comp.get("component") != "Chart":
                continue
            props = comp.get("props") or {}
            records = data_model.get(props.get("dataPath"))
            if not isinstance(records, list) or not records:
                return False, f"Chart '{comp['id']}' dataPath must reference a non-empty dataModel array"
            for record in records:
                if not isinstance(record, dict) or props["labelKey"] not in record:
                    return False, f"Chart '{comp['id']}' records must include labelKey '{props['labelKey']}'"
                label = record[props["labelKey"]]
                if (
                    isinstance(label, bool)
                    or not (
                        isinstance(label, str) and label.strip()
                        or isinstance(label, (int, float))
                    )
                    or isinstance(label, float) and not math.isfinite(label)
                ):
                    return False, f"Chart '{comp['id']}' labels must be non-empty strings or numbers"
                value = record.get(props["valueKey"])
                if (
                    isinstance(value, bool)
                    or not isinstance(value, (int, float))
                    or isinstance(value, float) and not math.isfinite(value)
                    or value < 0
                ):
                    return False, f"Chart '{comp['id']}' values must be non-negative numbers at '{props['valueKey']}'"

        children_by_parent = {cid: children for cid, children in child_references}

        def has_cycle(node_id: str, visiting: set, visited: set) -> bool:
            if node_id in visiting:
                return True
            if node_id in visited:
                return False
            visiting.add(node_id)
            for child in children_by_parent.get(node_id, []):
                if has_cycle(child, visiting, visited):
                    return True
            visiting.remove(node_id)
            visited.add(node_id)
            return False

        visited: set = set()
        if any(has_cycle(cid, set(), visited) for cid in seen_ids):
            return False, "Component hierarchy cannot contain cycles"

        return True, None

    @classmethod
    def _validate_update_components(cls, payload: Dict[str, Any]) -> Tuple[bool, Optional[str]]:
        components = payload.get("components")
        if not isinstance(components, list):
            return False, "updateComponents must include a list of 'components'"

        parent_by_child: Dict[str, str] = {}
        for comp in components:
            if not isinstance(comp, dict):
                return False, "Each component must be an object"
            cid = comp.get("id")
            ctype = comp.get("component")
            if not cid or not isinstance(cid, str):
                return False, "Component missing valid 'id'"
            if ctype and ctype not in ASTRYX_ALLOWED_COMPONENTS:
                return False, f"Component type '{ctype}' not in Astryx Catalog"
            props_error = _validate_component_props(comp)
            if props_error:
                return False, props_error

            action_error = _validate_action(comp)
            if action_error:
                return False, action_error
            children = comp.get("children")
            if isinstance(children, list):
                for child in children:
                    if isinstance(child, str):
                        parent_by_child[child] = cid

        layout_error = validate_grid_content_fit(components, parent_by_child)
        return (False, layout_error) if layout_error else (True, None)

    @classmethod
    def _validate_update_data_model(cls, payload: Dict[str, Any]) -> Tuple[bool, Optional[str]]:
        if "value" not in payload:
            return False, "updateDataModel must include 'value'"
        path = payload.get("path")
        if path is not None and not isinstance(path, str):
            return False, "Path in updateDataModel must be a string or omitted"
        return True, None
