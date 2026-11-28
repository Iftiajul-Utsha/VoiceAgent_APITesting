import asyncio
import json
import os
import re
import sqlite3
import socket
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")

import auth
import db
import providers
import prompts
import reports
import safety


@asynccontextmanager
async def lifespan(_app: FastAPI):
    db.init_db()
    auth.initialize_password()
    yield


app = FastAPI(title="SerDunkin", lifespan=lifespan)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])

if (BASE_DIR / "frontend" / "dist" / "assets").is_dir():
    app.mount(
        "/assets",
        StaticFiles(directory=BASE_DIR / "frontend" / "dist" / "assets"),
        name="assets",
    )


class LoginRequest(BaseModel):
    password: str


class PasswordRequest(BaseModel):
    current: str
    new: str


class SessionRequest(BaseModel):
    title: str | None = None


class ChatRequest(BaseModel):
    session_id: str | None = None
    message: str = Field(min_length=1, max_length=20000)
    memory_enabled: bool = True
    thinking: bool | None = None


class SpeakRequest(BaseModel):
    text: str = Field(min_length=1, max_length=5000)


class MemoryCreate(BaseModel):
    text: str = Field(min_length=1, max_length=2000)
    category: str = "other"
    pinned: bool = False


class DigestRequest(BaseModel):
    period: str


def _now() -> str:
    return reports.utc_now()


def _row_dict(row) -> dict:
    return dict(row) if row is not None else {}


def _require_category(category: str) -> None:
    if not isinstance(category, str) or category not in {"profile", "preferences", "projects", "other"}:
        raise HTTPException(422, "Category must be profile, preferences, projects, or other.")


def _session_exists(session_id: str) -> bool:
    with db.connection() as conn:
        return conn.execute("SELECT 1 FROM sessions WHERE id = ?", (session_id,)).fetchone() is not None


def _insert_memory(
    text: str,
    category: str = "other",
    pinned: bool = False,
    source: str = "manual",
    status: str = "active",
) -> str:
    if safety.looks_like_secret(text):
        raise HTTPException(422, "This memory appears to contain a secret or sensitive number.")
    _require_category(category)
    if status not in {"active", "pending"} or source not in {"manual", "auto"}:
        raise HTTPException(422, "Invalid memory status or source.")
    memory_id = str(uuid.uuid4())
    now = _now()
    with db.connection() as conn:
        duplicate = conn.execute(
            "SELECT id FROM memories WHERE lower(trim(text)) = lower(trim(?))",
            (text,),
        ).fetchone()
        if duplicate:
            return duplicate["id"]
        conn.execute(
            "INSERT INTO memories(id, text, category, pinned, source, status, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (memory_id, text.strip(), category, int(pinned), source, status, now, now),
        )
    return memory_id


def _save_message(
    session_id: str,
    role: str,
    content: str,
    first_token_ms: float | None = None,
    total_ms: float | None = None,
    truncated: bool = False,
    source: str = "text",
) -> str:
    message_id = str(uuid.uuid4())
    with db.connection() as conn:
        conn.execute(
            "INSERT INTO messages(id, session_id, role, content, source, first_token_ms, total_ms, "
            "truncated, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                message_id,
                session_id,
                role,
                content,
                source,
                first_token_ms,
                total_ms,
                int(truncated),
                _now(),
            ),
        )
        conn.execute("UPDATE sessions SET updated_at = ? WHERE id = ?", (_now(), session_id))
    return message_id


def _create_session(title: str = "New chat") -> dict:
    session_id = str(uuid.uuid4())
    now = _now()
    with db.connection() as conn:
        conn.execute(
            "INSERT INTO sessions(id, title, created_at, updated_at) VALUES (?, ?, ?, ?)",
            (session_id, title[:80], now, now),
        )
        row = conn.execute("SELECT * FROM sessions WHERE id = ?", (session_id,)).fetchone()
    return _row_dict(row)


def _sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


def _setting_bool(key: str) -> bool:
    return db.get_setting(key).lower() in {"true", "1", "yes"}


async def _collect_brain(messages: list[dict[str, str]]) -> tuple[str, float | None, float]:
    started = asyncio.get_running_loop().time()
    content = await providers.complete_brain(messages)
    elapsed = (asyncio.get_running_loop().time() - started) * 1000
    return content, elapsed, elapsed


