# SerDunkin — Personal AI Agent

SerDunkin is a locally hosted, single-user conversational AI agent. It combines a React web interface with a FastAPI backend, SQLite persistence, provider-backed chat and speech, and user-managed long-term memory.

The project has evolved beyond its original API-testing purpose. Phase 1 provides text chat, memory, reports, settings, and optional text-to-speech. Real-time microphone conversation and public production hosting are not implemented yet.

## Features

### Chat and sessions

- Stream assistant responses from NVIDIA Nemotron through the FastAPI backend.
- Keep separate chat sessions and persist their messages locally.
- Optionally include retrieved memories and persona instructions in chat context.
- Enable or disable the model's thinking mode; display thinking separately from the answer.
- Capture response timing and provider usage for the reports panel.
- Preserve partial output when a streamed response is interrupted.

### Long-term memory

- Create, search, edit, pin, categorize, and delete memories.
- Use SQLite FTS5 search when available, with a `LIKE` fallback.
- Review automatically suggested memories before approving them.
- Import and export memory data as JSON.
- Support the `/remember` chat command.
- Filter likely secrets from memory content before saving. This is a safeguard, not a guarantee; do not enter credentials or other sensitive information into chats or memories.

### Speech and provider status

- Generate speech from assistant text using ElevenLabs text-to-speech.
- Configure a voice, automatic speech, and a character-allowance value.
- Test NVIDIA, Gemini, and ElevenLabs provider connectivity from Reports.
- Use mock providers for local development and smoke tests without making real provider calls.

The Gemini integration currently provides a connectivity check only. Continuous microphone input, Gemini Live/WebSocket conversations, and full voice-agent turn-taking are future work.

### Reports, settings, and interface

- Review provider usage, recent response latency, provider health checks, and saved daily/weekly digests.
- Configure persona, thinking defaults, automatic memory suggestions/summaries, auto-speak, and auto-lock.
- Change the application password, view provider connection status, and import/export application data.
- Navigate Chat, Reports, Memory, and Settings panels using the hash-based interface.
- Use keyboard-accessible dialogs, responsive layout, and a reduced-effects option.

The ElevenLabs character-allowance value is a reporting/configuration value; it is not a hard usage cap enforced against the provider.

## Architecture

```text
Browser (React 18, TypeScript, Vite)
           │ same-origin /api requests
           ▼
FastAPI application (main.py)
     ├── authentication and local-origin checks
     ├── provider adapters (NVIDIA, Gemini checks, ElevenLabs)
     ├── memory retrieval, safety filtering, reports
     └── SQLite database (data/assistant.db by default)
```

### Main files

| File | Responsibility |
| --- | --- |
| [main.py](./main.py) | FastAPI routes, startup, local-only binding, authentication/origin enforcement, chat streaming, and API orchestration. |
| [auth.py](./auth.py) | Password hashing, cookie/session handling, and login throttling. |
| [db.py](./db.py) | SQLite schema, persistence helpers, WAL mode, FTS5 setup, and settings defaults. |
| [providers.py](./providers.py) | NVIDIA chat, provider health checks, ElevenLabs speech, and mock provider behavior. |
| [prompts.py](./prompts.py) | Persona and retrieved-memory context for chat. |
| [safety.py](./safety.py) | Secret-pattern filtering for memory content. |
| [reports.py](./reports.py) | Usage, latency, and digest report logic. |
| [frontend/src/App.tsx](./frontend/src/App.tsx) | Main frontend state and panel navigation. |
| [frontend/src/api.ts](./frontend/src/api.ts) | Typed browser-side API client. |
| [frontend/src/components/](./frontend/src/components/) | Chat, Reports, Memory, Settings, and shared panel components. |
| [frontend/src/styles/](./frontend/src/styles/) | Theme hooks and layout styling. |
| [scripts/smoke_test.py](./scripts/smoke_test.py) | Authenticated mock-mode API smoke test. |
| [requirements.txt](./requirements.txt), [frontend/package.json](./frontend/package.json) | Python and frontend dependencies. |
| [.env.example](./.env.example), [.gitignore](./.gitignore) | Safe environment-variable template and ignored local/generated files. |

### Data and request flow

- Chat messages, sessions, memories, settings, usage records, and digests are stored in SQLite. The default database is `data/assistant.db`; `SERDUNKIN_DB` can point to another path.
- SQLite WAL mode is used for local persistence. Memory search uses FTS5 where supported and falls back to a plain text query.
- The browser calls the same-origin `/api` endpoints. Provider credentials remain on the server and are not sent to the frontend.
- Authentication sessions are held in server memory. Restarting the process invalidates active sessions, so users must sign in again; persisted application data remains in SQLite.

## Security and privacy

This project is designed for local, single-user use, not as a hardened public service.

- Set a strong `APP_PASSWORD` before the first run. The initial password is stored as a scrypt hash in the database, not as plaintext.
- The backend uses an HttpOnly, SameSite cookie, login throttling, and local host/origin checks.
- The application binds to `127.0.0.1`. It does not currently support access from other machines or production deployment without security and hosting changes.
- Keep real provider keys in an untracked local `.env` file or the deployment platform's secret manager. Never commit `.env`, database files, or real credentials.
- Provider keys are masked in the settings UI. Memory secret filtering is best-effort and does not sanitize ordinary chat messages.
- Application data is local to the database unless exported. Keep your own secure backups if the data matters.

