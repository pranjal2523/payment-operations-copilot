# Payment Operations Copilot

Full-stack AI chat application built with **React + TypeScript + Vite** on the frontend and **FastAPI + SQLAlchemy 2.0 + PostgreSQL + Redis + Google Gemini** on the backend, featuring real-time Server-Sent Events (SSE) streaming and conversation persistence.

## Architecture Overview

- **Frontend (`frontend/`)**: React, TypeScript, Vite, Tailwind CSS, React Router, TanStack Query, Lucide React, `react-markdown` + `rehype-highlight`, and Fetch `ReadableStream` SSE client.
- **Backend (`backend/`)**: FastAPI (`/api/v1`), Pydantic v2, async SQLAlchemy 2.0 (PostgreSQL), async Redis service, and `GeminiClient` (`google-genai` async SDK).
- **SDLC Docs (`sdlc/`)**: Architecture, API/SSE contract, task breakdown, and traceability matrix.

## Prerequisites

- **Option A (Full Docker Compose)**: Docker & Docker Compose, plus a Google Gemini API key (`GOOGLE_API_KEY`).
- **Option B (Local App + Docker Infra)**: Docker & Docker Compose (for PostgreSQL + Redis), Python 3.12+, Node.js 20+, and `GOOGLE_API_KEY`.

## Environment Setup

1. Copy the root environment template and add your Gemini API key:
   ```bash
   cp .env.example .env
   ```
   Set:
   ```env
   GOOGLE_API_KEY=your-gemini-api-key
   GOOGLE_MODEL=gemini-3.5-flash-lite
   ```
2. Copy the frontend environment template:
   ```bash
   cp frontend/.env.example frontend/.env
   ```

---

## PostgreSQL 16 and pgvector

Compose uses the `postgres_vector_data` volume. On first initialization,
[`init-vector.sql`](backend/db/init-vector.sql) enables pgvector and creates
`documents` and `document_chunks`. Existing pgvector installations can run
the same SQL once against the application database. FastAPI still initializes
the chat tables. Docker services use `postgres:5432`. For a local port
conflict, set `POSTGRES_HOST_PORT=5433` and use `localhost:5433` in the
root `.env` database URL. The default host port is 5432.

**Upgrading an older checkout** — The previous `postgres_data` volume is
separate. Compose does not migrate it automatically. Before switching, pause
writers and back up the old database with `pg_dump -Fc`. Restore the dump
with `pg_restore --single-transaction` into a fresh pgvector volume before
starting FastAPI. Compare chat counts and contents before accepting writes.
Keep the original volume and dump. Avoid `docker compose down -v` and volume
pruning. Already migrated installations should skip this restore.

Each chunk stores its model identifier and a variable-length vector. Only
compare embeddings from the same model and dimension. Document ingestion
and retrieval are separate from this storage setup.

## Local document ingestion (REQ-025)

Start the migrated PostgreSQL service. From the repository root, use PowerShell
and the backend virtual environment. Install the extra packages once.

```powershell
Set-Location backend
.\.venv\Scripts\python.exe -m pip install -r requirements-ingest.txt
.\.venv\Scripts\python.exe ingest.py
```

Place complete text PDFs and UTF-8 Markdown files directly in `backend/docs/new/`.
Run the last command from `backend` each time. The first nonempty run downloads
the pinned [E5 model](https://huggingface.co/intfloat/multilingual-e5-small)
to `backend/.models/`. Inference runs locally on CPU. No Gemini key is needed.
PDF pages need selectable text. A page without text fails the import so it
can be checked or processed with OCR. Markdown sections start at ATX headings.

Each page or section is split at up to 480 tokens with a 48-token overlap
for long sections. The script prefixes passages with `passage: ` for encoding,
stores their original text, page or heading, fingerprint and normalized
384-dimensional vector. Future searches should use the same model with
`query: `. This script does not change chat responses.

To update a document, copy the revision into `new/` with the **exact same
filename**, including case and extension. The SHA-256 digest, model revision
and chunker version determine when a full document needs re-embedding.
Renaming creates a separate database record. Editing an archived file alone
does not trigger ingestion. Keep separate backups if you need older versions.

After each successful commit the script moves the file to `docs/embedded/`,
replacing the archived copy. If encoding or the database transaction fails,
the previous chunks remain. If only archiving fails, fix the file lock or
permissions and rerun to finish the move without a second write. Check the
console for failed files left in `new/`. The script exits nonzero on failures.

## Workflow 1: Run Postgres & Redis in Docker + Backend & Frontend Locally

1. **Start PostgreSQL and Redis**:
   ```bash
   docker compose up -d postgres redis
   ```

2. **Start FastAPI Backend**:
   ```bash
   cd backend
   python -m venv .venv
   # Windows PowerShell:
   .venv\Scripts\Activate.ps1
   # macOS/Linux:
   # source .venv/bin/activate
   pip install -r requirements.txt
   uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
   ```

3. **Start React Frontend**:
   ```bash
   cd frontend
   npm install
   npm run dev
   ```
   Open http://localhost:5173 in your browser.

---

## Workflow 2: Run Full Stack via Docker Compose

```bash
docker compose up -d --build
```
- Frontend: http://localhost:5173
- Backend API: http://localhost:8000
- Backend Health: http://localhost:8000/api/v1/health

---

## API Endpoints (`/api/v1`)

- `GET /api/v1/health` — Service, PostgreSQL, Redis, and non-secret Gemini configuration status
- `GET /api/v1/conversations` — List persisted conversations
- `GET /api/v1/conversations/{conversation_id}` — Fetch conversation with ordered messages
- `POST /api/v1/chat` — Non-streaming Gemini chat completion
- `POST /api/v1/chat/stream` — Real-time SSE chat stream (`activity`, `stream_started`, `delta`, `usage`, `completed`, `error`)

---

## Running Tests

### Backend Tests (mocked `google-genai` SDK; no real API key required)
```bash
cd backend
pytest -v
```

### Frontend Tests & Build
```bash
cd frontend
npm test
npm run build
```
