"""Speech provider adapters.

Local providers are deliberately *not* speech providers: they fail closed.  A
deterministic fake exists for tests only and requires both an explicit provider
name and SUPERASPEN_TESTING.
"""
from __future__ import annotations

import asyncio
import base64
import concurrent.futures
import hashlib
import io
import json
import math
import os
import struct
import subprocess
import tempfile
import threading
import wave
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

import httpx

from ..config import settings


# openai-whisper loads its checkpoint lazily.  All inferences share one worker
# thread because a Whisper instance is not safe to call concurrently.
_whisper_model: Any = None
_whisper_model_lock = threading.Lock()
_whisper_executor = concurrent.futures.ThreadPoolExecutor(max_workers=1, thread_name_prefix="superaspen-whisper")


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
    if fake_enabled(p) or (p == "dashscope" and bool(settings.dashscope_api_key)):
        return True
    return p == "whisper" and _whisper_ready()


def _whisper_path() -> Path:
    model = os.path.expanduser(settings.asr_model)
    direct = Path(model)
    if direct.is_file():
        return direct
    return Path(os.path.expanduser(settings.whisper_download_root)) / f"{model}.pt"


def _whisper_ready() -> bool:
    """Report usable local ASR without loading weights or touching the network."""
    try:
        import numpy  # noqa: F401
        import whisper  # noqa: F401
    except Exception:
        return False
    return _whisper_path().is_file()


def _load_whisper() -> Any:
    global _whisper_model
    if _whisper_model is None:
        with _whisper_model_lock:
            if _whisper_model is None:
                import whisper

                path = _whisper_path()
                _whisper_model = whisper.load_model(
                    str(path) if path.is_file() else settings.asr_model,
                    device="cpu",
                    download_root=os.path.expanduser(settings.whisper_download_root),
                )
    return _whisper_model


def _transcribe_sync(audio: bytes, sample_rate: int) -> str:
    import numpy as np

    model = _load_whisper()
    pcm = np.frombuffer(audio, dtype="<i2").astype(np.float32) / 32768.0
    if sample_rate != 16000 and len(pcm):
        target = max(1, int(round(len(pcm) * 16000 / sample_rate)))
        pcm = np.interp(np.linspace(0, 1, target, endpoint=False), np.linspace(0, 1, len(pcm), endpoint=False), pcm).astype(np.float32)
    result = model.transcribe(
        pcm,
        language="zh",
        fp16=False,
        temperature=0.0,
        condition_on_previous_text=False,
        initial_prompt="以下是一次中文会议中的普通话发言，请准确转写。",
    )
    return str(result.get("text", "")).strip()


@lru_cache(maxsize=4)
def _sapi_resolve_voice(requested: str) -> str:
    """Resolve a usable Windows SAPI voice without assuming a locale."""
    if os.name != "nt":
        return ""
    script = (
        "Add-Type -AssemblyName System.Speech;"
        "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer;"
        "try { $s.GetInstalledVoices() | ForEach-Object { "
        "$_.VoiceInfo.Name + '|' + $_.VoiceInfo.Culture.Name } } finally { $s.Dispose() }"
    )
    try:
        cp = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=min(10.0, max(3.0, settings.voice_provider_timeout)),
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except Exception:
        return ""
    if cp.returncode != 0:
        return ""
    voices: list[tuple[str, str]] = []
    for line in cp.stdout.splitlines():
        if "|" not in line:
            continue
        name, culture = line.strip().split("|", 1)
        if name:
            voices.append((name, culture))
    if requested:
        return requested if any(name == requested for name, _ in voices) else ""
    for name, culture in voices:
        if culture.lower().startswith("zh"):
            return name
    return ""


def _sapi_ready() -> bool:
    return bool(_sapi_resolve_voice(settings.tts_sapi_voice.strip()))


def _wav_duration_ms(data: bytes) -> int:
    try:
        with wave.open(io.BytesIO(data), "rb") as w:
            return int(w.getnframes() / w.getframerate() * 1000)
    except Exception:
        return max(1, len(data) // 32)


def _sapi_synthesize_sync(text: str, voice: str) -> bytes:
    """Synthesize on Windows SAPI in an isolated process (no network, no cloned voice)."""
    script = (
        "Add-Type -AssemblyName System.Speech;"
        "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer;"
        "try {"
        "if ($env:SA_SAPI_VOICE) { $s.SelectVoice($env:SA_SAPI_VOICE) };"
        "$rate = 0; if ($env:SA_SAPI_RATE) { $rate = [Math]::Max(-10, [Math]::Min(10, [int]$env:SA_SAPI_RATE)) };"
        "$s.Rate = $rate;"
        "$s.SetOutputToWaveFile($env:SA_SAPI_OUT);"
        "$s.Speak($env:SA_SAPI_TEXT)"
        "} finally { $s.Dispose() }"
    )
    fd, out = tempfile.mkstemp(prefix="sa-sapi-", suffix=".wav")
    os.close(fd)
    env = dict(os.environ)
    env["SA_SAPI_TEXT"] = text
    env["SA_SAPI_OUT"] = out
    env["SA_SAPI_VOICE"] = voice
    env["SA_SAPI_RATE"] = str(settings.tts_sapi_rate)
    try:
        cp = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
            capture_output=True, timeout=settings.voice_provider_timeout,
            env=env, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if cp.returncode != 0:
            raise ProviderError("provider_unavailable", cp.stderr.decode("utf-8", "replace")[:200])
        data = Path(out).read_bytes()
        if len(data) <= 44 or data[:4] != b"RIFF":
            raise ProviderError("provider_unavailable", "empty SAPI audio")
        return data
    except ProviderError:
        raise
    except (subprocess.TimeoutExpired, TimeoutError) as exc:
        raise ProviderError("provider_timeout") from exc
    except Exception as exc:
        raise ProviderError("provider_unavailable", str(exc)[:200]) from exc
    finally:
        try:
            os.unlink(out)
        except OSError:
            pass


def tts_enabled() -> bool:
    p = settings.tts_provider
    return fake_enabled(p) or (p == "dashscope" and bool(settings.dashscope_api_key)) or (p == "sapi" and _sapi_ready())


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
    if p == "whisper":
        if not _whisper_ready():
            raise ProviderError("provider_unavailable", "Whisper model or package is not installed")
        try:
            loop = asyncio.get_running_loop()
            text = await asyncio.wait_for(
                loop.run_in_executor(_whisper_executor, _transcribe_sync, bytes(audio), sample_rate),
                settings.whisper_timeout,
            )
            return Transcript(text, max(1, int(len(audio) / (sample_rate * 2) * 1000)), "whisper", settings.asr_model, "")
        except asyncio.TimeoutError as exc:
            raise ProviderError("provider_timeout") from exc
        except Exception as exc:
            raise ProviderError("provider_unavailable", str(exc)[:200]) from exc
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
    if p == "sapi":
        if provider != "sapi":
            raise ProviderError("provider_unavailable")
        voice = _sapi_resolve_voice(settings.tts_sapi_voice.strip())
        if not voice:
            raise ProviderError("provider_unavailable", "no SAPI voice")
        data = await asyncio.to_thread(_sapi_synthesize_sync, text, voice)
        return Audio(data, "audio/wav", _wav_duration_ms(data), "sapi", model or settings.tts_model, voice)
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
