"""Semantic intent routing, separate from execution policy.

The classifier only interprets the user's speech act. It never decides whether
an edit is permitted; that remains deterministic orchestrator policy.
"""
from dataclasses import dataclass
import json
import os
from typing import Any, Dict, Optional

import httpx

INTENTS = {"generate_new", "edit_section", "change_theme", "chat_inquiry", "ambiguous"}
TARGETS = {"new_website", "new_homepage", "new_landing_page", "new_dashboard", "existing_surface", "theme", "conversation", "unknown"}

CLASSIFIER_SYSTEM_PROMPT = """You classify the user's intent for a website builder.
Return ONLY JSON with exactly these fields:
{"intent":"...","confidence":0.0,"has_explicit_ui_deliverable":true,"target":"...","reason":"..."}
intent must be one of generate_new, edit_section, change_theme, chat_inquiry, ambiguous.
target must be one of new_website, new_homepage, new_landing_page, new_dashboard, existing_surface, theme, conversation, unknown.
Understand the whole request, not isolated keywords. A request to create/build/design a UI artifact is generate_new. A question asking how or what to do is chat_inquiry. A request to modify an existing UI is edit_section. A request to change visual styling of an existing UI is change_theme. If the user merely states a need without asking for creation or advice, use ambiguous. Long briefs containing questions are still generate_new when their final deliverable is an interface.
"""

@dataclass(frozen=True)
class IntentDecision:
    intent: str
    confidence: float
    has_explicit_ui_deliverable: bool
    target: str
    reason: str

    @classmethod
    def from_dict(cls, raw: Dict[str, Any]) -> Optional["IntentDecision"]:
        if raw.get("intent") not in INTENTS or raw.get("target") not in TARGETS:
            return None
        try:
            confidence = max(0.0, min(1.0, float(raw.get("confidence", 0))))
        except (TypeError, ValueError):
            return None
        return cls(raw["intent"], confidence, bool(raw.get("has_explicit_ui_deliverable")), raw["target"], str(raw.get("reason", "")))


def _fallback(prompt: str) -> IntentDecision:
    """Conservative offline fallback; semantic model remains primary when configured."""
    from .planners.ui_planner import UIPlanner
    intent = UIPlanner.classify_intent(prompt, False)
    target = "new_homepage" if intent == "generate_new" and "homepage" in prompt.lower() else (
        "new_dashboard" if intent == "generate_new" and "dashboard" in prompt.lower() else (
            "theme" if intent == "change_theme" else ("existing_surface" if intent == "edit_section" else "conversation")
        )
    )
    return IntentDecision(intent, 0.72 if intent != "chat_inquiry" else 0.68, intent == "generate_new", target, "Offline fallback classification")


class IntentClassifier:
    def __init__(self, api_key: Optional[str] = None, model: Optional[str] = None) -> None:
        self.api_key = api_key or os.getenv("OPENROUTER_API_KEY")
        self.model = model or os.getenv("OPENROUTER_INTENT_MODEL", "openai/gpt-4o-mini")
        self.base_url = os.getenv("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1").rstrip("/")

    async def classify(self, prompt: str, has_existing_surface: bool) -> IntentDecision:
        if not self.api_key:
            return _fallback(prompt)
        payload = {
            "model": self.model,
            "temperature": 0,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": CLASSIFIER_SYSTEM_PROMPT},
                {"role": "user", "content": json.dumps({"message": prompt, "has_existing_surface": has_existing_surface}, ensure_ascii=False)},
            ],
        }
        try:
            async with httpx.AsyncClient(timeout=15) as client:
                response = await client.post(f"{self.base_url}/chat/completions", headers={"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"}, json=payload)
            response.raise_for_status()
            content = response.json()["choices"][0]["message"]["content"]
            decision = IntentDecision.from_dict(json.loads(content))
            if decision is not None:
                return decision
        except (httpx.HTTPError, KeyError, TypeError, ValueError, json.JSONDecodeError):
            pass
        return _fallback(prompt)


def resolve_action(decision: IntentDecision, has_existing_surface: bool) -> str:
    """Execution policy; classifier output is never allowed to bypass this."""
    if decision.intent == "generate_new":
        return "generate"
    if decision.intent == "edit_section":
        return "edit" if has_existing_surface else "ask_for_surface"
    if decision.intent == "change_theme":
        return "change_theme" if has_existing_surface else "ask_for_surface"
    if decision.intent == "chat_inquiry":
        return "chat"
    return "clarify"