async def _background_agent_tasks(session_id: str) -> None:
    with db.connection() as conn:
        rows = conn.execute(
            "SELECT role, content FROM messages WHERE session_id = ? ORDER BY created_at",
            (session_id,),
        ).fetchall()
        session = conn.execute("SELECT summary FROM sessions WHERE id = ?", (session_id,)).fetchone()
    messages = [dict(row) for row in rows]
    if _setting_bool("auto_summarize") and len(messages) > 30:
        older = messages[:-12]
        prompt = [
            {
                "role": "system",
                "content": (
                    "Update the concise factual rolling summary of this conversation. "
                    f"Previous summary:\n{session['summary']}"
                ),
            },
            {"role": "user", "content": json.dumps(older, ensure_ascii=False)},
        ]
        started = asyncio.get_running_loop().time()
        try:
            summary, first_ms, total_ms = await _collect_brain(prompt)
            reports.log_usage("nvidia", "summary", True, first_ms=first_ms, total_ms=total_ms,
                              session_id=session_id)
            with db.connection() as conn:
                conn.execute("UPDATE sessions SET summary = ?, updated_at = ? WHERE id = ?",
                             (summary, _now(), session_id))
        except providers.ProviderError:
            total_ms = (asyncio.get_running_loop().time() - started) * 1000
            reports.log_usage("nvidia", "summary", False, total_ms=total_ms, session_id=session_id)
    if _setting_bool("auto_suggest_memories") and messages:
        prompt = [
            {"role": "system", "content": "Extract durable facts about the user as a JSON list of strings. Return [] if none."},
            {"role": "user", "content": json.dumps(messages[-12:], ensure_ascii=False)},
        ]
        started = asyncio.get_running_loop().time()
        try:
            answer, first_ms, total_ms = await _collect_brain(prompt)
            reports.log_usage("nvidia", "extract", True, first_ms=first_ms, total_ms=total_ms,
                              session_id=session_id)
            facts = json.loads(answer)
            if isinstance(facts, list):
                for fact in facts[:10]:
                    if isinstance(fact, str) and fact.strip() and not safety.looks_like_secret(fact):
                        _insert_memory(fact.strip()[:2000], source="auto", status="pending")
        except (providers.ProviderError, json.JSONDecodeError, HTTPException):
            total_ms = (asyncio.get_running_loop().time() - started) * 1000
            reports.log_usage("nvidia", "extract", False, total_ms=total_ms, session_id=session_id)


@app.middleware("http")
async def secure_api(request: Request, call_next):
    path = request.url.path
    if path.startswith("/api"):
        if request.method != "GET":
            origin = request.headers.get("origin")
            valid = False
            if origin:
                parsed = urlsplit(origin)
                try:
                    port = parsed.port
                except ValueError:
                    port = None
                valid = (
                    parsed.scheme == "http"
                    and parsed.hostname in {"127.0.0.1", "localhost"}
                    and port == request.url.port
                )
            if not valid:
                return JSONResponse({"detail": "Untrusted or missing Origin."}, status_code=403)
        if path not in {"/api/auth/login", "/api/auth/status"}:
            token = request.cookies.get(auth.COOKIE_NAME)
            if not auth.authenticated(token):
                return JSONResponse({"detail": "Authentication required."}, status_code=401)
    return await call_next(request)


@app.get("/")
async def index() -> Response:
    built_index = BASE_DIR / "frontend" / "dist" / "index.html"
    if not built_index.is_file():
        raise HTTPException(503, "Frontend is not built. Run npm run build in frontend/.")
    return FileResponse(built_index)


@app.get("/api/auth/status")
async def auth_status(request: Request) -> dict:
    return {"authenticated": auth.authenticated(request.cookies.get(auth.COOKIE_NAME))}


@app.post("/api/auth/login")
async def login(payload: LoginRequest, request: Request, response: Response) -> dict:
    client_id = request.client.host if request.client else "unknown"
    delay = auth.login_delay(client_id)
    if delay:
        raise HTTPException(
            429,
            f"Too many failed attempts. Try again in {delay} seconds.",
            headers={"Retry-After": str(delay)},
        )
    if not auth.verify_password(payload.password, db.get_setting("password_hash")):
        auth.record_failed_login(client_id)
        raise HTTPException(401, "Incorrect password.")
    token = auth.successful_login(client_id)
    response.set_cookie(
        auth.COOKIE_NAME,
        token,
        httponly=True,
        samesite="strict",
        secure=False,
        path="/",
    )
    return {"ok": True}


@app.post("/api/auth/logout")
async def auth_logout(request: Request, response: Response) -> dict:
    auth.logout(request.cookies.get(auth.COOKIE_NAME))
    response.delete_cookie(auth.COOKIE_NAME, path="/", httponly=True, samesite="strict")
    return {"ok": True}


