# SerDunkin

SerDunkin is a local, password-locked personal AI assistant with chat history,
memory, provider health checks, usage reports, digests, and data export/import.

## Requirements

- Python 3.11 or newer
- Node.js and npm
- Set `APP_PASSWORD` in `.env` before the first run. There is no default password.
- Configure the provider keys for features you want to use. Keys stay server-side.

## Setup and run

If `.env` does not already exist, copy `.env.example` to `.env`, then edit the
values. Preserve an existing `.env` so its credentials are not overwritten. For
local testing without provider requests, set `MOCK_PROVIDERS=1`.

### macOS and Linux

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
test -e .env || cp .env.example .env
# Edit .env and set APP_PASSWORD before first startup.
cd frontend
npm install
npm run build
cd ..
MOCK_PROVIDERS=1 python main.py
```

### Windows PowerShell

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
if (!(Test-Path .env)) { Copy-Item .env.example .env }
# Edit .env and set APP_PASSWORD before first startup.
Set-Location frontend
npm install
npm run build
Set-Location ..
$env:MOCK_PROVIDERS = "1"
python main.py
```

Open the `http://127.0.0.1:<port>` URL printed by the server. It tries port 3000,
then the next available port through 3020, and finally an OS-assigned port.
For real provider requests, set the relevant keys in `.env` and use
`MOCK_PROVIDERS=0` (or leave it unset).

Run `MOCK_PROVIDERS=1 python scripts/smoke_test.py` while the server is running
with mock providers enabled. In PowerShell, run `$env:MOCK_PROVIDERS = "1"` and
then `python scripts/smoke_test.py`. The smoke test uses `APP_PASSWORD` from
the process environment or `.env`.

For frontend iteration, run `npm run build:watch` from `frontend/`; run
`npm run build` before starting the Python server to type-check and create the
production bundle.

## Assumptions

- Phase 1 is a single-user local application, bound to `127.0.0.1`; there is no
  account registration or remote access.
- `APP_PASSWORD` is used only to initialize the password hash on first startup.
  Later password changes are made from Settings.
- `MOCK_PROVIDERS=1` is for local development and testing only. It simulates
  responses and records mock usage without calling external providers.
- Voice conversations over Gemini Live are Phase 2 and are not implemented here.
- This server is not configured for Vercel deployment: its loopback-only binding
  and local SQLite data store require deployment-specific changes for hosted use.
