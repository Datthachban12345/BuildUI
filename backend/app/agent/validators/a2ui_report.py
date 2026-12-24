"""Structured validation, safe normalization, and non-blocking findings.

The legacy validator remains strict for existing callers. Generation uses this
module to distinguish renderer/security failures from recoverable design advice.
"""
from copy import deepcopy
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from .a2ui_validator import (
    ASTRYX_ALLOWED_COMPONENTS,
    A2UIValidator,
    _validate_action,
    _validate_component_props,
)
from .design_validator import (
    assess_content_integrity_issues,
    assess_design_quality,
    assess_required_feature_issues,
)
from ..catalog import DESIGN_CONSTRAINTS


@dataclass
class NormalizationRecord:
    code: str
    path: str
    before: Any
    after: Any
    reason: str

    def as_dict(self) -> Dict[str, Any]:
        return {
            "code": self.code,
            "path": self.path,
            "before": self.before,
            "after": self.after,
            "reason": self.reason,
        }


@dataclass
class ValidationFinding:
    level: str
    code: str
    message: str
    component_id: Optional[str] = None
    path: Optional[str] = None
    repair_guidance: Optional[str] = None

    def as_dict(self) -> Dict[str, Any]:
        value = {
            "level": self.level,
            "code": self.code,
            "message": self.message,
        }
        if self.component_id:
            value["componentId"] = self.component_id
        if self.path:
            value["path"] = self.path
        if self.repair_guidance:
            value["repairGuidance"] = self.repair_guidance
        return value


@dataclass
class ValidationReport:
    candidate: Dict[str, Any]
    hard_errors: List[Dict[str, Any]] = field(default_factory=list)
    findings: List[ValidationFinding] = field(default_factory=list)
    normalizations: List[NormalizationRecord] = field(default_factory=list)

    @property
    def valid(self) -> bool:
        return not self.hard_errors

    def finding_messages(self) -> List[str]:
        return [finding.message for finding in self.findings]


def _component_id(error: str) -> Optional[str]:
    marker = "Component '"
    if marker not in error:
        return None
    rest = error.split(marker, 1)[1]
    return rest.split("'", 1)[0] or None


def _soft_finding(error: str) -> Optional[ValidationFinding]:
    """Classify recoverable design issues without weakening safety errors."""
    component_id = _component_id(error)
    lowered = error.lower()

    if "grid.props.cols must be" in lowered or "responsive cols" in lowered:
        level = "critical_warning" if "2 or more children" in lowered else "warning"
        return ValidationFinding(
            level=level,
            code="responsive_intent_missing",
            component_id=component_id,
            message=error,
            repair_guidance="Use a mobile-first cols map when the content needs responsive reflow; preserve the authored layout if the scalar count is intentional.",
        )
    if "grid '" in lowered and "requests" in lowered and "content needs" in lowered:
        return ValidationFinding(
            level="critical_warning",
            code="grid_content_fit",
            component_id=component_id,
            message=error,
            repair_guidance="Render the candidate, then consider fewer columns or simpler card content if the rendered mobile view is cramped.",
        )
    if "spacing" in lowered and "classname" in lowered:
        return ValidationFinding(
            level="info",
            code="spacing_preference",
            component_id=component_id,
            message=error,
            repair_guidance="Use a supported spacing token when changing the design; do not remove visible content.",
        )
    if "cannot combine maxwidth" in lowered or "cannot combine paddingx" in lowered:
        return ValidationFinding(
            level="warning",
            code="semantic_class_conflict",
            component_id=component_id,
            message=error,
            repair_guidance="Prefer the semantic Container prop, but preserve the candidate if the class is otherwise safe.",
        )
    if "uses unsupported at-rule '@keyframes'" in lowered:
        return ValidationFinding(
            level="warning",
            code="unsupported_safe_animation",
            message=error,
            repair_guidance="Prefer renderer-owned motion tokens; animation preference is non-blocking unless it loads resources or executes unsafe CSS.",
        )
    if "uses unsupported prop 'classname'" in lowered:
        return ValidationFinding(
            level="warning",
            code="class_name_preference",
            component_id=component_id,
            message=error,
            repair_guidance="Keep className inside props and prefer semantic props where available.",
        )
    return None