@app.post("/api/auth/change-password")
async def change_password(payload: PasswordRequest, request: Request) -> dict:
    if len(payload.new) < 8:
        raise HTTPException(422, "New password must be at least 8 characters.")
    current_hash = db.get_setting("password_hash")
    if not auth.verify_password(payload.current, current_hash):
        raise HTTPException(401, "Current password is incorrect.")
    db.set_setting("password_hash", auth.hash_password(payload.new))
    auth.clear_sessions()
    return {"ok": True}


@app.get("/api/sessions")
async def list_sessions() -> list[dict]:
    with db.connection() as conn:
        rows = conn.execute(
            "SELECT s.*, COUNT(m.id) AS message_count FROM sessions s "
            "LEFT JOIN messages m ON m.session_id = s.id "
            "GROUP BY s.id ORDER BY s.updated_at DESC"
        ).fetchall()
    return [dict(row) for row in rows]


@app.post("/api/sessions")
async def create_session(payload: SessionRequest) -> dict:
    return _create_session(payload.title or "New chat")


@app.patch("/api/sessions/{session_id}")
async def rename_session(session_id: str, payload: SessionRequest) -> dict:
    if not _session_exists(session_id):
        raise HTTPException(404, "Chat session not found.")
    title = (payload.title or "").strip()
    if not title:
        raise HTTPException(422, "A session title is required.")
    with db.connection() as conn:
        conn.execute("UPDATE sessions SET title = ?, updated_at = ? WHERE id = ?",
                     (title[:80], _now(), session_id))
        row = conn.execute("SELECT * FROM sessions WHERE id = ?", (session_id,)).fetchone()
    return _row_dict(row)


@app.delete("/api/sessions/{session_id}")
async def delete_session(session_id: str) -> dict:
    with db.connection() as conn:
        cursor = conn.execute("DELETE FROM sessions WHERE id = ?", (session_id,))
        if not cursor.rowcount:
            raise HTTPException(404, "Chat session not found.")
    return {"ok": True}


@app.get("/api/sessions/{session_id}/messages")
async def session_messages(session_id: str) -> list[dict]:
    if not _session_exists(session_id):
        raise HTTPException(404, "Chat session not found.")
    with db.connection() as conn:
        rows = conn.execute(
            "SELECT * FROM messages WHERE session_id = ? ORDER BY created_at, rowid",
            (session_id,),
        ).fetchall()
    return [dict(row) for row in rows]


@app.post("/api/chat")
async def chat(payload: ChatRequest) -> StreamingResponse:
    message = payload.message.strip()
    if not message:
        raise HTTPException(422, "Message cannot be empty.")
    if payload.session_id:
        with db.connection() as conn:
            session = conn.execute("SELECT * FROM sessions WHERE id = ?", (payload.session_id,)).fetchone()
        if not session:
            raise HTTPException(404, "Chat session not found.")
        session = _row_dict(session)
    else:
        session = _create_session(message[:60] or "New chat")
    session_id = session["id"]
    _save_message(session_id, "user", message)

    if message.startswith("/remember "):
        memory_text = message[len("/remember ") :].strip()
        if not memory_text:
            raise HTTPException(422, "Add text after /remember.")
        memory_id = _insert_memory(memory_text)
        response_text = "I’ll remember that."

        async def remember_events():
            started = asyncio.get_running_loop().time()
            yield _sse("session", {"id": session_id, "title": session["title"]})
            yield _sse("token", {"text": response_text})
            total = (asyncio.get_running_loop().time() - started) * 1000
            message_id = _save_message(session_id, "assistant", response_text, 0, total)
            yield _sse("done", {"message_id": message_id, "first_token_ms": 0, "total_ms": total,
                                "memory_id": memory_id})

        return StreamingResponse(remember_events(), media_type="text/event-stream")

    with db.connection() as conn:
        session = conn.execute("SELECT * FROM sessions WHERE id = ?", (session_id,)).fetchone()
        history = conn.execute(
            "SELECT role, content FROM messages WHERE session_id = ? ORDER BY created_at, rowid LIMIT -1 OFFSET MAX(0, (SELECT COUNT(*) FROM messages WHERE session_id = ?) - 12)",
            (session_id, session_id),
        ).fetchall()
    context = prompts.assemble_messages(
        db.get_setting("persona"),
        payload.memory_enabled,
        message,
        session["summary"],
        [dict(row) for row in history],
    )
    thinking = payload.thinking if payload.thinking is not None else _setting_bool("thinking_default")

    async def stream_events():
        started = asyncio.get_running_loop().time()
        first_token_ms = None
        answer = []
        ok = False
        http_status = None
        yield _sse("session", {"id": session_id, "title": session["title"]})
        try:
            async for chunk in providers.stream_brain(context, thinking):
                if chunk["event"] == "first":
                    continue
                if chunk["event"] == "reasoning":
                    yield _sse("reasoning", {"text": chunk["text"]})
                elif chunk["event"] == "token":
                    if first_token_ms is None:
                        first_token_ms = (asyncio.get_running_loop().time() - started) * 1000
                    answer.append(chunk["text"])
                    yield _sse("token", {"text": chunk["text"]})
            ok = True
            http_status = 200
        except providers.ProviderError as exc:
            http_status = exc.http_status
            yield _sse("error", {"code": exc.code, "message": str(exc)})
        except asyncio.CancelledError:
            total = (asyncio.get_running_loop().time() - started) * 1000
            text = "".join(answer)
            if text:
                _save_message(session_id, "assistant", text, first_token_ms, total, True)
            reports.log_usage("nvidia", "chat", False, http_status, first_token_ms, total,
                              session_id=session_id)
            raise
        except Exception:
            http_status = 500
            yield _sse("error", {"code": "internal_error", "message": "The chat request failed unexpectedly."})
        total = (asyncio.get_running_loop().time() - started) * 1000
        text = "".join(answer)
        message_id = None
        if text:
            message_id = _save_message(session_id, "assistant", text, first_token_ms, total, not ok)
        reports.log_usage("nvidia", "chat", ok, http_status, first_token_ms, total,
                          session_id=session_id)
        yield _sse("done", {
            "message_id": message_id,
            "first_token_ms": first_token_ms,
            "total_ms": total,
        })
        if ok:
            asyncio.create_task(_background_agent_tasks(session_id))

    return StreamingResponse(stream_events(), media_type="text/event-stream")


