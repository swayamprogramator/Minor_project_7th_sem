"""FastAPI entry point for the local question-generation service."""

from fastapi import FastAPI

app = FastAPI(title="Interview LLM Service", version="0.1.0")


@app.get("/health", tags=["health"])
def health() -> dict[str, str]:
    """Report whether the LLM service process is running."""
    return {"status": "ok", "service": "llm-service"}
