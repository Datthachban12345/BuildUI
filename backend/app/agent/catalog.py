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


_CATALOG_PATH = Path(__file__).resolve().parents[3] / "shared" / "a2ui-catalog.json"
CATALOG: Dict[str, object] = json.loads(_CATALOG_PATH.read_text(encoding="utf-8"))
COMPONENTS = CATALOG["components"]
CATALOG_ID = CATALOG["id"]


def catalog_prompt() -> str:
    component_lines = "\n".join(f"- {name} {{{props}}}" for name, props in COMPONENTS.items())
    contracts: List[str] = [
        "=== STRICT PROP CONTRACTS (validated before rendering) ===",
        '- DataTable.props.columns: list of {"key": "<field>", "title": "<header>", "sortable"?: bool, "type"?: "badge"} objects.',
        "- DataTable.props.data: array of plain objects whose keys match columns[].key.",
        "- Grid.props.cols: integer 1..4 OR object with subset of keys {base, sm, md, lg} mapped to 1..4.",
        '- Button.props.actionPayload: {"targetId": "..."} (required for scroll_to; targetId or url required for navigate).',
        "- Chart.props: chartType ('bar'|'donut'), dataPath, labelKey, valueKey (must reference non-empty dataModel array with non-negative numeric values).",
        "- Image.props.src: relative path (/..., ./..., ../...) or http(s):// URL only; never data: URIs.",
    ]
    return component_lines + "\n\n" + "\n".join(contracts)