@app.post("/api/speak")
async def speak(payload: SpeakRequest) -> Response:
    started = asyncio.get_running_loop().time()
    voice = db.get_setting("elevenlabs_voice_id", providers.ELEVENLABS_DEFAULT_VOICE)
    try:
        audio = await providers.speak(payload.text, voice)
        elapsed = (asyncio.get_running_loop().time() - started) * 1000
        reports.log_usage("elevenlabs", "speak", True, 200, elapsed, elapsed,
                          units=len(payload.text), unit_type="chars")
        return Response(audio, media_type="audio/mpeg")
    except providers.ProviderError as exc:
        elapsed = (asyncio.get_running_loop().time() - started) * 1000
        reports.log_usage("elevenlabs", "speak", False, exc.http_status, total_ms=elapsed,
                          units=len(payload.text), unit_type="chars")
        raise HTTPException(502, str(exc)) from exc


@app.get("/api/memories")
async def list_memories(q: str = "", category: str | None = None) -> list[dict]:
    if category:
        _require_category(category)
    with db.connection() as conn:
        if q:
            candidates = prompts.search_memories(q, category, limit=100)
            terms = [term for term in re.findall(r"[\w'-]+", q) if term]
            where = " OR ".join("text LIKE ?" for _ in terms)
            rows = (
                conn.execute(
                    "SELECT * FROM memories WHERE ("
                    + where
                    + ") "
                    + ("AND category = ? " if category else "")
                    + "ORDER BY status, pinned DESC, updated_at DESC",
                    tuple([*(f"%{term}%" for term in terms), *([category] if category else [])]),
                ).fetchall()
                if terms
                else []
            )
            by_id = {row["id"]: dict(row) for row in candidates}
            by_id.update({row["id"]: dict(row) for row in rows})
            return list(by_id.values())
        sql = "SELECT * FROM memories"
        params: list[str] = []
        if category:
            sql += " WHERE category = ?"
            params.append(category)
        sql += " ORDER BY status, pinned DESC, updated_at DESC"
        rows = conn.execute(sql, params).fetchall()
    return [dict(row) for row in rows]


@app.post("/api/memories")
async def create_memory(payload: MemoryCreate) -> dict:
    memory_id = _insert_memory(payload.text.strip(), payload.category, payload.pinned)
    with db.connection() as conn:
        row = conn.execute("SELECT * FROM memories WHERE id = ?", (memory_id,)).fetchone()
    return _row_dict(row)


