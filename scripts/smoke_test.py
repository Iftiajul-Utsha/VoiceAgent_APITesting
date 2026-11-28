import json
import os
from pathlib import Path

import httpx
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")

BASE_URL = os.getenv("SERDUNKIN_URL", "http://127.0.0.1:3000").rstrip("/")
PASSWORD = os.getenv("APP_PASSWORD", "")
ORIGIN = BASE_URL


def require(condition: bool, message: str) -> None:
    if not condition:
        raise RuntimeError(message)


def post(client: httpx.Client, path: str, **kwargs) -> httpx.Response:
    headers = kwargs.pop("headers", {})
    headers["Origin"] = ORIGIN
    return client.post(path, headers=headers, **kwargs)


def main() -> None:
    if not PASSWORD:
        raise RuntimeError("Set APP_PASSWORD in the environment or .env before running the smoke test.")
    if os.getenv("MOCK_PROVIDERS") != "1":
        raise RuntimeError("Set MOCK_PROVIDERS=1 for the app process and smoke test.")

    with httpx.Client(base_url=BASE_URL, timeout=30) as client:
        unauthenticated = client.get("/api/sessions")
        require(unauthenticated.status_code == 401, "Unauthenticated API request was not rejected.")

        login = post(client, "/api/auth/login", json={"password": PASSWORD})
        require(login.status_code == 200 and login.json().get("ok"), "Login failed.")

        session_response = post(client, "/api/sessions", json={"title": "Smoke test"})
        require(session_response.status_code == 200, "Could not create a chat session.")
        session_id = session_response.json()["id"]

        events = []
        with client.stream(
            "POST",
            "/api/chat",
            headers={"Origin": ORIGIN},
            json={
                "session_id": session_id,
                "message": "Say hello",
                "memory_enabled": True,
                "thinking": False,
            },
        ) as response:
            require(response.status_code == 200, "Chat stream did not start.")
            current_event = ""
            for line in response.iter_lines():
                if line.startswith("event:"):
                    current_event = line[6:].strip()
                elif line.startswith("data:"):
                    events.append((current_event, json.loads(line[5:].strip())))
        require(any(name == "done" for name, _ in events), "Chat stream did not complete.")

        saved = client.get(f"/api/sessions/{session_id}/messages")
        require(saved.status_code == 200 and len(saved.json()) >= 2, "Chat history was not saved.")

        memory = post(
            client,
            "/api/memories",
            json={"text": "My favorite color is teal", "category": "preferences"},
        )
        require(memory.status_code == 200, "Could not create a memory.")
        memory_id = memory.json()["id"]

        blocked_secret = post(
            client,
            "/api/memories",
            json={"text": "My API key is abc123secretvalue", "category": "other"},
        )
        require(blocked_secret.status_code == 422, "Secret-like memory was not rejected.")

        second_chat = post(
            client,
            "/api/chat",
            json={
                "session_id": None,
                "message": "What's my favorite color?",
                "memory_enabled": True,
                "thinking": False,
            },
        )
        require(second_chat.status_code == 200, "Could not start a memory-aware chat.")
        answer = ""
        current_event = ""
        for line in second_chat.iter_lines():
            if line.startswith("event:"):
                current_event = line[6:].strip()
            elif line.startswith("data:") and current_event == "token":
                answer += json.loads(line[5:].strip()).get("text", "")
        require("favorite color is teal" in answer.lower(), "Mock assistant did not recall the memory.")
        # The streamed event data is checked through a second export of its persisted session.
        sessions = client.get("/api/sessions").json()
        newest_id = sessions[0]["id"]
        newest_messages = client.get(f"/api/sessions/{newest_id}/messages").json()
        require(
            any("favorite color is teal" in row["content"].lower() for row in newest_messages),
            "Memory-aware chat was not persisted.",
        )

        remember_chat = post(
            client,
            "/api/chat",
            json={
                "session_id": None,
                "message": "/remember I prefer concise answers",
                "memory_enabled": True,
                "thinking": False,
            },
        )
        require(
            remember_chat.status_code == 200
            and any(
                item["text"] == "I prefer concise answers"
                for item in client.get("/api/memories").json()
            ),
            "The /remember command did not save an active memory.",
        )

        crud = post(client, "/api/memories", json={"text": "Smoke CRUD record", "category": "other"})
        require(crud.status_code == 200, "Could not create CRUD memory.")
        crud_id = crud.json()["id"]
        changed = client.patch(
            f"/api/memories/{crud_id}",
            headers={"Origin": ORIGIN},
            json={"pinned": True},
        )
        require(changed.status_code == 200 and changed.json()["pinned"], "Could not update memory.")
        removed = client.delete(f"/api/memories/{crud_id}", headers={"Origin": ORIGIN})
        require(removed.status_code == 200, "Could not delete memory.")

        exported = client.get("/api/export")
        require(exported.status_code == 200, "Could not export app data.")
        imported = post(client, "/api/import", json=exported.json())
        require(imported.status_code == 200, "Could not round-trip app data.")

        setting = client.get("/api/settings")
        require(setting.status_code == 200, "Could not read settings.")
        changed_setting = client.put(
            "/api/settings",
            headers={"Origin": ORIGIN},
            json={"auto_lock_minutes": 0},
        )
        require(
            changed_setting.status_code == 200
            and changed_setting.json()["auto_lock_minutes"] == 0,
            "Could not update settings.",
        )
        client.put(
            "/api/settings",
            headers={"Origin": ORIGIN},
            json={"auto_lock_minutes": 15},
        )

        report = client.get("/api/reports/usage")
        require(report.status_code == 200 and report.json()["rows"], "Usage report has no rows.")
        require(client.get("/api/reports/latency").status_code == 200, "Latency report failed.")
        health = post(client, "/api/health/check", json={})
        require(
            health.status_code == 200
            and len(health.json().get("results", [])) == 3
            and all(item["ok"] for item in health.json()["results"]),
            "Mock provider health checks did not pass.",
        )
        speech = post(client, "/api/speak", json={"text": "Hello from smoke test."})
        require(
            speech.status_code == 200 and speech.headers["content-type"].startswith("audio/mpeg"),
            "Mock speech generation failed.",
        )
        connection_info = client.get("/api/connections")
        require(
            connection_info.status_code == 200
            and all(set(item) == {"provider", "status", "masked"} for item in connection_info.json()),
            "Connection status exposed an unexpected shape.",
        )
        require(client.get("/api/models").status_code == 200, "Could not load model choices.")
        digest = post(client, "/api/digests", json={"period": "day"})
        require(digest.status_code == 200, "Could not generate a digest.")
        require(
            client.get(f"/api/digests/{digest.json()['id']}/export?format=md").status_code == 200,
            "Could not export a Markdown digest.",
        )
        require(client.get("/api/sessions").status_code == 200, "Authenticated API access failed.")
        print("Smoke test passed: auth, chat/memory recall, persistence, settings, reports, digests, export/import.")


if __name__ == "__main__":
    main()
