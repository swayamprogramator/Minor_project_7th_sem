"""Direct smoke check for the configured local Qwen model; prints no generated text."""

import json
import os
from pathlib import Path

from llama_cpp import Llama

from app.question_validation import extract_json, validate_questions

MODEL_PATH = Path(os.getenv("MODEL_PATH", Path(__file__).parent / "models" / "qwen3-0.6b-v3-q4_k_m.gguf"))
PROFILE = {
    "skills": ["Python", "FastAPI"],
    "projects": ["Synthetic Ledger API"],
    "experience": ["Built a Python API service"],
    "education": ["Computer Science"],
    "domains": ["backend"],
}
QUESTION_COUNT = 5
SYSTEM_PROMPT = """Generate five distinct resume-grounded interview questions with one each of
Project, Technical, Scenario, Deep Dive, and Role-Specific categories. Ground every question in
a profile detail. Do not invent facts. Return valid JSON only."""


def main() -> None:
    if not MODEL_PATH.is_file():
        raise SystemExit("Configured GGUF model file was not found.")
    model = Llama(
        model_path=str(MODEL_PATH),
        n_ctx=4096,
        n_threads=max(1, int(os.getenv("MODEL_THREADS", "2"))),
        n_batch=128,
        verbose=False,
    )
    completion = model.create_chat_completion(
        messages=[
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": "Candidate profile and category distribution:\n" + json.dumps({"profile": PROFILE, "count": QUESTION_COUNT, "categories": ["Project", "Technical", "Scenario", "Deep Dive", "Role-Specific"]}) + "\nGenerate the requested questions."},
        ],
        response_format={"type": "json_object"},
        temperature=0.2,
        top_p=0.8,
        max_tokens=QUESTION_COUNT * 180,
        repeat_penalty=1.1,
    )
    questions = validate_questions(
        extract_json(completion["choices"][0]["message"]["content"]), PROFILE, QUESTION_COUNT
    )
    print(f"SUCCESS: validated {len(questions)} questions; categories={','.join(item['category'] for item in questions)}")


if __name__ == "__main__":
    main()
