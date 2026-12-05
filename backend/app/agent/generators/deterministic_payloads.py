"""Prompt-aware deterministic A2UI payloads used when an LLM is unavailable."""
import re
from datetime import date, timedelta
from typing import Any, Dict, List


_TECH_PRODUCTS = [
    "MacBook Pro M4",
    "Dell XPS 15",
    "ASUS ROG Zephyrus",
    "iPhone 17 Pro",
    "Samsung Galaxy S26",
    "iPad Pro M5",
    "Sony WH-1000XM6",
    "Logitech MX Master 4",
]


def _brand_from_prompt(prompt: str) -> str:
    match = re.search(
        r"(?:tên thương hiệu|brand(?: name)?)\s*[:：]\s*([^\n.;]+)",
        prompt,
        re.IGNORECASE,
    )
    return match.group(1).strip(" -*`") if match else ""


def _subject_from_prompt(prompt: str) -> str:
    match = re.search(
        r"(?:website|trang web|landing page|portfolio)\s+(?:cho|về|dành cho)\s+([^,\n.!]+)",
        prompt,
        re.IGNORECASE,
    )
    if not match:
        match = re.search(r"\b(?:bán|kinh doanh|giới thiệu)\s+([^,\n.!]+)", prompt, re.IGNORECASE)
    if not match:
        return "thương hiệu của bạn"
    subject = re.split(r"\s+(?:phong cách|có|với|bao gồm)\s+", match.group(1), maxsplit=1, flags=re.IGNORECASE)[0]
    return subject.strip(" -*`")[:60] or "thương hiệu của bạn"


def _product_names_from_prompt(prompt: str) -> List[str]:
    match = re.search(
        r"(?:tạo ít nhất\s+\d+\s+sản phẩm|dữ liệu mẫu)\s*:?\s*(.*?)(?=\n\s*\*\*\d+[.)]|\Z)",
        prompt,
        re.IGNORECASE | re.DOTALL,
    )
    if match:
        names = [
            re.sub(r"\s+", " ", line.strip().lstrip("-*• ")).strip()
            for line in match.group(1).splitlines()
            if line.strip().startswith(("-", "*", "•"))
        ]
        names = [name for name in names if name and len(name) < 100]
        if names:
            return names[:12]

    lowered = prompt.lower()
    mentioned = [name for name in _TECH_PRODUCTS if name.lower() in lowered]
    return mentioned or _TECH_PRODUCTS


def _category_for_product(name: str) -> str:
    lowered = name.lower()
    if any(token in lowered for token in ("iphone", "galaxy", "phone")):
        return "Điện thoại"
    if any(token in lowered for token in ("ipad", "tablet")):
        return "Máy tính bảng"
    if any(token in lowered for token in ("sony", "headphone", "tai nghe")):
        return "Âm thanh"
    if any(token in lowered for token in ("logitech", "mouse", "chuột")):
        return "Phụ kiện"
    if "rog" in lowered or "gaming" in lowered:
        return "Laptop gaming"
    return "Laptop"


def _message(title: str, components: List[Dict[str, Any]], data_model: Dict[str, Any] | None = None) -> Dict[str, Any]:
    return {
        "version": "1.0",
        "createSurface": {
            "surfaceId": "page-main",
            "catalogId": "astryx-web-v1",
            "title": title,
            "components": components,
            "dataModel": data_model or {},
        },
    }


