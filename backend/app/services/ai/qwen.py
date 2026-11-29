"""Optional adapter for the existing local Qwen HTTP service."""

from __future__ import annotations

import logging
import re

import httpx
from pydantic import ValidationError

from app.services.ai.base import (
    AIInvalidResponse,
    AIModelUnavailable,
    AIProviderNotConfigured,
    AIProviderQuotaExceeded,
    AIProviderTimeout,
    AIProviderUnavailable,
)
from app.services.ai.schemas import AnswerEvaluation, GeneratedQuestions
from app.services.resume_parser import match_skills, normalize_skill

logger = logging.getLogger(__name__)


class QwenProvider:
    """Call the existing local Qwen service only when explicitly selected."""

    name = "local-qwen"

    def __init__(self, service_url: str) -> None:
        self._service_url = service_url.rstrip("/")

    async def check_connection(self) -> None:
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(5.0, connect=2.0)) as client:
                response = await client.get(f"{self._service_url}/health")
                response.raise_for_status()
                health = response.json()
            if health.get("model_loaded") is not True:
                raise AIModelUnavailable("Local Qwen model is not loaded.")
        except AIModelUnavailable:
            raise
        except httpx.TimeoutException as error:
            raise AIProviderTimeout("Local Qwen health check timed out.") from error
        except httpx.HTTPError as error:
            logger.warning("Local Qwen health check failed (%s)", type(error).__name__)
            raise AIProviderUnavailable("Local Qwen service is unavailable.") from error

    async def evaluate_answer(self, context: dict[str, object]) -> AnswerEvaluation:
        """Do not silently substitute a local heuristic for semantic evaluation."""
        raise AIProviderUnavailable("Semantic answer evaluation requires the configured Gemini provider.")

    async def generate_questions(
        self,
        profile: dict[str, list[str]],
        *,
        job_role: str | None,
        job_description: str | None,
        count: int,
    ) -> GeneratedQuestions:
        payload = {**profile, "job_role": job_role, "job_description": job_description, "count": count}
        try:
            async with httpx.AsyncClient(
                timeout=httpx.Timeout(300.0, connect=10.0)
            ) as client:
                response = await client.post(f"{self._service_url}/generate-questions", json=payload)
                response.raise_for_status()
                body = response.json()
            if not isinstance(body, dict):
                raise AIInvalidResponse("Local Qwen returned invalid interview-question data.")
            qwen_questions = body.get("questions")
            if isinstance(qwen_questions, list):
                for question in qwen_questions:
                    if isinstance(question, dict) and "skill_tags" not in question:
                        question["skill_tags"] = question.get("expected_concepts")
                    if isinstance(question, dict) and "supporting_facts" not in question:
                        question["supporting_facts"] = self._resume_citations(question, profile)
                        question["grounding_type"] = (
                            "resume_experience"
                            if question.get("category") in {"Project", "Deep Dive"}
                            else "general_technical"
                        )
                        if question.get("category") == "Role-Specific" and (job_role or job_description):
                            if job_role:
                                question["supporting_facts"].append({
                                    "source": "job_role", "section": "job_role", "fact": job_role,
                                })
                            if job_description:
                                description_fact = next((
                                    part.strip() for part in re.split(r"(?:\r?\n)+|(?<=[.!?])\s+", job_description)
                                    if len(part.strip()) >= 8
                                ), None)
                                if description_fact:
                                    question["supporting_facts"].append({
                                        "source": "job_description", "section": "job_description", "fact": description_fact,
                                    })
                            has_resume_skill = any(
                                item.get("source") == "resume" and item.get("section") == "skills"
                                for item in question["supporting_facts"]
                            )
                            has_job_citation = any(
                                item.get("source") in {"job_role", "job_description"}
                                for item in question["supporting_facts"]
                            )
                            if has_resume_skill and has_job_citation:
                                question["grounding_type"] = "job_fit"
                            question["supporting_facts"] = question["supporting_facts"][:4]
            return GeneratedQuestions.model_validate({"questions": qwen_questions}).validate_requested_count(count)
        except httpx.TimeoutException as error:
            raise AIProviderTimeout("Local Qwen generation timed out.") from error
        except httpx.HTTPStatusError as error:
            status = error.response.status_code
            logger.warning("Local Qwen request failed status=%d", status)
            if status == 429:
                raise AIProviderQuotaExceeded("Local Qwen request was rate limited.") from error
            if status == 404:
                raise AIModelUnavailable("Local Qwen model endpoint was not found.") from error
            raise AIProviderUnavailable("Local Qwen service rejected the request.") from error
        except httpx.HTTPError as error:
            logger.warning("Local Qwen request failed (%s)", type(error).__name__)
            raise AIProviderUnavailable("Local Qwen service is unavailable.") from error
        except (ValueError, ValidationError) as error:
            raise AIInvalidResponse("Local Qwen returned invalid interview-question data.") from error

    @staticmethod
    def _resume_citations(question: dict[str, object], profile: dict[str, list[str]]) -> list[dict[str, str]]:
        """Attach only exact profile facts that support the provider's skill tags."""
        tags = question.get("skill_tags", question.get("expected_concepts", []))
        if not isinstance(tags, list):
            return []
        cited: list[dict[str, str]] = []
        for tag in tags:
            normalized_tag = normalize_skill(str(tag))
            tag_words = set(re.findall(r"[a-z0-9+#.-]{2,}", normalized_tag))
            if not tag_words:
                continue
            best: tuple[str, str, int] | None = None
            for section, values in profile.items():
                if not isinstance(values, list):
                    continue
                for value in values:
                    if not isinstance(value, str):
                        continue
                    fact_words = set(re.findall(r"[a-z0-9+#.-]{2,}", value.casefold()))
                    if normalized_tag in match_skills(value) or tag_words <= fact_words:
                        score = len(tag_words) + min(len(fact_words), 100) / 1000
                        if best is None or score > best[2]:
                            best = (section, value, score)
            if best:
                section, fact, _ = best
                citation = {"source": "resume", "section": section, "fact": fact}
                if citation not in cited:
                    cited.append(citation)
        return cited[:4]
