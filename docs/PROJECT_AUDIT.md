# Project Audit — Resume Interview Platform

**Audit date:** 2026-11-03  
**Scope:** Read-only inspection of application code plus safe local baseline commands. No application code or database data was changed. Documentation was updated after inspection.  
**Repository state:** This directory has no `.git` metadata, so a Git status or diff cannot be produced.

## Executive summary

The active implementation is a five-container Compose design: React/Vite frontend, FastAPI orchestration backend, PostgreSQL 16, a separate FastAPI local Qwen service, and a separate confidence-service process. The backend has resume parsing and upload persistence plus a question-generation route. The LLM source loads the local Qwen GGUF and requests structured questions. The confidence service has only a health route. Interview answer submission, evaluation, question retrieval, and reports are not wired into API routes or UI flows.

The compose file parses, the Qwen GGUF exists at the path used by the service, and the model checksum file records the same filename for the transfer copy. Runtime verification is blocked: Docker cannot connect to its Linux engine; local Python 3.13 lacks the project dependencies and pytest; frontend's `vite` executable is unavailable. PostgreSQL connectivity, migrations, service health, inference, and end-to-end behavior therefore remain untested.

## Architecture found

```mermaid
flowchart TD
    C[Candidate] -->|PDF/DOCX| FE[React 18 + Vite 6 :5173]
    FE -->|/api proxy| BE[FastAPI backend :8010]
    BE -->|temporary file| RP[Rule-based PDF/DOCX parser]
    BE -->|SQLAlchemy / psycopg| PG[(PostgreSQL 16 :5432)]
    BE -->|HTTP POST /generate-questions| LLM[FastAPI LLM service :8001]
    LLM --> CPP[llama-cpp-python]
    CPP --> GGUF[Qwen3-0.6B v3 GGUF Q4_K_M]
    BE -. configured URL; no call implemented .-> CS[Confidence service :8002]
    PG -. answer/report tables only .-> BE
```

The observed implementation sequence is upload → local parser → candidate/profile/session database writes → optional generation request → local LLM response → question database writes. The generation route does not retrieve persisted questions, and there are no answer or evaluation routes. The React interview and report routes are placeholders.

## Project layout

```text
.
├── backend/                       FastAPI orchestration app, ORM models, parser, settings
├── confidence-service/            Health-only FastAPI service
├── database/                      Alembic config and two PostgreSQL migrations
├── docs/                           This audit and debugging log
├── frontend/                      React/Vite app, lockfile, source and styles
├── llm-service/                    FastAPI Qwen inference app, GGUF model, smoke script
├── Minor_project-main/             Nested partial duplicate of compose/backend/frontend/LLM
├── backup_v3_integration/          Older implementation snapshots
├── scripts/check-project.ps1       Parser/build/health smoke script
├── tests/                           Parser tests and text fixtures
├── transfer/                       Second GGUF copy and checksum manifest
├── uploads/                         Two existing resume PDFs (sensitive user data)
├── Dockerfile.*                     Service images
├── docker-compose.yml               Local multi-container stack
├── package.json / package-lock.json Root package metadata
└── README.md                        Project and operation guide
```

Key source files: `backend/app/main.py`, `backend/app/services/resume_parser.py`, `backend/app/models/`, `backend/app/core/config.py`, `backend/app/db/session.py`, `llm-service/app/main.py`, `confidence-service/app/main.py`, `frontend/src/main.jsx`, `frontend/vite.config.js`, and `database/migrations/versions/`.

## Status table

