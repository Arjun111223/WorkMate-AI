"""Voice input (microphone -> text) and spoken replies (Windows speech).

* Recording uses sounddevice and stops automatically after a pause in speech
  (or after MAX_SECONDS).  The audio is transcribed by the configured AI
  service; nothing is recorded unless the user presses the microphone button.
* Speaking uses the built-in Windows SAPI voice on its own COM thread.
"""
from __future__ import annotations

import io
import logging
import queue
import threading
import time
import wave
from typing import Callable

import numpy as np

log = logging.getLogger(__name__)

RATE = 16000
MAX_SECONDS = 20
SILENCE_SECONDS = 1.4
MIN_SPEECH_SECONDS = 0.4


def to_wav(samples: np.ndarray, rate: int = RATE) -> bytes:
    pcm = np.clip(samples, -1, 1)
    pcm = (pcm * 32767).astype(np.int16)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm.tobytes())
    return buf.getvalue()


def find_speech_end(levels: list[float], block_s: float, threshold: float) -> bool:
    """True once speech has happened and has been followed by enough silence."""
    speaking = [lv > threshold for lv in levels]
    if sum(speaking) * block_s < MIN_SPEECH_SECONDS:
        return False
    last = max(i for i, s in enumerate(speaking) if s)
    return (len(levels) - 1 - last) * block_s >= SILENCE_SECONDS


class VoiceRecorder:
    """Records one utterance on a background thread."""

    BLOCK = 1600            # 0.1 s

    def __init__(self, on_level: Callable[[float], None] | None = None):
        self.on_level = on_level
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    @property
    def active(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self, done: Callable[[bytes | None, str], None]) -> None:
        if self.active:
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, args=(done,), name="workmate-mic", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _run(self, done) -> None:
        try:
            import sounddevice as sd
        except Exception as exc:
            done(None, f"microphone support is not installed ({exc})")
            return
        chunks, levels = [], []
        q: queue.Queue = queue.Queue()
        try:
            with sd.InputStream(samplerate=RATE, channels=1, dtype="float32", blocksize=self.BLOCK,
                                callback=lambda data, *_: q.put(data.copy())):
                start = time.monotonic()
                noise = None
                while not self._stop.is_set() and time.monotonic() - start < MAX_SECONDS:
                    try:
                        block = q.get(timeout=0.5)[:, 0]
                    except queue.Empty:
                        continue
                    chunks.append(block)
                    rms = float(np.sqrt(np.mean(block ** 2)))
                    levels.append(rms)
                    if self.on_level:
                        self.on_level(rms)
                    if len(levels) == 5:
                        noise = float(np.median(levels))
                    if noise is not None and find_speech_end(levels, self.BLOCK / RATE, max(0.015, noise * 3)):
                        break
        except Exception as exc:
            log.warning("microphone error: %s", exc)
            done(None, f"the microphone could not be opened ({exc})")
            return
        if not chunks:
            done(None, "no audio was recorded")
            return
        audio = np.concatenate(chunks)
        if float(np.max(np.abs(audio))) < 0.01:
            done(None, "I didn't hear anything — check that your microphone is on")
            return
        done(to_wav(audio), "")


class Speaker:
    """Reads text aloud with the Windows SAPI voice. stop() interrupts immediately."""

    def __init__(self):
        self._q: queue.Queue = queue.Queue()
        self._voice = None
        self._ready = threading.Event()
        self.available = False
        self._thread = threading.Thread(target=self._run, name="workmate-tts", daemon=True)
        self._thread.start()
        self._ready.wait(5)

    def _run(self) -> None:
        try:
            import pythoncom
            import win32com.client
            pythoncom.CoInitialize()
            self._voice = win32com.client.Dispatch("SAPI.SpVoice")
            self.available = True
        except Exception as exc:
            log.warning("Windows speech unavailable: %s", exc)
            self._ready.set()
            return
        self._ready.set()
        while True:
            text = self._q.get()
            if text is None:
                break
            if text == "\x00purge":
                try:
                    self._voice.Speak("", 2 | 1)          # SVSFPurgeBeforeSpeak | async
                except Exception:
                    pass
                continue
            try:
                self._voice.Speak(text, 1)              # SVSFlagsAsync
            except Exception as exc:
                log.warning("speech failed: %s", exc)

    def say(self, text: str) -> None:
        if self.available and text.strip():
            self._q.put(text.strip()[:400])

    def stop(self) -> None:
        if self.available:
            while not self._q.empty():
                try:
                    self._q.get_nowait()
                except queue.Empty:
                    break
            self._q.put("\x00purge")

    def close(self) -> None:
        self.stop()
        self._q.put(None)
