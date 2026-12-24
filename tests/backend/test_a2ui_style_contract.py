import json
import subprocess
from pathlib import Path

from backend.app.agent.prompts.apple_designer import AppleDesignerPrompt
from backend.app.agent.style_contract import STYLE_CONTRACT, supported_class_names
from backend.app.agent.validators.a2ui_validator import A2UIValidator


PROJECT_ROOT = Path(__file__).resolve().parents[2]


def test_effect_utilities_are_allowed_and_compiled_from_shared_contract():
    expected_classes = {
        "group",
        "transition-all",
        "duration-200",
        "group-hover:text-zinc-900",
        "group-hover:scale-105",
    }
    assert expected_classes <= supported_class_names()

    message = {
        "version": "1.0",
        "createSurface": {
            "surfaceId": "style-contract-test",
            "catalogId": "astryx-web-v1",
            "components": [
                {"id": "root", "component": "Container", "children": ["label"]},
                {
                    "id": "label",
                    "component": "Text",
                    "props": {
                        "text": "Allowed effects",
                        "className": "group transition-all duration-200 group-hover:text-zinc-900 group-hover:scale-105",
                    },
                },
            ],
        },
    }
    assert A2UIValidator.validate_message(message) == (True, None)

    message["createSurface"]["components"][1]["props"]["className"] = (
        "group-hover:text-purple-950"
    )
    valid, error = A2UIValidator.validate_message(message)
    assert not valid
    assert "unsupported utility" in error


def test_prompt_and_tailwind_safelist_are_generated_from_style_contract():
    prompt = AppleDesignerPrompt.system()
    assert "{{A2UI_STYLE_CONTRACT}}" not in prompt
    assert "Remote resources are permitted only as direct HTTPS sources on" in prompt
    assert "Leave `src` empty" in prompt
    assert "retrieves a matching reusable image after generation" in prompt
    assert "Do not invent or hardcode" in prompt
    assert "Do not use global resets, `@import`, `@font-face`, `url()`" in prompt
    for token in STYLE_CONTRACT["effects"]["classes"]:
        assert token in prompt
    for token in STYLE_CONTRACT["effects"]["groupHoverClasses"]:
        assert token in prompt

    script = (
        "import config from './frontend/tailwind.config.js';"
        "process.stdout.write(JSON.stringify(config.safelist.filter(x => typeof x === 'string')));"
    )
    output = subprocess.run(
        ["node", "--input-type=module", "-e", script],
        cwd=PROJECT_ROOT,
        check=True,
        capture_output=True,
        text=True,
    )
    compiled_allowlist = set(json.loads(output.stdout))
    assert supported_class_names() <= compiled_allowlist
