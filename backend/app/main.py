import json
import os
from pathlib import Path
from pydantic import BaseModel
from typing import Optional, Dict, Any
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from dotenv import load_dotenv

from .agent.harness.orchestrator import AgentOrchestrator
from .agent.model_adapters.registry import get_adapter

# Load environment variables.
# main.py lives at backend/app/main.py, so backend/.env is two levels up.
# Using an absolute path means the key works regardless of which directory
# the dev launcher (pnpm dev / python dev.py) starts uvicorn from.
load_dotenv(Path(__file__).resolve().parent.parent / ".env")
# Also pick up a .env from the current working directory if one exists there.
load_dotenv()


def _configured_cors_origins() -> list[str]:
    configured = os.getenv("CORS_ORIGINS")
    if configured is None:
        return ["http://localhost:5173", "http://127.0.0.1:5173"]

    origins = [origin.strip().rstrip("/") for origin in configured.split(",") if origin.strip()]
    if not origins or "*" in origins:
        raise ValueError("CORS_ORIGINS must contain one or more explicit frontend origins.")
    return origins


app = FastAPI(
    title="BuildUI Agent Harness API",
    version="1.0.0",
    description="Agent Harness Core implementing A2UI v1.0 protocol for conversational website generation."
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=_configured_cors_origins(),
    allow_credentials=False,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Content-Type", "Authorization"],
)

class ChatRequest(BaseModel):
    prompt: str
    current_surface_id: Optional[str] = None
    current_surface_summary: Optional[Dict[str, Any]] = None

@app.get("/api/health")
async def health_check():
    adapter = get_adapter()
    return {
        "status": "healthy",
        "service": "buildui-agent-harness",
        "protocol": "A2UI v1.0",
        "llm_provider": adapter.name,
        "llm_configured": bool(getattr(adapter, "api_key", None)),
        "fallback": "deterministic" if adapter.name == "deterministic" else "on-error"
    }

@app.post("/api/agent/chat")
async def agent_chat(req: ChatRequest):
    """
    Primary Conversational Endpoint:
    Receives prompt, plans UI, and streams both text reasoning and A2UI v1.0 messages.
    """
    return StreamingResponse(
        AgentOrchestrator.process_chat_stream(
            prompt=req.prompt,
            current_surface_id=req.current_surface_id,
            current_surface_summary=req.current_surface_summary
        ),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )

@app.get("/api/fixtures/{name}")
async def get_fixture(name: str):
    """
    Serves deterministic A2UI v1.0 fixtures for testing and evaluation.
    """
    root_dir = Path(__file__).resolve().parent.parent.parent
    fixture_path = root_dir / "tests" / "fixtures" / "a2ui" / f"{name}_fixture.json"
    if not fixture_path.exists():
        raise HTTPException(status_code=404, detail=f"Fixture '{name}' not found at {fixture_path}")
    
    with open(fixture_path, "r", encoding="utf-8") as f:
        return json.load(f)
