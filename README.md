# Payment Operations Copilot

Full-stack AI chat application built with **React + TypeScript + Vite** on the frontend and **FastAPI + SQLAlchemy 2.0 + PostgreSQL + Redis** on the backend, featuring real-time Server-Sent Events (SSE) streaming, conversation persistence, and a loosely coupled multi-provider LLM architecture (**OpenAI**, **Anthropic Claude**, **Google Gemini**) with automatic failover.

## Architecture Overview

- **Frontend (`frontend/`)**: React, TypeScript, Vite, Tailwind CSS, React Router, TanStack Query, Lucide React, `react-markdown` + `rehype-highlight`, and Fetch `ReadableStream` SSE client.
- **Backend (`backend/`)**: FastAPI (`/api/v1`), Pydantic v2, async SQLAlchemy 2.0 (PostgreSQL), async Redis service, and a controller-service-provider LLM abstraction (`OpenAIProvider`, `AnthropicProvider`, `GeminiProvider`) with pre-stream automatic failover.
- **SDLC Docs (`sdlc/`)**: Requirements breakdown, architecture, API/SSE contract, task list, and traceability matrix.

## Prerequisites

- **Option A (Full Docker Compose)**: Docker & Docker Compose
- **Option B (Local App + Docker Infra)**: Docker & Docker Compose (for PostgreSQL + Redis), Python 3.12+, Node.js 20+

## Environment Setup

1. Copy the root environment template and add at least one LLM provider API key:
   ```bash
   cp .env.example .env
   ```
2. Copy the frontend environment template:
   ```bash
   cp frontend/.env.example frontend/.env
   ```

Key environment variables in `.env`:
- `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_DB`, `DATABASE_URL`
- `REDIS_URL`
- `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `GOOGLE_API_KEY`
- `DEFAULT_LLM_PROVIDER`, `DEFAULT_LLM_MODEL`, `OPENAI_MODEL`, `ANTHROPIC_MODEL`, `GOOGLE_MODEL`
- `LLM_FAILOVER_ENABLED`, `LLM_FAILOVER_ORDER`
- `BACKEND_CORS_ORIGINS`

> Missing credentials for one or more providers will not prevent the backend from starting; unconfigured providers are marked unavailable in `GET /api/v1/models`.

---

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
   Database tables (`conversations`, `messages`) are initialized automatically on startup via SQLAlchemy 2.0.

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
docker compose up --build
```
- Frontend: http://localhost:5173
- Backend API: http://localhost:8000
- Backend Health: http://localhost:8000/api/v1/health

---

## API Endpoints (`/api/v1`)

- `GET /api/v1/health` — Service, PostgreSQL, Redis, and non-secret LLM configuration status
- `GET /api/v1/models` — Registered models with availability and default indicator
- `GET /api/v1/conversations` — List persisted conversations
- `GET /api/v1/conversations/{conversation_id}` — Fetch conversation with ordered messages
- `POST /api/v1/chat` — Non-streaming chat completion
- `POST /api/v1/chat/stream` — Real-time SSE chat stream (`activity`, `stream_started`, `delta`, `usage`, `completed`, `error`)

---

## Running Tests

### Backend Tests (no real API keys required)
```bash
cd backend
pytest -v
```

### Frontend Typecheck, Tests & Build
```bash
cd frontend
npm test
npm run build
```
