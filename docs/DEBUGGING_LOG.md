# Debugging Log

## 2026-11-03 — Initial baseline (audit only)

No application code or database data was changed. This log records observed issues and safe baseline results before any approved implementation fixes.

| ID | Severity | Issue / root cause | Affected paths | Baseline result / next action |
|---|---|---|---|---|
| C1 | Critical | Runtime verification is blocked by missing local Python packages and inaccessible Docker engine. | Environment, all services | Python 3.13.12; `pytest` absent; core requirements absent; Docker CLI exists but daemon named pipe denied. Restore usable runtime before service debugging. |
| H1 | High | Backend accepts/clamps count 1–10; active LLM only accepts exactly 3. | `backend/app/main.py`, `llm-service/app/main.py`, `frontend/src/main.jsx` | Frontend currently sends 3. Non-3 request behavior is source-inspected only. Define one API contract and add schema/error validation after approval. |
| H2 | High | Raw model completion is included in LLM validation exception detail; backend returns upstream response text. | `llm-service/app/main.py`, `backend/app/main.py` | Source-inspected; avoid exposing candidate-derived model output in diagnostics. No runtime error path tested. |
| H3 | High | Output validation checks category membership/count/nonempty/duplicates but not candidate grounding/category coverage. | `llm-service/app/main.py` | Source-inspected; design testable grounding validation without fallback generation. |
| H4 | High | Answer evaluation path does not exist; confidence service is health-only. | `confidence-service/app/main.py`, backend, frontend | Source-inspected. Remains unimplemented. |
| M1 | Medium | Schema depends on both migrations, with no automatic migration execution in Compose. | `database/migrations/`, `docker-compose.yml` | Compose YAML valid; no live DB available. Apply migrations and compare DB schema to ORM once runtime works. |
| M2 | Medium | Local default DB URL credentials/host differ from Compose values. | `backend/app/core/config.py`, `docker-compose.yml` | Compose injects override; local settings behavior inferred from source, not run. |
| M3 | Medium | Compose has no LLM readiness gate; backend health only returns process status. | `docker-compose.yml`, `backend/app/main.py` | Source-inspected; startup race and dependency health untested. |
| M4 | Medium | Resume path write precedes DB commit and filename may collide/overwrite. | `backend/app/main.py` | Source-inspected only; do not test with existing uploaded resumes or mutate data without approved fix design. |
| M5 | Medium | No endpoint retrieves persisted questions. | `backend/app/main.py` | Routes found by source inspection: health, upload, generate only. |
| M6 | Medium | Smoke script's backend default port is 8000; Compose publishes 8010; script also cannot test DB integration. | `scripts/check-project.ps1`, `docker-compose.yml` | Source-inspected; smoke script itself not run because dependencies are missing. |
| M7 | Medium | Stale nested and backup copies include a demo LLM generator. | `Minor_project-main/`, `backup_v3_integration/` | Root Compose uses root service folders; root and nested service files differ. No files removed. |
| L1 | Low | README's root `npm install` does not install frontend package dependencies; no `.env.example`. | `README.md`, package metadata | README rewritten to use `npm --prefix frontend`; `.env.example` not needed for current Compose-provided settings. |
| — | Baseline | Compose configuration syntax. | `docker-compose.yml` | `docker compose config --quiet`: passed. |
| — | Baseline | Parser test suite. | `tests/test_resume_parser.py` | Not run: `pytest` missing. |
| — | Baseline | Frontend production build. | `frontend/` | Failed: Vite executable not found. No dependency installation was attempted. |
| — | Baseline | Model artifact availability. | `llm-service/models/` | File exists, 396,704,608 bytes. Model loading/inference not tested. |

## End-to-end workflow status

No end-to-end steps passed runtime verification in this baseline. Source presence is not counted as a pass.

