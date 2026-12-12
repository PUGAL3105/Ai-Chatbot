# Application AI Chatbot (FastAPI + LiteLLM + PostgreSQL/pgvector + React)

Embedded, security-first AI assistant built according to the **AI Chatbot Implementation Blueprint** (LiteLLM multi-provider architecture, PostgreSQL + pgvector RAG, JWT + RBAC, allow-listed route navigation, and explicit action confirmation).

## Architecture Overview

- **Frontend (`frontend/`)**: React + TypeScript + Vite embedded **Ask AI** launcher & responsive side-panel (full-screen on mobile) inside a host application shell (`Dashboard`, `My Requests`, `Reports`, `Help Center`, `Settings`).
- **Backend (`backend/`)**: Modular FastAPI service with JWT validation, RBAC, sliding-window rate limiting, correlation IDs, secret-redacting structured logs, and Alembic database migrations.
- **AI Integration (`backend/app/services/ai_service.py`)**: Centralized asynchronous LiteLLM SDK (`acompletion`) using server-controlled `AI_MODEL` (`gemini/...` default, ready for `openai/`, `anthropic/`, `ollama/`), backend-only API keys, allow-list enforcement, and bounded retries for transient errors.
- **RAG (`backend/app/services/rag_service.py`, `ingestion_service.py`)**: PDF/DOCX extraction preserving page & section metadata, chunking, `BAAI/bge-small-en-v1.5` embeddings (`fastembed`), and permission-filtered PostgreSQL/pgvector retrieval (`access_scope` enforced in SQL *before* context reaches the LLM).
- **Safe Actions & Navigation (`backend/app/services/action_service.py`)**: Allow-listed route navigation keys and explicit confirmation workflow (`POST /api/v1/chat/actions/{id}/confirm`).

## Quick Start (Local Development)

### 1. Backend
```bash
cd backend
cp .env.example .env
# Edit .env to set GEMINI_API_KEY (or another configured provider key) and JWT_SECRET_KEY
# For local SQLite quickstart without Postgres, set:
# DATABASE_URL=sqlite+aiosqlite:///./chatbot_dev.db
# EMBEDDING_PROVIDER=mock  (or fastembed for BAAI/bge-small-en-v1.5)
.venv\Scripts\uvicorn app.main:app --reload
```

### 2. Frontend
```bash
cd frontend
npm install
npm run dev
```

Demo accounts seeded in `development` mode:
- Regular user: `user@example.com` / `DemoPass123!`
- Second user (for isolation checks): `bob@example.com` / `DemoPass123!`
- Admin (can access restricted docs & upload PDF/DOCX): `admin@example.com` / `AdminPass123!`

### 3. Docker (PostgreSQL + pgvector + Backend + Frontend)
```bash
cp backend/.env.example backend/.env
# Set secrets in backend/.env
docker compose up --build
```

## Running Tests

### Backend (`pytest`)
```bash
cd backend
.venv\Scripts\pytest
```

### Frontend (`vitest`)
```bash
cd frontend
npm test
npm run build
```

## Switching AI Providers

Update `AI_MODEL` (and the corresponding provider key) in `backend/.env` or your secret manager and restart the backend:
- Gemini: `AI_MODEL=gemini/gemini-3.5-flash-lite` + `GEMINI_API_KEY=...`
- OpenAI: `AI_MODEL=openai/gpt-4o-mini` + `OPENAI_API_KEY=...`
- Anthropic: `AI_MODEL=anthropic/claude-3-5-sonnet-latest` + `ANTHROPIC_API_KEY=...`
- Ollama: `AI_MODEL=ollama/llama3.1` + `OLLAMA_API_BASE=http://localhost:11434`

Ensure the target model is listed in `ALLOWED_AI_MODELS`. No frontend changes are required.