There is no password recovery flow. Change the password from Settings while signed in. If the password is lost, resetting the local database will also remove its application data.

## Configuration

Copy [.env.example](./.env.example) to `.env` and set values locally. Do not copy secret values into this README or commit them.

| Variable | Required | Purpose |
| --- | --- | --- |
| `APP_PASSWORD` | First startup | Initial single-user login password. The database hash is authoritative after initialization; changing this variable later does not change the stored password. |
| `NVIDIA_API_KEY` | For real chat | Server-side key used by the NVIDIA chat provider. |
| `ELEVENLABS_API_KEY` | For real speech | Server-side key used for ElevenLabs text-to-speech and its health check. |
| `ELEVENLABS_VOICE_ID` | Optional | Default speech voice; can also be configured in Settings. |
| `GOOGLE_API_KEY` | Optional | Used by the Gemini provider connectivity check. Real-time Gemini Live conversation is not implemented. |
| `MOCK_PROVIDERS` | Optional | Set to `1` to use mock provider responses and avoid external provider calls. |

## Run locally

Requirements: Python 3.11 or newer and Node.js/npm.

1. Install the Python dependencies:

   ```bash
   python -m pip install -r requirements.txt
   ```

2. Install frontend dependencies and create the production bundle:

   ```bash
   cd frontend
   npm ci
   npm run build
   cd ..
   ```

3. Create `.env` from `.env.example` and set at least `APP_PASSWORD`. Add provider keys to use real providers, or set `MOCK_PROVIDERS=1` for local mock mode.

4. Start the application from the repository root:

   ```bash
   python main.py
   ```

5. Open the local URL printed by the application in your browser and sign in with `APP_PASSWORD`.

The application serves the built frontend and API together. Re-run `npm run build` after frontend changes. Do not expose this local server directly to the public internet.

## Development and verification

Run these commands from the repository root unless noted:

```bash
python -m py_compile main.py auth.py db.py providers.py prompts.py reports.py safety.py scripts/smoke_test.py
cd frontend && npm run build
cd frontend && npm run lint
```

For an API smoke test, start the application and test script with the same `APP_PASSWORD` and `MOCK_PROVIDERS=1` environment values. The test creates chat, memory, and digest records, so use an isolated database selected with `SERDUNKIN_DB` rather than your normal application database.

```bash
python scripts/smoke_test.py
```

The smoke test exercises the authenticated mock-mode API. It does not validate real provider credentials, quotas, or live speech quality. `npm run lint` currently completes with React hook/effect and fast-refresh warnings; the production TypeScript/Vite build succeeds.

## API capabilities

The frontend uses the following authenticated API areas:

- Authentication: login, status, logout, and password change.
- Chat: session and message management, streaming chat, and text-to-speech.
- Memory: list/search, create/update/delete, suggestions, approval, import, and export.
- Settings: read/update settings, provider connection status, and available models.
- Reports: usage, latency, health checks, and digests.
- Data: application-data export/import and supported data-management actions.

The exact request and response types used by the UI are defined in [frontend/src/api.ts](./frontend/src/api.ts); route handlers are in [main.py](./main.py).

## Current state and limitations

- Phase 1 is implemented in the repository: local authentication, text chat, persistence, memory, reports, settings, mock providers, and a browser UI.
- Python compilation, the frontend production build, and the mock-mode smoke test are the intended local validation path. Real provider behavior requires valid provider credentials and has not been verified by the mock test.
- This is a local single-user application, not a deployed multi-user service. The server binds to loopback, uses local SQLite, and keeps auth sessions in memory.
- There is no deployment configuration for Vercel, Render, or another hosting provider. A hosted deployment needs a durable/shared database, shared session storage, configurable host/port and trusted origins, HTTPS-secure cookies, production secret management, and deployment-specific hardening.
- The browser microphone-to-agent voice conversation is not implemented. Current speech support is assistant text-to-speech only.
- Local app data and provider credentials are not included in Git. `.env`, SQLite databases, frontend dependencies, build output, and caches are intentionally excluded.

## Roadmap

### Phase 1 — Local personal agent (implemented)

- Single-user login and local security boundaries.
- Streaming text chat and persistent sessions.
- Searchable, user-managed memory and reviewable suggestions.
- Provider-backed speech output, reports, settings, and data import/export.
- Mock providers and an authenticated smoke test.

### Phase 2 — Real-time voice

- Browser microphone capture and audio playback for interactive conversations.
- Gemini Live/WebSocket session handling, interruption and turn-taking behavior.
- Permission/error states, audio device handling, and focused end-to-end tests.

### Phase 3 — Deployment readiness

- Configurable network binding, port, trusted hosts, and production HTTPS behavior.
- Durable database and migration strategy suitable for hosted environments.
- Shared session storage, backups, operational logging, and deployment instructions.
- Re-test authentication, provider handling, and data privacy under the chosen hosting model before public exposure.

### Later improvements

- Broader automated tests for provider failures, imports, memory retrieval, and browser behavior.
- Clearer usage/cost controls and optional export/backup workflows.
- Additional provider/model options based on user needs.