1. Start platform — **Blocked / not tested** (Docker engine unavailable).
2. Upload resume — **Not tested**.
3. Parse resume — **Not tested** (tests unavailable).
4. Extract candidate profile — **Not tested**.
5. Persist candidate/profile in PostgreSQL — **Not tested**.
6. Generate questions with local model — **Not tested**.
7. Validate questions — **Not tested**.
8. Persist questions — **Not tested**.
9. Retrieve questions through backend — **Not implemented** (no retrieval route found).
10. Display retrieved questions in frontend — **Not implemented as retrieval flow**; generation response can be displayed if runtime works, but not verified.

## Autonomous follow-up log — 2026-11-03

| Date | Phase | Issue | Root cause | Fix | Test result |
|---|---|---|---|---|---|
| 2026-11-03 | Environment | Backend dependencies and pytest missing | Only system Python 3.13 was present without project packages | Created root `.venv`; installed `backend/requirements.txt` and pytest; added `requirements-dev.txt` | Parser suite initially passed 8 tests; final combined result recorded below. |
| 2026-11-03 | Environment / frontend | Vite absent; npm install sandbox network failed | Frontend lockfile dependencies were not installed and registry access was restricted | Installed using `npm ci` with approved network access | Frontend production build passed. |
| 2026-11-03 | Dependency security | npm reported two high-severity findings | Lockfile selected vulnerable Vite and source-map-js versions | Ran compatible `npm audit fix`; lockfile updated, manifest range unchanged | Registry audit reported 0 vulnerabilities; build passed on Vite 6.4.5. |
| 2026-11-03 | LLM | Local llama-cpp-python installation failed | PyPI had no matching Windows wheel and source build requires missing `nmake`/C++ compiler | Kept model and dependency declarations; did not substitute any model or API | Real model loading/inference blocked; pure validation tests run independently. |
| 2026-11-03 | Resume parsing | Education headings were recognized but contents discarded | Section loop only collected work/project section names | Expanded section collector; added conservative education and first-line candidate-name candidates | Synthetic PDF/DOCX parser and API tests pass. |
| 2026-11-03 | Upload/storage | User-supplied filenames could collide and DB failure left files behind | Stored path was deterministic and written before commit with no cleanup | UUID-based exclusive file creation, bounded read/signature checks, transaction rollback and newly-created-file cleanup | Synthetic duplicate-name and simulated DB-failure tests pass with SQLite. |
| 2026-11-03 | API contract | Backend accepted 1–10 while LLM accepted only 3 | Contract differed across request layers | Enforced exactly three at backend and LLM; output validation and safe errors added | Count mismatch test returns 422; malformed response test returns safe 502 with no persisted questions. |
| 2026-11-03 | LLM generation | Output categories/grounding/diagnostics weak | Output checks omitted required coverage and profile overlap; raw completion leaked into error detail | Added pure validator, required category coverage, profile-term checks, single validation retry, sanitized diagnostics and no fallback generator | Pure validation and synthetic backend tests pass; actual model remains blocked. |
| 2026-11-03 | Database / readiness | New profile/evaluation fields and startup dependencies lacked migration/readiness coverage | Existing migrations stopped at experience; process health did not inspect dependencies | Added additive migration 0003, `/ready`, schema revision check, model-loaded and service health checks in Compose | Compose config passed with placeholder env; Alembic offline SQL through head generated; live DB unavailable. |
| 2026-11-03 | Interview workflow | No question retrieval or answer/evaluation path | Backend exposed only upload/generate; confidence service was health-only | Added session/questions retrieval, answer submission, literal evidence-coverage service, answer JSON persistence, and React interview form | Synthetic SQLite route flow and direct confidence unit test pass; actual HTTP downstream and PostgreSQL remain untested. |
| 2026-11-03 | Test harness | Full pytest collection imported model smoke script and Windows TestClient stalled in sandbox | Pytest discovery included the model script; Windows asyncio socketpair was blocked by sandbox | Added `pytest.ini` test path and selector loop policy for Windows; ran TestClient suite outside sandbox | Final combined suite: **18 passed** (see exact final command below); one upstream Starlette deprecation warning. |
| 2026-11-03 | Docker/runtime | Container/database/model integration unavailable | Docker CLI denied access to Linux engine; no local postgres process; LLM native build blocked | Avoided repeated Docker retries and destructive operations; documented manual steps | No live containers, Postgres, migrations, or real inference verified. |
| 2026-11-03 | Local service smoke | Backend and confidence liveness had not been exercised | FastAPI TestClient covered routes but not standalone Uvicorn startup | Ran the repository smoke script with a temporary in-memory SQLite URL; skipped only LLM process because `llama-cpp-python` is unavailable | Backend `/health` and confidence `/health` returned OK; script stopped both processes. LLM remained unverified. |
| 2026-11-03 | Model artifact | Active model integrity had not been checked | Two repository copies existed | Read-only SHA-256 compared active and transfer GGUF copies | Hashes match each other and the checked-in checksum manifest; neither file was changed. |