| Component | Status | Evidence / Notes |
|---|---|---|
| Frontend | Working and verified | Compose frontend started after backend became healthy; Vite ready and HTTP 200. Full UI workflow not tested. |
| Backend | Working and verified | Rebuilt container healthy; `/health` and `/ready` return 200 with DB, schema, LLM, confidence true. Upload workflow not covered by this verification. |
| PostgreSQL | Working and verified | Live connectivity confirmed, pre-migration revision 0002 inspected, forward upgrade reached revision 0003; persistent volume preserved. |
| Resume parsing | Not tested | Parser and test files/fixtures present; pytest unavailable. Upload PDF samples exist but were not inspected for content. |
| Profile extraction | Not tested | Parser source extracts skills, years, experience, projects, domains; output quality unverified. |
| LLM inference | Not tested | GGUF exists (396,704,608 bytes); local `llama-cpp-python` absent and Docker unavailable. |
| Question generation | Not tested | LLM route and backend caller exist. No runtime verification, and generation contract has mismatches noted below. |
| Interview sessions | Partially working | Upload handler creates session and generation route writes questions; session retrieval/state lifecycle absent and database behavior untested. |
| Answer evaluation | Not implemented | Confidence app only exposes `/health`; backend has no answer route. ORM has answer fields but no evaluator. |
| Docker deployment | Partially working | Compose config validates; PostgreSQL, LLM, confidence, backend healthy and frontend running. Frontend has no Compose health check, but HTTP 200 verified. |

## Findings by severity

### Critical

- **C1 — Runtime availability blocks validation.** Local project dependencies are missing and Docker Desktop's Linux engine cannot be reached from this session. As a result, none of the running services, database, or model can be claimed healthy. This is an environment/access limitation pending a usable runtime.

### High

- **H1 — LLM question contract is inconsistent.** `backend/app/main.py` clamps `count` to 1–10, while `llm-service/app/main.py` rejects any count except 3. Backend also relies on an unvalidated `response.json().get("questions", [])` shape and then indexes each item. A malformed service response can become a 500, and a caller requesting 1 or 2 receives an upstream 400/502. Frontend currently sends 3.
- **H2 — Question-generation diagnostics can expose generated resume-derived content.** LLM validation errors include the raw model completion in the HTTP detail; the backend relays upstream response text. Avoid logging/returning raw resume-derived content when later implementing safer diagnostics.
- **H3 — Profile-grounding/category validation is incomplete.** LLM service checks count, nonempty text, allowed category, and exact duplicates, but does not establish that each question is grounded in supplied profile facts, does not require category coverage, and does not enforce a JSON schema beyond these partial checks.
- **H4 — No implemented answer/evaluation path.** Confidence service has only `/health`; no backend endpoint persists answers or calls the confidence service. UI interview/report screens are explanatory placeholders.

### Medium

- **M1 — Schema and ORM require migration/runtime confirmation.** Migration `0002` adds the model's `experience` JSON field after `0001`; correct operation depends on both migrations running. No initialization automation is present in Compose, and the README migration command must be run manually. Live schema was not inspectable.
- **M2 — Settings defaults differ from Compose.** `backend/app/core/config.py` defaults to `postgres:postgres@localhost`, while Compose injects `interview:interview@postgres`. Compose deployment overrides the defaults; local runs without a matching `.env` will target different credentials.
- **M3 — Compose startup readiness is incomplete.** Backend waits for healthy PostgreSQL, but does not declare a dependency/health gate for LLM or confidence services. Calls can fail while LLM is starting or model loading. Backend health only indicates process availability and does not check its database.
- **M4 — Upload file/database writes are not one atomic operation.** The handler writes the saved resume before database commit, uses a filename-derived path that may overwrite a previous file, and has no cleanup on a later DB error. Repeated uploads with the same sanitized filename can replace prior file content.
- **M5 — API surface is incomplete.** Active backend exposes only `GET /health`, `POST /resume/upload`, and `POST /interview/generate`. There is no GET endpoint to retrieve stored questions, despite the requested workflow requiring it.
- **M6 — Smoke script assumptions drift from Compose.** `scripts/check-project.ps1` defaults backend to port 8000 while Compose publishes 8010. It starts services without PostgreSQL and is only a process-health/parser/build check; it cannot validate persistence or the full workflow.
- **M7 — Duplicate/stale implementations create ambiguity.** `Minor_project-main/` is a nested partial copy; `backup_v3_integration/` is older. The nested LLM is explicitly a demo template generator, unlike the root LLM service. Compose at repository root uses the root directories and root Dockerfiles. Root compose files match byte-for-byte with nested compose; service implementations differ.
- **M8 — Existing uploaded PDFs are inside the working tree.** `uploads/` contains two candidate resume PDFs. They are mounted into the backend and should be treated as personal data. They were not read or copied into docs.

