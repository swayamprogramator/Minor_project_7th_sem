"""Shared isolated test configuration for service modules."""

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
os.environ.setdefault("DATABASE_URL", "sqlite:///./test-only.db")
os.environ.setdefault("LLM_SERVICE_URL", "http://llm.test")
os.environ.setdefault("CONFIDENCE_SERVICE_URL", "http://confidence.test")
sys.path.insert(0, str(ROOT / "backend"))

# The sandboxed Windows Proactor self-pipe can block while TestClient starts.
if hasattr(__import__("asyncio"), "WindowsSelectorEventLoopPolicy"):
    import asyncio

    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

