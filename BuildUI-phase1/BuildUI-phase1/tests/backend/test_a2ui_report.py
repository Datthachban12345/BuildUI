from backend.app.agent.validators.a2ui_report import validate_and_report


def _surface(components):
    return {
        "version": "1.0",
        "createSurface": {
            "surfaceId": "report-test",
            "catalogId": "astryx-web-v1",
            "components": components,
        },
    }


def test_hard_tree_error_blocks_candidate():
    report = validate_and_report(_surface([
        {"id": "root", "component": "Container", "children": ["missing"]},
    ]))
    assert not report.valid
    assert report.hard_errors[0]["componentId"] == "root"
    assert report.findings == []


def test_grid_responsive_contract_is_a_finding_and_candidate_is_preserved():
    report = validate_and_report(_surface([
        {"id": "root", "component": "Container", "children": ["grid"]},
        {"id": "grid", "component": "Grid", "props": {"cols": 3}, "children": ["a", "b", "c"]},
        {"id": "a", "component": "Card", "props": {"title": "A"}},
        {"id": "b", "component": "Card", "props": {"title": "B"}},
        {"id": "c", "component": "Card", "props": {"title": "C"}},
    ]))
    assert report.valid
    assert report.candidate["createSurface"]["components"][1]["props"]["cols"] == {
        "base": 3,
        "sm": 3,
        "md": 3,
        "lg": 3,
    }
    assert any(record.code == "scalar_cols_expanded" for record in report.normalizations)


def test_legacy_updates_alias_is_normalized_and_recorded():
    message = {
        "version": "1.0",
        "updateComponents": {
            "surfaceId": "report-test",
            "updates": [{"id": "hero", "props": {"className": "py-8"}}],
        },
    }
    report = validate_and_report(message)
    assert report.valid
    assert report.candidate["updateComponents"]["components"][0]["id"] == "hero"
    assert report.normalizations[0].code == "legacy_updates_alias"
