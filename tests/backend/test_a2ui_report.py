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


def test_empty_cards_and_missing_requested_sections_block_candidate():
    prompt = (
        "Thêm khu vực sản phẩm bán chạy, chương trình khuyến mãi, "
        "đánh giá của khách hàng và thông tin liên hệ ở cuối trang."
    )
    report = validate_and_report(_surface([
        {"id": "root", "component": "Container", "children": ["navbar", "hero", "categories"]},
        {"id": "navbar", "component": "Container"},
        {"id": "hero", "component": "Container", "children": ["hero-title"]},
        {"id": "hero-title", "component": "Heading", "props": {"text": "Công nghệ hiện đại"}},
        {
            "id": "categories",
            "component": "Container",
            "children": ["categories-title", "categories-grid"],
        },
        {"id": "categories-title", "component": "Heading", "props": {"text": "Danh mục phổ biến"}},
        {
            "id": "categories-grid",
            "component": "Grid",
            "props": {"cols": {"base": 1, "lg": 2}},
            "children": ["empty-card-1", "empty-card-2"],
        },
        {"id": "empty-card-1", "component": "Card"},
        {"id": "empty-card-2", "component": "Card"},
    ]), prompt)

    assert not report.valid
    messages = [error["message"] for error in report.hard_errors]
    assert any("Card 'empty-card-1' has no visible" in message for message in messages)
    assert any("Top-level section 'navbar' has no visible content" in message for message in messages)
    assert any("best-selling products section" in message for message in messages)
    assert any("promotions section" in message for message in messages)
    assert any("customer reviews section" in message for message in messages)
    assert any("footer contact information section" in message for message in messages)


def test_requested_sections_with_visible_content_are_accepted():
    prompt = (
        "Có thanh điều hướng, khu vực sản phẩm bán chạy, chương trình khuyến mãi, "
        "đánh giá của khách hàng và thông tin liên hệ ở cuối trang."
    )
    report = validate_and_report(_surface([
        {"id": "root", "component": "Container", "children": ["navbar", "products", "promotions", "reviews", "footer"]},
        {"id": "navbar", "component": "Container", "children": ["brand"]},
        {"id": "brand", "component": "Text", "props": {"text": "Tech Store"}},
        {"id": "products", "component": "Container", "children": ["products-heading", "product-card"]},
        {"id": "products-heading", "component": "Heading", "props": {"text": "Sản phẩm bán chạy"}},
        {"id": "product-card", "component": "Card", "props": {"title": "Laptop"}},
        {"id": "promotions", "component": "Container", "children": ["promotion-copy"]},
        {"id": "promotion-copy", "component": "Text", "props": {"text": "Ưu đãi mùa hè"}},
        {"id": "reviews", "component": "Container", "children": ["review-copy"]},
        {"id": "review-copy", "component": "Text", "props": {"text": "Đánh giá khách hàng"}},
        {"id": "footer", "component": "Container", "children": ["contact-copy"]},
        {"id": "contact-copy", "component": "Text", "props": {"text": "Thông tin liên hệ"}},
    ]), prompt)

    assert report.valid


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
