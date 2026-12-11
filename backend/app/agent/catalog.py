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
    )
    contracts: List[str] = [
        constraints,
        "=== STRICT PROP CONTRACTS (validated before rendering) ===",
        '- DataTable.props.columns: list of {"key": "<field>", "title": "<header>", "sortable"?: bool, "type"?: "badge"} objects.',
        "- DataTable.props.data: array of plain objects whose keys match columns[].key.",
        '- Button.props.actionPayload: {"targetId": "..."} (required for scroll_to; targetId or url required for navigate).',
        "- Chart.props: chartType ('bar'|'donut'), dataPath, labelKey, valueKey (must reference non-empty dataModel array with non-negative numeric values).",
        "- Image.props.src: relative path (/..., ./..., ../...) or http(s):// URL only; never data: URIs.",
    ]
    return component_lines + "\n\n" + "\n".join(contracts)
