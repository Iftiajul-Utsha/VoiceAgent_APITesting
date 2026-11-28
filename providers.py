import asyncio
import json
import os
import time
from typing import AsyncIterator
from urllib.parse import quote

import httpx
from websockets.asyncio.client import connect
from websockets.exceptions import InvalidStatus, WebSocketException

NVIDIA_MODEL = "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning"
MODEL_OPTIONS = [NVIDIA_MODEL]
ELEVENLABS_DEFAULT_VOICE = "pNInz6obpgDQGcFmaJgB"
MOCK_AUDIO = b"ID3\x04\x00\x00\x00\x00\x00\x0fSerDunkin mock audio"


class ProviderError(Exception):
    def __init__(self, code: str, message: str, http_status: int | None = None):
        super().__init__(message)
        self.code = code
        self.http_status = http_status


def mock_mode() -> bool:
    return os.getenv("MOCK_PROVIDERS", "").strip() == "1"


def _failure(status: int | None, message: str) -> ProviderError:
    if status in (401, 403):
        return ProviderError("invalid_key", "The provider key is invalid or lacks permission.", status)
    if status == 429:
        return ProviderError("rate_limited", "The provider rate limit was reached. Try again shortly.", status)
    if status == 402:
        return ProviderError("billing", "The provider account has no available credits.", status)
    return ProviderError("provider_error", message or "The provider request failed.", status)


def mock_reply(messages: list[dict[str, str]]) -> str:
    prompt = messages[-1]["content"] if messages else ""
    memory_text = "\n".join(
        message["content"] for message in messages if "Facts about the user." in message["content"]
    )
    if "favorite color" in prompt.lower() and "favorite color is teal" in memory_text.lower():
        return "Your favorite color is teal."
    return f"Mock reply: {prompt[:300]}"


async def stream_brain(
    messages: list[dict[str, str]], thinking: bool
) -> AsyncIterator[dict[str, str]]:
    if mock_mode():
        reply = mock_reply(messages)
        for start in range(0, len(reply), 12):
            await asyncio.sleep(0.015)
            yield {"event": "token", "text": reply[start : start + 12]}
        return

    api_key = os.getenv("NVIDIA_API_KEY", "").strip()
    if not api_key:
        raise ProviderError("missing_key", "NVIDIA_API_KEY is not configured.")
    headers = {"Authorization": f"Bearer {api_key}"}
    payload = {
        "model": NVIDIA_MODEL,
        "messages": messages,
        "stream": True,
        "temperature": 0.6,
        "top_p": 0.95,
        "chat_template_kwargs": {"enable_thinking": thinking},
    }
    first_chunk = True
    try:
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(90, connect=10)
        ) as client:
            async with client.stream(
                "POST",
                "https://integrate.api.nvidia.com/v1/chat/completions",
                headers=headers,
                json=payload,
            ) as response:
                if not 200 <= response.status_code < 300:
                    body = (await response.aread()).decode("utf-8", errors="replace")
                    try:
                        body = str(json.loads(body).get("error", {}).get("message", body))
                    except (json.JSONDecodeError, AttributeError):
                        pass
                    body = body.replace(api_key, "[redacted]")
                    raise _failure(response.status_code, body[:500])
                async for line in response.aiter_lines():
                    if not line.startswith("data:"):
                        continue
                    data = line[5:].strip()
                    if data == "[DONE]":
                        break
                    try:
                        chunk = json.loads(data)
                        delta = chunk["choices"][0]["delta"]
                    except (json.JSONDecodeError, KeyError, IndexError, TypeError):
                        continue
                    if first_chunk:
                        first_chunk = False
                        yield {"event": "first"}
                    reasoning = delta.get("reasoning_content")
                    content = delta.get("content")
                    if reasoning:
                        yield {"event": "reasoning", "text": str(reasoning)}
                    if content:
                        yield {"event": "token", "text": str(content)}
    except ProviderError:
        raise
    except httpx.TimeoutException as exc:
        raise ProviderError("timeout", "The provider took too long to respond.") from exc
    except httpx.RequestError as exc:
        raise ProviderError("connection_error", "Could not connect to the provider.") from exc
    except Exception as exc:
        raise ProviderError("provider_error", "The provider stream ended unexpectedly.") from exc


