"""
Maximus-X Sentinel — FastAPI Server
=====================================
Exposes /chat endpoint consumed by OpenClaw webhook.
"""

import os
import secrets
from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from contextlib import asynccontextmanager
from pydantic import BaseModel
from app.agent import run_agent
from app.reminders import start_reminder_worker
import logging

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("maximus-x")

# ── Security ───────────────────────────────────────────────────────────────────
# Every request must carry the shared key the gateway (OpenClaw / bots) sends.
# The server refuses to start without one, so it can never run open by mistake.
API_KEY = os.environ.get("MAXIMUS_API_KEY", "")
if len(API_KEY) < 24:
    raise RuntimeError("Set MAXIMUS_API_KEY (24+ random characters) in .env")

# Defence in depth: the gateway allowlists senders too, but the server checks again.
ALLOWED_USER_IDS = {u.strip() for u in os.environ.get("ALLOWED_USER_IDS", "").split(",") if u.strip()}
ALLOWED_ORIGINS = [o.strip() for o in os.environ.get("ALLOWED_ORIGINS", "").split(",") if o.strip()]
MODEL_NAME = os.environ.get("OLLAMA_MODEL", "llama3.2:3b")


def require_key(x_maximus_key: str = Header(default="")):
    if not secrets.compare_digest(x_maximus_key, API_KEY):
        raise HTTPException(status_code=401, detail="Unauthorized")

@asynccontextmanager
async def lifespan(app: FastAPI):
    start_reminder_worker()
    logger.info("Maximus-X Sentinel online.")
    yield

app = FastAPI(
    title="Maximus-X Sentinel",
    description="Private GPU-accelerated multi-agent AI assistant",
    version="1.1.0",
    lifespan=lifespan,
)

if ALLOWED_ORIGINS:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=ALLOWED_ORIGINS,
        allow_methods=["GET", "POST"],
        allow_headers=["Content-Type", "X-Maximus-Key"],
    )

# ── Request/Response models ────────────────────────────────────────────────────

class ChatRequest(BaseModel):
    message: str
    user_id: str = "default"
    channel: str = "api"          # telegram, whatsapp, signal, discord, api

class ChatResponse(BaseModel):
    reply: str
    agent_used: str = "supervisor"
    channel: str

# ── Routes ─────────────────────────────────────────────────────────────────────

@app.get("/health")
def health():
    return {"status": "online", "model": MODEL_NAME}

@app.post("/chat", response_model=ChatResponse, dependencies=[Depends(require_key)])
def chat(req: ChatRequest):
    """Main endpoint — receives messages from OpenClaw, returns agent reply."""
    if ALLOWED_USER_IDS and req.user_id not in ALLOWED_USER_IDS:
        raise HTTPException(status_code=403, detail="Sender not allowed")
    try:
        logger.info(f"[{req.channel}] user={req.user_id} msg={req.message[:80]}...")
        reply = run_agent(req.message, user_id=req.user_id, channel=req.channel)
        return ChatResponse(reply=reply, channel=req.channel)
    except Exception as e:
        logger.exception("Agent error")
        raise HTTPException(status_code=500, detail="Agent error")

@app.get("/agents", dependencies=[Depends(require_key)])
def list_agents():
    return {
        "agents": {
            "research":  ["find", "search", "what is", "explain", "summarize"],
            "chembiz":   ["chemrich", "intelliform", "formulation", "lead", "pricing"],
            "home":      ["lights", "temperature", "lock", "sensor", "scene"],
            "schedule":  ["remind", "calendar", "meeting", "when", "schedule"],
        }
    }

@app.get("/reminders", dependencies=[Depends(require_key)])
def list_reminders():
    from app.reminders import get_qdrant, REMINDER_COLLECTION
    from qdrant_client.models import Filter, FieldCondition
    client = get_qdrant()
    results, _ = client.scroll(
        collection_name=REMINDER_COLLECTION,
        scroll_filter=Filter(must=[FieldCondition(key="fired", match={"value": False})]),
        limit=50, with_payload=True,
    )
    return {"pending": [p.payload for p in results]}