### Low

- **L1 — Configuration/docs drift.** Root `package.json` defines `dev` as `docker compose up --build`; the README also suggests `npm install` at repository root even though the actual frontend dependencies are in `frontend/`. `.env.example` is absent; Compose currently supplies all required service URLs/database settings directly, and no real credentials were found in env files because none exist.
- **L2 — LLM model size descriptions need unit clarity.** Active GGUF is 396,704,608 bytes (about 378.3 MiB or 396.7 MB decimal), broadly consistent with the historical “approximately 379 MB” only if MiB was intended.
- **L3 — Confidence config is unused.** `CONFIDENCE_SERVICE_URL` is set in Compose and Settings, but no backend code uses it.

## Dependency order for debugging

1. Restore a runnable environment: Docker engine access or install matching Python/Node dependencies. Resolve runtime versions and reproducible dependency installation first.
2. Start Compose and verify PostgreSQL health/connectivity; apply Alembic migrations and compare the live schema with ORM models.
3. Start/verify backend and inspect OpenAPI routes; verify its DB health behavior.
4. Start/verify local GGUF loading and inference independently; validate JSON and safe diagnostics.
5. Fix and verify the upload/parser/profile persistence path against PostgreSQL.
6. Align question request/response validation, grounding and persistence; add retrieval only after contract review.
7. Wire frontend loading/error states to verified routes.
8. Implement answer evaluation and reporting only after upstream lifecycle works.
9. Run a complete end-to-end flow and record each step explicitly.

## Baseline commands and results

| Check | Result |
|---|---|
| Python | 3.13.12 available; project requirements pin packages but no project dependencies except unrelated `httpx` were installed in this interpreter. |
| Node.js / npm | Node 22.16.0 / npm 10.9.2 available. |
| Docker / Compose | Docker 29.9.2 / Compose v5.6.1 available. |
| Compose syntax | `docker compose config --quiet` passed. |
| Container status | Could not inspect: permission denied connecting to `npipe:////./pipe/dockerDesktopLinuxEngine`. |
| Parser tests | Could not run: `python -m pytest` reports `No module named pytest`. |
| Frontend build | Failed: `'vite' is not recognized as an internal or external command`; the frontend dependency directory exists but Vite is not runnable. |
| Model artifact | Exists at `llm-service/models/qwen3-0.6b-v3-q4_k_m.gguf`, size 396,704,608 bytes. Inference not attempted. |
| Backend/dependencies | FastAPI, Uvicorn, SQLAlchemy, psycopg, Alembic, pydantic-settings, PDF/DOCX parsers, multipart, and llama-cpp-python were absent in local Python. |
| DB, routes, service health, browser | Not tested because services cannot be started here. |

## API contracts observed in source

| Method/path | Request | Response/behavior |
|---|---|---|
| `GET /health` | None | `{"status":"ok","service":"backend"}`; process-only check. |
| `POST /resume/upload` | Multipart form field `file` containing PDF or DOCX | `filename`, `skills`, `experience_years`, `experience`, `projects`, `domain_tags`, `candidate_id`, `session_id`; handler attempts DB persistence. |
| `POST /interview/generate` | JSON `{ "candidate_id": 1, "session_id": 1, "count": 5 }` with optional role/job-description context | Candidate/session identifiers and exactly 5, 7, or 10 validated questions; backend persists only a complete set. |
| LLM `GET /health` | None | Load state, service, mode, and `model_loaded`. |
| LLM `POST /generate-questions` | JSON `skills`, `projects`, `experience`, `domains`, `count` (must equal 3) | `questions` with question, difficulty, expected concepts, category; generator and model metadata. |
| Confidence `GET /health` | None | Process status. No scoring endpoint. |

