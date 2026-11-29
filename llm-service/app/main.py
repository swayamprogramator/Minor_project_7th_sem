"""Local Qwen GGUF inference API."""

from __future__ import annotations

import json
import logging
import os
import threading
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Literal

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field, model_validator

try:
    from llama_cpp import Llama
except ImportError:  # Keep validation helpers importable without native inference libraries.
    Llama = None  # type: ignore[assignment,misc]

from app.question_validation import QuestionValidationError, extract_json, validate_questions

logger = logging.getLogger(__name__)
MODEL_PATH = Path(os.getenv("MODEL_PATH", "/app/llm-service/models/qwen3-0.6b-v3-q4_k_m.gguf"))
llm = None
inference_lock = threading.Lock()

SYSTEM_PROMPT = """You are a professional resume-based interview question generator.
Generate the requested number of distinct questions and match the supplied category distribution.
Use the resume as the only source of candidate facts; do not invent skills, projects, results,
or experience. Use a job role and job description only to assess relevance, not as proof of
candidate qualifications. If neither job role nor job description is supplied, never generate a
Role-Specific question; follow the resume-only category distribution. Every question must mention
a concrete resume fact and avoid generic wording. Return JSON with question text and category only;
do not include markdown."""

QUESTION_CATEGORIES = ("Project", "Technical", "Scenario", "Deep Dive", "Role-Specific")
QUESTION_DISTRIBUTIONS = {
    5: {category: 1 for category in QUESTION_CATEGORIES},
    7: {"Project": 2, "Technical": 2, "Scenario": 1, "Deep Dive": 1, "Role-Specific": 1},
    10: {category: 2 for category in QUESTION_CATEGORIES},
}


def question_distribution(count: int, *, job_targeted: bool) -> dict[str, int]:
    distribution = dict(QUESTION_DISTRIBUTIONS[count])
    if not job_targeted:
        distribution["Technical"] += distribution.pop("Role-Specific")
    return distribution


class QuestionRequest(BaseModel):
    skills: list[Annotated[str, Field(max_length=120)]] = Field(default_factory=list, max_length=30)
    projects: list[Annotated[str, Field(max_length=500)]] = Field(default_factory=list, max_length=20)
    experience: list[Annotated[str, Field(max_length=500)]] = Field(default_factory=list, max_length=20)
    education: list[Annotated[str, Field(max_length=300)]] = Field(default_factory=list, max_length=20)
    domains: list[Annotated[str, Field(max_length=120)]] = Field(default_factory=list, max_length=20)
    job_role: Annotated[str | None, Field(max_length=100)] = None
    job_description: Annotated[str | None, Field(max_length=8000)] = None
    count: Literal[5, 7, 10] = 5

    @model_validator(mode="after")
    def limit_total_profile_size(self) -> "QuestionRequest":
        profile = self.model_dump(include={"skills", "projects", "experience", "education", "domains"})
        total = sum(len(item) for values in profile.values() for item in values)
        total += len(self.job_role or "") + len(self.job_description or "")
        if total > 12000:
            raise ValueError("Candidate profile is too large for question generation")
        if not any(profile.values()):
            raise ValueError("Candidate profile is empty")
        return self


@asynccontextmanager
async def lifespan(app: FastAPI):
    global llm
    if Llama is None:
        raise RuntimeError("llama-cpp-python is not installed")
    if not MODEL_PATH.is_file():
        raise RuntimeError("Configured GGUF model file is missing")
    try:
        llm = Llama(
            model_path=str(MODEL_PATH),
            n_ctx=4096,
            n_threads=max(1, int(os.getenv("MODEL_THREADS", "2"))),
            n_batch=128,
            verbose=False,
        )
    except Exception as error:
        logger.error("Local Qwen model failed to load (%s)", type(error).__name__)
        raise RuntimeError("Local Qwen model failed to load") from error
    logger.info("Local Qwen model loaded (%s)", MODEL_PATH.name)
    try:
        yield
    finally:
        llm = None


app = FastAPI(title="Interview LLM Service", version="1.1.0", lifespan=lifespan)


@app.get("/health", tags=["health"])
def health() -> dict[str, object]:
    return {
        "status": "ok" if llm is not None else "loading",
        "service": "llm-service",
        "mode": "qwen3-0.6b-gguf",
        "model_loaded": llm is not None,
    }


@app.post("/generate-questions", tags=["generation"])
def generate_questions(request: QuestionRequest) -> dict[str, object]:
    if llm is None:
        raise HTTPException(status_code=503, detail="Local question model is not ready.")
    profile = request.model_dump(include={"skills", "projects", "experience", "education", "domains"})
    prompt_data = {
        "candidate_profile": profile,
        "selected_job_role": request.job_role,
        "job_description": request.job_description,
        "job_targeted": bool(request.job_role or request.job_description),
        "question_count": request.count,
        "category_distribution": question_distribution(
            request.count, job_targeted=bool(request.job_role or request.job_description),
        ),
    }
    prompt = "Candidate profile, role, job description, requested count and distribution:\n" + json.dumps(prompt_data, ensure_ascii=False) + "\nGenerate the requested questions now."

    for attempt in range(2):
        attempt_prompt = prompt
        if attempt:
            attempt_prompt += "\nYour previous output did not satisfy the requested structure or grounding. Correct it."
        try:
            with inference_lock:
                result = llm.create_chat_completion(
                    messages=[
                        {"role": "system", "content": SYSTEM_PROMPT},
                        {"role": "user", "content": attempt_prompt},
                    ],
                    response_format={"type": "json_object"},
                    temperature=0.2,
                    top_p=0.8,
                    max_tokens=min(1800, request.count * 180),
                    repeat_penalty=1.1,
                )
            content = result["choices"][0]["message"]["content"]
            parsed = extract_json(content)
            questions = validate_questions(
                parsed, profile, request.count,
                job_targeted=bool(request.job_role or request.job_description),
            )
            return {
                "questions": questions,
                "generator": "qwen3-0.6b-v3-qlora",
                "model": MODEL_PATH.name,
                "count": len(questions),
            }
        except QuestionValidationError as error:
            logger.warning("Question output validation failed (attempt %d, %s)", attempt + 1, str(error))
            if attempt == 1:
                raise HTTPException(
                    status_code=502,
                    detail="The local model did not return valid grounded questions after retry.",
                ) from error
        except HTTPException:
            raise
        except Exception as error:
            logger.error("Local question inference failed (%s)", type(error).__name__)
            raise HTTPException(status_code=500, detail="Local question inference failed.") from error

    raise HTTPException(status_code=502, detail="The local model did not return valid grounded questions.")
