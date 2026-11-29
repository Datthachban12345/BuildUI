"""Prompt-aware hierarchy guidance for generation; not a fixed template."""
import re

from ..design.layout_patterns import select_pattern


_CHART_TERMS = ("chart", "graph", "biểu đồ", "đồ thị")
_COUNT_TWO = re.compile(r"\b(?:2|two|hai)\s+(?:biểu đồ|charts?|graphs?|đồ thị)\b", re.IGNORECASE)
_NEGATED_CHART = re.compile(
    r"\b(?:no|without|không(?:\s+cần|\s+có)?)\s+(?:any\s+)?(?:charts?|graphs?|biểu đồ|đồ thị)\b",
    re.IGNORECASE,
)


def requested_chart_count(prompt: str) -> int:
    text = prompt.lower()
    if _NEGATED_CHART.search(text):
        return 0
    if not any(term in text for term in _CHART_TERMS):
        return 0
    return 2 if _COUNT_TWO.search(text) else 1


def build_layout_plan(prompt: str) -> str:
    """Return flexible domain guidance; only dashboards receive a hierarchy sketch."""
    prior, score = select_pattern(prompt)
    if prior.name != "dashboard":
        return (
            f"Layout plan ({prior.name}, confidence {score}): choose the hierarchy and "
            "composition that best fit this request. Treat the prior's directions as "
            "options, not required sections; make layout relationships explicit with "
            "Row, Column, and Grid where useful."
        )

    chart_count = requested_chart_count(prompt)
    requirements = (
        f" The request explicitly needs {chart_count} data-bound Chart component(s); "
        "each must reference a non-empty dataModel array with label and numeric value keys."
        if chart_count else
        " Add Chart components only when the requested task needs visualized data."
    )
    return (
        "Dashboard layout plan (adapt this hierarchy to the brief; do not force "
        "irrelevant widgets):\n"
        "root Container (app shell, flex row)\n"
        "├─ sidebar Container (brand + Column navigation; navigation controls use Button actions)\n"
        "└─ main-layout Container (Column)\n"
        "   ├─ dashboard-header Row (page title + relevant actions)\n"
        "   └─ dashboard-content Column or Grid, composed from the requested data:\n"
        "      metrics -> charts/trends -> rich project/task cards or table as relevant.\n"
        "For project cards, show title, status/deadline, a Progress component and member "
        "Avatar components when those details are requested. Put chart records in dataModel "
        "and bind Chart.dataPath, labelKey and valueKey. Keep the root's direct children "
        "as Containers so Live Assembly can update their blocks."
        f"{requirements}"
    )
