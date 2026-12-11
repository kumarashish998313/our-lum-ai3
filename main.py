import hashlib
import json
import os
import secrets
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import AsyncIterator

import asyncpg
import httpx
from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

ROOT = Path(__file__).parent
FRONTEND = ROOT / "frontend"
DATABASE_URL = os.getenv("DATABASE_URL", "").strip()
AI_API_KEY = os.getenv("AI_API_KEY", "").strip()
AI_BASE_URL = os.getenv("AI_BASE_URL", "https://generativelanguage.googleapis.com/v1beta/openai").rstrip("/")
AI_MODEL = os.getenv("AI_MODEL", "gemini-2.5-flash")
MAX_MESSAGE_CHARS = int(os.getenv("MAX_MESSAGE_CHARS", "12000"))
MAX_HISTORY_MESSAGES = int(os.getenv("MAX_HISTORY_MESSAGES", "20"))

pool = None
sessions: dict[str, str] = {}
memory_messages: dict[str, list[dict]] = {}
request_times: dict[str, list[float]] = {}

@asynccontextmanager
async def lifespan(app: FastAPI):
    global pool
    if DATABASE_URL:
        pool = await asyncpg.create_pool(DATABASE_URL, min_size=1, max_size=5, command_timeout=20)
        async with pool.acquire() as conn:
            await conn.execute("""
                CREATE TABLE IF NOT EXISTS lum_sessions (
                    id TEXT PRIMARY KEY,
                    token_hash TEXT NOT NULL,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                );
                CREATE TABLE IF NOT EXISTS lum_messages (
                    id BIGSERIAL PRIMARY KEY,
                    session_id TEXT NOT NULL REFERENCES lum_sessions(id) ON DELETE CASCADE,
                    role TEXT NOT NULL CHECK (role IN ('user', 'assistant')),
                    content TEXT NOT NULL,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                );
                CREATE INDEX IF NOT EXISTS lum_messages_session_id_id_idx
                ON lum_messages(session_id, id);
            """)
    yield
    if pool:
        await pool.close()

app = FastAPI(title="OUR LUM AI API", version="1.0.0", lifespan=lifespan)

