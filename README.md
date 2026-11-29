# Resume Interview Platform

A resume-based interview platform. Its root implementation uses React/Vite, FastAPI, PostgreSQL, SQLAlchemy/Alembic, and provider-independent Gemini question generation and semantic answer evaluation. Gemini (`gemini-3.5-flash-lite`) is the default provider; the existing local Qwen3-0.6B GGUF remains optional for question generation. The code includes resume intake, extracted candidate profiles, personalized questions, written answers, semantic feedback, and bounded follow-ups; status and verification limits are listed below.

## Current verified status

| Component | Status | Evidence / Notes |
|---|---|---|
| Environment | Partially working | Python 3.13.12, Node 22.16.0, npm 10.9.2, Docker 29.9.2, Compose v5.6.1 available. Project `.venv` created. Native LLM build lacks Windows C++ build tools. |
| Docker | Working and verified | Backend image rebuilt; PostgreSQL, backend, and confidence are healthy; frontend is running after the forward migration. |
| PostgreSQL | Working and verified | Existing database is at `0005_question_grounding`; historical rows and volume preserved. |
| Backend | Working and verified | Rebuilt container healthy; `/health` and `/ready` return 200 at Alembic head. |
| Resume parsing | Working and verified | Parser tests cover synthetic text/PDF/DOCX; education and conservative name-candidate extraction included. |
| Candidate extraction | Working and verified | Synthetic API tests confirm profile/session persistence in SQLite; outputs remain heuristic and unverified facts. |
| Gemini provider | Working and verified for synthetic data | Actual live generation passed for resume-only, role-only, description-only, and role-plus-description modes; live semantic evaluation and reports also passed in isolated SQLite. |
| Local Qwen3 model | Optional / not tested | Existing inference implementation and model are preserved; Compose exposes it only under `local-llm` profile. |
| Question generation | Working and verified for synthetic data | Exactly 5, 7, or 10 grounded questions are validated before persistence. Resume-only omits Role-Specific/job-fit questions; targeted modes require job context plus a matching cited resume skill. |
| Question persistence | Partially working | Synthetic SQLite API test verifies persistence and retrieval; PostgreSQL persistence not tested. |
| Frontend | Working and verified by automated checks | Navigation tests, production build, and HTTP response pass. Manual browser click-through remains unverified because the Windows UI helper failed to capture Edge. |
| Answer evaluation | Working and verified for synthetic data | Ten live Gemini evaluations returned validated scores; answers persisted before evaluation. Confidence and hiring suitability are not assessed. |
| End-to-end workflow | API verified for synthetic data | Four live Gemini modes, 10 evaluations, two completions/reports, and same-candidate session isolation passed using in-memory SQLite. No live PostgreSQL records were created. |

Latest automated results: backend suite **107 passed**; focused API/Gemini/evaluation suite **81 passed**; frontend tests **3 passed**; production build and `docker compose config --quiet` passed. Manual browser click-through is still unverified because the Windows UI helper failed to capture the Edge window.