@app.patch("/api/memories/{memory_id}")
async def update_memory(memory_id: str, payload: dict) -> dict:
    allowed = {"text", "category", "pinned"}
    if set(payload) - allowed:
        raise HTTPException(422, "Only text, category, and pinned can be updated.")
    with db.connection() as conn:
        row = conn.execute("SELECT * FROM memories WHERE id = ?", (memory_id,)).fetchone()
        if not row:
            raise HTTPException(404, "Memory not found.")
        current = dict(row)
        text = payload.get("text", current["text"])
        category = payload.get("category", current["category"])
        pinned = payload.get("pinned", bool(current["pinned"]))
        if not isinstance(text, str) or not text.strip() or len(text) > 2000:
            raise HTTPException(422, "Memory text must contain 1 to 2000 characters.")
        if safety.looks_like_secret(text):
            raise HTTPException(422, "This memory appears to contain a secret or sensitive number.")
        _require_category(category)
        if not isinstance(pinned, bool):
            raise HTTPException(422, "Pinned must be true or false.")
        conn.execute(
            "UPDATE memories SET text = ?, category = ?, pinned = ?, updated_at = ? WHERE id = ?",
            (text.strip(), category, int(pinned), _now(), memory_id),
        )
        updated = conn.execute("SELECT * FROM memories WHERE id = ?", (memory_id,)).fetchone()
    return _row_dict(updated)


@app.delete("/api/memories/{memory_id}")
async def delete_memory(memory_id: str) -> dict:
    with db.connection() as conn:
        cursor = conn.execute("DELETE FROM memories WHERE id = ?", (memory_id,))
    if not cursor.rowcount:
        raise HTTPException(404, "Memory not found.")
    return {"ok": True}


@app.post("/api/memories/{memory_id}/approve")
async def approve_memory(memory_id: str) -> dict:
    with db.connection() as conn:
        cursor = conn.execute(
            "UPDATE memories SET status = 'active', updated_at = ? WHERE id = ?",
            (_now(), memory_id),
        )
        if not cursor.rowcount:
            raise HTTPException(404, "Memory not found.")
        row = conn.execute("SELECT * FROM memories WHERE id = ?", (memory_id,)).fetchone()
    return _row_dict(row)


@app.post("/api/memories/{memory_id}/reject")
async def reject_memory(memory_id: str) -> dict:
    return await delete_memory(memory_id)


@app.get("/api/memories/export")
async def export_memories() -> dict:
    with db.connection() as conn:
        rows = conn.execute("SELECT * FROM memories ORDER BY created_at").fetchall()
    return {"memories": [dict(row) for row in rows]}


@app.post("/api/memories/import")
async def import_memories(request: Request) -> dict:
    raw = await request.body()
    if len(raw) > 5 * 1024 * 1024:
        raise HTTPException(413, "Import file must be 5 MB or smaller.")
    try:
        body = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise HTTPException(422, "Import must be valid JSON.") from exc
    items = body.get("memories") if isinstance(body, dict) else body
    if not isinstance(items, list):
        raise HTTPException(422, "Import must contain a memories list.")
    validated = []
    for item in items:
        if not isinstance(item, dict) or not isinstance(item.get("text"), str):
            raise HTTPException(422, "Each memory must contain text.")
        text = item["text"].strip()
        if not text or len(text) > 2000:
            raise HTTPException(422, "Memory text must contain 1 to 2000 characters.")
        if safety.looks_like_secret(text):
            raise HTTPException(422, "This memory appears to contain a secret or sensitive number.")
        category = item.get("category", "other")
        _require_category(category)
        status = item.get("status", "active")
        if status not in {"active", "pending"}:
            raise HTTPException(422, "Invalid memory status.")
        validated.append((text, category, bool(item.get("pinned", False)), status))
    imported = 0
    for text, category, pinned, status in validated:
        _insert_memory(
            text,
            category,
            pinned,
            "manual",
            status,
        )
        imported += 1
    return {"imported": imported}


@app.delete("/api/memories")
async def clear_memories(payload: dict) -> dict:
    if payload.get("confirm") != "DELETE":
        raise HTTPException(422, 'Confirmation must be "DELETE".')
    with db.connection() as conn:
        conn.execute("DELETE FROM memories")
    return {"ok": True}


SETTING_KEYS = set(db.DEFAULT_SETTINGS) - {"password_hash"}


@app.get("/api/settings")
async def get_settings() -> dict:
    with db.connection() as conn:
        rows = conn.execute("SELECT key, value FROM settings WHERE key != 'password_hash'").fetchall()
    values = {row["key"]: row["value"] for row in rows}
    for key in ("thinking_default", "auto_speak", "auto_suggest_memories", "auto_summarize", "reduce_effects"):
        values[key] = values.get(key, "false") == "true"
    values["auto_lock_minutes"] = int(values.get("auto_lock_minutes", "15"))
    values["elevenlabs_allowance_chars"] = int(values.get("elevenlabs_allowance_chars", "20000"))
    return values