def token_digest(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()

def check_rate_limit(request: Request) -> None:
    ip = request.client.host if request.client else "unknown"
    now = time.time()
    recent = [t for t in request_times.get(ip, []) if now - t < 60]
    if len(recent) >= 20:
        raise HTTPException(status_code=429, detail="Too many requests. Please wait a minute.")
    recent.append(now)
    request_times[ip] = recent

async def get_session(session_id: str, token: str) -> bool:
    digest = token_digest(token)
    if pool:
        async with pool.acquire() as conn:
            row = await conn.fetchrow("SELECT token_hash FROM lum_sessions WHERE id=$1", session_id)
            return bool(row and secrets.compare_digest(row["token_hash"], digest))
    return bool(sessions.get(session_id) and secrets.compare_digest(sessions[session_id], digest))

class SessionOut(BaseModel):
    session_id: str
    session_token: str

class ChatIn(BaseModel):
    message: str = Field(min_length=1, max_length=12000)

@app.get("/api/health")
async def health():
    return {"ok": True, "service": "OUR LUM AI API",
            "database": "connected" if pool else ("not_configured" if not DATABASE_URL else "unavailable")}

@app.post("/api/session", response_model=SessionOut)
async def create_session():
    session_id, token = secrets.token_urlsafe(18), secrets.token_urlsafe(32)
    digest = token_digest(token)
    if pool:
        async with pool.acquire() as conn:
            await conn.execute("INSERT INTO lum_sessions(id, token_hash) VALUES($1, $2)", session_id, digest)
    else:
        sessions[session_id] = digest
        memory_messages[session_id] = []
    return SessionOut(session_id=session_id, session_token=token)

@app.get("/api/history")
async def get_history(session_id: str, x_session_token: str = Header(default="")):
    if not x_session_token or not await get_session(session_id, x_session_token):
        raise HTTPException(status_code=401, detail="Invalid session.")
    if pool:
        async with pool.acquire() as conn:
            rows = await conn.fetch(
                "SELECT role, content FROM lum_messages WHERE session_id=$1 ORDER BY id DESC LIMIT 50",
                session_id)
        return {"messages": [dict(r) for r in reversed(rows)]}
    return {"messages": memory_messages.get(session_id, [])[-50:]}

async def save_message(session_id: str, role: str, content: str):
    if pool:
        async with pool.acquire() as conn:
            await conn.execute(
                "INSERT INTO lum_messages(session_id, role, content) VALUES($1, $2, $3)",
                session_id, role, content)
    else:
        memory_messages.setdefault(session_id, []).append({"role": role, "content": content})

async def provider_stream(messages: list[dict]) -> AsyncIterator[str]:
    if not AI_API_KEY:
        yield "AI provider is not configured. Add AI_API_KEY in Render environment variables."
        return
    payload = {
        "model": AI_MODEL,
        "messages": [{"role": "system", "content":
            "You are OUR LUM AI, a helpful and accurate assistant. Be clear and honest about uncertainty."}, *messages],
        "stream": True,
        "temperature": 0.7
    }
    headers = {"Authorization": f"Bearer {AI_API_KEY}", "Content-Type": "application/json"}
    async with httpx.AsyncClient(timeout=httpx.Timeout(90.0, connect=15.0)) as client:
        async with client.stream("POST", f"{AI_BASE_URL}/chat/completions",
                                 headers=headers, json=payload) as response:
            if response.status_code >= 400:
                body = (await response.aread()).decode("utf-8", errors="replace")[:500]
                raise RuntimeError(f"AI provider returned {response.status_code}: {body}")
            async for line in response.aiter_lines():
                if not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if data == "[DONE]":
                    break
                try:
                    chunk = json.loads(data)
                    part = chunk.get("choices", [{}])[0].get("delta", {}).get("content")
                    if part:
                        yield part
                except (json.JSONDecodeError, IndexError, AttributeError):
                    continue

@app.post("/api/chat/stream")
async def chat_stream(body: ChatIn, request: Request,
                      x_session_id: str = Header(default=""),
                      x_session_token: str = Header(default="")):
    check_rate_limit(request)
    if not x_session_id or not x_session_token or not await get_session(x_session_id, x_session_token):
        raise HTTPException(status_code=401, detail="Create a session first.")
    message = body.message.strip()
    if not message:
        raise HTTPException(status_code=422, detail="Message cannot be empty.")
    if len(message) > MAX_MESSAGE_CHARS:
        raise HTTPException(status_code=413, detail="Message is too long.")
    await save_message(x_session_id, "user", message)
    if pool:
        async with pool.acquire() as conn:
            rows = await conn.fetch(
                "SELECT role, content FROM lum_messages WHERE session_id=$1 ORDER BY id DESC LIMIT $2",
                x_session_id, MAX_HISTORY_MESSAGES)
        history = [dict(r) for r in reversed(rows)]
    else:
        history = memory_messages.get(x_session_id, [])[-MAX_HISTORY_MESSAGES:]

    async def generate():
        parts = []
        try:
            async for part in provider_stream(history):
                parts.append(part)
                yield "data: " + json.dumps({"text": part}, ensure_ascii=False) + "\n\n"
            answer = "".join(parts).strip()
            if answer:
                await save_message(x_session_id, "assistant", answer)
            yield "data: [DONE]\n\n"
        except Exception as exc:
            yield "data: " + json.dumps({"error": str(exc)[:400]}) + "\n\n"
            yield "data: [DONE]\n\n"

    return StreamingResponse(generate(), media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

if FRONTEND.exists():
    app.mount("/assets", StaticFiles(directory=FRONTEND), name="assets")

@app.get("/")
async def index():
    index_file = FRONTEND / "index.html"
    if not index_file.exists():
        return {"service": "OUR LUM AI", "status": "frontend_missing"}
    return FileResponse(index_file)

@app.get("/{file_path:path}")
async def frontend_files(file_path: str):
    candidate = (FRONTEND / file_path).resolve()
    if FRONTEND.resolve() not in candidate.parents or not candidate.is_file():
        raise HTTPException(status_code=404, detail="Not found")
    return FileResponse(candidate)
