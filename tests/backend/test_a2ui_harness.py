import json
import pytest
from pathlib import Path
from backend.app.agent.validators.a2ui_validator import A2UIValidator, ASTRYX_ALLOWED_COMPONENTS
from backend.app.agent.planners.ui_planner import UIPlanner
from backend.app.agent.generators.a2ui_generator import A2UIGenerator
from backend.app.agent.validators.design_validator import assess_required_feature_issues

def test_a2ui_validator_valid():
    msg = {
        "version": "1.0",
        "createSurface": {
            "surfaceId": "test-surface",
            "catalogId": "astryx-web-v1",
            "title": "Test Title",
            "components": [
                {"id": "root", "component": "Container", "children": ["t1"]},
                {"id": "t1", "component": "Heading", "props": {"level": 1, "text": "Hello World"}}
            ],
            "dataModel": {"count": 0}
        }
    }
    valid, err = A2UIValidator.validate_message(msg)
    assert valid is True
    assert err is None

def test_a2ui_validator_reject_unsupported_component():
    msg = {
        "version": "1.0",
        "createSurface": {
            "surfaceId": "test-surface",
            "catalogId": "astryx-web-v1",
            "components": [
                {"id": "malicious", "component": "UnregisteredScriptTag", "props": {}}
            ]
        }
    }
    valid, err = A2UIValidator.validate_message(msg)
    assert valid is False
    assert "not permitted by Astryx Catalog" in err

def test_a2ui_validator_reject_duplicate_ids():
    msg = {
        "version": "1.0",
        "createSurface": {
            "surfaceId": "test-surface",
            "catalogId": "astryx-web-v1",
            "components": [
                {"id": "c1", "component": "Heading"},
                {"id": "c1", "component": "Text"}
            ]
        }
    }
    valid, err = A2UIValidator.validate_message(msg)
    assert valid is False
    assert "Duplicate component id" in err


def test_a2ui_validator_rejects_form_input_directly_under_root():
    msg = {
        "version": "1.0",
        "createSurface": {
            "surfaceId": "test-surface",
            "components": [
                {"id": "root", "component": "Container", "children": ["footer", "email"]},
                {"id": "footer", "component": "Container"},
                {"id": "email", "component": "Input", "props": {"type": "email"}},
            ],
        },
    }

    valid, err = A2UIValidator.validate_message(msg)

    assert not valid
    assert "Input 'email' is a direct child of root" in err


def test_progress_plan_is_operation_oriented():
    steps = UIPlanner.create_generation_plan("brief")
    assert len(steps) >= 4
    assert any("Agent" in step for step in steps)
    assert not any("bảng giá" in step.lower() or "form liên hệ" in step.lower() for step in steps)

def test_chart_requires_nonempty_data_bound_records():
    message = {
        "version": "1.0",
        "createSurface": {
            "surfaceId": "test-surface",
            "catalogId": "astryx-web-v1",
            "components": [
                {"id": "root", "component": "Container", "children": ["chart"]},
                {
                    "id": "chart",
                    "component": "Chart",
                    "props": {
                        "chartType": "bar",
                        "dataPath": "weekly",
                        "labelKey": "week",
                        "valueKey": "done",
                    },
                },
            ],
            "dataModel": {"weekly": [{"week": "Tuần 1", "done": 4}]},
        },
    }
    assert A2UIValidator.validate_message(message) == (True, None)

    message["createSurface"]["dataModel"]["weekly"] = [{"week": "Tuần 1", "done": -1}]
    valid, error = A2UIValidator.validate_message(message)
    assert not valid
    assert "non-negative numbers" in error

    message["createSurface"]["dataModel"]["weekly"] = []
    valid, error = A2UIValidator.validate_message(message)
    assert not valid
    assert "non-empty dataModel array" in error

    message["createSurface"]["dataModel"]["weekly"] = [{"week": "", "done": 4}]
    valid, error = A2UIValidator.validate_message(message)
    assert not valid
    assert "labels must be non-empty" in error


def test_update_components_chart_requires_valid_data_model():
    message = {
        "version": "1.0",
        "updateComponents": {
            "surfaceId": "test-surface",
            "components": [
                {
                    "id": "chart",
                    "component": "Chart",
                    "props": {
                        "chartType": "donut",
                        "dataPath": "purchaseRatio",
                        "labelKey": "package",
                        "valueKey": "ratio",
                    },
                },
            ],
            "dataModel": {
                "purchaseRatio": [
                    {"package": "Cơ bản", "ratio": 30},
                    {"package": "Tiêu chuẩn", "ratio": 50},
                    {"package": "Đặc biệt", "ratio": 20},
                ],
            },
        },
    }
    assert A2UIValidator.validate_message(message) == (True, None)

    message["updateComponents"]["dataModel"]["purchaseRatio"][0]["ratio"] = -1
    valid, error = A2UIValidator.validate_message(message)
    assert not valid
    assert "non-negative numbers" in error


def test_update_components_chart_rejects_missing_data():
    message = {
        "version": "1.0",
        "updateComponents": {
            "surfaceId": "test-surface",
            "components": [
                {
                    "id": "chart",
                    "component": "Chart",
                    "props": {
                        "chartType": "donut",
                        "dataPath": "purchaseRatio",
                        "labelKey": "package",
                        "valueKey": "ratio",
                    },
                },
            ],
        },
    }
    valid, error = A2UIValidator.validate_message(message)
    assert not valid
    assert "non-empty dataModel array" in error


def test_explicit_chart_requirements_are_reported_when_missing():
    message = {
        "version": "1.0",
        "createSurface": {
            "components": [
                {"id": "root", "component": "Container", "children": ["sidebar", "main-layout"]},
                {"id": "sidebar", "component": "Container"},
                {"id": "main-layout", "component": "Container"},
            ],
        },
    }
    issues = assess_required_feature_issues(
        message,
        "Dashboard có hai biểu đồ: tiến độ công việc theo tuần và phân bổ theo trạng thái",
    )
    assert any("requests 2 chart(s)" in issue for issue in issues)

def test_design_quality_does_not_infer_dashboard_shell_from_prompt_keywords():
    message = {
        "version": "1.0",
        "createSurface": {
            "components": [
                {"id": "root", "component": "Container", "children": ["header"]},
                {"id": "header", "component": "Row"},
            ],
        },
    }
    issues = assess_required_feature_issues(message, "Dashboard dự án")
    assert not any("app shell" in issue for issue in issues)

def test_fixture_integrity():
    fixture_dir = Path(__file__).resolve().parent.parent / "fixtures" / "a2ui"
    with open(fixture_dir / "landing_page_fixture.json", "r", encoding="utf-8") as f:
        landing_fixture = json.load(f)
    valid, err = A2UIValidator.validate_message(landing_fixture)
    assert valid is True, f"Landing fixture invalid: {err}"

    with open(fixture_dir / "data_table_fixture.json", "r", encoding="utf-8") as f:
        data_fixture = json.load(f)
    valid, err = A2UIValidator.validate_message(data_fixture)
    assert valid is True, f"Data table fixture invalid: {err}"

if __name__ == "__main__":
    test_a2ui_validator_valid()
    test_a2ui_validator_reject_unsupported_component()
    test_a2ui_validator_reject_duplicate_ids()
    test_ui_planner()
    test_deterministic_generator_validity()
    test_fixture_integrity()
    print("ALL HARNESS & VALIDATOR UNIT TESTS PASSED: 100%!")