### Final commands and results

- `python -m pytest -q` from the root with `PYTHONPATH=backend`: **20 passed** in the latest suite (synthetic SQLite and service logic; actual model/database excluded).
- `npm --prefix frontend run build`: **passed** after dependency update.
- `npm audit fix`: **passed**, registry reported zero vulnerabilities.
- `docker compose config --quiet` with placeholder environment values: **passed**.
- Alembic offline `upgrade head --sql`: **passed**; no database connection was made.
- `pip install -r llm-service/requirements.txt`: **failed** building llama-cpp-python because native C++ build tools are missing.
- Docker/PostgreSQL/backend/frontend startup and health were verified in the later runtime repair section below; direct model inference and end-to-end user workflow remain untested.
- Repository smoke script: parser/API tests and frontend build passed; backend and confidence liveness passed; LLM smoke skipped because its native dependency is unavailable.

No uploaded resume, GGUF, backup directory, database volume, or remote repository was deleted or overwritten. The root implementation remains the active implementation.

### Current 15-step workflow check

| Step | Result | Evidence / blocker |
|---|---|---|
| 1. Start all services | Partially verified | All five Compose services are running; backend, PostgreSQL, LLM, and confidence health checks are healthy. Resume-to-answer flow not exercised. |
| 2. Verify PostgreSQL | Passed | Live backend connection succeeded and Alembic advanced from 0002 to 0003. |
| 3. Upload synthetic resume | Passed in test environment | FastAPI TestClient uploaded synthetic DOCX. |
| 4. Extract candidate information | Passed in test environment | Skills, project, education, and candidate-name candidate extracted in synthetic API test. |
| 5. Store candidate profile | Passed in test environment | SQLite API test confirms candidate/profile rows and unique file paths. |
| 6. Create interview session | Passed in test environment | Upload route creates session; SQLite test confirms persisted row. |
| 7. Invoke actual local Qwen | Not tested | Docker health reports the model loaded; no generation request was made during this repair. |
| 8. Generate three structured questions | Partial | Backend integration test uses test-only HTTP response; generation code is implemented, actual model output untested. |
| 9. Validate grounding/structure | Passed for synthetic fixtures | Direct validator and backend contract tests check category coverage, duplicates, concepts, and profile overlap; no live model sample to validate. |
| 10. Save questions to PostgreSQL | Not tested | PostgreSQL is reachable, but a real model-backed question workflow was not run. |
| 11. Retrieve questions | Passed in test environment | `GET /interview/{id}/questions` returns SQLite-persisted questions. |
| 12. Display questions in React | Not tested | Frontend build passes, but browser/live API interaction was unavailable. |
| 13. Submit candidate answers | Passed in test environment | Synthetic answer API route writes answer in SQLite. |
| 14. Evaluate answers | Partial | Literal evidence service function and backend route tested with a synthetic downstream response; live HTTP service call not exercised. |
| 15. Retrieve evaluation results | Passed in test environment | Session retrieval API test confirms persisted evaluation JSON is returned. |


## 2026-11-03 — Alembic configuration and Compose runtime repair

