# Architecture

## Services and responsibilities

```mermaid
flowchart LR
    Candidate --> UI[React/Vite]
    UI -->|/api proxy| API[FastAPI backend]
    API -->|temporary upload| Parser[PDF/DOCX text + profile extraction]
    API -->|SQLAlchemy / psycopg| DB[(PostgreSQL)]
    API --> AI[AI provider interface]
    AI -->|HTTPS; backend-only key| Gemini[Gemini API]
    AI -. optional .->|HTTP| LLM[Local Qwen service]
    LLM --> CPP[llama-cpp-python]
    CPP --> GGUF[Existing Qwen3-0.6B GGUF]
    API -->|question/profile/role/answer context| AI
    API -. health diagnostics only .-> Evidence[Confidence service]
    API --> UI
```

- **Frontend:** React routes provide resume upload, generated question display, interview question retrieval, written-answer submission, semantic feedback, and explicit optional follow-up presentation. The Vite `/api` proxy strips `/api` and forwards to the backend.
- **Backend:** validates uploads, parses profiles, persists candidates/profiles/sessions and target role context, orchestrates provider-independent question generation/evaluation, serves session/questions, and persists answers before invoking semantic evaluation.
- **PostgreSQL:** persistent data store. Alembic migrations are authoritative; `0004_semantic_answer_eval` adds nullable role/job-description context, evaluation state/lease timestamp, and a separate legacy-evaluation JSON field. `0005_question_grounding` adds question provenance and preserves existing rows with `legacy` grounding markers.
- **AI provider interface:** `backend/app/services/ai/base.py` defines the async generation/evaluation/health contract. Gemini is selected by default and calls the Google REST API using a backend-only key; question generation uses bounded retries for transient or malformed responses, while answer evaluation deliberately makes one request per user action to avoid duplicate free-tier usage. Structured outputs are Pydantic-validated and logs contain timing/token metadata, not candidate content.
- **Optional Qwen service:** the existing local service independently loads the configured GGUF through llama.cpp only when selected. Docker Compose puts it behind the `local-llm` profile; normal startup does not load the model. It remains available without becoming a required dependency.
- **Confidence service:** retained as a separately available literal phrase-coverage endpoint for compatibility, but it is no longer used for written-answer scoring. It cannot measure confidence or hiring suitability.

## Database relationships

```mermaid
erDiagram
    CANDIDATES ||--o| RESUME_PROFILES : has
    CANDIDATES ||--o{ INTERVIEW_SESSIONS : participates
    INTERVIEW_SESSIONS ||--o{ QUESTIONS_ASKED : contains
    QUESTIONS_ASKED ||--o{ ANSWERS : receives
    INTERVIEW_SESSIONS ||--o{ VIOLATIONS : records
    INTERVIEW_SESSIONS ||--o| FINAL_REPORTS : summarizes
    QUESTIONS_ASKED ||--o| QUESTIONS_ASKED : followup_to
```

`ResumeProfile` has one row per candidate (`candidate_id` unique). Interview sessions retain the optional target job role and description. Answers store the transcript, evaluation status and start lease, semantic result in `evaluation_json`, and prior literal results in `legacy_evaluation_json`. `uncertainty`, `decision`, and old `completeness_score` are not used for confidence claims. Follow-up questions use `is_followup` plus a parent-question foreign key and do not count among primary questions.

## Request/data flow

