"""Shared request-scope and Astryx-research decision contract."""
from typing import Any, Dict, Tuple


REQUEST_DECISION_REASON_LIMIT = 300
REQUEST_DECISION_GUIDANCE = (
    "First decide whether the USER REQUEST is within BuildUI scope: website UI/UX, A2UI canvas "
    "creation/editing, or advice specifically about that work. Set in_scope=false for requests "
    "wholly unrelated to website UI, such as general math, general knowledge, or unrelated coding. "
    "Do not mark a website UI request out of scope just because its context contains code or JSON. "
    "Then decide whether Astryx knowledge would improve an in-scope UI request. "
    "Use research for useful design-pattern exploration, specific component APIs/props/variants, "
    "design tokens, templates, or requested build workflows. Skip simple content/data changes, "
    "clearly specified A2UI property edits, and component removal. Make both decisions semantically, "
    "not by keywords, and do not require the user to mention Astryx. Return in_scope and required "
    "as JSON booleans, plus a concise reason of at most 300 characters. The host immediately refuses "
    "out-of-scope requests and only runs research for in-scope requests. A missing or invalid "
    "in_scope value fails closed; a missing or invalid required value defaults to true for in-scope "
    "requests. The host uses the user request when reason is missing or invalid."
)

REQUEST_DECISION_ARGUMENT_SCHEMA: Dict[str, Any] = {
    "type": "object",
    "properties": {
        "in_scope": {
            "type": "boolean",
            "description": "Whether the user request is about website UI/UX or the BuildUI A2UI canvas.",
        },
        "required": {
            "type": ["boolean", "string"],
            "enum": [True, False, "true", "false"],
            "description": "Whether design research is needed; boolean preferred.",
        },
        "reason": {
            "type": "string",
            "maxLength": REQUEST_DECISION_REASON_LIMIT,
            "description": "Concise design knowledge needed, up to 300 characters.",
        },
    },
    "required": ["in_scope", "required", "reason"],
    "additionalProperties": True,
}


def normalize_request_decision_arguments(arguments: Any, prompt: str) -> Tuple[bool, bool, str, bool]:
    """Normalize model arguments using the same compatibility rules shown to it."""
    values = arguments if isinstance(arguments, dict) else {}
    raw_in_scope = values.get("in_scope")
    if isinstance(raw_in_scope, bool):
        in_scope = raw_in_scope
        recovered = False
    else:
        in_scope = False
        recovered = True

    raw_required = values.get("required")
    if isinstance(raw_required, bool):
        required = raw_required
    elif isinstance(raw_required, str) and raw_required.lower() in {"true", "false"}:
        required = raw_required.lower() == "true"
        recovered = True
    else:
        required = True
        recovered = True

    raw_reason = values.get("reason")
    if isinstance(raw_reason, str) and raw_reason.strip():
        reason = " ".join(raw_reason.split())
        if len(reason) > REQUEST_DECISION_REASON_LIMIT:
            reason = reason[:REQUEST_DECISION_REASON_LIMIT]
            recovered = True
    else:
        reason = " ".join(prompt.split())[:REQUEST_DECISION_REASON_LIMIT]
        recovered = True

    return in_scope, required if in_scope else False, reason, recovered