## Historical claims

The repository contains no training scripts, dataset, training configuration, or reproducible record of the previously reported 150/40 examples and three epochs. The active service identifies its generator as `qwen3-0.6b-v3-qlora` and the bundled filename is a Q4_K_M GGUF; these source labels do not independently verify fine-tuning history or the prior 24-profile evaluation. Those observations remain unverified.

## Open limitations

- No auth, candidate identity model, session retrieval, answer submission, evaluation, report generation, or full interview UI.
- Model inference, parse accuracy, persistence, API schemas at runtime, and browser integration were not exercised.
- No automated DB initialization or Compose health check for backend/LLM/confidence/frontend.
- Status is updated in the follow-up section below; revisit it after runtime verification becomes possible.

## Follow-up implementation and verification — 2026-11-03

The initial findings above are preserved as the starting audit. The following root implementation changes were made after the user authorized autonomous development:

| Initial finding | Resolution / affected files | Verification |
|---|---|---|
| C1 runtime blocked by missing dependencies | Created project `.venv`; installed backend requirements and pytest. Installed frontend dependencies from its lockfile. | Existing and new Python tests pass; frontend build passes. Docker and native llama.cpp remain host-blocked. |
| H1 count mismatch | Initial three-question contract superseded 2026-11-27 by a 5/7/10 selectable contract. | Current tests cover all three supported lengths, invalid counts, distributions, and no partial persistence. |
| H2 unsafe diagnostics | Backend and LLM return generic failure details; logs contain failure classes/attempts, never raw model completion or resume content. | Malformed LLM response test confirms raw synthetic string absent and no question persisted. |
| H3 incomplete question validation | LLM requires Technical/Project/Scenario coverage, uniqueness, nonempty bounds, and profile overlap; one output-validation retry; backend independently validates shape, categories, concepts, and profile overlap. | Pure LLM validation tests cover valid structure, duplicates, and ungrounded output; API tests cover malformed output. Actual local model remains untested. |
| H4 answer path absent | Added answer endpoint, evidence-coverage service, answer JSON storage, and React written-answer UI. This is literal phrase coverage only. | Service unit test and synthetic backend/SQLite answer flow pass; PostgreSQL and live HTTP service integration remain untested. |
| M1 migration/model mismatch | Added additive migration 0003 for education, question category, and evaluation JSON; models use generic JSON type. Readiness checks migration revision. | Alembic generated offline SQL through head; DB live schema remains untested. |
| M2 DB URL defaults inconsistent | `DATABASE_URL` is now required; `.env.example` contains placeholders; Compose requires explicit DB variables. | Compose config passed with placeholder env variables; live connection untested. |
| M3 startup/readiness gap | Added dependency health checks, model-loaded LLM health, backend `/ready` checks for database/schema and dependent APIs, frontend waits for healthy backend. | Compose syntax verified; runtime checks blocked by engine. |
| M4 upload collision/transaction issue | UUID names opened with exclusive creation; 10 MiB default limit and PDF/DOCX signature checks; DB failures roll back and remove only newly created file. | Synthetic API tests verify duplicate names produce distinct files and simulated DB failure cleans up file/rows. |
| M5 question retrieval missing | Added session and question retrieval endpoints. | Synthetic backend test retrieves persisted SQLite questions. |
| M6 smoke script port drift | Default backend port updated to 8010; it runs full pytest suite and waits for model-loaded health. | Script source reviewed; script itself not run because local native LLM dependency cannot install. |
| L1 docs/env drift | Replaced stale README; added `.env.example`, architecture guide, and dev requirements. | Docs reviewed; no real credentials or candidate resume content added. |
| npm vulnerabilities | Updated compatible frontend lockfile dependencies using `npm audit fix`. | Registry reported zero vulnerabilities; frontend production build passed with Vite 6.4.5. |
| Model checksum | Compared active and transfer model copies. | SHA-256 hashes match each other and the checked-in manifest; no model file was changed. |
| Standalone process liveness | Ran the repository smoke script with a temporary in-memory SQLite URL. | Backend `/health` and confidence `/health` passed; LLM smoke skipped because native dependency is absent; script stopped started processes. |