| Date | Phase | Issue | Root cause | Fix | Test result |
|---|---|---|---|---|---|
| 2026-11-03 | Alembic configuration | Bare CLI said no `alembic.ini` | Config exists only at `database/alembic.ini`; backend image had `/app` working directory and no Alembic config environment setting. | Set `ALEMBIC_CONFIG=/app/database/alembic.ini`; kept one config; `env.py` reads application settings and metadata. | In-container bare `alembic current`, `history` and `upgrade head` passed. |
| 2026-11-03 | Database connectivity | Backend and explicit Alembic connection initially failed password authentication | Existing PostgreSQL volume retained an older role password than the current `.env` value. Updating Compose env does not alter an existing PostgreSQL role. | Using the existing configured secret, aligned that role through PostgreSQL's trusted local socket; no secret was emitted, and no schema/data/volume reset occurred. | Backend DB connectivity and migration checks now pass. |
| 2026-11-03 | Forward migration | Initial 0003 attempt failed with value-too-long on `alembic_version.version_num` | Existing version column is `VARCHAR(32)`; the revision identifier exceeded 32 chars. Postgres transaction rolled back. | Shortened revision identifier to `0003_education_answer_eval`; kept the migration file and additive DDL. Updated readiness and test expectations. | Before: `0002_add_experience_details`; after: `0003_education_answer_eval` (head). `current`/`history` pass. |
| 2026-11-03 | Backend readiness | `/ready` was unhealthy | Backend could not authenticate and current schema was behind the required migration. `/ready` correctly rejected readiness. | Aligned configured DB role credential, applied forward migration, recreated backend. | `/health`: `{"status":"ok","service":"backend"}`. `/ready`: status `ok`; database, database_schema, llm, confidence all true; migration revision `0003_education_answer_eval`. Docker backend healthy. |
| 2026-11-03 | Frontend startup | Frontend had exited | Startup was gated on healthy backend. | Started frontend after backend readiness recovered. | Vite reports ready; frontend HTTP 200; all five services running, four health-checked services healthy. |

Safety: no database or schema reset, downgrade, volume removal, upload deletion, or model replacement was performed. LLM service health confirms `model_loaded`; direct inference and full browser workflow were not tested in this repair.


### Final runtime status for this repair

| Component | Status | Evidence |
|---|---|---|
| PostgreSQL | Working and verified | Current database connected; final migration revision is `0003_education_answer_eval`. |
| Backend | Working and verified | Container healthy; `/health` and `/ready` return 200. |
| Local Qwen | Partially working | Model-loaded health is true; direct inference was not performed. |
| Confidence service | Working and verified | Compose reports healthy and backend readiness check succeeds. |
| Frontend | Working and verified | Vite ready; HTTP 200 at port 5173. |
| Full interview workflow | Partially working | Infra startup verified; upload, actual inference and answer submission were not run end to end. |

## 2026-11-27 — Gemini provider integration

| Date | Phase | Issue | Root cause | Fix | Test result |
|---|---|---|---|---|---|
| 2026-11-27 | AI provider | Interview generation was hardwired to local Qwen and normal backend readiness required the model service | `backend/app/main.py` directly posted to `LLM_SERVICE_URL`; Compose always started Qwen and backend readiness probed it | Added an async provider contract, Gemini REST adapter with structured JSON schema and sanitized errors, optional Qwen adapter, Gemini-default settings, and an opt-in `local-llm` Compose profile. Readiness checks key configuration (not repeated Gemini API requests) or model-loaded Qwen health when selected. Frontend now collects optional job-role context. | Mocked provider/backend tests passed; live Gemini API connectivity was not tested because no key was configured. Docker rebuild was not run in this session. |
| 2026-11-27 | Question validation | Provider success alone did not guarantee the existing persistence contract | Generated output needs both a structured schema and resume grounding validation | Added Pydantic question models; backend retains category/uniqueness/profile-overlap validation and commits only after both provider and backend validation succeed. Added optional `job_role` request context. | SQLite API tests verify all three categories, role forwarding, persistence/retrieval, malformed output rejection, and no persistence on quota failure. |
| 2026-11-27 | AI diagnostics | Upstream errors could expose response content if logged | Provider errors and outputs can contain sensitive request data | Adapter sends key in a header, never logs response bodies/profile/completions, maps timeout/401/403/404/429 and other failures to safe messages, logs timing/token usage only, retries transient 5xx/network once, and does not retry quota/key/model errors. | Unit tests cover malformed JSON/schema, credentials, unavailable model, 429, bounded 503 retry, timeout, and safe logging. |
| 2026-11-27 | Dependency selection | Gemini integration needed a client library | `httpx` is already a backend dependency and Google exposes a compatible REST API | Used the documented REST interface with `httpx`; no new Python package was added. |