async def complete_brain(messages: list[dict[str, str]]) -> str:
    if mock_mode():
        if messages and "JSON list" in messages[0]["content"]:
            return "[]"
        return "Mock summary of the supplied conversation."
    api_key = os.getenv("NVIDIA_API_KEY", "").strip()
    if not api_key:
        raise ProviderError("missing_key", "NVIDIA_API_KEY is not configured.")
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(90, connect=10)) as client:
            response = await client.post(
                "https://integrate.api.nvidia.com/v1/chat/completions",
                headers={"Authorization": f"Bearer {api_key}"},
                json={
                    "model": NVIDIA_MODEL,
                    "messages": messages,
                    "stream": False,
                    "temperature": 0.6,
                    "top_p": 0.95,
                    "chat_template_kwargs": {"enable_thinking": False},
                },
            )
        if not response.is_success:
            body = response.text.replace(api_key, "[redacted]")[:500]
            raise _failure(response.status_code, body)
        payload = response.json()
        return str(payload["choices"][0]["message"].get("content") or "")
    except ProviderError:
        raise
    except httpx.TimeoutException as exc:
        raise ProviderError("timeout", "The provider took too long to respond.") from exc
    except httpx.RequestError as exc:
        raise ProviderError("connection_error", "Could not connect to the provider.") from exc
    except (ValueError, KeyError, IndexError, TypeError) as exc:
        raise ProviderError("provider_error", "The provider returned an invalid response.") from exc


def _health_result(
    provider: str,
    ok: bool,
    total_ms: float,
    status: int | None = None,
    first_ms: float | None = None,
    error: str = "",
) -> dict:
    return {
        "provider": provider,
        "ok": ok,
        "status": status,
        "first_ms": first_ms,
        "total_ms": total_ms,
        "error": error,
    }


async def check_provider(provider: str, text: str, voice_id: str) -> dict:
    voice_id = voice_id.strip() or ELEVENLABS_DEFAULT_VOICE
    if mock_mode():
        return _health_result(provider, True, 28.0, 200, 8.0)
    if provider == "gemini":
        return await _check_gemini(text)
    if provider == "elevenlabs":
        return await _check_elevenlabs(text, voice_id)
    if provider == "nvidia":
        return await _check_nvidia()
    raise ValueError(f"Unknown provider: {provider}")


async def _check_gemini(text: str) -> dict:
    api_key = os.getenv("GOOGLE_API_KEY", "").strip()
    if not api_key:
        return _health_result("gemini", False, 0, error="GOOGLE_API_KEY is not configured.")
    started = time.perf_counter()
    url = (
        "wss://generativelanguage.googleapis.com/ws/"
        "google.ai.generativelanguage.v1alpha.GenerativeService."
        f"BidiGenerateContent?key={quote(api_key, safe='')}"
    )
    first = None
    try:
        async with asyncio.timeout(20):
            async with connect(url, open_timeout=10, close_timeout=2) as websocket:
                await websocket.send(
                    json.dumps(
                        {
                            "setup": {
                                "model": "models/gemini-3.8-live",
                                "generationConfig": {"responseModalities": ["AUDIO"]},
                            }
                        }
                    )
                )
                while True:
                    message = json.loads(await websocket.recv())
                    if "setupComplete" in message:
                        break
                    if "error" in message:
                        code = message["error"].get("code") if isinstance(message["error"], dict) else None
                        raise _failure(code, "Gemini rejected the connection.")
                await websocket.send(json.dumps({"realtimeInput": {"text": text}}))
                async with asyncio.timeout(15):
                    while True:
                        message = json.loads(await websocket.recv())
                        if message.get("serverContent", {}).get("modelTurn", {}).get("parts"):
                            first = (time.perf_counter() - started) * 1000
                        if message.get("serverContent", {}).get("turnComplete"):
                            break
        total = (time.perf_counter() - started) * 1000
        return _health_result("gemini", first is not None, total, 101, first,
                              "" if first is not None else "Gemini returned no response.")
    except ProviderError as exc:
        return _health_result("gemini", False, (time.perf_counter() - started) * 1000,
                              exc.http_status, first, str(exc))
    except TimeoutError:
        return _health_result("gemini", False, (time.perf_counter() - started) * 1000,
                              error="Gemini timed out.")
    except InvalidStatus as exc:
        status = getattr(exc.response, "status_code", None)
        error = str(_failure(status, "Gemini rejected the connection."))
        return _health_result("gemini", False, (time.perf_counter() - started) * 1000,
                              status, first, error)
    except WebSocketException:
        return _health_result("gemini", False, (time.perf_counter() - started) * 1000,
                              error="Gemini health check could not establish a WebSocket.")
    except (OSError, ValueError, json.JSONDecodeError):
        return _health_result("gemini", False, (time.perf_counter() - started) * 1000,
                              error="Could not connect to Gemini.")


