"""Provider selection for interview question generation."""

from app.core.config import settings
from app.services.ai.base import AIProvider
from app.services.ai.gemini import GeminiProvider
from app.services.ai.qwen import QwenProvider


def get_ai_provider() -> AIProvider:
    """Create the selected provider without loading a model at backend startup."""
    if settings.ai_provider == "gemini":
        return GeminiProvider(
            settings.gemini_api_key,
            settings.gemini_model,
            request_timeout_seconds=settings.answer_evaluation_timeout_seconds,
        )
    if settings.ai_provider == "qwen":
        return QwenProvider(settings.llm_service_url)
    raise ValueError("AI_PROVIDER must be 'gemini' or 'qwen'.")


__all__ = ["get_ai_provider"]