Verification:

- `.venv\\Scripts\\python.exe -m pytest -q` — **31 passed**, 1 Starlette deprecation warning.
- Live Gemini connectivity and generation — **not tested**; no key was present in the process environment. Tests use mocked responses and consume no API quota.
- Docker image rebuild / Compose startup — **not tested** in this turn.
- No PostgreSQL operation, migration, uploaded-resume change, or model-file change was performed.

## 2026-11-27 — Backend readiness and 5/7/10 interview upgrade

| Date | Phase | Issue | Root cause | Fix | Test result |
|---|---|---|---|---|---|
| 2026-11-27 | Docker readiness | Backend `/ready` returned 503, holding the frontend until health retries expired | PostgreSQL rejected the backend role password: the persistent volume retained an older password than the current Compose configuration. Runtime logs and a sanitized connection probe confirmed PostgreSQL authentication failure. | Aligned the existing PostgreSQL role password with the already configured Compose secret using local PostgreSQL administration. No secret was printed; database/schema/records/volume were preserved. Readiness was also updated so optional AI and confidence outages do not gate startup. | Backend database `SELECT 1` succeeds; Alembic is at `0003_education_answer_eval`; `/health` and `/ready` return HTTP 200; Docker marks backend healthy. |
| 2026-11-27 | Question count | Generation was fixed at three in backend, provider, local service, and UI | Pydantic and prompt validators enforced the earlier contract | Added validated counts 5/7/10, default 5, category allocation, optional job description, tags, near-duplicate detection, and complete-set validation before persistence. The UI supports count selection and sequential question progress. | Full suite covers all supported lengths and invalid counts; incomplete generation returns 502 without saving partial questions. |
| 2026-11-27 | Evaluation boundary | Existing answer feedback was literal phrase matching | The answer route called the confidence service before saving the transcript | Replaced primary feedback with provider-backed semantic evaluation; confidence service remains a separate compatibility endpoint and is not called for written answers. | New mocked provider and synthetic API tests exercise six scores, persistence, retry, and follow-up behavior. |

### Runtime follow-up (same date)

The initial diagnosis above was corrected after safe access to Docker became available. The unhealthy backend was failing its required PostgreSQL check: logs reported `OperationalError`, and a sanitized connection check identified PostgreSQL password authentication failure for the configured application role. The existing PostgreSQL volume had an older role password than the current Compose configuration. This was a database credential mismatch, not a Gemini outage or missing Gemini key.

The existing database role password was aligned with the already configured Compose secret using PostgreSQL's local administrative connection. The password was neither printed nor added to files. No database, schema, record, uploaded resume, or volume was reset. Afterward, `SELECT 1` from the backend succeeded and Alembic remained at `0003_education_answer_eval` (head).

Rebuilt and started the backend and frontend with `docker compose up -d --build backend frontend`. Compose also rebuilt the confidence image as part of dependency/build resolution, but its running container remained healthy. PostgreSQL remained healthy. Backend became healthy; `/health` and `/ready` returned HTTP 200; frontend returned HTTP 200 on port 5173. Readiness reported database/schema true, optional AI provider and confidence true, and no diagnostics. Direct Gemini generation and browser resume-to-interview flow were not exercised; automated AI tests use mocks.