def _generate_storefront(prompt: str) -> Dict[str, Any]:
    brand = _brand_from_prompt(prompt) or "TechNova"
    names = _product_names_from_prompt(prompt)
    categories = ["Laptop", "Điện thoại", "Tai nghe", "Phụ kiện"]
    components: List[Dict[str, Any]] = [
        {"id": "root", "component": "Container", "props": {"maxWidth": "xl", "className": "bg-white"},
         "children": ["navbar", "hero", "categories", "main-content", "promotion", "reviews", "footer"]},
        {"id": "navbar", "component": "Container", "props": {"maxWidth": "full", "paddingX": "lg", "className": "border-b border-zinc-200 py-4"}, "children": ["navbar-row"]},
        {"id": "navbar-row", "component": "Row", "props": {"justify": "between", "align": "center", "gap": "md"}, "children": ["navbar-brand", "navbar-links", "search-input", "cart-button"]},
        {"id": "navbar-brand", "component": "Heading", "props": {"level": 3, "text": brand, "tone": "accent"}},
        {"id": "navbar-links", "component": "Row", "props": {"gap": "sm"}, "children": ["nav-products", "nav-promotion", "nav-reviews"]},
        {"id": "nav-products", "component": "Button", "props": {"label": "Sản phẩm", "variant": "ghost", "size": "sm", "action": "scroll_to", "actionPayload": {"targetId": "main-content"}}},
        {"id": "nav-promotion", "component": "Button", "props": {"label": "Ưu đãi", "variant": "ghost", "size": "sm", "action": "scroll_to", "actionPayload": {"targetId": "promotion"}}},
        {"id": "nav-reviews", "component": "Button", "props": {"label": "Đánh giá", "variant": "ghost", "size": "sm", "action": "scroll_to", "actionPayload": {"targetId": "reviews"}}},
        {"id": "search-input", "component": "Input", "props": {"placeholder": "Tìm laptop, điện thoại...", "dataPath": "searchQuery"}},
        {"id": "cart-button", "component": "Button", "props": {"label": "Giỏ hàng", "dataPath": "cartCount", "showValue": True, "variant": "primary", "size": "sm", "action": "submit_form", "actionPayload": {"formId": "cart"}}},
        {"id": "hero", "component": "Container", "props": {"maxWidth": "full", "paddingX": "lg", "className": "bg-zinc-950 py-20"}, "children": ["hero-kicker", "hero-title", "hero-description", "hero-cta"]},
        {"id": "hero-kicker", "component": "Badge", "props": {"label": "CÔNG NGHỆ TUYỂN CHỌN", "variant": "success"}},
        {"id": "hero-title", "component": "Heading", "props": {"level": 1, "text": "Thiết bị tốt hơn cho nhịp sống hiện đại", "tone": "inverse"}},
        {"id": "hero-description", "component": "Text", "props": {"text": f"Khám phá laptop, điện thoại, tai nghe và phụ kiện chính hãng từ {brand}.", "tone": "inverse", "size": "lg"}},
        {"id": "hero-cta", "component": "Button", "props": {"label": "Khám phá sản phẩm", "variant": "primary", "size": "lg", "action": "scroll_to", "actionPayload": {"targetId": "main-content"}}},
        {"id": "categories", "component": "Container", "props": {"maxWidth": "xl", "paddingX": "lg", "className": "bg-zinc-50 py-16"}, "children": ["categories-title", "categories-grid"]},
        {"id": "categories-title", "component": "Heading", "props": {"level": 2, "text": "Mua sắm theo danh mục"}},
        {"id": "categories-grid", "component": "Grid", "props": {"cols": {"base": 1, "sm": 2, "lg": 4}, "gap": "md"}, "children": [f"category-{i + 1}" for i in range(4)]},
        {"id": "main-content", "component": "Container", "props": {"maxWidth": "xl", "paddingX": "lg", "className": "py-20"}, "children": ["catalog-title", "catalog-description", "product-grid"]},
        {"id": "catalog-title", "component": "Heading", "props": {"level": 2, "text": "Sản phẩm bán chạy"}},
        {"id": "catalog-description", "component": "Text", "props": {"text": "Thiết bị được chọn kỹ, giao nhanh và hỗ trợ tận tâm."}},
        {"id": "product-grid", "component": "Grid", "props": {"cols": {"base": 1, "sm": 2, "lg": 4}, "gap": "lg"}, "children": [f"product-{i + 1}" for i in range(len(names))]},
        {"id": "promotion", "component": "Container", "props": {"maxWidth": "xl", "paddingX": "lg", "className": "bg-blue-50 py-16"}, "children": ["promotion-card"]},
        {"id": "promotion-card", "component": "Card", "props": {"title": "Ưu đãi công nghệ trong tuần", "description": "Giảm đến 20% cho sản phẩm chọn lọc và miễn phí giao hàng toàn quốc.", "variant": "soft"}, "children": ["promotion-cta"]},
        {"id": "promotion-cta", "component": "Button", "props": {"label": "Xem ưu đãi", "variant": "primary", "action": "scroll_to", "actionPayload": {"targetId": "main-content"}}},
        {"id": "reviews", "component": "Container", "props": {"maxWidth": "xl", "paddingX": "lg", "className": "py-20"}, "children": ["reviews-title", "reviews-grid"]},
        {"id": "reviews-title", "component": "Heading", "props": {"level": 2, "text": "Khách hàng nói gì"}},
        {"id": "reviews-grid", "component": "Grid", "props": {"cols": {"base": 1, "md": 3}, "gap": "md"}, "children": ["review-1", "review-2", "review-3"]},
        {"id": "review-1", "component": "Card", "props": {"title": "Minh Anh · 5/5", "description": "Tư vấn nhanh, máy đúng mô tả và đóng gói rất kỹ.", "variant": "outline"}},
        {"id": "review-2", "component": "Card", "props": {"title": "Hoàng Nam · 5/5", "description": "Tìm được laptop phù hợp, giao hàng đúng hẹn.", "variant": "outline"}},
        {"id": "review-3", "component": "Card", "props": {"title": "Thảo Vy · 5/5", "description": "Tai nghe chính hãng, trải nghiệm mua sắm rõ ràng.", "variant": "outline"}},
        {"id": "footer", "component": "Container", "props": {"maxWidth": "xl", "paddingX": "lg", "className": "bg-zinc-950 py-12"}, "children": ["footer-brand", "footer-contact"]},
        {"id": "footer-brand", "component": "Heading", "props": {"level": 3, "text": brand, "tone": "inverse"}},
        {"id": "footer-contact", "component": "Text", "props": {"text": "Hỗ trợ: 1900 6868 · hello@technova.vn · Hà Nội và TP. Hồ Chí Minh", "tone": "inverse"}},
    ]

    for index, category in enumerate(categories, start=1):
        components.extend([
            {"id": f"category-{index}", "component": "Card", "props": {"title": category, "description": "Khám phá lựa chọn phù hợp", "variant": "default"}, "children": [f"category-{index}-action"]},
            {"id": f"category-{index}-action", "component": "Button", "props": {"label": "Xem danh mục", "variant": "ghost", "size": "sm", "action": "scroll_to", "actionPayload": {"targetId": "main-content"}}},
        ])

    products = []
    for index, name in enumerate(names, start=1):
        category = _category_for_product(name)
        original = 12990000 + index * 1700000
        sale = original - 1500000
        components.extend([
            {"id": f"product-{index}", "component": "Card", "props": {"title": name, "description": f"{category} · Chính hãng, bảo hành đầy đủ", "variant": "default"}, "children": [f"product-image-{index}", f"product-category-{index}", f"product-original-{index}", f"product-sale-{index}", f"product-buy-{index}"]},
            {"id": f"product-image-{index}", "component": "Image", "props": {"alt": name, "ratio": "square", "fit": "contain"}},
            {"id": f"product-category-{index}", "component": "Badge", "props": {"label": category, "variant": "default"}},
            {"id": f"product-original-{index}", "component": "Text", "props": {"text": f"Giá niêm yết: {original:,}₫", "size": "sm", "tone": "muted"}},
            {"id": f"product-sale-{index}", "component": "Text", "props": {"text": f"Giá ưu đãi: {sale:,}₫", "size": "lg", "weight": "semibold", "tone": "accent"}},
            {"id": f"product-buy-{index}", "component": "Button", "props": {"label": "Thêm vào giỏ hàng", "variant": "primary", "size": "sm", "action": "submit_form", "actionPayload": {"formId": "cart", "productId": index, "productName": name, "price": sale}}},
        ])
        products.append({"id": index, "name": name, "category": category, "originalPrice": original, "salePrice": sale})

    return _message(f"{brand} - Thiết bị công nghệ", components, {
        "searchQuery": "", "cartCount": 0, "products": products,
        "categories": categories, "promotion": {"discount": "20%"}, "reviews": [
            {"name": "Minh Anh", "rating": 5}, {"name": "Hoàng Nam", "rating": 5}, {"name": "Thảo Vy", "rating": 5},
        ],
    })


