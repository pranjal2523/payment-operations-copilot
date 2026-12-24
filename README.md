# Payment Operations Copilot

Full-stack AI chat application built with **React + TypeScript + Vite** on the frontend and **FastAPI + SQLAlchemy 2.0 + PostgreSQL + Redis + Google Gemini** on the backend, featuring real-time Server-Sent Events (SSE) streaming and conversation persistence.

## Grounded chat (REQ-029)

Read the [RAG walkthrough](backend/README.md) for the complete journey from a
PDF or Markdown file to a streamed answer with expandable source citations.
Both chat routes offer Gemini the native `search_documents` tool. Direct replies skip retrieval. A search returns up to eight labeled passages to Gemini. Only indexed documents are searchable. The assistant
stores cited excerpts with its answer for later review.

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
`query: `. Newly committed chunks are available to subsequent chat requests.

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

## Retrieval (REQ-026 to REQ-028, REQ-031)

When Gemini calls the tool, the backend requests a structured search plan before local hybrid
search. The original question controls the answer. To inspect the plan and
rankings from the backend folder, run
`python retrieve.py --rewrite "tell me about 5 p-pay clients ?"`.
The flag enables one Gemini call for ordinary questions. Explicit P-Pay IDs
skip it. See the [worked example](backend/README.md#generic-query-planning-req-031).

From `backend`, with the ingestion dependencies installed and PostgreSQL
running, search the already ingested documents in PowerShell.

```powershell
.\.venv\Scripts\python.exe retrieve.py "How many working days does a UPI refund take?"
.\.venv\Scripts\python.exe retrieve.py "What is PP-UPI-008?"
.\.venv\Scripts\python.exe retrieve.py "Who is PP-101?"
.\.venv\Scripts\python.exe retrieve.py --mode semantic "How long until I get my money back?"
```

Hybrid search is the default. It takes up to 20 candidates from each
search and merges matching chunk IDs with reciprocal rank fusion (RRF).
Each list contributes 1 / (60 + position) starting at position 1, or zero
when absent. The top five results show both positions and the fused score.
Ties use ascending chunk ID. The score is not a confidence percentage.

For identifiers like PP-UPI-008 or PP-101, only exact matches to at least
one requested ID are eligible. Matching headings and repeated exact occurrences receive priority.
RRF orders each group. Unknown IDs alone return no results.

Explicit semantic mode prints the five closest chunks, including their complete text,
source, zero-based chunk index, PDF page or Markdown heading, and cosine
similarity. E5 encodes the question locally with the `query: ` prefix using
the same model revision as ingestion. The maximum input is 512 tokens
including the prefix and special tokens. PostgreSQL ranks all compatible
vectors by cosine distance. Fewer than five eligible chunks yield fewer hits.
There is no relevance threshold. A high score alone does not establish that
a passage answers the question. Without `--plan` or its alias `--rewrite` the CLI runs locally.
It never writes chat messages. Set `TEST_RETRIEVAL_DB=1` to enable the optional pytest comparison
with NumPy against the original P-Pay data.

### Keyword search (REQ-027)

Run these examples from the same backend environment.

~~~powershell
.\.venv\Scripts\python.exe retrieve.py --mode keyword "What does PP-UPI-008 mean?"
.\.venv\Scripts\python.exe retrieve.py --mode keyword "UPI refund working days"
~~~

Keyword mode reads existing chunk text without running E5.
P-Pay identifiers take precedence. Matching is case-insensitive and
requires the whole identifier. A definition ranks 2 and a body match ranks 1.
Other queries use PostgreSQL English full-text search. Common question
framing and stop words are removed and word endings are normalized.
Partial matches qualify. More matched terms, full matches, nearby words
and filename matches increase rank. The planner can favor relevant documents and section starts.
Up to five matches are printed, with chunk ID breaking ties. No match means
no results. Keyword ranks and cosine similarities use different scales.
Use semantic mode alone to compare results for paraphrases or multilingual questions.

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
