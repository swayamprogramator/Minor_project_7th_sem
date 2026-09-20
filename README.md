# Resume Interview Platform

## What we are trying to build

This project is a personalized interview platform that helps evaluate candidates using their uploaded resume as the starting point.

The core idea is:

- a candidate uploads a PDF or DOCX resume
- the system extracts skills, domains, work history, and project summary
- the backend prepares a candidate profile for interviews
- an LLM service generates interview questions based on the profile
- a confidence service evaluates the candidate's spoken or written answers
- the platform produces a final interview report for talent review

In short, the product is meant to turn a static resume into a guided, skill-based interview and assessment workflow.

---

## Current architecture

The project is split into multiple services so the system remains modular:

- `backend/` - main orchestration API and resume parsing layer
- `llm-service/` - local service responsible for generating interview questions
- `confidence-service/` - service for confidence scoring and answer assessment
- `frontend/` - React + Vite application to interact with the platform
- `database/` - SQLAlchemy/Alembic configuration for PostgreSQL schema management
- `tests/` - parser and validation tests for the resume extraction logic
- `docker-compose.yml` - local development stack for PostgreSQL, backend, frontend, and supporting services

This is intentionally designed as a multi-service backend, not a single monolith.

Docker is the recommended way to run the project. Python and Node dependencies
are installed inside containers, so a local Python virtual environment is not
required.

---

## What we have already done

### Completed foundation

- Project structure created for backend, frontend, database, and service modules
- FastAPI services created for backend, LLM, and confidence services
- Health endpoints added for each service
- CORS configured for local frontend access
- React frontend created with resume upload form and route structure
- SQLAlchemy models defined for:
  - candidates
  - resume profiles
  - interview sessions
  - questions asked
  - answers
  - violations

### Resume parsing is working

The backend includes a resume parser that extracts:

- normalized technical skills
- years of experience
- work experience entries
- project summaries
- domain tags such as frontend, backend, databases, and cloud/devops

Supported inputs:

- PDF resumes
- DOCX resumes

The parser uses lightweight rule-based extraction instead of a hosted LLM, which makes it fast, local, and easy to test.

### Test coverage for parsing

The repository includes tests covering:

- synthetic resume parsing
- skill normalization and alias handling
- domain detection logic
- project and experience extraction
- PDF and DOCX parsing behavior

### Local project validation scripts

A smoke-test script exists to validate the current project state by checking:

- parser tests
- frontend build status
- service health endpoints

---

## Current status summary

The project is in an early-to-mid implementation phase.

### Done

- [x] Product concept and service boundaries defined
- [x] Backend service skeleton created
- [x] LLM and confidence service skeletons created
- [x] Frontend skeleton and upload UI created
- [x] Resume parsing pipeline implemented
- [x] SQL model definitions created
- [x] Database migration structure initialized
- [x] Parser tests added

### Partially implemented or not fully connected

- [ ] End-to-end candidate flow from upload to database persistence
- [ ] Real interview session creation and state tracking
- [ ] LLM-generated interview questions
- [ ] Answer scoring integration with the confidence service
- [ ] Final report generation
- [ ] Authentication and user session management
- [ ] Deployment and environment configuration

---

## What remains to be built

### 1. Candidate lifecycle and persistence

We still need to connect the frontend and backend so that a resume upload creates or updates a candidate record in the database, stores the parsed profile, and links it to an interview session.

### 2. Interview generation flow

The next major milestone is to generate personalized interview questions from the candidate profile. This work belongs in the LLM service and must be connected to the main backend.

### 3. Answer evaluation

The platform needs to capture responses, send them to the confidence service, and store evaluation results such as completeness, uncertainty, and final decision.

### 4. Interview and report pages

The frontend currently contains placeholder pages for interview and report screens. Those need to become working end-to-end flows.

### 5. Production readiness

The remaining work also includes:

- secure environment configuration
- database connection setup and migration execution
- error handling and validation
- logging and monitoring
- deployment setup for local/production use

---

## How to run the project with Docker

Install Docker Desktop, then run these commands from the project root:

```powershell
docker compose up --build
```

This starts:

- frontend on `http://localhost:5173`
- backend on `http://localhost:8010`
- LLM service on `http://localhost:8001`
- confidence service on `http://localhost:8002`
- PostgreSQL on `localhost:5432`

The frontend automatically proxies `/api` requests to the backend container.
PostgreSQL data is stored in the named `postgres-data` Docker volume.

To stop the stack:

```powershell
docker compose down
```

To stop it and remove the local PostgreSQL volume:

```powershell
docker compose down -v
```

### Apply the database schema in Docker

After starting the stack, run:

```powershell
docker compose run --rm backend alembic -c database/alembic.ini upgrade head
```

The current backend image contains the backend application and dependencies.

## How to run without Docker

Docker is preferred for reproducibility, but the project can still be run
manually when Python and Node.js are installed locally.

### Install frontend dependencies

```powershell
npm install
```

### Start the app stack manually

```powershell
uvicorn app.main:app --app-dir backend --reload --port 8010
```

Start the frontend in a second terminal:

```powershell
npm --prefix frontend run dev
```

### Start services manually

```powershell
uvicorn app.main:app --app-dir backend --reload --port 8010
uvicorn app.main:app --app-dir llm-service --port 8001
uvicorn app.main:app --app-dir confidence-service --port 8002
```

### Apply the database schema manually

After PostgreSQL is running and the database exists:

```powershell
alembic -c database\alembic.ini upgrade head
```

### Run the smoke-test script

```powershell
.\scripts\check-project.ps1
```

---

## GitHub publishing

The repository includes `.gitignore` and `.dockerignore` files so local
virtual environments, `node_modules`, build output, caches, secrets, and the
personal resume PDF are not uploaded to GitHub or copied into Docker images.

```powershell
git init
git add .
git commit -m "Initial project setup"
git branch -M main
git remote add origin https://github.com/Tejasmishra66/Minor_project.git
git push -u origin main
```

## Project direction

The end goal is not just resume parsing. The real value is a complete AI-assisted hiring workflow that can:

- understand a candidate profile from resume text
- ask relevant technical questions
- assess answer quality and confidence
- provide a structured evaluation summary for recruiters or interviewers

That is the intended product outcome for this repository.

---

## Roadmap

### Phase 1: Project skeleton
- [x] service architecture
- [x] frontend scaffold
- [x] backend skeleton
- [x] database structure

### Phase 2: Resume intelligence
- [x] skill extraction
- [x] domain identification
- [x] experience detection
- [x] project extraction
- [x] parser tests

### Phase 3: Interview orchestration
- [ ] candidate creation and resume profile persistence
- [ ] interview session creation
- [ ] question generation
- [ ] answer collection
- [ ] confidence evaluation

### Phase 4: Reporting and UX
- [ ] interview dashboard
- [ ] result summary/report page
- [ ] candidate review workflow

### Phase 5: Deployment and hardening
- [ ] environment configuration
- [ ] database wiring
- [ ] security and validation
- [ ] production deployment

---

## Short version

We are building an AI-powered resume-to-interview platform. Most of the base system and resume intelligence is already in place, but the major remaining work is to connect the pieces into a full interview lifecycle, from resume upload to question generation, evaluation, and reporting.