def _generate_dashboard() -> Dict[str, Any]:
    projects = [
        {
            "id": "project-1",
            "title": "Nền tảng học trực tuyến",
            "description": "Ra mắt trải nghiệm học tập mới cho học viên.",
            "progress": 72,
            "status": "Đang thực hiện",
            "deadline": (date.today() + timedelta(days=12)).strftime("%d/%m/%Y"),
            "members": [("An Nguyễn", "AN"), ("Minh Trần", "MT"), ("Linh Phạm", "LP")],
        },
        {
            "id": "project-2",
            "title": "Ứng dụng quản lý chi tiêu",
            "description": "Hoàn thiện báo cáo và đồng bộ giao dịch.",
            "progress": 48,
            "status": "Cần theo dõi",
            "deadline": (date.today() + timedelta(days=19)).strftime("%d/%m/%Y"),
            "members": [("Hà Lê", "HL"), ("Quân Võ", "QV")],
        },
        {
            "id": "project-3",
            "title": "Website thương hiệu mới",
            "description": "Chuẩn bị nội dung và bàn giao thiết kế.",
            "progress": 91,
            "status": "Gần hoàn tất",
            "deadline": (date.today() + timedelta(days=5)).strftime("%d/%m/%Y"),
            "members": [("Vy Đặng", "VĐ"), ("An Nguyễn", "AN")],
        },
    ]

    components: List[Dict[str, Any]] = [
        {
            "id": "root",
            "component": "Container",
            "props": {"maxWidth": "full", "className": "flex flex-col md:flex-row min-h-screen bg-zinc-50"},
            "children": ["sidebar", "main-layout"],
        },
        {
            "id": "sidebar",
            "component": "Container",
            "props": {"className": "border-r border-zinc-200 bg-white p-6 space-y-8 md:w-1/4 shrink-0"},
            "children": ["sidebar-brand", "sidebar-nav"],
        },
        {"id": "sidebar-brand", "component": "Heading", "props": {"level": 3, "text": "Astryx Studio"}},
        {
            "id": "sidebar-nav",
            "component": "Column",
            "props": {"gap": "sm"},
            "children": ["nav-overview", "nav-projects", "nav-analytics"],
        },
        {
            "id": "nav-overview",
            "component": "Button",
            "props": {"label": "Tổng quan", "variant": "secondary", "size": "sm", "action": "scroll_to", "actionPayload": {"targetId": "metrics-grid"}},
        },
        {
            "id": "nav-projects",
            "component": "Button",
            "props": {"label": "Dự án", "variant": "ghost", "size": "sm", "action": "scroll_to", "actionPayload": {"targetId": "projects-section"}},
        },
        {
            "id": "nav-analytics",
            "component": "Button",
            "props": {"label": "Phân tích", "variant": "ghost", "size": "sm", "action": "scroll_to", "actionPayload": {"targetId": "chart-grid"}},
        },
        {
            "id": "main-layout",
            "component": "Container",
            "props": {"className": "flex-1 min-w-0 p-6 md:p-8"},
            "children": ["dashboard-header", "dashboard-content"],
        },
        {
            "id": "dashboard-header",
            "component": "Row",
            "props": {"justify": "between", "align": "center", "gap": "md", "className": "mb-8"},
            "children": ["header-copy", "header-action"],
        },
        {
            "id": "header-copy",
            "component": "Column",
            "props": {"gap": "sm"},
            "children": ["header-title", "header-description"],
        },
        {"id": "header-title", "component": "Heading", "props": {"level": 1, "text": "Không gian dự án"}},
        {"id": "header-description", "component": "Text", "props": {"text": "Theo dõi tiến độ, thành viên và các mốc quan trọng."}},
        {
            "id": "header-action",
            "component": "Button",
            "props": {"label": "Xem dự án", "variant": "primary", "size": "md", "action": "scroll_to", "actionPayload": {"targetId": "projects-section"}},
        },
        {
            "id": "dashboard-content",
            "component": "Column",
            "props": {"gap": "lg"},
            "children": ["metrics-grid", "chart-grid", "projects-section", "activity-card"],
        },
        {
            "id": "metrics-grid",
            "component": "Grid",
            "props": {"cols": {"base": 1, "sm": 2, "lg": 3}, "gap": "md"},
            "children": ["metric-1", "metric-2", "metric-3"],
        },
        {"id": "metric-1", "component": "MetricsCard", "props": {"label": "Tổng dự án", "value": "12", "change": "+2 tháng này", "trend": "up"}},
        {"id": "metric-2", "component": "MetricsCard", "props": {"label": "Đang thực hiện", "value": "8", "change": "67% tổng số", "trend": "up"}},
        {"id": "metric-3", "component": "MetricsCard", "props": {"label": "Hoàn thành đúng hạn", "value": "94%", "change": "+6%", "trend": "up"}},
        {
            "id": "chart-grid",
            "component": "Grid",
            "props": {"cols": {"base": 1, "lg": 2}, "gap": "md"},
            "children": ["weekly-chart", "status-chart"],
        },
        {
            "id": "weekly-chart",
            "component": "Chart",
            "props": {"chartType": "bar", "title": "Tiến độ công việc theo tuần", "dataPath": "weeklyProgress", "labelKey": "week", "valueKey": "completed"},
        },
        {
            "id": "status-chart",
            "component": "Chart",
            "props": {"chartType": "donut", "title": "Phân bổ công việc theo trạng thái", "dataPath": "statusDistribution", "labelKey": "status", "valueKey": "count"},
        },
        {
            "id": "projects-section",
            "component": "Column",
            "props": {"gap": "md"},
            "children": ["projects-heading", "project-grid"],
        },
        {"id": "projects-heading", "component": "Heading", "props": {"level": 2, "text": "Dự án nổi bật"}},
        {
            "id": "project-grid",
            "component": "Grid",
            "props": {"cols": {"base": 1, "lg": 2}, "gap": "md"},
            "children": [project["id"] for project in projects],
        },
    ]

    for project in projects:
        project_id = project["id"]
        row_id = f"{project_id}-meta"
        progress_id = f"{project_id}-progress"
        members_id = f"{project_id}-members"
        status_variant = (
            "warning" if project["status"] == "Cần theo dõi"
            else "success" if project["status"] == "Gần hoàn tất"
            else "default"
        )
        member_ids = [f"{project_id}-member-{index + 1}" for index in range(len(project["members"]))]
        components.extend([
            {
                "id": project_id,
                "component": "Card",
                "props": {"title": project["title"], "description": project["description"]},
                "children": [row_id, progress_id, members_id],
            },
            {
                "id": row_id,
                "component": "Row",
                "props": {"justify": "between", "align": "center", "gap": "sm"},
                "children": [f"{project_id}-status", f"{project_id}-deadline"],
            },
            {
                "id": f"{project_id}-status",
                "component": "Badge",
                "props": {"label": project["status"], "variant": status_variant},
            },
            {"id": f"{project_id}-deadline", "component": "Text", "props": {"text": f"Hạn {project['deadline']}", "size": "xs"}},
            {
                "id": progress_id,
                "component": "Progress",
                "props": {"value": project["progress"], "label": "Tiến độ"},
            },
            {"id": members_id, "component": "Row", "props": {"gap": "sm"}, "children": member_ids},
        ])
        for index, (member_name, initials) in enumerate(project["members"]):
            components.append({
                "id": member_ids[index],
                "component": "Avatar",
                "props": {"name": member_name, "initials": initials},
            })

    components.extend([
        {
            "id": "activity-card",
            "component": "Card",
            "props": {"title": "Hoạt động gần đây"},
            "children": ["data-table"],
        },
        {
            "id": "data-table",
            "component": "DataTable",
            "props": {
                "dataPath": "records",
                "searchable": True,
                "pageSize": 5,
                "columns": [
                    {"key": "name", "title": "Công việc"},
                    {"key": "project", "title": "Dự án"},
                    {"key": "status", "title": "Trạng thái", "type": "badge"},
                ],
            },
        },
    ])
    return _message("Không gian dự án", components, {
        "weeklyProgress": [
            {"week": "Tuần 1", "completed": 12},
            {"week": "Tuần 2", "completed": 18},
            {"week": "Tuần 3", "completed": 15},
            {"week": "Tuần 4", "completed": 24},
            {"week": "Tuần 5", "completed": 21},
            {"week": "Tuần 6", "completed": 28},
        ],
        "statusDistribution": [
            {"status": "Hoàn thành", "count": 18},
            {"status": "Đang thực hiện", "count": 12},
            {"status": "Chưa bắt đầu", "count": 6},
        ],
        "records": [
            {"name": "Hoàn thiện luồng đăng ký", "project": "Học trực tuyến", "status": "Đang thực hiện"},
            {"name": "Rà soát báo cáo tháng", "project": "Quản lý chi tiêu", "status": "Hoàn thành"},
            {"name": "Duyệt bộ nhận diện", "project": "Website thương hiệu", "status": "Chờ duyệt"},
        ],
    })


