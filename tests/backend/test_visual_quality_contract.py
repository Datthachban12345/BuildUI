def test_visual_quality_contract_is_documented_by_frontend_types():
    # The visual score is intentionally computed from rendered DOM, not from
    # prompt keywords or model-generated claims.
    from pathlib import Path

    source = (
        Path(__file__).resolve().parents[2]
        / "frontend"
        / "src"
        / "a2ui"
        / "renderer"
        / "visual-quality.ts"
    ).read_text(encoding="utf-8")

    assert "assessVisualQuality" in source
    assert "horizontalOverflow" in source
    assert "contrastRatio" in source
    assert "h1s.length" in source