@app.put("/api/settings")
async def update_settings(payload: dict) -> dict:
    invalid = set(payload) - SETTING_KEYS
    if invalid:
        raise HTTPException(422, f"Unsupported settings: {', '.join(sorted(invalid))}.")
    bool_keys = {"thinking_default", "auto_speak", "auto_suggest_memories", "auto_summarize", "reduce_effects"}
    for key, value in payload.items():
        if key in bool_keys:
            if not isinstance(value, bool):
                raise HTTPException(422, f"{key} must be a boolean.")
            encoded = "true" if value else "false"
        elif key in {"auto_lock_minutes", "elevenlabs_allowance_chars"}:
            try:
                number = int(value)
            except (TypeError, ValueError) as exc:
                raise HTTPException(422, f"{key} must be an integer.") from exc
            bounds = (0, 1440) if key == "auto_lock_minutes" else (0, 10_000_000)
            if not bounds[0] <= number <= bounds[1]:
                raise HTTPException(422, f"{key} is outside the supported range.")
            encoded = str(number)
        else:
            if not isinstance(value, str) or len(value) > (4000 if key == "persona" else 200):
                raise HTTPException(422, f"{key} must be a valid string.")
            encoded = value
        db.set_setting(key, encoded)
    return await get_settings()


@app.get("/api/connections")
async def connections() -> list[dict]:
    values = {
        "gemini": os.getenv("GOOGLE_API_KEY", ""),
        "elevenlabs": os.getenv("ELEVENLABS_API_KEY", ""),
        "nvidia": os.getenv("NVIDIA_API_KEY", ""),
    }
    return [
        {
            "provider": name,
            "status": "loaded" if value.strip() else "missing",
            "masked": f"****{value.strip()[-4:]}" if value.strip() else "",
        }
        for name, value in values.items()
    ]


@app.get("/api/models")
async def models() -> dict:
    return {"models": providers.MODEL_OPTIONS}


@app.get("/api/reports/usage")
async def usage_report(days: int = 30) -> dict:
    if not 1 <= days <= 365:
        raise HTTPException(422, "days must be between 1 and 365.")
    return {"days": days, "rows": reports.usage(days)}


@app.get("/api/reports/latency")
async def latency_report() -> dict:
    return reports.latency()


@app.post("/api/health/check")
async def health_check() -> dict:
    test_text = "SerDunkin health check."
    voice_id = db.get_setting("elevenlabs_voice_id", providers.ELEVENLABS_DEFAULT_VOICE)
    voice_id = voice_id.strip() or providers.ELEVENLABS_DEFAULT_VOICE
    results = []
    for provider in ("gemini", "elevenlabs", "nvidia"):
        result = await providers.check_provider(provider, test_text, voice_id)
        reports.log_usage(
            provider,
            "health",
            result["ok"],
            result["status"],
            result["first_ms"],
            result["total_ms"],
        )
        results.append(result)
    return {"results": results}


@app.post("/api/digests")
async def create_digest(payload: DigestRequest) -> dict:
    if payload.period not in {"day", "week"}:
        raise HTTPException(422, "period must be day or week.")
    now = datetime.now(timezone.utc)
    start = now - timedelta(days=1 if payload.period == "day" else 7)
    with db.connection() as conn:
        rows = conn.execute(
            "SELECT s.title, m.role, m.content, m.created_at FROM messages m "
            "JOIN sessions s ON s.id = m.session_id WHERE m.created_at >= ? "
            "ORDER BY m.created_at",
            (start.isoformat(),),
        ).fetchall()
    if not rows:
        raise HTTPException(422, "There are no messages in this digest period.")
    started = asyncio.get_running_loop().time()
    try:
        content, first_ms, total_ms = await _collect_brain(
            [
                {"role": "system", "content": "Summarize the following conversations into a concise, useful digest."},
                {"role": "user", "content": json.dumps([dict(row) for row in rows], ensure_ascii=False)},
            ]
        )
        reports.log_usage("nvidia", "summary", True, first_ms=first_ms, total_ms=total_ms)
    except providers.ProviderError as exc:
        total_ms = (asyncio.get_running_loop().time() - started) * 1000
        reports.log_usage("nvidia", "summary", False, exc.http_status, total_ms=total_ms)
        raise HTTPException(502, str(exc)) from exc
    digest_id = str(uuid.uuid4())
    with db.connection() as conn:
        conn.execute(
            "INSERT INTO digests(id, period, range_start, range_end, content, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (digest_id, payload.period, start.isoformat(), now.isoformat(), content, _now()),
        )
        row = conn.execute("SELECT * FROM digests WHERE id = ?", (digest_id,)).fetchone()
    return _row_dict(row)


@app.get("/api/digests")
async def list_digests() -> list[dict]:
    with db.connection() as conn:
        rows = conn.execute("SELECT * FROM digests ORDER BY created_at DESC").fetchall()
    return [dict(row) for row in rows]