def _generate_generic_site(prompt: str) -> Dict[str, Any]:
    brand = _brand_from_prompt(prompt)
    subject = _subject_from_prompt(prompt)
    display_name = brand or subject
    title = f"{display_name} - Website"
    components = [
        {"id": "root", "component": "Container", "props": {"maxWidth": "xl", "className": "bg-white"}, "children": ["navbar", "hero", "main-content", "pricing", "footer"]},
        {"id": "navbar", "component": "Row", "props": {"justify": "between", "align": "center", "className": "px-8 py-4 border-b border-zinc-200"}, "children": ["navbar-brand", "navbar-cta"]},
        {"id": "navbar-brand", "component": "Heading", "props": {"level": 3, "text": display_name}},
        {"id": "navbar-cta", "component": "Button", "props": {"label": "Liên hệ", "variant": "outline", "size": "sm"}},
        {"id": "hero", "component": "Container", "props": {"maxWidth": "lg", "paddingX": "lg", "className": "py-24 text-center space-y-6"}, "children": ["hero-title", "hero-description", "hero-cta"]},
        {"id": "hero-title", "component": "Heading", "props": {"level": 1, "text": f"Khám phá {subject}"}},
        {"id": "hero-description", "component": "Text", "props": {"text": f"Trải nghiệm được thiết kế riêng cho {subject}, với chất lượng và sự tận tâm trong từng chi tiết."}},
        {"id": "hero-cta", "component": "Button", "props": {"label": "Khám phá ngay", "variant": "primary", "size": "lg"}},
        {"id": "main-content", "component": "Container", "props": {"maxWidth": "xl", "paddingX": "lg", "className": "py-16"}, "children": ["main-title", "feature-grid"]},
        {"id": "main-title", "component": "Heading", "props": {"level": 2, "text": "Điểm nổi bật"}},
        {"id": "feature-grid", "component": "Grid", "props": {"cols": 3, "gap": "lg"}, "children": ["feature-1", "feature-2", "feature-3"]},
        {"id": "feature-1", "component": "Card", "props": {"title": f"Dành riêng cho {subject}", "description": "Giải pháp phù hợp với nhu cầu thực tế của bạn."}},
        {"id": "feature-2", "component": "Card", "props": {"title": "Chất lượng đáng tin cậy", "description": "Chú trọng trải nghiệm nhất quán trong từng chi tiết."}},
        {"id": "feature-3", "component": "Card", "props": {"title": "Đồng hành lâu dài", "description": "Đội ngũ sẵn sàng hỗ trợ bạn khi cần."}},
        {"id": "pricing", "component": "Container", "props": {"maxWidth": "lg", "paddingX": "lg", "className": "py-20 border-t border-zinc-200 text-center"}, "children": ["pricing-title", "pricing-card"]},
        {"id": "pricing-title", "component": "Heading", "props": {"level": 2, "text": "Giải pháp phù hợp"}},
        {"id": "pricing-card", "component": "Card", "props": {"title": f"{display_name}", "description": "Liên hệ để được tư vấn lựa chọn phù hợp."}},
        {"id": "footer", "component": "Container", "props": {"maxWidth": "xl", "paddingX": "lg", "className": "py-12 border-t border-zinc-200 text-center"}, "children": ["footer-copy"]},
        {"id": "footer-copy", "component": "Text", "props": {"text": f"© 2026 {display_name}. All rights reserved."}},
    ]
    return _message(title, components)


