"""Shared A2UI catalog contract used by prompts and backend validation."""
import json
from pathlib import Path
from typing import Dict


_CATALOG_PATH = Path(__file__).resolve().parents[3] / "shared" / "a2ui-catalog.json"
CATALOG: Dict[str, object] = json.loads(_CATALOG_PATH.read_text(encoding="utf-8"))
COMPONENTS = CATALOG["components"]
CATALOG_ID = CATALOG["id"]


def catalog_prompt() -> str:
    return "\n".join(f"- {name} {{{props}}}" for name, props in COMPONENTS.items())
