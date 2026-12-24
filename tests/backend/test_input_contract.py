from backend.app.agent.validators.a2ui_validator import A2UIValidator


def _message(props):
    return {
        "version": "1.0",
        "createSurface": {
            "surfaceId": "input-test",
            "components": [
                {"id": "root", "component": "Container", "children": ["section"]},
                {"id": "section", "component": "Container", "children": ["field"]},
                {"id": "field", "component": "Input", "props": props},
            ],
            "dataModel": {"auth": {"email": "", "remember": False}},
        },
    }


def test_input_accepts_nested_data_path_and_checkbox_type():
    assert A2UIValidator.validate_message(_message({
        "type": "checkbox",
        "dataPath": "auth.remember",
    })) == (True, None)


def test_input_rejects_empty_data_path():
    valid, error = A2UIValidator.validate_message(_message({"dataPath": ""}))
    assert not valid
    assert "dataPath must be a non-empty string" in error
