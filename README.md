# API Key Tester

Run locally with Python 3.11 or newer:

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
# Add your API keys to .env
python main.py
```

Open the local address printed in the terminal. The app tries port 3000, then
ports 3001–3020, and finally an OS-assigned free port.
