# Payment Operations Copilot

Full-stack AI chat application built with **React + TypeScript + Vite** on the frontend and **FastAPI + SQLAlchemy 2.0 + PostgreSQL + Redis + AWS Bedrock** on the backend, featuring real-time Server-Sent Events (SSE) streaming, conversation persistence, dynamic AWS Bedrock model discovery, and **Qwen selected by default**.

## Architecture Overview

- **Frontend (`frontend/`)**: React, TypeScript, Vite, Tailwind CSS, React Router, TanStack Query, Lucide React, `react-markdown` + `rehype-highlight`, and Fetch `ReadableStream` SSE client.
- **Backend (`backend/`)**: FastAPI (`/api/v1`), Pydantic v2, async SQLAlchemy 2.0 (PostgreSQL), async Redis service, and `BedrockProvider` (`boto3` `Converse` / `ConverseStream` + `list_foundation_models` / `list_inference_profiles`).
- **SDLC Docs (`sdlc/`)**: Architecture, API/SSE contract, task breakdown, and traceability matrix.

## Prerequisites

- **Option A (Full Docker Compose)**: Docker & Docker Compose, plus an AWS account with Amazon Bedrock access.
- **Option B (Local App + Docker Infra)**: Docker & Docker Compose (for PostgreSQL + Redis), Python 3.12+, Node.js 20+, and AWS credentials.

---

## AWS Bedrock Setup Guide

1. **Choose a Bedrock Region supporting Qwen** (for example: `us-east-1`, `us-west-2`, `ap-south-1`, `ap-northeast-1`, or `eu-west-1`).
2. **Verify Model Access in AWS Console**:
   - Open **Amazon Bedrock** in the selected region.
   - Open **Model catalog** / **Model access** and check that **Qwen** (e.g., `Qwen3 32B`, `Qwen3 235B`, `Qwen3 Coder`) and any other models you want in the dropdown are enabled/accessible. (First-time third-party marketplace models may require a quick EULA / Marketplace subscription acceptance or payment method on the AWS account.)
3. **Create an IAM User (or IAM Role / SSO Profile) with Least-Privilege Bedrock Permissions**:
   Attach a policy like:
   ```json
   {
     "Version": "2012-10-17",
     "Statement": [
       {
         "Sid": "BedrockModelDiscoveryAndInvoke",
         "Effect": "Allow",
         "Action": [
           "bedrock:ListFoundationModels",
           "bedrock:ListInferenceProfiles",
           "bedrock:GetFoundationModel",
           "bedrock:InvokeModel",
           "bedrock:InvokeModelWithResponseStream"
         ],
         "Resource": "*"
       },
       {
         "Sid": "MarketplaceThirdPartyModelAccess",
         "Effect": "Allow",
         "Action": [
           "aws-marketplace:ViewSubscriptions",
           "aws-marketplace:Subscribe"
         ],
         "Resource": "*"
       }
     ]
   }
   ```
4. **Create Access Keys** (for local `.env` / Docker):
   - In IAM → **Users → Your User → Security credentials → Create access key** (choose *Local code*).

---

## Local Machine Configuration

1. Copy the environment templates:
   ```bash
   cp .env.example .env
   cp frontend/.env.example frontend/.env
   ```
2. Add your AWS credentials to `.env`:
   ```env
   AWS_REGION=us-east-1
   AWS_ACCESS_KEY_ID=AKIA...
   AWS_SECRET_ACCESS_KEY=...
   # Optional for temporary STS / SSO credentials:
   AWS_SESSION_TOKEN=
   # Optional: leave empty to auto-select Qwen by default
   BEDROCK_DEFAULT_MODEL=
   BEDROCK_DISCOVER_MODELS=true
   ```
   *(If running FastAPI directly on your host machine rather than inside Docker, you can alternatively leave `AWS_ACCESS_KEY_ID`/`AWS_SECRET_ACCESS_KEY` empty and run `aws configure` or set `AWS_PROFILE` to use `~/.aws/credentials`.)*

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

- `GET /api/v1/health` — Service, PostgreSQL, Redis, and non-secret AWS Bedrock configuration status
- `GET /api/v1/models` — Discovered AWS Bedrock models (`?refresh=true` forces refresh), with Qwen marked `is_default: true`
- `GET /api/v1/conversations` — List persisted conversations
- `GET /api/v1/conversations/{conversation_id}` — Fetch conversation with ordered messages
- `POST /api/v1/chat` — Non-streaming chat completion
- `POST /api/v1/chat/stream` — Real-time SSE chat stream (`activity`, `stream_started`, `delta`, `usage`, `completed`, `error`)

---

## Running Tests

### Backend Tests (mocked `boto3` clients; no AWS credentials required)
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
