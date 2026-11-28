import asyncio
import base64
import io
import json
import os
import re
import socket
import time
import wave
from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx
from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.responses import FileResponse
from pydantic import BaseModel
from websockets.asyncio.client import connect
from websockets.exceptions import InvalidStatus

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")

app = FastAPI(title="API Key Tester")
TEST_TEXT = (
    "Hey Boss, I just finished checking your schedule. You have a meeting at "
    "three, and then nothing until evening. Want me to set a reminder?"
)


class TestRequest(BaseModel):
    text: str = TEST_TEXT


def _key_status(variable: str) -> str:
    value = os.getenv(variable, "").strip()
    return f"loaded ****{value[-4:]}" if value else "missing"


@app.get("/")
async def index() -> FileResponse:
    return FileResponse(BASE_DIR / "static" / "index.html")


@app.get("/api/status")
async def status() -> dict[str, str]:
    return {
        "gemini": _key_status("GOOGLE_API_KEY"),
        "elevenlabs": _key_status("ELEVENLABS_API_KEY"),
        "nvidia": _key_status("NVIDIA_API_KEY"),
    }


def _rate_limit_headers(headers: Any) -> dict[str, str]:
    return {
        key: value
        for key, value in headers.items()
        if key.lower().startswith("x-ratelimit-") or key.lower() == "retry-after"
    }


def _provider_message(body: str) -> str:
    try:
        payload = json.loads(body)
        if isinstance(payload, dict):
            error = payload.get("error", payload)
            if isinstance(error, dict):
                message = error.get("message") or error.get("detail")
                if message:
                    return str(message)
    except (json.JSONDecodeError, TypeError):
        pass
    return body.strip()[:1000] or "Provider returned an empty error response."


def _failure_message(status_code: int | None, raw_message: str) -> str:
    if status_code in (401, 403):
        message = "Key is invalid or lacks permission."
    elif status_code == 402:
        message = "Plan or credits issue."
    elif status_code == 429:
        message = "Rate limited."
    elif status_code is None:
        return raw_message or "Provider request failed."
    else:
        message = f"Provider returned HTTP {status_code}."
    if raw_message:
        message += f" Provider message: {raw_message}"
    return message


def _result(
    *,
    ok: bool = False,
    http_status: int | None = None,
    first_byte_ms: float | None = None,
    total_ms: float | None = None,
    preview: str = "",
    error: str = "",
    rate_limit_headers: dict[str, str] | None = None,
    audio_base64: str = "",
    audio_mime: str = "",
) -> dict[str, Any]:
    return {
        "ok": ok,
        "httpStatus": http_status,
        "firstByteMs": first_byte_ms,
        "totalMs": total_ms,
        "preview": preview,
        "error": error,
        "rateLimitHeaders": rate_limit_headers or {},
        "audioBase64": audio_base64,
        "audioMime": audio_mime,
    }


def _elapsed_ms(start: float) -> float:
    return round((time.perf_counter() - start) * 1000, 1)


def _redact(message: str, secret: str) -> str:
    return message.replace(secret, "[redacted]") if secret else message


def _missing_key(variable: str) -> dict[str, Any]:
    return _result(error=f"Missing key: set {variable} in .env.")


def _pcm_to_wav(chunks: list[bytes], mime_type: str) -> bytes:
    match = re.search(r"(?:^|;)\s*rate=(\d+)", mime_type, re.IGNORECASE)
    sample_rate = int(match.group(1)) if match else 24000
    output = io.BytesIO()
    with wave.open(output, "wb") as wav_file:
        wav_file.setnchannels(1)
        wav_file.setsampwidth(2)
        wav_file.setframerate(sample_rate)
        wav_file.writeframes(b"".join(chunks))
    return output.getvalue()