Updated runtime verification: the password mismatch was the actual root cause of the unhealthy state. The readiness change is retained so optional Gemini, confidence, and Qwen availability do not prevent startup; database connectivity and current schema revision remain required.

## 2026-11-27 — Gemini semantic answer evaluation

| Area | Change | Verification |
|---|---|---|
| Provider | Added structured Gemini semantic evaluation over the question, category/difficulty, related skills, extracted profile, session role/JD, original question for follow-ups, and submitted answer. No candidate data is logged. One request per explicit attempt; quota, timeout, invalid schema and service failures are safely classified. | Mocked Gemini tests cover structured context, synonyms/semantic evaluation intent, technical-inaccuracy output, partial answers, bounded scores, malformed JSON, quota, timeout and connect/read timeout settings. Live Gemini was not called. |
| Rubric | Pydantic validates six integer scores in 0–10, feedback arrays, stronger-answer example, summary and optional follow-up consistency. Backend computes `overall_score`: technical correctness 25%, conceptual understanding 20%, relevance 15%, completeness 15%, practical application 15%, written clarity 10%. | Unit tests verify weighted examples and bounds. This is coaching guidance, not a validated hiring/psychometric score. Written clarity is not spoken communication; confidence is not inferred. |
| Persistence/retries | Answer transcript commits before Gemini is invoked. Evaluation status/lease suppresses concurrent duplicate calls; identical completed submissions return stored results. Failures leave the answer and allow a later retry. Existing literal evaluation JSON is moved to a separate legacy field when the same answer is re-evaluated. Empty answers get an explicit zero result without an AI request. | API tests cover answer retained on quota failure, successful same-answer retry, idempotent completed result, empty submission, and legacy result preservation. |
| Follow-ups | Optional follow-up is a separate child question with `is_followup`/`parent_question_id`. Default limit is one per primary; configuration allows 0–2; follow-ups cannot recursively add more. Primary progress remains based only on the requested 5/7/10 set. | API test verifies one child and no recursive child. UI presents it in a separate optional card. |
| Database | Forward-only migration `0004_semantic_answer_eval` adds nullable role/JD, evaluation state/lease, and legacy-evaluation fields. Existing database was at `0003_education_answer_eval`; no existing records were deleted or rewritten. | `docker compose run --rm backend alembic upgrade head` succeeded; `current` and `history` show `0004_semantic_answer_eval` head. `/ready` reports schema true. Migration downgrade intentionally refuses to protect answer history. |
| Frontend | Replaced literal coverage messaging with semantic score panel, six dimensions, strengths, missing concepts, inaccuracies, suggestions, example answer, loading/status messages, retry and optional follow-up rendering. | Vite production build passed. Docker frontend responded HTTP 200; manual browser interaction was not performed. |

Verification: full suite **61 passed**, one Starlette deprecation warning; frontend production build passed; `docker compose config --quiet` passed. Backend image rebuilt; database migrated forward; Docker reports PostgreSQL/backend/confidence healthy and frontend running; `/health` and `/ready` returned HTTP 200. No live Gemini request was made and no interview answer was written to the live database during verification.

Security cleanup: `.env.example` contained a non-placeholder provider key on inspection. Replaced it with an empty placeholder and added only non-secret evaluation settings. Rotate/revoke the exposed key in the provider console before relying on it; no key value is included in this log.

## 2026-11-27 — Final-question completion and report navigation