@app.get("/api/digests/{digest_id}/export")
async def export_digest(digest_id: str, format: str = "md") -> Response:
    with db.connection() as conn:
        row = conn.execute("SELECT * FROM digests WHERE id = ?", (digest_id,)).fetchone()
    if not row:
        raise HTTPException(404, "Digest not found.")
    digest = dict(row)
    if format == "json":
        return JSONResponse(digest)
    if format != "md":
        raise HTTPException(422, "format must be md or json.")
    body = f"# {digest['period'].title()} digest\n\n{digest['content']}\n"
    return PlainTextResponse(body, media_type="text/markdown")


def _export_data() -> dict:
    tables = ("sessions", "messages", "memories", "usage_log", "digests")
    data = {}
    with db.connection() as conn:
        for table in tables:
            data[table] = [dict(row) for row in conn.execute(f"SELECT * FROM {table}").fetchall()]
        data["settings"] = [
            dict(row)
            for row in conn.execute("SELECT key, value FROM settings WHERE key != 'password_hash'").fetchall()
        ]
    return {"version": 1, **data}


@app.get("/api/export")
async def export_data() -> dict:
    return _export_data()


@app.post("/api/import")
async def import_data(request: Request) -> dict:
    raw = await request.body()
    if len(raw) > 5 * 1024 * 1024:
        raise HTTPException(413, "Import file must be 5 MB or smaller.")
    try:
        body = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise HTTPException(422, "Import must be valid JSON.") from exc
    required = {"sessions", "messages", "memories", "usage_log", "digests", "settings"}
    if not isinstance(body, dict) or not required.issubset(body):
        raise HTTPException(422, "Import file is missing required data sections.")
    if any(not isinstance(body[key], list) for key in required):
        raise HTTPException(422, "Each data section must be a list.")
    sessions = body["sessions"]
    messages = body["messages"]
    memories = body["memories"]
    for session in sessions:
        if (
            not isinstance(session, dict)
            or not all(k in session for k in ("id", "title", "created_at", "updated_at"))
            or not all(isinstance(session[k], str) for k in ("id", "title", "created_at", "updated_at"))
        ):
            raise HTTPException(422, "Invalid session record.")
    session_ids = {row["id"] for row in sessions}
    for message in messages:
        if (
            not isinstance(message, dict)
            or message.get("session_id") not in session_ids
            or not all(k in message for k in ("id", "role", "content", "created_at"))
            or not all(isinstance(message[k], str) for k in ("id", "session_id", "content", "created_at"))
            or not isinstance(message.get("role"), str)
            or message.get("role") not in {"user", "assistant"}
            or not isinstance(message.get("source", "text"), str)
            or message.get("source", "text") not in {"text", "voice"}
        ):
            raise HTTPException(422, "Invalid message record or session reference.")
    for memory in memories:
        if not isinstance(memory, dict) or not isinstance(memory.get("text"), str):
            raise HTTPException(422, "Invalid memory record.")
        if (
            not memory["text"].strip()
            or len(memory["text"]) > 2000
            or safety.looks_like_secret(memory["text"])
        ):
            raise HTTPException(422, "Import contains a memory that appears to include a secret.")
        _require_category(memory.get("category", "other"))
        if (
            not isinstance(memory.get("status", "active"), str)
            or not isinstance(memory.get("source", "manual"), str)
            or memory.get("status", "active") not in {"active", "pending"}
            or memory.get("source", "manual") not in {"manual", "auto"}
            or not isinstance(memory.get("pinned", False), (bool, int))
            or memory.get("pinned", False) not in (False, True, 0, 1)
        ):
            raise HTTPException(422, "Invalid memory status or source.")
    for row in body["usage_log"]:
        if (
            not isinstance(row, dict)
            or not all(k in row for k in ("id", "ts", "provider", "kind", "ok", "unit_type"))
            or not isinstance(row["unit_type"], str)
            or row["unit_type"] not in {"requests", "chars", "seconds"}
        ):
            raise HTTPException(422, "Invalid usage record.")
    for row in body["digests"]:
        if (
            not isinstance(row, dict)
            or not all(k in row for k in ("id", "period", "range_start", "range_end", "content", "created_at"))
            or not isinstance(row["period"], str)
            or row["period"] not in {"day", "week"}
        ):
            raise HTTPException(422, "Invalid digest record.")
    for setting in body["settings"]:
        if (
            not isinstance(setting, dict)
            or not isinstance(setting.get("key"), str)
            or not isinstance(setting.get("value"), str)
        ):
            raise HTTPException(422, "Invalid settings record.")
        key, value = setting["key"], setting["value"]
        if key not in SETTING_KEYS:
            continue
        if key in {"thinking_default", "auto_speak", "auto_suggest_memories", "auto_summarize", "reduce_effects"}:
            if value not in {"true", "false"}:
                raise HTTPException(422, f"Invalid imported setting: {key}.")
        elif key in {"auto_lock_minutes", "elevenlabs_allowance_chars"}:
            try:
                number = int(value)
            except ValueError as exc:
                raise HTTPException(422, f"Invalid imported setting: {key}.") from exc
            bounds = (0, 1440) if key == "auto_lock_minutes" else (0, 10_000_000)
            if not bounds[0] <= number <= bounds[1]:
                raise HTTPException(422, f"Imported setting out of range: {key}.")
        elif len(value) > (4000 if key == "persona" else 200):
            raise HTTPException(422, f"Imported setting is too long: {key}.")
    with db.connection() as conn:
        try:
            for session in sessions:
                conn.execute(
                    "INSERT OR REPLACE INTO sessions(id, title, summary, created_at, updated_at) VALUES (?, ?, ?, ?, ?)",
                    (session["id"], session["title"], session.get("summary", ""),
                     session["created_at"], session["updated_at"]),
                )
            for message in messages:
                conn.execute(
                    "INSERT OR REPLACE INTO messages(id, session_id, role, content, source, first_token_ms, "
                    "total_ms, truncated, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (message["id"], message["session_id"], message["role"], message["content"],
                     message.get("source", "text"), message.get("first_token_ms"),
                     message.get("total_ms"), int(message.get("truncated", 0)), message["created_at"]),
                )
            for memory in memories:
                now = _now()
                conn.execute(
                    "INSERT OR REPLACE INTO memories(id, text, category, pinned, source, status, created_at, updated_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (memory.get("id", str(uuid.uuid4())), memory["text"][:2000],
                     memory.get("category", "other"), int(bool(memory.get("pinned", False))),
                     memory.get("source", "manual"), memory.get("status", "active"),
                     memory.get("created_at", now), memory.get("updated_at", now)),
                )
            for row in body["usage_log"]:
                conn.execute(
                    "INSERT OR REPLACE INTO usage_log(id, ts, provider, kind, ok, http_status, first_ms, "
                    "total_ms, units, unit_type, session_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (row["id"], row["ts"], row["provider"], row["kind"], int(bool(row["ok"])),
                     row.get("http_status"), row.get("first_ms"), row.get("total_ms"),
                     row.get("units", 1), row["unit_type"], row.get("session_id")),
                )
            for row in body["digests"]:
                conn.execute(
                    "INSERT OR REPLACE INTO digests(id, period, range_start, range_end, content, created_at) "
                    "VALUES (?, ?, ?, ?, ?, ?)",
                    (row["id"], row["period"], row["range_start"], row["range_end"],
                     row["content"], row["created_at"]),
                )
            for setting in body["settings"]:
                if setting.get("key") in SETTING_KEYS:
                    conn.execute(
                       "INSERT INTO settings(key, value) VALUES (?, ?) "
                       "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                       (setting["key"], str(setting.get("value", ""))),
                    )
        except (KeyError, TypeError, ValueError, sqlite3.IntegrityError) as exc:
            raise HTTPException(422, "Import contains malformed records.") from exc
    return {"ok": True, "sessions": len(sessions), "messages": len(messages), "memories": len(memories)}


