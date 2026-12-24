"""Shared policy and argument contract for Astryx research decisions."""
from typing import Any, Dict, Tuple


DECISION_REASON_LIMIT = 300
DECISION_GUIDANCE = (
    "Decide semantically whether Astryx knowledge would improve the requested UI work. "
    "Use research for useful design-pattern exploration, specific component APIs/props/variants, "
    "design tokens, templates, or requested build workflows. Skip simple content/data changes, "
    "clearly specified A2UI property edits, and component removal. Do not rely on keywords alone "
    "and do not require the user to mention Astryx. Call this decision before producing UI. "
    "Return required as a JSON boolean and reason as a concise string of at most 300 characters. "
    "The host runs an initial search when required. For compatibility, the host also accepts "
    '"true"/"false", ignores extra fields, defaults a missing or invalid required value to true, '
    "and uses the user request when reason is missing or invalid."
)

DECISION_ARGUMENT_SCHEMA: Dict[str, Any] = {
    "type": "object",
    "properties": {
        "required": {
            "type": ["boolean", "string"],
            "enum": [True, False, "true", "false"],
            "description": "Whether design research is needed; boolean preferred.",
        },
        "reason": {
            "type": "string",
            "maxLength": DECISION_REASON_LIMIT,
            "description": "Concise design knowledge needed, up to 300 characters.",
        },
    },
    "required": ["required", "reason"],
    "additionalProperties": True,
}


def normalize_decision_arguments(arguments: Any, prompt: str) -> Tuple[bool, str, bool]:
    """Normalize model arguments using the same compatibility rules shown to it."""
    values = arguments if isinstance(arguments, dict) else {}
    raw_required = values.get("required")
    if isinstance(raw_required, bool):
        required = raw_required
        recovered = False
    elif isinstance(raw_required, str) and raw_required.lower() in {"true", "false"}:
        required = raw_required.lower() == "true"
        recovered = True
    else:
        required = True
        recovered = True

    raw_reason = values.get("reason")
    if isinstance(raw_reason, str) and raw_reason.strip():
        reason = " ".join(raw_reason.split())
        if len(reason) > DECISION_REASON_LIMIT:
            reason = reason[:DECISION_REASON_LIMIT]
            recovered = True
    else:
        reason = " ".join(prompt.split())[:DECISION_REASON_LIMIT]
        recovered = True

    return required, reason, recovered