### Current component status

| Component | Status | Current evidence |
|---|---|---|
| Environment | Partially working | Python and frontend project dependencies installed; LLM native build requires unavailable C++ tools. |
| Docker | Partially working | Compose stack launched; supporting services and backend healthy; frontend HTTP 200. |
| PostgreSQL | Working and verified | Live DB reachable; revision advanced safely from 0002 to 0003. |
| Backend | Working and verified | Docker backend healthy; `/health` and `/ready` returned 200 with dependencies ready. |
| Resume parsing | Working and verified | Synthetic parser tests include PDF and DOCX. |
| Candidate extraction | Working and verified | Synthetic profile upload/persistence tests pass. |
| Local Qwen | Partially working | Compose LLM health confirms model loaded; direct inference not tested. |
| Question generation | Partially working | Contract and validation tests pass; actual inference unavailable. |
| Question persistence | Partially working | SQLite persistence/retrieval tests pass; PostgreSQL unavailable. |
| Frontend | Working and verified | Locked dependency install and production build pass; live UI integration untested. |
| Answer evaluation | Partially working | Literal coverage unit/API flow passes; semantic correctness intentionally not assessed. |
| Full end-to-end | Partially working | Runtime services and frontend HTTP are verified; resume-to-answer flow not exercised. |

### Remaining manual environment steps

1. Start Docker Desktop's Linux engine and make its named pipe available to this shell.
2. Install a compatible Windows C/C++ build toolchain if local LLM inference is needed; otherwise use the root Linux Docker service after restoring the engine.
3. Copy `.env.example` to `.env`, replace every placeholder, and keep the database URL credentials synchronized.
4. Start PostgreSQL, LLM, and confidence containers; run Alembic `upgrade head`; then start backend/frontend.
5. Verify model load, live DB revision, `/ready`, and a synthetic browser upload-to-answer flow.

Existing uploads, model files, backup directories, and database volumes were not deleted or overwritten.


## Runtime follow-up — 2026-11-03

This section supersedes the initial environment/runtime statements above for the current Docker Compose project. The initial audit accurately recorded the then-current inaccessible daemon; Docker access became available for this follow-up. The root project was rebuilt and checked without resetting volumes.

| Finding | Severity | Root cause | Affected files | Resolution | Verification evidence |
|---|---|---|---|---|---|
| Alembic CLI did not find configuration | High | The only config is `database/alembic.ini`, while bare Alembic searches in `/app` by default; image did not set its config path. | `Dockerfile.backend`, `database/alembic.ini`, `database/migrations/env.py` | Set `ALEMBIC_CONFIG=/app/database/alembic.ini`; retain the sole config and use application settings for DB URL/metadata. | Bare `alembic current`, `history`, and `upgrade head` execute from the backend image. |
| Backend PostgreSQL login failed | High | The persistent database role password differed from the current Compose `.env` password. PostgreSQL initialization variables do not rotate a role password on an already initialized volume. | `docker-compose.yml`, `backend/app/core/config.py` (prior fix), existing PostgreSQL role | Aligned the existing login role password to the configured value using local socket admin access. No database/schema/volume was reset; no credential was printed. | Backend connected successfully; `/ready` reports database true. |
| Forward migration exceeded Alembic version column width | High | `0003_add_education_and_answer_evaluation` exceeds the existing `alembic_version.version_num VARCHAR(32)`. First attempt failed transactionally; revision and columns remained unchanged. | `database/migrations/versions/0003_add_education_and_answer_evaluation.py`, `backend/app/main.py`, `tests/test_backend_api.py` | Changed the revision identifier to `0003_education_answer_eval` (migration filename retained) and updated readiness/test references. No DDL widening or existing history rewrite was needed. | Upgrade reached new head; `current` reports `0003_education_answer_eval`; additive columns now exist. |
| Backend readiness unhealthy | High | Database authentication and migration head requirements were unsatisfied; `/ready` correctly returned 503 instead of masking failures. | `backend/app/main.py`, `docker-compose.yml` | Fixed authentication and applied forward migration; readiness retains explicit DB, schema, LLM and confidence checks. | `/health` and `/ready` return 200; dependency booleans all true; Docker marks backend healthy. |
| Frontend previously exited | Medium | Existing frontend container was stopped; Compose gated its startup on backend health. | `docker-compose.yml` | Started frontend after backend became healthy; no frontend implementation change required. | Container running, Vite ready, `http://127.0.0.1:5173` returns HTTP 200. |