@app.delete("/api/data")
async def clear_data(payload: dict) -> dict:
    if payload.get("confirm") != "DELETE":
        raise HTTPException(422, 'Confirmation must be "DELETE".')
    with db.connection() as conn:
        conn.execute("DELETE FROM messages")
        conn.execute("DELETE FROM sessions")
        conn.execute("DELETE FROM memories")
        conn.execute("DELETE FROM usage_log")
        conn.execute("DELETE FROM digests")
    return {"ok": True}


def _bind_available_socket() -> tuple[socket.socket, int]:
    for port in range(3000, 3021):
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            sock.bind(("127.0.0.1", port))
            sock.listen(socket.SOMAXCONN)
            return sock, port
        except OSError:
            sock.close()
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))
    sock.listen(socket.SOMAXCONN)
    return sock, sock.getsockname()[1]


if __name__ == "__main__":
    import uvicorn

    db.init_db()
    auth.initialize_password()
    server_socket, port = _bind_available_socket()
    print(f"SerDunkin running at http://127.0.0.1:{port}", flush=True)
    if port != 3000:
        print(f"Port 3000 was busy, using {port}", flush=True)
    try:
        uvicorn.Server(uvicorn.Config(app, log_level="info")).run(sockets=[server_socket])
    finally:
        server_socket.close()
