"""All settings come from environment variables (see .env.example)."""
import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

DATABASE_URL = os.getenv("DATABASE_URL", "postgresql://postgres:postgres@localhost:5432/helpdesk")
AGENT_DATABASE_URL = os.getenv(
    "AGENT_DATABASE_URL", "postgresql://helpdesk_agent:agent_demo_pw@localhost:5432/helpdesk")

LLM_API_KEY = os.getenv("LLM_API_KEY", "")
LLM_BASE_URL = os.getenv("LLM_BASE_URL", "https://api.groq.com/openai/v1").rstrip("/")
LLM_MODEL = os.getenv("LLM_MODEL", "openai/gpt-oss-120b")
LLM_FALLBACK_MODEL = os.getenv("LLM_FALLBACK_MODEL", "openai/gpt-oss-20b")  # used when LLM_MODEL hits its limit
STT_MODEL = os.getenv("STT_MODEL", "whisper-large-v3-turbo")

EMBEDDINGS = os.getenv("EMBEDDINGS", "bge")  # "bge" (semantic) or "hash" (no download)
MODE = "llm" if LLM_API_KEY else "offline"
