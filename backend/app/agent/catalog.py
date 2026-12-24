"""Shared A2UI catalog contract used by prompts and backend validation."""
import json
from pathlib import Path
from typing import Dict, List, Literal, Optional
from pydantic import BaseModel, Field


class DataTableColumnSchema(BaseModel):
    key: str = Field(..., description="Field name matching each record in data or dataModel[dataPath]")
    title: str = Field(..., description="Visible column header label")
    sortable: Optional[bool] = None
    type: Optional[Literal["badge"]] = None


class ButtonActionPayloadSchema(BaseModel):
    targetId: Optional[str] = None
    url: Optional[str] = None


_SHARED_PATH = Path(__file__).resolve().parents[3] / "shared"
_CATALOG_PATH = _SHARED_PATH / "a2ui-catalog.json"
_CONSTRAINTS_PATH = _SHARED_PATH / "a2ui-design-constraints.json"
CATALOG: Dict[str, object] = json.loads(_CATALOG_PATH.read_text(encoding="utf-8"))
DESIGN_CONSTRAINTS: Dict[str, object] = json.loads(_CONSTRAINTS_PATH.read_text(encoding="utf-8"))
COMPONENTS = CATALOG["components"]
CATALOG_ID = CATALOG["id"]
COMPONENT_CONSTRAINTS = CATALOG["validation"]["components"]


def catalog_prompt() -> str:
    component_lines = "\n".join(f"- {name} {{{props}}}" for name, props in COMPONENTS.items())
    enum_contracts: List[str] = []
    for component_name, component_contract in COMPONENT_CONSTRAINTS.items():
        props = component_contract.get("props", {})
        if not isinstance(props, dict):
            continue
        for prop_name, values in props.items():
            if isinstance(values, list) and values and all(isinstance(value, str) for value in values):
                enum_contracts.append(
                    f"- {component_name}.props.{prop_name}: {' | '.join(values)}"
                )
    responsive = DESIGN_CONSTRAINTS.get("responsive", {})
    constraints = (
        "=== SHARED DESIGN CONSTRAINTS ===\n"
        f"- Model-facing styling: {DESIGN_CONSTRAINTS['styling']['modelFacing']}.\n"
        f"- Forbidden props: {', '.join(DESIGN_CONSTRAINTS['styling']['forbiddenProps'])}.\n"
        f"- Supported breakpoints: {', '.join(DESIGN_CONSTRAINTS['breakpoints'])}.\n"
        f"- Maximum components per surface: {DESIGN_CONSTRAINTS['quota']['maxComponentsPerSurface']}.\n"
        f"- Component semantic props: {json.dumps(COMPONENT_CONSTRAINTS, ensure_ascii=False, sort_keys=True)}\n"
        "=== EXACT ENUM VALUES (do not substitute styling utility values) ===\n"
        + "\n".join(enum_contracts)
        + "\n"
        "Use semantic props where available; props.className is renderer-supported and must follow "
        "the system prompt's utility whitelist. Spacing values and structural conflicts are validated. "
        "A className utility value does not make that value valid for a semantic prop enum. "
        "Never emit style, CSS declarations, or arbitrary styling fields.\n"
        f"- Surface CSS may use only these at-rules: {', '.join(DESIGN_CONSTRAINTS['styling'].get('surfaceCssAllowedAtRules', []))}; "
        "never emit @keyframes, @font-face, @import, or animation definitions.\n"
        + (
            "=== RESPONSIVE OWNERSHIP (the agent decides, the renderer executes) ===\n"
            f"- {responsive.get('description', '')}\n"
            f"- Breakpoints are {', '.join(DESIGN_CONSTRAINTS['breakpoints'])}; '{responsive.get('baseBreakpoint', 'base')}' "
            "is the mobile layout and every later breakpoint may only increase the column count.\n"
            "- Grid validation estimates the minimum width of each direct child from its component types, visible text/actions, "
            "and Card padding, then checks (container width - gaps) / columns at each supported size.\n"
            "- Simple category tiles can use 2 columns on mobile when each cell still meets its estimated minimum width; "
            "image + description + actions generally need a single mobile column. Detailed product cards can use 4 columns "
            "on a wide desktop container when the measured cell width fits.\n"
            f"- A {responsive.get('component', 'Grid')} with {responsive.get('requireMapWhenChildren', 2)} or more children SHOULD declare a {responsive.get('prop', 'cols')} map. "
            "A valid scalar is normalized into a constant map and the change is recorded; it is not a validation failure.\n"
            "- Malformed breakpoint names, non-integer values, or a map without 'base' remain hard errors.\n"
            if responsive
            else ""
        )
    )
    contracts: List[str] = [
        constraints,
        "=== STRICT PROP CONTRACTS (validated before rendering) ===",
        '- DataTable.props.columns: list of {"key": "<field>", "title": "<header>", "sortable"?: bool, "type"?: "badge"} objects.',
        "- DataTable.props.data: array of plain objects whose keys match columns[].key.",
        '- Button.props.actionPayload: {"targetId": "..."} (required for scroll_to; targetId or url required for navigate).',
        "- Chart.props: chartType ('bar'|'donut'), dataPath, labelKey, valueKey (must reference non-empty dataModel array with non-negative numeric values).",
        "- updateComponents.dataModel: optional object merged into the current surface; every Chart in that update must reference a non-empty array there with non-negative numeric values.",
        "- Image.props.src: relative path (/..., ./..., ../...) or http(s):// URL only; never data: URIs.",
    ]
    return component_lines + "\n\n" + "\n".join(contracts)
