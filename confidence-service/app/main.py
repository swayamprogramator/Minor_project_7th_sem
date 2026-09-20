"""FastAPI entry point for the confidence scoring service."""

from fastapi import FastAPI

app = FastAPI(title="Interview Confidence Service", version="0.1.0")


@app.get("/health", tags=["health"])
def health() -> dict[str, str]:
    """Report whether the confidence service process is running."""
    return {"status": "ok", "service": "confidence-service"}
