"""Intent understanding tests: semantic cases that keyword matching gets wrong."""
import asyncio
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from backend.app.agent.intent_classifier import IntentDecision, resolve_action


# (input, expected_intent, expected_action, has_existing_surface)
INTENT_SUITE = [
    ("Build me a complete SaaS website", "generate_new", "generate", False),
    ("I want to create a landing page for my startup", "generate_new", "generate", False),
    ("Create a dashboard with charts and filters", "generate_new", "generate", False),
    ("How should I design a SaaS landing page?", "chat_inquiry", "chat", False),
    ("What makes a good dashboard design?", "chat_inquiry", "chat", False),
    ("Make the hero section more attractive", "edit_section", "edit", True),
    ("Change the website to a dark theme", "change_theme", "change_theme", True),
    ("Can you help me with my website?", "ambiguous", "clarify", False),
    ("Remove the pricing section from the current page", "edit_section", "edit", True),
    # A long brief containing question words and "what" in prose must stay generate_new.
    (
        "I want to build a website for a startup that helps people discover and "
        "book unique local experiences. The target audience is young professionals. "
        "What should the visual direction be? Create a complete homepage that "
        "communicates the value proposition and is responsive and interactive.",
        "generate_new", "generate", False,
    ),
    # Vietnamese: request to build despite mentioning a question about style.
    (
        "Tạo website cho tiệm hoa, phong cách tối giản, màu xanh rêu. "
        "Bạn nghĩ tôi nên dùng font nào? Hãy tạo trang chủ hoàn chỉnh.",
        "generate_new", "generate", False,
    ),
    # Edit request with empty canvas must ask for a surface.
    ("Di chuyển form đặt lịch sang cột bên phải", "edit_section", "ask_for_surface", False),
    ("Đổi giao diện hiện tại sang màu tối", "change_theme", "ask_for_surface", False),
    ("Xin chào", "chat_inquiry", "chat", False),
]


def test_intent_suite_offline_fallback():
    """Runs the deterministic fallback path; the semantic LLM path is covered
    in integration tests with a configured OPENROUTER_API_KEY."""
    from backend.app.agent.intent_classifier import _fallback

    for prompt, expected_intent, expected_action, has_surface in INTENT_SUITE:
        decision = _fallback(prompt)
        assert decision.intent == expected_intent, (
            f"fallback misread: {prompt!r} -> {decision.intent}, expected {expected_intent}"
        )
        assert resolve_action(decision, has_surface) == expected_action, (
            f"policy wrong for {prompt!r}: {expected_action}"
        )


def test_policy_never_allows_edit_without_surface():
    for intent in ("edit_section", "change_theme"):
        decision = IntentDecision(intent, 0.99, True, "existing_surface", "test")
        assert resolve_action(decision, False) == "ask_for_surface"
        assert resolve_action(decision, True) == ("edit" if intent == "edit_section" else "change_theme")


def test_classifier_returns_structured_decision(monkeypatch):
    """With a configured key, the classifier must return a valid decision even
    when the provider is unreachable (offline fallback keeps the contract)."""
    import os
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-test")
    monkeypatch.setenv("OPENROUTER_INTENT_MODEL", "openai/gpt-4o-mini")
    from backend.app.agent.intent_classifier import IntentClassifier
    import backend.app.agent.intent_classifier as module
    import httpx

    class BoomClient(httpx.AsyncClient):
        async def post(self, *args, **kwargs):
            raise httpx.ConnectError("offline test")

    monkeypatch.setattr(module.httpx, "AsyncClient", BoomClient)
    classifier = IntentClassifier()
    decision = asyncio.run(classifier.classify("Build me a complete SaaS website", False))
    assert isinstance(decision, IntentDecision)
    assert decision.intent == "generate_new"
    assert 0.0 <= decision.confidence <= 1.0
