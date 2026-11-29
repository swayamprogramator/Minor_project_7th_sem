"""Provider-independent contract and safe errors for interview generation."""

from typing import Protocol

from app.services.ai.schemas import AnswerEvaluation, GeneratedQuestions


class AIProviderError(Exception):
    """Base class for sanitized provider failures."""


class AIProviderNotConfigured(AIProviderError):
    """Raised when a provider is selected without its required settings."""


class AIProviderTimeout(AIProviderError):
    """Raised when the provider does not respond within its configured timeout."""


class AIProviderQuotaExceeded(AIProviderError):
    """Raised for provider rate limits or exhausted quota."""


class AIModelUnavailable(AIProviderError):
    """Raised when the configured model is unknown or unavailable to this key."""


class AIInvalidResponse(AIProviderError):
    """Raised when provider output cannot satisfy the validated question schema."""


class AIProviderUnavailable(AIProviderError):
    """Raised for provider connectivity and upstream service failures."""


class AIProvider(Protocol):
    """Async interface shared by hosted and optional local model providers."""

    name: str

    async def generate_questions(
        self,
        profile: dict[str, list[str]],
        *,
        job_role: str | None,
        job_description: str | None,
        count: int,
    ) -> GeneratedQuestions:
        """Generate validated, profile-grounded interview questions."""

    async def evaluate_answer(self, context: dict[str, object]) -> AnswerEvaluation:
        """Assess an answer against its question and supplied candidate context."""

    async def check_connection(self) -> None:
        """Check provider availability without generating model output."""
