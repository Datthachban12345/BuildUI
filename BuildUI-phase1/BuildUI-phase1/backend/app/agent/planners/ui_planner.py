"""Provider-independent progress copy for the single-turn agent flow.

This module deliberately contains no semantic routing, keyword lists, or intent
classification. The model chooses the operation; the host only reports stable
execution steps.
"""
from typing import List


class UIPlanner:
    @staticmethod
    def create_generation_plan(prompt: str) -> List[str]:
        return [
            "Đọc toàn bộ yêu cầu, đối tượng và phong cách",
            "Agent tự chọn cấu trúc theo domain được mô tả",
            "Sinh operation envelope theo catalog A2UI",
            "Kiểm tra cấu trúc, dữ liệu và hành động trước khi áp dụng",
        ]

    @staticmethod
    def create_edit_plan() -> List[str]:
        return [
            "Đọc toàn bộ yêu cầu và canvas context",
            "Agent chọn delta phù hợp với component hiện có",
            "Áp dụng updateComponents nếu envelope hợp lệ",
        ]

    @staticmethod
    def create_theme_plan() -> List[str]:
        return [
            "Đọc toàn bộ yêu cầu theme và canvas context",
            "Agent chọn updateDataModel hoặc trả lời làm rõ",
            "Giữ nguyên cấu trúc khi áp dụng delta an toàn",
        ]
