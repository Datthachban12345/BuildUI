"""Shared model-facing styling contract loaded from the repository source of truth."""
import json
from pathlib import Path
from typing import Any, Dict, Set

_STYLE_CONTRACT_PATH = Path(__file__).resolve().parents[3] / "shared" / "a2ui-style-contract.json"
STYLE_CONTRACT: Dict[str, Any] = json.loads(_STYLE_CONTRACT_PATH.read_text(encoding="utf-8"))


def supported_class_names() -> Set[str]:
    contract = STYLE_CONTRACT
    classes = set(contract.get("classes", []))
    classes.update(contract.get("variantClasses", []))
    classes.update(contract.get("responsiveClasses", []))
    effects = contract.get("effects", {})
    classes.update(effects.get("classes", []))
    classes.update(effects.get("groupHoverClasses", []))
    for breakpoint in contract.get("breakpoints", []):
        classes.update(f"{breakpoint}:{name}" for name in contract.get("responsiveVariants", []))

    spacing = contract["spacing"]
    for prefix in spacing["prefixes"]:
        classes.update(f"{prefix}-{token}" for token in spacing["tokens"])
    for prefix in spacing.get("autoPrefixes", []):
        classes.add(f"{prefix}-auto")
    for breakpoint in contract.get("breakpoints", []):
        for prefix in spacing.get("responsivePrefixes", []):
            classes.update(f"{breakpoint}:{prefix}-{token}" for token in spacing["tokens"])

    colors = contract["colors"]
    color_names = list(colors.get("literal", []))
    color_names.extend(f"{family}-{shade}" for family in colors["families"] for shade in colors["shades"])
    for utility in colors["utilities"]:
        classes.update(f"{utility}-{color}" for color in color_names)
    for utility in colors.get("hoverUtilities", []):
        classes.update(f"hover:{utility}-{color}" for color in color_names)
    for utility, alpha in colors.get("alpha", {}).items():
        classes.update(
            f"{utility}-{color}/{opacity}"
            for color in alpha["colors"]
            for opacity in alpha["opacities"]
        )
    return classes


def style_contract_prompt() -> str:
    """Render a compact, exact description of the shared class allowlist."""
    contract = STYLE_CONTRACT
    spacing = contract["spacing"]
    colors = contract["colors"]
    effects = contract.get("effects", {})
    lines = [
        f"- Base utilities: {', '.join(sorted(contract.get('classes', [])))}.",
        (
            f"- Spacing utilities: {', '.join(spacing['prefixes'])}-"
            f"{{{','.join(spacing['tokens'])}}}; auto values: "
            f"{', '.join(f'{prefix}-auto' for prefix in spacing.get('autoPrefixes', []))}. "
            "Use only these spacing tokens; no arbitrary values."
        ),
        (
            f"- Responsive spacing: breakpoints {{{','.join(contract.get('breakpoints', []))}}} "
            f"with prefixes {{{','.join(spacing.get('responsivePrefixes', []))}}} "
            f"and tokens {{{','.join(spacing['tokens'])}}}."
        ),
        (
            f"- Colors: {{{','.join(colors.get('utilities', []))}}}-"
            f"{{{','.join(colors.get('literal', []))}, "
            f"{','.join(colors.get('families', []))}-"
            f"{{{','.join(colors.get('shades', []))}}}}}; "
            f"hover utilities: {{{','.join(colors.get('hoverUtilities', []))}}}."
        ),
        (
            "- Explicit variants: "
            f"{', '.join(sorted(contract.get('variantClasses', [])))}."
        ),
        (
            "- Responsive variants: "
            + ", ".join(
                f"{breakpoint}:{name}"
                for breakpoint in contract.get("breakpoints", [])
                for name in contract.get("responsiveVariants", [])
            )
            + "."
        ),
    ]
    alpha_classes = [
        f"{utility}-{color}/{opacity}"
        for utility, alpha in colors.get("alpha", {}).items()
        for color in alpha["colors"]
        for opacity in alpha["opacities"]
    ]
    if alpha_classes:
        lines.append(f"- Alpha colors: {', '.join(alpha_classes)}.")
    if effects.get("classes"):
        lines.append(f"- Effects/group marker: {', '.join(effects['classes'])}.")
    if effects.get("groupHoverClasses"):
        lines.append(
            f"- Allowed group-hover utilities: {', '.join(effects['groupHoverClasses'])}."
        )
    return "\n".join(lines)