Current runtime evidence: PostgreSQL, LLM (model-loaded health), confidence, backend are healthy; frontend is running. `alembic current` before upgrade was `0002_add_experience_details`; after upgrade it is `0003_education_answer_eval`. The failed first upgrade rolled back its DDL and left version at `0002`. Direct LLM inference and full candidate workflow were not part of this repair verification.

## Upgrade follow-up — 2026-11-27

The root Compose backend now defaults to Gemini and uses an async provider boundary; local Qwen is opt-in. The API and UI support 5, 7, or 10 generated questions with optional job-role/job-description context, category distribution, question skill tags, similarity checks, and resume-grounding validation before persistence. Existing answer persistence and literal phrase-coverage evaluation remain unchanged; semantic answer scoring and confidence measurement are not implemented.

The actual unhealthy-container root cause was PostgreSQL password authentication failure: the existing PostgreSQL volume retained a role password that differed from the configured Compose secret. Docker logs and sanitized probes confirmed the failure; Gemini configuration was not the cause. The existing role password was aligned with the configured secret without printing it or resetting the database, schema, records, or volume. Readiness still requires database connectivity and the current schema revision, while optional AI and confidence services do not block startup.

Latest verification before semantic-evaluation upgrade: 46 Python tests passed; frontend production build and `docker compose config --quiet` passed. Backend and frontend images were rebuilt and started at revision `0003_education_answer_eval`; live Gemini generation and browser resume-to-interview flow were untested.

## Semantic evaluation upgrade — 2026-11-27

The answer route previously called the literal phrase-coverage confidence service before saving an answer. It now commits the transcript first, then invokes the selected provider's semantic-evaluation interface. Gemini is the configured default; optional Qwen explicitly does not substitute keyword heuristics for semantic evaluation. The Gemini prompt sends only the relevant question, category/difficulty, expected skills, extracted candidate profile, persisted target role/job description, original primary question for a follow-up, and answer. Schema errors, quota and timeout errors are sanitized; logs contain provider/error type and duration, not candidate answer/profile.

The response has six 0–10 dimensions and a backend-computed weighted score: correctness 25%, conceptual understanding 20%, relevance 15%, completeness 15%, practical application 15%, written clarity 10%. It also returns strengths, missing concepts, technical inaccuracies, suggestions, an example stronger answer, summary, and optional follow-up. This is coaching feedback, not an objective hiring score. Text clarity is not spoken communication and confidence is not inferred.

Answers are stored before AI calls. An evaluation state plus lease prevents concurrent duplicate calls; identical completed requests reuse their evaluation. Failed evaluation preserves the transcript and becomes retryable. The UI continues the interview and displays no score when evaluation failed. A follow-up persists as a separately flagged child question, does not alter the primary interview count, and defaults to at most one child per primary; follow-ups do not recursively generate more. Existing phrase-based evaluations are preserved in `legacy_evaluation_json` when that transcript is upgraded.

Forward-only Alembic migration `0004_semantic_answer_eval` adds nullable session role/JD and evaluation status/start/legacy JSON columns. The existing database was at `0003_education_answer_eval`; migration applied successfully and `current/history` verify `0004` head. No database reset or record deletion occurred.

