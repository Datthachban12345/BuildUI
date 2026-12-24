from backend.app.agent.generators.live_assembly import chunk_create_surface
from backend.app.agent.model_adapters.base import make_trimmed_context
from backend.app.agent.model_adapters.openrouter_adapter import _normalize_create_surface
from backend.app.agent.validators.a2ui_validator import A2UIValidator
from backend.app.agent.validators.surface_css import MAX_SURFACE_CSS_CHARS, validate_surface_css


def _create_surface(styles):
    return {
        "version": "1.0",
        "createSurface": {
            "surfaceId": "css-test",
            "catalogId": "astryx-web-v1",
            "styles": styles,
            "components": [
                {"id": "root", "component": "Container", "children": ["hero"]},
                {"id": "hero", "component": "Container"},
            ],
        },
    }


def test_surface_css_accepts_scoped_design_rules_and_responsive_rules():
    styles = """
    [data-a2ui-id="hero"] { color: rebeccapurple; display: inline; }
    .card:hover { text-decoration: line-through; }
    @media (max-width: 640px) { .card { font-family: Georgia, serif; } }
    """

    assert validate_surface_css(styles) is None
    assert A2UIValidator.validate_message(_create_surface(styles)) == (True, None)


def test_surface_css_rejects_selectors_that_escape_the_canvas_scope():
    for selector in ("body .card", "html .card", ":root .card", ":host .card", ":global(.card)"):
        assert "outside the A2UI surface" in validate_surface_css(f"{selector} {{ color: red; }}")

    assert validate_surface_css(".body { color: red; }") is None
    assert validate_surface_css('[data-label="body"] { color: red; }') is None


def test_surface_css_rejects_external_resources_and_global_imports():
    assert "external resources" in validate_surface_css(
        ".card { background-image: url(https://example.com/image.png); }"
    )
    assert "unsupported at-rule" in validate_surface_css(
        "@import url(https://example.com/styles.css);"
    )
    assert "unsupported at-rule" in validate_surface_css(
        "@font-face { font-family: remote; src: url(https://example.com/font.woff2); }"
    )


def test_surface_css_rejects_invalid_input_and_oversized_stylesheets():
    assert "CSS string" in validate_surface_css(None)
    assert "invalid CSS declaration" in validate_surface_css(".card { color red; }")
    assert "character limit" in validate_surface_css(" " * (MAX_SURFACE_CSS_CHARS + 1))


def test_css_only_component_update_is_valid():
    message = {
        "version": "1.0",
        "updateComponents": {
            "surfaceId": "css-test",
            "components": [],
            "styles": ".card { text-decoration: line-through; }",
        },
    }

    assert A2UIValidator.validate_message(message) == (True, None)


def test_create_surface_normalization_preserves_styles():
    styles = '[data-a2ui-id="hero"] { font-family: Georgia, serif; }'

    normalized = _normalize_create_surface(_create_surface(styles))

    assert normalized["createSurface"]["styles"] == styles
    assert A2UIValidator.validate_message(normalized) == (True, None)


def test_current_stylesheet_is_included_in_edit_context():
    styles = '[data-a2ui-id="hero"] { font-family: Georgia, serif; }'

    context = make_trimmed_context("css-test", {"styles": styles})

    assert context["styles"] == styles


def test_visual_quality_finding_is_included_in_edit_context():
    context = make_trimmed_context("css-test", {
        "visual_quality": {
            "overall": 68,
            "viewport": "mobile",
            "categories": [
                {"name": "Bố cục", "score": 45, "finding": "Nội dung rộng hơn canvas 18px"},
            ],
        },
    })

    assert context["visual_quality"]["overall"] == 68
    assert context["visual_quality"]["viewport"] == "mobile"
    assert "18px" in context["visual_quality"]["categories"][0]["finding"]


def test_live_assembly_carries_styles_on_skeleton_not_component_blocks():
    styles = ".card { color: rebeccapurple; }"
    message = {
        "version": "1.0",
        "createSurface": {
            "surfaceId": "live-css",
            "catalogId": "astryx-web-v1",
            "styles": styles,
            "components": [
                {"id": "root", "component": "Container", "children": ["navbar", "hero"]},
                {"id": "navbar", "component": "Container"},
                {"id": "hero", "component": "Container"},
            ],
        },
    }

    blocks = chunk_create_surface(message)

    assert blocks[0]["createSurface"]["styles"] == styles
    assert len(blocks) == 3
    assert all("styles" not in block["updateComponents"] for block in blocks[1:])
