"""Speech provider adapters.

Local providers are deliberately *not* speech providers: they fail closed.  A
deterministic fake exists for tests only and requires both an explicit provider
name and SUPERASPEN_TESTING.
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import io
import json
import math
import os
import struct
import wave
from dataclasses import dataclass
from typing import Any

import httpx

from ..config import settings


class ProviderError(Exception):
    def __init__(self, code: str, message: str = ""):
        super().__init__(message or code)
        self.code = code


@dataclass
class Transcript:
    text: str
    duration_ms: int
    provider: str
    model: str
    request_id: str = ""


@dataclass
class Audio:
    data: bytes
    mime: str
    duration_ms: int
    provider: str
    model: str
    request_id: str = ""


def fake_enabled(provider: str) -> bool:
    return bool(settings.testing) and provider == "fake"


def asr_enabled() -> bool:
    p = settings.asr_provider
    return fake_enabled(p) or (p == "dashscope" and bool(settings.dashscope_api_key))


def tts_enabled() -> bool:
    p = settings.tts_provider
    return fake_enabled(p) or (p == "dashscope" and bool(settings.dashscope_api_key))


def clone_enabled() -> bool:
    p = settings.voice_clone_provider
    return fake_enabled(p) or (p == "dashscope" and bool(settings.dashscope_api_key))


def _wav(sample_rate: int = 16000, seconds: float = 0.5, hz: int = 440) -> bytes:
    n = int(sample_rate * seconds)
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sample_rate)
        w.writeframes(b"".join(struct.pack("<h", int(9000 * math.sin(2 * math.pi * hz * i / sample_rate))) for i in range(n)))
    return out.getvalue()


async def transcribe(audio: bytes, sample_rate: int = 16000) -> Transcript:
    p = settings.asr_provider
    if not audio:
        raise ProviderError("empty_audio")
    if fake_enabled(p):
        await asyncio.sleep(0)
        # A controller may install a deterministic result for an E2E/integration run.
        text = getattr(settings, "_fake_asr_text", "") or "我们继续讨论下一步安排。"
        return Transcript(text, max(1, int(len(audio) / (sample_rate * 2) * 1000)), "fake", settings.asr_model, "fake-asr")
    if p != "dashscope" or not settings.dashscope_api_key:
        raise ProviderError("provider_unavailable")
    try:
        import websockets

        url = f"{settings.dashscope_ws_url}?model={settings.asr_model}"
        async with websockets.connect(url, additional_headers={"Authorization": f"Bearer {settings.dashscope_api_key}"}, open_timeout=settings.voice_provider_timeout) as ws:
            await ws.send(json.dumps({"type": "session.update", "session": {"modalities": ["text"], "input_audio_format": "pcm16", "sample_rate": sample_rate, "input_audio_transcription": {"model": settings.asr_model}}}))
            for i in range(0, len(audio), 3200):
                await ws.send(json.dumps({"type": "input_audio_buffer.append", "audio": base64.b64encode(audio[i:i + 3200]).decode()}))
            await ws.send(json.dumps({"type": "input_audio_buffer.commit"}))
            deadline = asyncio.get_running_loop().time() + settings.voice_provider_timeout
            final: list[str] = []
            while True:
                remaining = deadline - asyncio.get_running_loop().time()
                if remaining <= 0:
                    raise ProviderError("provider_timeout")
                raw = await asyncio.wait_for(ws.recv(), remaining)
                if isinstance(raw, bytes):
                    continue
                event = json.loads(raw)
                typ = event.get("type", "")
                if typ == "error":
                    raise ProviderError("provider_unavailable", str(event)[:200])
                if typ in ("conversation.item.input_audio_transcription.completed", "response.audio_transcript.done"):
                    t = event.get("transcript") or event.get("text") or (event.get("item", {}).get("content", [{}])[0].get("transcript", ""))
                    final.append(str(t)); break
                if typ in ("conversation.item.input_audio_transcription.text", "response.audio_transcript.delta"):
                    continue
            return Transcript("".join(final).strip(), max(1, int(len(audio) / (sample_rate * 2) * 1000)), "dashscope", settings.asr_model, str(event.get("event_id", "")))
    except ProviderError:
        raise
    except Exception as exc:
        code = "provider_timeout" if isinstance(exc, (asyncio.TimeoutError, TimeoutError)) else "provider_unavailable"
        raise ProviderError(code, str(exc)[:200]) from exc


def _preview_wav(text: str) -> bytes:
    # Stable, deterministic placeholder audio (not speech) used only by tests.
    return _wav(16000, max(0.2, min(1.0, len(text) * 0.02)), 220 + int(hashlib.sha256(text.encode()).hexdigest()[:4], 16) % 600)


async def clone_voice(sample: bytes, mime: str, name: str) -> tuple[str, str, str, str]:
    """Return provider, model, provider voice ref, preview key-independent mime."""
    p = settings.voice_clone_provider
    if fake_enabled(p):
        await asyncio.sleep(0)
        return "fake", settings.tts_model, "fake-" + hashlib.sha256(sample).hexdigest()[:24], "audio/wav"
    if p != "dashscope" or not settings.dashscope_api_key:
        raise ProviderError("provider_unavailable")
    # CosyVoice customization API.  The reference audio must be reachable by the
    # provider (public URL).  A local-only deployment fails closed here instead
    # of silently pretending to clone a voice.
    public_url = os.getenv("VOICEPRINT_PUBLIC_AUDIO_URL", "")
    if not public_url:
        raise ProviderError("provider_unavailable", "VOICEPRINT_PUBLIC_AUDIO_URL is required for DashScope enrollment")
    try:
        async with httpx.AsyncClient(timeout=settings.voice_provider_timeout) as client:
            r = await client.post(f"{settings.dashscope_http_base}/services/audio/tts/customization", headers={"Authorization": f"Bearer {settings.dashscope_api_key}", "X-DashScope-Async": "enable"}, json={"model": "voice-enrollment", "parameters": {"action": "create_voice", "target_model": settings.tts_model, "prefix": "aspen", "url": public_url}})
            if r.status_code >= 400:
                raise ProviderError("provider_unavailable", r.text[:200])
            data = r.json()
            voice = (data.get("output") or {}).get("voice_id") or data.get("voice_id")
            if not voice:
                raise ProviderError("provider_unavailable")
            return "dashscope", settings.tts_model, str(voice), "audio/wav"
    except ProviderError:
        raise
    except Exception as exc:
        raise ProviderError("provider_timeout" if isinstance(exc, (httpx.TimeoutException, TimeoutError)) else "provider_unavailable", str(exc)[:200]) from exc


async def synthesize(text: str, voice_ref: str, provider: str, model: str) -> Audio:
    p = settings.tts_provider
    if not tts_enabled():
        raise ProviderError("provider_unavailable")
    if fake_enabled(p):
        await asyncio.sleep(0)
        data = _preview_wav(text)
        return Audio(data, "audio/wav", int((len(data) - 44) / 32), "fake", model or settings.tts_model)
    if p != "dashscope" or provider != "dashscope":
        raise ProviderError("provider_unavailable")
    try:
        import websockets

        async with websockets.connect("wss://dashscope.aliyuncs.com/api-ws/v1/inference", additional_headers={"Authorization": f"Bearer {settings.dashscope_api_key}"}, open_timeout=settings.voice_provider_timeout) as ws:
            task = hashlib.sha256((text + voice_ref).encode()).hexdigest()[:32]
            await ws.send(json.dumps({"header": {"action": "run-task", "task_id": task, "streaming": "duplex"}, "payload": {"task_group": "audio", "task": "tts", "function": "SpeechSynthesizer", "model": model or settings.tts_model, "parameters": {"text_type": "PlainText", "voice": voice_ref, "format": "wav", "sample_rate": 16000}, "input": {"text": text}}}))
            audio = bytearray()
            deadline = asyncio.get_running_loop().time() + settings.voice_provider_timeout
            while True:
                remaining = deadline - asyncio.get_running_loop().time()
                if remaining <= 0:
                    raise ProviderError("provider_timeout")
                raw = await asyncio.wait_for(ws.recv(), remaining)
                if isinstance(raw, bytes):
                    audio.extend(raw); continue
                event = json.loads(raw)
                h = event.get("header") or {}
                if h.get("event") == "task-failed":
                    raise ProviderError("provider_unavailable", str(h)[:200])
                if h.get("event") == "task-finished":
                    break
            if not audio:
                raise ProviderError("provider_unavailable")
            data = bytes(audio)
            dur = 0
            try:
                with wave.open(io.BytesIO(data), "rb") as w:
                    dur = int(w.getnframes() / w.getframerate() * 1000)
            except Exception:
                dur = max(1, len(data) // 32)
            return Audio(data, "audio/wav", dur, "dashscope", model or settings.tts_model, task)
    except ProviderError:
        raise
    except Exception as exc:
        raise ProviderError("provider_timeout" if isinstance(exc, (asyncio.TimeoutError, TimeoutError)) else "provider_unavailable", str(exc)[:200]) from exc


async def delete_provider_voice(provider: str, provider_voice_id: str) -> bool:
    if provider == "fake":
        return True
    if provider != "dashscope" or not settings.dashscope_api_key:
        raise ProviderError("provider_unavailable")
    try:
        async with httpx.AsyncClient(timeout=settings.voice_provider_timeout) as client:
            r = await client.post(f"{settings.dashscope_http_base}/services/audio/tts/customization", headers={"Authorization": f"Bearer {settings.dashscope_api_key}", "X-DashScope-Async": "enable"}, json={"model": "voice-enrollment", "parameters": {"action": "delete_voice", "voice_id": provider_voice_id}})
            if r.status_code >= 400:
                raise ProviderError("provider_unavailable", r.text[:200])
            return True
    except ProviderError:
        raise
    except Exception as exc:
        raise ProviderError("provider_unavailable", str(exc)[:200]) from exc