def _normalize_grid_columns(components: List[Any], path_prefix: str, records: List[NormalizationRecord]) -> None:
    """Expand scalar/omitted Grid column counts without changing the intent.

    A scalar column count means "the same count at every width", so expanding it
    into an explicit constant map preserves the authored layout while making
    the responsive contract explicit. A missing count falls back to the shared
    policy default, which is recorded so the change is visible.
    """
    policy = DESIGN_CONSTRAINTS.get("responsive", {}).get("normalization", {})
    fallback = policy.get("missingColsFallback") or {"base": 1}
    for index, component in enumerate(components):
        if not isinstance(component, dict) or component.get("component") != "Grid":
            continue
        props = component.get("props")
        if not isinstance(props, dict):
            continue
        cols = props.get("cols")
        path = f"{path_prefix}[{index}].props.cols"
        if isinstance(cols, int) and not isinstance(cols, bool) and 1 <= cols <= 4:
            expanded = {breakpoint: cols for breakpoint in ("base", "sm", "md", "lg")}
            props["cols"] = expanded
            records.append(NormalizationRecord(
                code="scalar_cols_expanded",
                path=path,
                before=cols,
                after=expanded,
                reason="A scalar column count applies at every width; expanded into an explicit constant map.",
            ))
        elif cols is None:
            props["cols"] = dict(fallback)
            records.append(NormalizationRecord(
                code="missing_cols_fallback",
                path=path,
                before=None,
                after=dict(fallback),
                reason="Grid had no column count; applied the shared responsive fallback.",
            ))


def normalize_candidate(message: Dict[str, Any]) -> tuple[Dict[str, Any], List[NormalizationRecord]]:
    """Apply only deterministic, intent-preserving fixes.

    This pass intentionally does not invent components, delete nodes, or alter
    authored layout values. Sanitization still handles legacy aliases before it.
    """
    candidate = deepcopy(message)
    records: List[NormalizationRecord] = []
    for action_key in ("createSurface", "updateComponents"):
        payload = candidate.get(action_key)
        if not isinstance(payload, dict):
            continue
        if "updates" in payload and "components" not in payload and isinstance(payload["updates"], list):
            before = payload["updates"]
            payload["components"] = payload.pop("updates")
            records.append(NormalizationRecord(
                code="legacy_updates_alias",
                path=f"{action_key}.updates",
                before=before,
                after=payload["components"],
                reason="The protocol field is components; updates is a deterministic legacy alias.",
            ))
        components = payload.get("components")
        if isinstance(components, list):
            _normalize_grid_columns(components, f"{action_key}.components", records)
    return candidate, records


def _hard_error(message: str, *, component_id: Optional[str] = None, path: Optional[str] = None) -> Dict[str, Any]:
    return {
        "code": "a2ui_validation",
        "path": path,
        "componentId": component_id or _component_id(message),
        "received": None,
        "expected": None,
        "message": message,
        "repairGuidance": "Fix this exact A2UI or requested-content error without deleting other requested content.",
    }


def _collect_component_errors(candidate: Dict[str, Any]) -> List[str]:
    errors: List[str] = []
    for action_key in ("createSurface", "updateComponents"):
        payload = candidate.get(action_key)
        if not isinstance(payload, dict) or not isinstance(payload.get("components"), list):
            continue
        components = payload["components"]
        seen_ids = set()
        for component in components:
            if not isinstance(component, dict):
                errors.append("Each component must be an object")
                continue
            cid = component.get("id")
            ctype = component.get("component")
            if not isinstance(cid, str) or not cid:
                errors.append("Component missing valid 'id'")
                continue
            if cid in seen_ids:
                errors.append(f"Duplicate component id: '{cid}'")
            seen_ids.add(cid)
            if action_key == "createSurface" and ctype not in ASTRYX_ALLOWED_COMPONENTS:
                errors.append(f"Component type '{ctype}' is not permitted by Astryx Catalog")
                continue
            if action_key == "updateComponents" and ctype is not None and ctype not in ASTRYX_ALLOWED_COMPONENTS:
                errors.append(f"Component type '{ctype}' not in Astryx Catalog")
                continue
            props_error = _validate_component_props(component)
            if props_error:
                errors.append(props_error)
            action_error = _validate_action(component)
            if action_error:
                errors.append(action_error)
    return errors


def validate_and_report(message: Dict[str, Any], prompt: str = "") -> ValidationReport:
    candidate, normalizations = normalize_candidate(message)
    valid, error = A2UIValidator.validate_message(candidate)
    report = ValidationReport(candidate=candidate, normalizations=normalizations)
    component_errors = _collect_component_errors(candidate)
    errors = list(dict.fromkeys(component_errors + ([str(error)] if not valid and error else [])))
    for error_message in errors:
        finding = _soft_finding(error_message)
        if finding:
            report.findings.append(finding)
        else:
            report.hard_errors.append(_hard_error(error_message))

    if not report.hard_errors and "createSurface" in candidate:
        content_errors = (
            assess_content_integrity_issues(candidate)
            + assess_required_feature_issues(candidate, prompt)
        )
        report.hard_errors.extend(_hard_error(issue) for issue in content_errors)

    if not report.hard_errors and "createSurface" in candidate:
        for issue in assess_design_quality(candidate, prompt):
            level = "info"
            lowered = issue.lower()
            if "responsive" in lowered or "spacing and width" in lowered or "sibling cards" in lowered:
                level = "warning"
            report.findings.append(ValidationFinding(
                level=level,
                code="design_composition",
                message=issue,
                repair_guidance="Treat this as a design suggestion; preserve requested content and render the candidate.",
            ))
    return report