def generate_deterministic(prompt: str) -> Dict[str, Any]:
    """Choose a simple local layout based on the user's actual request."""
    lowered = prompt.lower()
    if any(term in lowered for term in ("dashboard", "analytics", "thống kê", "bảng điều khiển")):
        return _generate_dashboard()
    if any(term in lowered for term in (
        "thương mại điện tử", "bán thiết bị", "cửa hàng công nghệ",
        "e-commerce", "ecommerce", "online store", "shopping cart",
    )):
        return _generate_storefront(prompt)
    return _generate_generic_site(prompt)


def _ascii_fold(value: str) -> str:
    import unicodedata
    folded = "".join(
        char for char in unicodedata.normalize("NFKD", value)
        if not unicodedata.combining(char)
    ).lower()
    return folded.replace("đ", "d")


def generate_edit_delta(prompt: str, current_surface_id: str, context: Dict[str, Any] | None = None) -> Dict[str, Any]:
    """Surgically update a known node while retaining all unrelated state."""
    lowered = _ascii_fold(prompt)
    context = context or {}
    ids = set(context.get("component_ids", []))
    props_by_id = context.get("component_props", {}) or {}

    def existing_node(target_id: str, fallback_component: str) -> Dict[str, Any]:
        node = props_by_id.get(target_id, {})
        props = dict(node.get("props", {}) or {})
        component = node.get("component") or fallback_component
        result: Dict[str, Any] = {"id": target_id, "component": component, "props": props}
        return result

    target_id = None
    for candidate in ("btn-contact", "hero-title", "hero-subtitle", "hero-description", "cta-primary", "cta-secondary", "hero-cta", "contact-btn", "contact-title"):
        if candidate in lowered:
            target_id = candidate
            break
    if target_id is None:
        if "tieu de" in lowered or "title" in lowered or "headline" in lowered or "hero" in lowered:
            target_id = "hero-title"
        elif "phu de" in lowered or "subtitle" in lowered:
            target_id = "hero-subtitle"
        elif "dat lich" in lowered or "lien he" in lowered or "contact" in lowered:
            target_id = "btn-contact" if "btn-contact" in ids else "cta-primary"
        elif "nut" in lowered or "cta" in lowered or "button" in lowered:
            target_id = "cta-primary" if "cta-primary" in ids else "hero-cta"

    if target_id and target_id in ids:
        node = existing_node(target_id, "Button" if "btn" in target_id or "cta" in target_id else "Heading")
        props = node["props"]

        if "sang trong" in lowered or "luxury" in lowered or "cao cap" in lowered:
            if node["component"] in ("Heading", "Text"):
                props["text"] = "Nâng tầm trải nghiệm với phong cách sang trọng"
        if "mau xam" in lowered or "gray" in lowered or "grey" in lowered:
            if node["component"] == "Button":
                props["variant"] = "secondary"
        if "nen den" in lowered or "jet-black" in lowered or "den" in lowered:
            if node["component"] == "Button":
                props["variant"] = "primary"
        if "outline" in lowered or "viền" in lowered:
            if node["component"] == "Button":
                props["variant"] = "outline"
        if "ghost" in lowered:
            if node["component"] == "Button":
                props["variant"] = "ghost"

        if " size sm" in f" {lowered} " or "kich thuoc nho" in lowered:
            props["size"] = "sm"
        elif " size lg" in f" {lowered} " or "kich thuoc lon" in lowered:
            props["size"] = "lg"
        elif " size md" in f" {lowered} " or "kich thuoc vua" in lowered:
            props["size"] = "md"

        return {
            "version": "1.0",
            "updateComponents": {
                "surfaceId": current_surface_id or "page-main",
                "components": [node],
            },
        }
    return {
        "version": "1.0",
        "updateDataModel": {
            "surfaceId": current_surface_id or "page-main",
            "path": "/updatedAt",
            "value": "just_now",
        },
    }