@app.post("/api/test/gemini")
async def test_gemini(request: TestRequest) -> dict[str, Any]:
    api_key = os.getenv("GOOGLE_API_KEY", "").strip()
    if not api_key:
        return _missing_key("GOOGLE_API_KEY")

    start = time.perf_counter()
    first_byte_ms = None
    audio_chunks: list[bytes] = []
    mime_type = "audio/pcm;rate=24000"
    url = (
        "wss://generativelanguage.googleapis.com/ws/"
        "google.ai.generativelanguage.v1alpha.GenerativeService."
        f"BidiGenerateContent?key={quote(api_key, safe='')}"
    )
    try:
        async with asyncio.timeout(20):
            async with connect(url, open_timeout=10, close_timeout=2) as websocket:
                await websocket.send(
                    json.dumps(
                        {
                            "setup": {
                                "model": "models/gemini-3.8-live",
                                "generationConfig": {
                                    "responseModalities": ["AUDIO"]
                                },
                            }
                        }
                    )
                )
                while True:
                    message = json.loads(await websocket.recv())
                    if "setupComplete" in message:
                        break
                    if "error" in message:
                        provider_error = _provider_message(
                            json.dumps(message["error"])
                        )
                        return _result(
                            error=_failure_message(
                                message["error"].get("code")
                                if isinstance(message["error"], dict)
                                else None,
                                _redact(provider_error, api_key),
                            ),
                            total_ms=_elapsed_ms(start),
                        )

                await websocket.send(
                    json.dumps({"realtimeInput": {"text": request.text}})
                )
                text_start = time.perf_counter()
                turn_complete = False
                while not turn_complete:
                    message = json.loads(await websocket.recv())
                    if "error" in message:
                        provider_error = _provider_message(
                            json.dumps(message["error"])
                        )
                        return _result(
                            error=_failure_message(
                                message["error"].get("code")
                                if isinstance(message["error"], dict)
                                else None,
                                _redact(provider_error, api_key),
                            ),
                            first_byte_ms=first_byte_ms,
                            total_ms=_elapsed_ms(text_start),
                        )
                    server_content = message.get("serverContent", {})
                    for part in (
                        server_content.get("modelTurn", {}).get("parts", [])
                    ):
                        inline_data = part.get("inlineData")
                        if inline_data and inline_data.get("data"):
                            if first_byte_ms is None:
                                first_byte_ms = _elapsed_ms(text_start)
                            audio_chunks.append(
                                base64.b64decode(inline_data["data"])
                            )
                            mime_type = inline_data.get("mimeType", mime_type)
                    turn_complete = bool(server_content.get("turnComplete"))

        audio = _pcm_to_wav(audio_chunks, mime_type) if audio_chunks else b""
        return _result(
            ok=bool(audio),
            http_status=101,
            first_byte_ms=first_byte_ms,
            total_ms=_elapsed_ms(text_start),
            preview="Audio response received." if audio else "No audio returned.",
            error="" if audio else "Provider completed without returning audio.",
            audio_base64=base64.b64encode(audio).decode("ascii"),
            audio_mime="audio/wav" if audio else "",
        )
    except TimeoutError:
        return _result(
            first_byte_ms=first_byte_ms,
            total_ms=_elapsed_ms(start),
            error="No response in time (20-second timeout).",
        )
    except InvalidStatus as exc:
        status_code = getattr(exc.response, "status_code", None)
        headers = getattr(exc.response, "headers", {})
        raw_message = _redact(str(exc), api_key)
        return _result(
            http_status=status_code,
            total_ms=_elapsed_ms(start),
            error=_failure_message(status_code, raw_message),
            rate_limit_headers=_rate_limit_headers(headers),
        )
    except Exception as exc:
        return _result(
            first_byte_ms=first_byte_ms,
            total_ms=_elapsed_ms(start),
            error=_redact(str(exc), api_key) or "Provider request failed.",
        )


