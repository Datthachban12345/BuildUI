"""Validation for optional pure-CSS styles attached to an A2UI surface."""
from typing import Any, List, Optional

import tinycss2

from ..catalog import DESIGN_CONSTRAINTS


MAX_SURFACE_CSS_CHARS = 16_000
_ALLOWED_AT_RULES = set(
    DESIGN_CONSTRAINTS["styling"].get(
        "surfaceCssAllowedAtRules", ["media", "supports", "container"]
    )
)
_BLOCKED_FUNCTIONS = {
    "url",
    "image",
    "image-set",
    "cross-fade",
    "element",
    "paint",
}
_OUT_OF_SCOPE_ELEMENTS = {"body", "html"}
_OUT_OF_SCOPE_PSEUDOS = {
    "global",
    "host",
    "host-context",
    "part",
    "root",
    "slotted",
}


def _unsafe_component_values(tokens: List[Any]) -> bool:
    for token in tokens:
        token_type = getattr(token, "type", "")
        if token_type in {"error", "url"}:
            return True
        if token_type == "function":
            if getattr(token, "lower_name", "") in _BLOCKED_FUNCTIONS:
                return True
            if _unsafe_component_values(getattr(token, "arguments", [])):
                return True
        content = getattr(token, "content", None)
        if content is not None and _unsafe_component_values(content):
            return True
    return False


def _selector_escapes_surface(tokens: List[Any]) -> bool:
    for index, token in enumerate(tokens):
        token_type = getattr(token, "type", "")
        if token_type == "ident":
            name = getattr(token, "value", "").lower()
            previous = tokens[index - 1] if index else None
            previous_type = getattr(previous, "type", "")
            previous_value = getattr(previous, "value", "")
            if name in _OUT_OF_SCOPE_ELEMENTS and (
                previous is None
                or previous_type == "whitespace"
                or (previous_type == "literal" and previous_value in {",", ">", "+", "~", "|"})
            ):
                return True
            if (
                name in _OUT_OF_SCOPE_PSEUDOS
                and previous_type == "literal"
                and previous_value == ":"
            ):
                return True
        if token_type == "function":
            if getattr(token, "lower_name", "") in _OUT_OF_SCOPE_PSEUDOS:
                return True
            if _selector_escapes_surface(getattr(token, "arguments", [])):
                return True
    return False


def _validate_rule_list(rules: List[Any]) -> Optional[str]:
    for rule in rules:
        rule_type = getattr(rule, "type", "")
        if rule_type == "error":
            return "styles contains invalid CSS syntax"
        if rule_type == "qualified-rule":
            if _selector_escapes_surface(rule.prelude):
                return "styles selector cannot target elements outside the A2UI surface"
            if _unsafe_component_values(rule.prelude):
                return "styles contains unsupported CSS selector syntax"
            declarations = tinycss2.parse_declaration_list(
                rule.content,
                skip_comments=True,
                skip_whitespace=True,
            )
            for declaration in declarations:
                declaration_type = getattr(declaration, "type", "")
                if declaration_type == "error":
                    return "styles contains an invalid CSS declaration"
                if declaration_type != "declaration":
                    return "styles cannot contain nested CSS rules"
                if _unsafe_component_values(declaration.value):
                    return "styles cannot load external resources or use executable CSS functions"
            continue
        if rule_type == "at-rule":
            name = getattr(rule, "lower_at_keyword", "")
            if name not in _ALLOWED_AT_RULES:
                allowed = ", ".join(f"@{item}" for item in sorted(_ALLOWED_AT_RULES))
                return (
                    f"styles uses unsupported at-rule '@{name}'; "
                    f"allowed at-rules are {allowed}. Remove the '@{name}' block and "
                    "express the effect with component props or transitions."
                )
            if _unsafe_component_values(rule.prelude):
                return "styles contains unsupported CSS at-rule syntax"
            if rule.content is not None:
                nested_rules = tinycss2.parse_rule_list(
                    rule.content,
                    skip_comments=True,
                    skip_whitespace=True,
                )
                error = _validate_rule_list(nested_rules)
                if error:
                    return error
            continue
        return "styles contains an unsupported CSS rule"
    return None


def validate_surface_css(styles: Any) -> Optional[str]:
    if not isinstance(styles, str):
        return "styles must be a CSS string"
    if len(styles) > MAX_SURFACE_CSS_CHARS:
        return f"styles exceeds the {MAX_SURFACE_CSS_CHARS}-character limit"
    rules = tinycss2.parse_stylesheet(
        styles,
        skip_comments=True,
        skip_whitespace=True,
    )
    return _validate_rule_list(rules)