Run the Python suite with `.\.venv\Scripts\python.exe -m pytest -q`, frontend navigation tests with `npm --prefix frontend test`, and the production build with `npm --prefix frontend run build`. See [docs/PROJECT_AUDIT.md](docs/PROJECT_AUDIT.md), [docs/DEBUGGING_LOG.md](docs/DEBUGGING_LOG.md), and [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for evidence and remaining work.

## Features

- PDF/DOCX upload with size and file-signature checks, unique stored filenames, and cleanup if database persistence fails.
- Rule-based extraction of a conservative first-line candidate-name candidate, skills, experience, projects, education/certifications, and domains.
- Candidate, profile, session, question, answer, and answer-evaluation persistence.
- Gemini-default question generation with 5, 7, or 10 questions; resume-only interviews omit Role-Specific, while job-targeted interviews include it; local Qwen is optional.
- Question/session retrieval and written-answer submission from the React UI.
- Gemini semantic answer evaluation with six scored dimensions, specific feedback, an illustrative stronger answer, and a bounded optional follow-up.
- Explicit interview completion after every primary question has a saved answer; unanswered optional follow-ups can be skipped.
- Idempotent completion and a persisted report route with honest aggregates over available primary-question evaluations.

Authentication, audio/video interviews, speech-derived confidence, and recruiter reports are not implemented.

## Architecture

```mermaid
flowchart TD
    C[Candidate] -->|PDF/DOCX| FE[React + Vite :5173]
    FE -->|/api proxy| BE[FastAPI backend :8010]
    BE --> RP[Resume parser]
    BE -->|SQLAlchemy / psycopg| DB[(PostgreSQL :5432)]
    BE --> AI[AI provider interface]
    AI -->|HTTPS; backend-only key| Gemini[Gemini API]
    AI -. optional .->|HTTP| LLM[Local Qwen API :8001]
    LLM --> CPP[llama-cpp-python]
    CPP --> GGUF[Existing Qwen3-0.6B GGUF Q4_K_M]
    BE -->|answer + question/profile context| AI
    BE -. optional diagnostics .-> CS[Confidence service :8002]
```

See [ARCHITECTURE.md](docs/ARCHITECTURE.md) for service responsibilities, relationships, and request flow.

## Project structure

```text
.
├── backend/
│   ├── app/main.py                   Upload, generation, session, question, answer APIs
│   ├── app/core/config.py            Environment settings
│   ├── app/db/{base,session}.py      SQLAlchemy base and connection
│   ├── app/models/{__init__,interview,report,resume,violation}.py
│   ├── app/services/{__init__,resume_parser}.py
│   ├── app/services/ai/              Provider interface, Gemini/Qwen adapters, schemas
│   ├── app/{__init__.py}
│   └── requirements.txt
├── confidence-service/
│   ├── app/{__init__,main}.py        Health and literal evidence endpoint
│   └── requirements.txt
├── database/
│   ├── alembic.ini
│   └── migrations/{env.py,script.py.mako,versions/0001_initial_schema.py,
│       versions/0002_add_experience_details.py,versions/0003_add_education_and_answer_evaluation.py,
│       versions/0004_semantic_answer_evaluation.py,versions/0005_question_grounding.py}
├── docs/{ARCHITECTURE,DEBUGGING_LOG,PROJECT_AUDIT}.md
├── frontend/
│   ├── src/{main.jsx,styles.css}
│   ├── {index.html,package.json,package-lock.json,vite.config.js}
├── llm-service/
│   ├── app/{__init__,main,question_validation}.py
│   ├── models/qwen3-0.6b-v3-q4_k_m.gguf
│   ├── {requirements.txt,test_inference.py}
├── Minor_project-main/              Nested partial copy (compose, backend, frontend, LLM app)
├── backup_v3_integration/           {requirements.txt,main.py,backend_main.py,
│                                     frontend_main.jsx,Dockerfile.llm}; retained unchanged
├── scripts/check-project.ps1        Tests/build/local service smoke check
├── tests/
│   ├── conftest.py
│   ├── test_{backend_api,confidence_service,llm_question_validation,resume_parser}.py
│   └── fixtures/{resume_alex_doe,resume_priya_shah,resume_sam_lee}.txt
├── transfer/                         Model copy and SHA256SUMS.txt
├── uploads/                           Existing candidate files; preserve as private data
├── Dockerfile.{backend,confidence,frontend,llm}
├── docker-compose.yml
├── {.dockerignore,.gitignore,.env.example,package.json,package-lock.json,pytest.ini,
│   requirements-dev.txt,README.md}
```
```

## Prerequisites and versions

- Python 3.12 in containers; local tests were run on Python 3.13.12.
- Node.js 22.16.0 and npm 10.9.2 were used for install/build.
- Docker Desktop with Linux engine and Compose v2+; observed CLI: Docker 29.9.2, Compose v5.6.1.
- The existing file `llm-service/models/qwen3-0.6b-v3-q4_k_m.gguf` (396,704,608 bytes; approximately 378.3 MiB).
- Sufficient memory for llama.cpp model loading. Runtime usage is unverified.

## Environment configuration

Copy `.env.example` to `.env` and replace the placeholder values. Set `GEMINI_API_KEY` locally; the key is read only by FastAPI and is never exposed to the frontend. Defaults are `AI_PROVIDER=gemini` and `GEMINI_MODEL=gemini-3.5-flash-lite`. Keep `POSTGRES_PASSWORD` and the password embedded in `DATABASE_URL` consistent; URL-encode reserved characters. `.env` is ignored by Git. Do not commit actual credentials.

Compose requires `POSTGRES_DB`, `POSTGRES_USER`, and `POSTGRES_PASSWORD`. The backend builds its SQLAlchemy URL safely from those same values and `DATABASE_HOST=postgres`, keeping backend authentication aligned with PostgreSQL's initialization settings. Optional settings include `LLM_SERVICE_URL`, `CONFIDENCE_SERVICE_URL`, `MODEL_THREADS`, `MODEL_PATH`, and `MAX_UPLOAD_SIZE_BYTES`. A locally run backend may instead use the optional `DATABASE_URL` override and must point to the host-accessible PostgreSQL address.

## Docker setup

From the repository root, after configuring `.env`:

```powershell
docker compose config --quiet
docker compose up -d postgres confidence-service
docker compose run --rm backend alembic current
docker compose run --rm backend alembic history
docker compose run --rm backend alembic upgrade head
docker compose up --build -d
docker compose ps
```

Migration execution is explicit and additive. Existing named volume `postgres-data` is preserved. Never use `docker compose down -v` for routine stopping; it deletes PostgreSQL data. To stop without removing data, run `docker compose down`.

Declared ports: PostgreSQL 5432, optional LLM 8001, confidence 8002, backend 8010, frontend 5173. Readiness requires PostgreSQL at revision `0005_question_grounding`. Gemini key configuration and confidence service are reported as optional dependencies; startup does not call Gemini or wait for its API. Optional Qwen readiness is also diagnostic rather than a frontend-start gate.

Runtime on 2026-11-28 verified PostgreSQL, backend, confidence service, and frontend running. The backend is healthy at revision `0005_question_grounding`; `/health` and `/ready` return HTTP 200. Synthetic live Gemini API workflows passed in all four context modes. The manual browser click-through remains unverified.

## Database and migrations

Alembic configuration is `database/alembic.ini`; migration scripts live in `database/migrations/versions/`. The backend image sets `ALEMBIC_CONFIG=/app/database/alembic.ini`, so `alembic current`, `alembic history`, and `alembic upgrade head` work from the backend container's `/app` working directory. On the host, use `alembic -c database/alembic.ini ...` from the repository root. `env.py` uses application settings for the database URL and imports the ORM metadata.

Alembic manages PostgreSQL tables for candidates, resume profiles, sessions, questions, answers, integrity violations, and reports. Migration `0002` adds experience details; migration `0003` adds education, question category, and evaluation JSON; migration `0004_semantic_answer_eval` adds interview role/job description, evaluation retry state, and a separate JSON field for prior literal evaluations; migration `0005_question_grounding` adds question citations and grounding type while backfilling legacy rows. Existing answer rows are preserved.

The project database was previously at `0003_education_answer_eval`; forward-only migrations to `0004_semantic_answer_eval` and `0005_question_grounding` have been applied and readiness reports the current revision. Revision identifiers must fit the existing Alembic `version_num VARCHAR(32)`. Never reset the database or run migration downgrades as a troubleshooting shortcut. The migrations refuse downgrade because it could discard preserved answer history or provenance.

## Backend setup

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
$env:DATABASE_URL = "postgresql+psycopg://<user>:<url-encoded-password>@localhost:5432/<database>"
$env:LLM_SERVICE_URL = "http://localhost:8001"
$env:AI_PROVIDER = "gemini"
$env:GEMINI_MODEL = "gemini-3.5-flash-lite"
$env:GEMINI_API_KEY = "<your-key>"
$env:CONFIDENCE_SERVICE_URL = "http://localhost:8002"
$env:PYTHONPATH = (Resolve-Path backend).Path
.\.venv\Scripts\python.exe -m uvicorn app.main:app --app-dir backend --reload --port 8010
```

`GET /health` is liveness. `GET /ready` requires database connectivity and the current migration revision. AI provider key/model configuration and confidence-service health are reported as optional diagnostics and do not block frontend startup. It makes no Gemini request. Safe diagnostic codes never include credentials or candidate data.

## Frontend setup

```powershell
npm --prefix frontend ci
npm --prefix frontend run dev
npm --prefix frontend run build
```

`VITE_API_PROXY_TARGET` defaults to `http://127.0.0.1:8010` outside Compose; Compose sets the internal backend address. `npm audit fix` applied updates within the declared compatible range; the registry reported zero vulnerabilities afterward. Live browser checks were not available.

## AI question generation

The backend uses an internal provider contract. Gemini is the default and calls the Google Generative Language REST API from the backend with `GEMINI_API_KEY` in a request header. Requests ask for JSON matching the question schema; Pydantic validates the response, then backend checks enforce requested count, category distribution, distinctness, skill tags, and overlap with extracted candidate information before any question rows are committed. The setup screen accepts an optional role and job description plus a 5/7/10 question count; resume facts remain the source of grounding. Timeout, quota/rate limit, credential, unavailable-model, invalid-output, and provider failures receive safe responses. Transient network/5xx and malformed/incomplete structured output receive at most one retry. Logs omit resume content and completions.

### Semantic answer evaluation

Answer submission saves the transcript first and then asks the selected provider to evaluate it against the question, category, difficulty, question skills, extracted profile, target role, job description, and submitted answer. Gemini returns a schema-validated evaluation. The API computes the overall score from six dimensions: technical correctness 25%, conceptual understanding 20%, relevance 15%, completeness 15%, practical application 15%, and written clarity 10%. This weighted score is coaching guidance, not a validated psychometric measure. Written clarity does not measure spoken communication, and text answers do not measure confidence.

Provider failures leave the submitted answer stored and mark evaluation unavailable; the UI lets the candidate retry or continue without showing a fabricated score. Repeating the same answer reuses a completed evaluation; an in-progress lease prevents concurrent duplicate calls and permits recovery after a stale request. Gemini does not retry evaluation automatically, reducing duplicate free-tier requests. Empty answers are explicitly persisted with a zero result and no Gemini request. Evaluation settings are `ANSWER_EVALUATION_TIMEOUT_SECONDS` (default 60), `ANSWER_EVALUATION_LEASE_SECONDS` (default 120), and `MAX_FOLLOW_UPS_PER_QUESTION` (default 1, maximum 2).

### Completing an interview and viewing its report

The interview page enables **Complete Interview & View Report** only after every primary question has a saved answer and no answer evaluation is still in progress. Optional follow-ups remain separately stored and evaluated; leaving one unanswered is equivalent to skipping it and never blocks completion or increases the primary question count. `POST /interview/{session_id}/complete` rechecks these conditions on the backend, changes the existing session status to `completed`, and creates or returns the unique persisted `FinalReport`. Repeated completion requests return the same report. `GET /interview/{session_id}/report` serves that report after a page refresh. Its aggregate uses the mean of available, schema-shaped primary-question semantic evaluations; unanswered evaluations are not treated as zero, and no aggregate score is presented if none are available. Follow-up evaluations remain available on the interview session.

Gemini can optionally return a follow-up. It is persisted as a child question with `is_followup=true` and `parent_question_id` and does not count toward the primary 5/7/10 interview length. The default per-primary limit is one and follow-up questions cannot recursively create more. The existing confidence service is not used to score written answers; any future speech confidence signal must be separate and based on measurable audio features.

Set `AI_PROVIDER=gemini`, `GEMINI_MODEL=gemini-3.5-flash-lite`, and a private `GEMINI_API_KEY`. Automated provider tests use mocked responses and do not consume API requests. A synthetic live Gemini workflow was verified on 2026-11-28 across all four context modes; no personal resume was sent.

### Optional local Qwen service

The local Docker image installs the declared `llama-cpp-python==0.3.16` requirement and expects the existing GGUF at `/app/llm-service/models/qwen3-0.6b-v3-q4_k_m.gguf`. It uses CPU inference with a 2048-token context, configurable `MODEL_THREADS` (default 2), and batch 128. Generation is serialized within the process, retried once on output-validation failure, and returns safe errors without raw completions. It never falls back to hardcoded/template questions.

The model artifact and implementation are retained. Default Compose startup does not start or load the model. To opt in, set `AI_PROVIDER=qwen` and `LLM_SERVICE_URL=http://llm-service:8001` in `.env`, then run `docker compose --profile local-llm up -d llm-service`. A direct inference request was not performed for this Gemini integration. The repository does not contain training scripts or data to independently verify historical QLoRA/training-set claims.

For a local run, install `llm-service/requirements.txt` in an environment with a compatible C/C++ build toolchain, set `MODEL_PATH` to the existing file's absolute path and `MODEL_THREADS` as desired, then run `python -m uvicorn app.main:app --app-dir llm-service --port 8001`. The confidence API can be started with `python -m uvicorn app.main:app --app-dir confidence-service --port 8002`.

## API endpoints

| Method/path | Request / behavior |
|---|---|
| `GET /health` | Backend liveness. |
| `GET /ready` | Required DB and Alembic head; optional provider and confidence diagnostics. |
| `POST /resume/upload` | Multipart `file`, PDF/DOCX, max 10 MiB by default; returns extracted profile and candidate/session IDs. |
| `POST /interview/generate` | JSON `{ "candidate_id": 1, "session_id": 1, "count": 5, "job_role": "Backend Engineer", "job_description": "..." }`; count may be 5, 7, or 10 and defaults to 5. Repeated generation conflicts. |
| `GET /interview/{session_id}` | Session, candidate/profile, questions, and stored evaluation feedback. |
| `GET /interview/{session_id}/questions` | Stored questions for the session. |
| `POST /interview/{session_id}/answers` | JSON `{ "question_id": 1, "answer": "..." }`; persists the answer first, then returns semantic evaluation status and feedback. |
| Optional Qwen `GET /health`, `POST /generate-questions` | Model readiness and local generation when `AI_PROVIDER=qwen`. |
| Confidence `GET /health`, `POST /evaluate-answer` | Health and literal evidence coverage; no semantic or psychological claims. |

Example successful generation response shape (values illustrative):

```json
{
  "candidate_id": 1,
  "session_id": 1,
  "generator": "gemini",
  "questions": [
    {"id": 1, "question": "How did Python support the project?", "category": "Technical", "difficulty": "medium", "expected_concepts": ["Python"], "skill_tags": ["Python"]}
  ]
}
```

The runtime response contains exactly the requested number of questions. The JSON snippet is a schema example, not a claim about actual model output.

An answer response has `evaluation_status` set to `completed`, `unavailable`, or `in_progress`. Only completed evaluations include a score; unavailable results retain the answer and return a safe retry message. Example completed evaluation shape (illustrative):

```json
{
  "id": 21,
  "question_id": 4,
  "evaluation_status": "completed",
  "evaluation": {
    "technical_correctness": 8,
    "conceptual_understanding": 7,
    "relevance": 9,
    "completeness": 6,
    "practical_application": 7,
    "communication_clarity": 8,
    "overall_score": 7.5,
    "strengths": ["Explained the request-validation approach"],
    "missing_concepts": ["Failure recovery detail"],
    "technical_inaccuracies": [],
    "improvement_suggestions": ["Explain how you would test the failure path."],
    "stronger_answer_example": "I would validate input, handle failures, and test recovery behavior.",
    "summary": "Relevant understanding, with room to expand the failure-handling explanation.",
    "follow_up_recommended": true,
    "follow_up_question": "How would you test recovery from that failure?"
  },
  "message": null,
  "follow_up_question": {"id": 22, "question": "How would you test recovery from that failure?", "is_followup": true}
}
```

## Tests and verification

```powershell
$env:PYTHONPATH = (Resolve-Path backend).Path
.\.venv\Scripts\python.exe -m pytest -q
npm --prefix frontend test
npm --prefix frontend run build
```

Synthetic Python tests and the frontend production build passed in the earlier audit phase. This repair additionally verified live Alembic `current`, `history`, and `upgrade head`, PostgreSQL connectivity, backend `/health` and `/ready`, Compose service health, and frontend HTTP 200. The synthetic backend integration test still does not prove actual inference or the complete resume upload-to-answer workflow. See the debugging log for exact results.

On 2026-11-27, the full Python suite passed (**67 passed**, one Starlette deprecation warning), the frontend production build passed, and `docker compose config --quiet` passed. Backend and frontend images were rebuilt; PostgreSQL, backend, and confidence are healthy; `/health` and `/ready` return HTTP 200; the frontend returns HTTP 200. Completion/report API cases use an isolated in-memory SQLite database. Gemini tests use mocked responses; a live Gemini evaluation and automated browser click-through were not tested.

## Troubleshooting

- **Alembic cannot find its config:** backend image sets `ALEMBIC_CONFIG=/app/database/alembic.ini`; on the host use `alembic -c database/alembic.ini ...`.
- **Alembic version value too long:** migration revision identifiers must be at most 32 characters for the current `alembic_version` column.
- **PostgreSQL password authentication fails although Compose variables match:** a persistent PGDATA volume retains the role password from initialization; reconcile the existing role credential deliberately with the configured secret without resetting the volume.
- **Compose says required variables are missing:** copy `.env.example` to `.env`, replace placeholders, and keep the DB URL password in sync.
- **Backend readiness is unhealthy:** inspect sanitized service health and apply Alembic `upgrade head`. For Gemini, configure `GEMINI_API_KEY`; for Qwen, start the optional `local-llm` profile and confirm the model loaded.
- **`llama-cpp-python` build fails on Windows:** install a compatible native C/C++ toolchain or use the provided Linux Docker image where supported; do not swap to an external API or another model.
- **Question generation returns an error:** check for a configured `GEMINI_API_KEY`, model availability, free-tier quota, and candidate profile signal. Provider logs record status/timing without candidate content; no fallback questions are generated.
- **`pytest` cannot import `app`:** run from repository root with `PYTHONPATH` set to `backend` as shown.

## Known limitations and next work

- Full browser navigation has not been automated; completion, report retrieval, optional-follow-up exclusion, missing-answer rejection, and idempotent completion are covered by API tests.
- No authentication/authorization; do not expose the prototype to the public internet.
- Resume extraction and name candidate detection are heuristic and can be incomplete or wrong; review extracted data.
- Audio/video capture, authentication, and recruiter reports are not implemented.
- The nested duplicate and backup directories remain intact; root Compose uses the root implementation.


## Multi-user product milestone (local)

The app now includes candidate registration/login, persistent revocable server-side sessions, owner-scoped candidate/resume/interview/report APIs, resume profile review/editing, a candidate dashboard, interview history, and report navigation. This is a local product foundation; it has not been security-reviewed or verified for public production deployment.

### Authentication and data ownership

Passwords are hashed with Argon2. Authentication uses an opaque random session token in an HttpOnly cookie; only its digest is stored in PostgreSQL. State-changing browser requests use a CSRF token and same-origin checks. Set `APP_ORIGIN` to the exact browser origin (for local Compose, `http://localhost:5173`). Set `AUTH_COOKIE_SECURE=true` only when serving over HTTPS; the local HTTP setup uses `false`. Do not expose the backend directly to untrusted networks.

Migration `0006_user_accounts_ownership` is additive: it adds account/session tables and nullable ownership/contact/profile columns. Existing candidate rows remain unclaimed (`owner_user_id` is null), and new accounts cannot discover or claim them automatically. Historical interviews, answers, reports and uploaded files are preserved. A future legacy association must use an identity verification and audited administrative process; do not bulk-assign old rows. The migration is intentionally not reversible through Alembic downgrade because dropping the new account/ownership structures could destroy data. Preserve a verified backup before any future rollback plan.

### Current scope and limitations

The dashboard and history use persisted candidate-owned data. Resume edits are saved separately from the extracted snapshot and are used for future interview generation. Learning roadmap, voice interview, speech-to-text/text-to-speech, per-skill longitudinal analytics, email verification, password reset, rate limiting and account recovery are not implemented. Logout revokes the current server-side session. Browser viewport/click-through testing has not been completed in this environment; automated DOM tests and the production build are not substitutes for it. Public SaaS deployment requires a security review, HTTPS and secure cookies, operational monitoring, backup/restore drills, rate limiting, dependency review, and a documented legacy-record linking process.

### Run the local multi-user app

1. Copy `.env.example` to `.env` if needed and fill only local credentials. Keep `.env` private. `GEMINI_API_KEY` is optional for auth/dashboard navigation and required for live Gemini generation/evaluation.
2. Start/rebuild the app with `docker compose up -d --build backend frontend`. PostgreSQL data is preserved; do not use volume-removal commands.
3. Open `http://localhost:5173`, register a new account, upload a synthetic or authorized resume, review its extracted profile, and prepare an interview.
4. Check `http://localhost:8010/health` and `http://localhost:8010/ready`; the ready response includes the current migration revision.

Automated UI checks are `npm --prefix frontend test`; frontend production build is `npm --prefix frontend run build`. Backend checks are `$env:PYTHONPATH = (Resolve-Path backend).Path; .\\.venv\\Scripts\\python.exe -m pytest -q`. The browser workflow and viewport matrix still require manual verification.