async def _http_test(
    *,
    url: str,
    headers: dict[str, str],
    body: dict[str, Any],
    timeout: float,
    secret: str,
    audio_mime: str = "",
) -> dict[str, Any]:
    start = time.perf_counter()
    first_byte_ms = None
    chunks: list[bytes] = []
    response_headers: dict[str, str] = {}
    status_code = None
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            async with client.stream(
                "POST", url, headers=headers, json=body, timeout=timeout
            ) as response:
                status_code = response.status_code
                response_headers = _rate_limit_headers(response.headers)
                async for chunk in response.aiter_bytes():
                    if chunk:
                        if first_byte_ms is None:
                            first_byte_ms = _elapsed_ms(start)
                        chunks.append(chunk)

        total_ms = _elapsed_ms(start)
        response_body = b"".join(chunks)
        if status_code is None or not 200 <= status_code < 300:
            raw_message = _redact(
                _provider_message(response_body.decode("utf-8", errors="replace")),
                secret,
            )
            return _result(
                http_status=status_code,
                first_byte_ms=first_byte_ms,
                total_ms=total_ms,
                error=_failure_message(status_code, raw_message),
                rate_limit_headers=response_headers,
            )
        return _result(
            ok=True,
            http_status=status_code,
            first_byte_ms=first_byte_ms,
            total_ms=total_ms,
            preview=(
                "Audio response received."
                if audio_mime
                else _nvidia_preview(response_body)
            ),
            rate_limit_headers=response_headers,
            audio_base64=base64.b64encode(response_body).decode("ascii")
            if audio_mime
            else "",
            audio_mime=audio_mime,
        )
    except httpx.TimeoutException:
        return _result(
            http_status=status_code,
            first_byte_ms=first_byte_ms,
            total_ms=_elapsed_ms(start),
            error=f"No response in time ({timeout:g}-second timeout).",
            rate_limit_headers=response_headers,
        )
    except Exception as exc:
        return _result(
            http_status=status_code,
            first_byte_ms=first_byte_ms,
            total_ms=_elapsed_ms(start),
            error=_redact(str(exc), secret) or "Provider request failed.",
            rate_limit_headers=response_headers,
        )


def _nvidia_preview(response_body: bytes) -> str:
    payload = json.loads(response_body)
    message = payload["choices"][0]["message"]
    return str(message.get("content") or message.get("reasoning_content") or "")


@app.post("/api/test/elevenlabs")
async def test_elevenlabs(request: TestRequest) -> dict[str, Any]:
    api_key = os.getenv("ELEVENLABS_API_KEY", "").strip()
    if not api_key:
        return _missing_key("ELEVENLABS_API_KEY")
    voice_id = os.getenv("ELEVENLABS_VOICE_ID", "pNInz6obpgDQGcFmaJgB").strip()
    if not voice_id:
        voice_id = "pNInz6obpgDQGcFmaJgB"
    return await _http_test(
        url=(
            f"https://api.elevenlabs.io/v1/text-to-speech/"
            f"{quote(voice_id, safe='')}/stream?output_format=mp3_44100_128"
        ),
        headers={"xi-api-key": api_key},
        body={"text": request.text, "model_id": "eleven_flash_v2_5"},
        timeout=30,
        secret=api_key,
        audio_mime="audio/mpeg",
    )


@app.post("/api/test/nvidia")
async def test_nvidia(request: TestRequest) -> dict[str, Any]:
    del request
    api_key = os.getenv("NVIDIA_API_KEY", "").strip()
    if not api_key:
        return _missing_key("NVIDIA_API_KEY")
    return await _http_test(
        url="https://integrate.api.nvidia.com/v1/chat/completions",
        headers={"Authorization": f"Bearer {api_key}"},
        body={
            "model": "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning",
            "messages": [
                {"role": "user", "content": "Reply with exactly: pong"}
            ],
            "max_tokens": 256,
            "temperature": 0.6,
            "top_p": 0.95,
            "chat_template_kwargs": {"enable_thinking": False},
        },
        timeout=60,
        secret=api_key,
    )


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

    server_socket, port = _bind_available_socket()
    print(f"API Key Tester running at http://127.0.0.1:{port}", flush=True)
    if port != 3000:
        print(f"Port 3000 was busy, using {port}", flush=True)
    try:
        uvicorn.Server(
            uvicorn.Config(app, log_level="info")
        ).run(sockets=[server_socket])
    finally:
        server_socket.close()
