"""Web API and page."""
import logging
from contextlib import asynccontextmanager

import httpx
import psycopg
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from . import config, guardrails, llm, rag
from .agent import ask

log = logging.getLogger("uvicorn.error")
LIMIT_MESSAGE = "The AI provider's usage limit has been reached. Try again later."


@asynccontextmanager
async def lifespan(_: FastAPI):
    log.info("Indexed %s policy sections. Mode: %s", rag.ingest(), config.MODE)
    yield


app = FastAPI(title="Lumora Helpdesk Agent", lifespan=lifespan)


class Question(BaseModel):
    question: str = Field(min_length=1, max_length=1000)
    # Demo sign-in. In production this comes from a verified SSO session, never from the request body.
    requester_id: str = Field(pattern=r"^E\d{3}$")


async def run(question: str, requester_id: str) -> dict:
    try:
        return await ask(question, requester_id)
    except llm.UsageLimit as e:
        log.warning("Provider usage limit: %s", e)
        raise HTTPException(429, LIMIT_MESSAGE) from e
    except Exception as e:
        log.exception("agent failed")
        raise HTTPException(502, "The agent couldn't answer just now. Try again in a moment.") from e


@app.get("/")
def page():
    return FileResponse(config.ROOT / "app/static/index.html")


@app.get("/api/config")
def settings():
    with psycopg.connect(config.DATABASE_URL) as conn:
        people = conn.execute("SELECT id, name, access_role FROM employees ORDER BY id").fetchall()
    return {"mode": config.MODE, "people": [{"id": i, "name": n, "role": r} for i, n, r in people]}


@app.post("/api/ask")
async def ask_text(q: Question):
    return await run(q.question, q.requester_id)


@app.post("/api/voice")
async def ask_voice(audio: UploadFile = File(...), requester_id: str = Form(pattern=r"^E\d{3}$")):
    if config.MODE != "llm":
        raise HTTPException(400, "Whisper needs LLM_API_KEY.")
    data = await audio.read(10_000_001)
    if len(data) > 10_000_000:
        raise HTTPException(413, "Recording is too long.")
    try:
        text = await llm.transcribe(data, audio.filename or "speech.webm")
    except llm.UsageLimit as e:
        raise HTTPException(429, LIMIT_MESSAGE) from e
    except httpx.HTTPError as e:
        raise HTTPException(502, "Couldn't transcribe that recording.") from e
    if not text:
        raise HTTPException(422, "I didn't hear anything. Try again.")
    return {"transcript": guardrails.redact(text), **await run(text, requester_id)}