| Area | Finding / change | Verification |
|---|---|---|
| Frontend navigation | The interview page had no action after the last primary answer. Added a prominent completion action once all primary answers are saved, retained previous/next navigation before the last item, and made optional follow-ups explicitly skippable. A completed session links back to its report. Pending evaluation status is polled without changing the selected question. Previous/next index behavior is extracted into a dependency-free helper. | `npm --prefix frontend test`: **3 passed**; production build passed. Full browser automation is not configured, so manual click-through remains unverified. |
| Completion API | Reused the existing `InterviewSession.status`, `ended_at`, and `FinalReport` model. Added `POST /interview/{session_id}/complete` with server-side missing-answer/pending checks and idempotent report creation, plus `GET /interview/{session_id}/report`. Follow-up questions and answers are excluded from primary completeness and score aggregates while remaining persisted. | API tests cover completed/no-follow-up, unanswered and answered optional follow-ups, missing primary rejection, pending rejection, duplicate requests, and report retrieval after refresh. Full suite: **67 passed**, one Starlette deprecation warning. |
| Pending status | Session retrieval exposed database state `evaluating`, while the UI expects the API value `in_progress`. Mapped the internal state at the response boundary so the UI can display/poll pending evaluation and keep completion disabled until ready. | API test confirms `in_progress`; production build passed. |
| Database | No schema change or migration was needed: the lifecycle columns and unique per-session `FinalReport` table already exist. | No live database writes or Docker volume changes made for tests. |
| Runtime verification | Rebuilt backend and frontend; Compose also rebuilt the confidence image as a dependency. | `docker compose config --quiet` passed; PostgreSQL/backend/confidence healthy, frontend running; `/health` and `/ready` returned `ok`; frontend returned HTTP 200. No migration or live interview completion was run. |

### Historical verification — earlier provider/count upgrade (superseded for current runtime below)

- `.venv\\Scripts\\python.exe -m pytest -q` — **46 passed**, 1 Starlette deprecation warning.
- A fresh post-rebuild rerun of the Python suite and the focused Gemini test command both remained without output for over 30 seconds and were interrupted; no new test result is claimed from those reruns. The recorded 46-pass result is from the completed suite earlier in this implementation turn.
- `npm --prefix frontend run build` — passed.
- `docker compose config --quiet` — passed.
- `docker compose up -d --build backend frontend` — passed; backend and frontend were rebuilt and started. Confidence image was also rebuilt as a Compose dependency.
- Docker service status — PostgreSQL, backend, and confidence healthy; frontend running. `/health` and `/ready` returned HTTP 200; frontend returned HTTP 200.
- Alembic `current` — `0003_education_answer_eval (head)`. No migration was applied during this check.
- Live Gemini generation — **not tested**; no request was made during this repair. Gemini tests use mocked responses.
- No database/schema/record/volume, resume, or model changes were made. The existing PostgreSQL role password was synchronized to the configured Compose credential to restore access.

## 2026-11-28 — Grounding and synthetic end-to-end regression audit

The latest synthetic live run completed after mode-aware category allocation, citation alias normalization, strict job-fit skill matching, tighter retry diagnostics, and a larger Gemini structured-output budget. The original Alka failure's exact tag/fact pair was not preserved, so the audit does not claim a direct reproduction of that particular upload. Synthetic API tests do reproduce and guard supported explicit skills, representation variations, unsupported tags, invalid citations, candidate/session context separation, and semantic-evaluation scoping.

Fixes made in this audit also address stale frontend profile/job state on selecting a new resume, sanitized field-level API validation errors, stale historical evaluation attempts blocking completion, and incorrect UI pending-state aggregation. Resume-only sessions now avoid job-fit categories; role-only and description-only sessions remain valid job-targeted modes. Strict grounding remains enabled and invalid questions are not persisted.

Verification: focused backend **81 passed**; full backend **107 passed**; frontend **3 passed**; production build and Compose config passed. Actual Gemini synthetic workflow passed four modes (five questions each), ten evaluations, two persisted report checks, idempotent completion, and session isolation using in-memory SQLite; it did not write to live PostgreSQL or use any personal resume. Docker rebuild and health/readiness checks passed at the time of that run; PostgreSQL/backend/confidence were healthy and frontend running, all HTTP endpoints returned 200, Alembic remained `0005_question_grounding`. No migration or destructive database operation occurred. Browser click-through and Qwen inference remain unverified.