async def _check_elevenlabs(text: str, voice_id: str) -> dict:
    api_key = os.getenv("ELEVENLABS_API_KEY", "").strip()
    if not api_key:
        return _health_result("elevenlabs", False, 0, error="ELEVENLABS_API_KEY is not configured.")
    started = time.perf_counter()
    try:
        async with httpx.AsyncClient(timeout=30) as client:
            response = await client.post(
                f"https://api.elevenlabs.io/v1/text-to-speech/{quote(voice_id, safe='')}",
                headers={"xi-api-key": api_key},
                json={"text": text, "model_id": "eleven_flash_v2_5"},
            )
        total = (time.perf_counter() - started) * 1000
        if not response.is_success:
            raise _failure(response.status_code, "ElevenLabs health check failed.")
        return _health_result("elevenlabs", bool(response.content), total, response.status_code, total)
    except ProviderError as exc:
        return _health_result("elevenlabs", False, (time.perf_counter() - started) * 1000,
                              exc.http_status, error=str(exc))
    except httpx.TimeoutException:
        return _health_result("elevenlabs", False, (time.perf_counter() - started) * 1000,
                              error="ElevenLabs timed out.")
    except httpx.RequestError:
        return _health_result("elevenlabs", False, (time.perf_counter() - started) * 1000,
                              error="Could not connect to ElevenLabs.")


async def _check_nvidia() -> dict:
    api_key = os.getenv("NVIDIA_API_KEY", "").strip()
    if not api_key:
        return _health_result("nvidia", False, 0, error="NVIDIA_API_KEY is not configured.")
    started = time.perf_counter()
    try:
        async with httpx.AsyncClient(timeout=60) as client:
            response = await client.post(
                "https://integrate.api.nvidia.com/v1/chat/completions",
                headers={"Authorization": f"Bearer {api_key}"},
                json={
                    "model": NVIDIA_MODEL,
                    "messages": [{"role": "user", "content": "Reply with exactly: pong"}],
                    "max_tokens": 16,
                    "temperature": 0.6,
                    "top_p": 0.95,
                    "chat_template_kwargs": {"enable_thinking": False},
                },
            )
        total = (time.perf_counter() - started) * 1000
        if not response.is_success:
            raise _failure(response.status_code, "NVIDIA health check failed.")
        return _health_result("nvidia", True, total, response.status_code, total)
    except ProviderError as exc:
        return _health_result("nvidia", False, (time.perf_counter() - started) * 1000,
                              exc.http_status, error=str(exc))
    except httpx.TimeoutException:
        return _health_result("nvidia", False, (time.perf_counter() - started) * 1000,
                              error="NVIDIA timed out.")
    except httpx.RequestError:
        return _health_result("nvidia", False, (time.perf_counter() - started) * 1000,
                              error="Could not connect to NVIDIA.")


async def speak(text: str, voice_id: str) -> bytes:
    if mock_mode():
        return MOCK_AUDIO
    api_key = os.getenv("ELEVENLABS_API_KEY", "").strip()
    if not api_key:
        raise ProviderError("missing_key", "ELEVENLABS_API_KEY is not configured.")
    voice_id = voice_id.strip() or ELEVENLABS_DEFAULT_VOICE
    try:
        async with httpx.AsyncClient(timeout=30) as client:
            response = await client.post(
                f"https://api.elevenlabs.io/v1/text-to-speech/{quote(voice_id, safe='')}/stream?output_format=mp3_44100_128",
                headers={"xi-api-key": api_key},
                json={"text": text, "model_id": "eleven_flash_v2_5"},
            )
        if not response.is_success:
            raise _failure(response.status_code, "ElevenLabs speech generation failed.")
        return response.content
    except ProviderError:
        raise
    except httpx.TimeoutException as exc:
        raise ProviderError("timeout", "ElevenLabs took too long to respond.") from exc
    except httpx.RequestError as exc:
        raise ProviderError("connection_error", "Could not connect to ElevenLabs.") from exc