1. UI sends a PDF/DOCX multipart upload to `POST /api/resume/upload`.
2. Backend enforces a configured byte limit and basic file signature checks, parses a temporary unique file, then writes the durable file under a generated UUID filename.
3. Candidate, extracted profile, and active session are inserted in one DB transaction. On DB failure, the newly created file is removed; pre-existing files are never overwritten.
4. UI requests `POST /api/interview/generate` with candidate/session IDs, a validated count of 5, 7, or 10, optional target role, and optional job description.
5. Backend verifies the profile and session, calls the selected AI provider, independently validates structure and resume grounding, then persists the full category/difficulty/concept data. A second generation request for the same session returns conflict.
6. UI loads `GET /api/interview/{session_id}` or `/questions`, renders stored questions, and sends answers to `/answers`.
7. Backend persists each answer transcript and an evaluation state before making an AI request. It sends only the relevant question, category, difficulty, skill tags, extracted profile, session role/job description, and answer to the provider.
8. Gemini returns structured scores/feedback. The backend validates the schema and computes overall as 25% technical correctness + 20% conceptual understanding + 15% relevance + 15% completeness + 15% practical application + 10% written clarity. The result and any permitted follow-up child question are persisted together. Provider failure leaves the transcript saved and makes evaluation explicitly retryable.
9. Candidate can optionally answer or skip follow-ups. Completion validates that all primary questions have saved answers and no answer evaluation is pending; follow-ups do not affect that requirement. `POST /interview/{session_id}/complete` marks the session completed and persists one `FinalReport` row. `GET /interview/{session_id}/report` returns the persisted report on the report route or after refresh. Completion retries are idempotent. Aggregate scores average only valid available primary semantic evaluations; unavailable results are never fabricated as zero.

## API contracts

- `GET /health`: backend liveness only.
- `GET /ready`: requires PostgreSQL connectivity and the current Alembic revision; provider/confidence status is optional diagnostic data and never triggers a Gemini request.
- `POST /resume/upload`: multipart `file`; returns filename, conservative candidate-name candidate, extracted skills/experience/projects/education/domains, and IDs.
- `POST /interview/generate`: `{candidate_id, session_id, count?: 5|7|10, job_role?: string, job_description?: string}`; returns exactly the requested persisted questions.
- `GET /interview/{session_id}`: session, profile, stored questions, and answer evaluations.
- `GET /interview/{session_id}/questions`: persisted questions.
- `POST /interview/{session_id}/answers`: `{question_id, answer}`; saves first, returns `evaluation_status` (`completed`, `unavailable`, `in_progress`), semantic evaluation when available, and an optional persisted follow-up. Identical retries reuse completed results; a lease suppresses concurrent duplicate requests.
- `POST /interview/{session_id}/complete`: validates required primary answers and pending evaluations, then marks the session completed and creates/returns its persisted report. Unanswered optional follow-ups do not block completion. Repeated calls return the same report.
- `GET /interview/{session_id}/report`: returns the persisted final report only after session completion.
- Optional Qwen `GET /health` and `POST /generate-questions`; confidence `GET /health` and `POST /evaluate-answer`.

## Interview lifecycle and limits

Authentication and authorization are not implemented, so the current local prototype must not be exposed publicly. Written answers only are supported. Parser outputs are heuristic candidates, and candidate-name extraction returns only a conservative first-line candidate; users/reviewers must verify extracted facts. Gemini scores are model-generated coaching feedback, not validated hiring decisions. Written clarity is not spoken communication and no confidence is inferred from text. Recruiter reports remain incomplete.

Compose readiness requires PostgreSQL and Alembic revision `0005_question_grounding` after migration. Gemini key configuration, confidence health, and optional Qwen model health are diagnostic dependencies and do not prevent startup. Startup and recurring Docker probes do not generate Gemini content. The sole Alembic config is `database/alembic.ini`; the backend image sets `ALEMBIC_CONFIG=/app/database/alembic.ini`, while host commands use `-c database/alembic.ini`. Apply migrations explicitly and forward-only.

## Interview length and evaluation boundary

Initial question sets support 5, 7, and 10 primary items. Resume-only generation uses no Role-Specific category; the removed slot is allocated to Technical questions. If a role or job description is supplied, the targeted distribution includes Role-Specific questions and backend validation requires a citation to the available session job context plus a matching cited resume skill. Optional AI-generated follow-ups are separately stored and limited to one by default (configurable up to two) per primary question, without recursive follow-ups. Skill tags reuse the existing JSON `expected_concepts` column.

The semantic scoring weights are technical correctness 25%, conceptual understanding 20%, relevance 15%, completeness 15%, practical application 15%, and written clarity 10%. This is a transparent feedback rubric, not a psychometric scale. Gemini evaluation has a configurable 60-second timeout and no automatic retry. Identical completed answer submissions do not make another model call. Empty answers receive an explicit zero without a Gemini request. The confidence service remains separate and is not called for written-answer evaluation.
