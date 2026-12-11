# OUR LUM AI

Responsive AI chat starter using FastAPI, HTML/CSS/JavaScript, optional Neon PostgreSQL persistence, and an OpenAI-compatible AI provider endpoint.

## Files

- `main.py` — API, session validation, streaming, frontend hosting
- `frontend/` — browser interface
- `requirements.txt` — Python packages
- `render.yaml` — Render Blueprint
- `.env.example` — environment variable template

## Environment variables

- `AI_API_KEY` — secret API key from your AI provider
- `AI_BASE_URL` — OpenAI-compatible API base URL
- `AI_MODEL` — model ID accepted by your provider
- `DATABASE_URL` — Neon PostgreSQL connection string (optional locally; recommended for deployed persistence)

The default base URL is Google's Gemini OpenAI-compatible endpoint:
`https://generativelanguage.googleapis.com/v1beta/openai`

Never place API keys in browser code or commit real secrets to GitHub. Set secrets in Render Environment settings.

## Local run

1. Use Python 3.11 or newer.
2. Install dependencies: `pip install -r requirements.txt`
3. Copy `.env.example` to `.env` and fill in values.
4. Start: `uvicorn main:app --reload`
5. Open `http://127.0.0.1:8000`

Without `DATABASE_URL`, sessions/history stay in process memory and disappear on restart. Use Neon for persistent storage.

## Render deployment

1. Create a Render Web Service or deploy the Blueprint.
2. Connect this repository; use the repository root.
3. Add `AI_API_KEY` and `DATABASE_URL` in Render Environment.
4. Check `AI_BASE_URL` and `AI_MODEL` for your provider.
5. Deploy and test `/api/health`.

The frontend and API are served by one Render service. Render Free services may sleep after inactivity; free hosting is not guaranteed to stay online 24/7.

## API routes

- `GET /api/health`
- `POST /api/session`
- `GET /api/history?session_id=...` with `X-Session-Token`
- `POST /api/chat/stream` with `X-Session-Id` and `X-Session-Token`

## Important limitations

This is a starter MVP, not a hardened public production service. It uses anonymous browser sessions and process-local rate limiting. It does not include account login, billing, moderation, persistent rate limiting, or per-user quotas. Add those before opening the app to public users. If running multiple server instances, move rate limiting and session storage to shared infrastructure.