Verification: **61 Python tests passed** (one Starlette deprecation warning), including mocked Gemini and synthetic API tests; frontend build passed; Compose config passed. Backend image was rebuilt, migration applied, `/health` and `/ready` returned HTTP 200 with schema ready, frontend returned HTTP 200, PostgreSQL/backend/confidence were healthy and frontend running. Actual Gemini and browser workflow remain untested. The full issue-by-issue results are in `docs/DEBUGGING_LOG.md`.

Security issue found and corrected: `.env.example` held a non-placeholder Gemini key. It now contains an empty `GEMINI_API_KEY=` placeholder. Revoke/rotate that provider key before further live usage; the value is intentionally omitted from project documentation.

## Interview completion follow-up — 2026-11-27

The final-question screen previously had no forward action once all primary answers were saved. This is resolved using the existing session lifecycle fields and `FinalReport` table. Backend completion validates all primary answers and pending evaluations; optional follow-ups do not block completion or count toward primary totals. Completion is idempotent, persists a report from available semantic primary evaluations, and the report is retrievable after refresh. No database migration was needed. Verification: 67 backend tests and 3 frontend navigation tests passed; frontend production build and Compose config passed; rebuilt backend/frontend are healthy/running and backend health/readiness and frontend HTTP checks succeeded. Full browser UI click-through was not automated.

## 2026-11-28 — Grounding, context-mode, and end-to-end audit

This addendum records a synthetic-only verification pass. The existing schema was at `0005_question_grounding`; no migration was run, and no PostgreSQL rows, uploaded resumes, historical interviews, answers, or evaluations were changed.

Question generation now distinguishes resume-only from job-targeted sessions. Resume-only category allocation does not demand role-fit questions or job citations. Role-only, description-only, and combined modes retain job-fit prompts, but those questions must cite session job context and connect it to a matching supported resume skill. Explicit extracted skills are included as candidate evidence, and reasonable aliases in citations are normalized to the exact extracted skill before storage. Unsupported claims, unsupported tags, or invalid/missing citations still fail validation; invalid outputs are retried once with safe, mode-specific correction guidance and are never persisted.

The audit also corrected the Gemini output-token cap after synthetic role-only generation exposed truncated structured JSON, made question validation allow experience claims only when supported by project/experience citations, and tightened diagnostics to safe reason codes. Completion now considers only the latest answer per primary question so stale earlier evaluation attempts do not block a newer successful answer; frontend pending-state detection follows the same rule. Selecting a new resume clears stale profile and job form state, and request validation errors show sanitized field-level guidance.

Automated verification: focused backend API/Gemini/evaluation tests **81 passed**; full backend suite **107 passed**; frontend tests **3 passed**; frontend production build passed; `docker compose config --quiet` passed. One Starlette deprecation warning was reported in backend runs.

Actual live Gemini verification used only the fictional Alex Morgan resume in a temporary directory and in-memory SQLite. Five questions were generated in each of resume-only, role-only, description-only, and combined modes. Resume-only had no role-fit question; each job-targeted mode had a role-fit question with session job evidence and a matching cited resume skill. Ten live evaluations passed, then completion/report retrieval and same-candidate isolation across four separate contexts passed. No live PostgreSQL records were created. The exact unsupported tag and citation from the original Alka upload failure were not retained in diagnostics, so this run verifies the corrected contract synthetically but does not establish the exact historical failing tag/fact pair.

Docker was rebuilt with `docker compose up -d --build backend frontend`; Compose also rebuilt the confidence dependency. At the time of that verification, PostgreSQL, backend, and confidence were healthy, frontend was running, and `/health`, `/ready`, and frontend HTTP returned 200. Readiness showed Alembic `0005_question_grounding`. No migration was applied. Manual browser click-through remains unverified: the Windows UI automation helper repeatedly failed to capture Edge, and no browser upload was performed. Local Qwen inference was not tested.

Limitations: candidate extraction remains heuristic; no authentication/authorization or dashboard/history route was found in this audit; actual Gemini verification covered synthetic data only; PostgreSQL write-path and browser behavior were not exercised by the synthetic workflow; Qwen remains optional and untested. The live Gemini test ran API workflows against isolated in-memory SQLite, not the running PostgreSQL service.
