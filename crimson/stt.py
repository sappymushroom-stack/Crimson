"""Crimson's ears: records from the mic and turns speech into text, all on this Mac.

Engines (STT_ENGINE in .env):
  faster-whisper  (default) local Whisper. Model size via WHISPER_MODEL (tiny.en, base.en, small.en ...).
Add another engine by writing a class with transcribe(audio) -> str and listing it in ENGINES.

Listening is hands-free: it waits for you to start talking and stops when you pause.
"""
import queue
import time

import numpy as np
import sounddevice as sd

from . import config

RATE = 16000          # Whisper wants 16 kHz mono
BLOCK = 480           # 30 ms of audio per block


class STTError(Exception):
    pass


class FasterWhisperEngine:
    name = "faster-whisper"

    def __init__(self):
        from faster_whisper import WhisperModel
        size = config.get("WHISPER_MODEL", "base.en")
        # First run downloads the model (base.en is about 145 MB) into ~/.cache/huggingface.
        self.model = WhisperModel(size, device="cpu", compute_type="int8")
        self.model_name = size

    def transcribe(self, audio):
        segments, _ = self.model.transcribe(audio, language="en", beam_size=1, vad_filter=True,
                                            condition_on_previous_text=False)
        return " ".join(s.text.strip() for s in segments).strip()


ENGINES = {"faster-whisper": FasterWhisperEngine}


def make_engine(name=None):
    name = name or config.get("STT_ENGINE", "faster-whisper")
    if name not in ENGINES:
        raise STTError(f"Unknown STT_ENGINE '{name}'. Use one of: {', '.join(ENGINES)}")
    return ENGINES[name]()


class Listener:
    """Records one utterance at a time: starts when you speak, stops after a short pause."""

    def __init__(self, engine=None):
        self.engine = engine or make_engine()
        self.silence_secs = float(config.get("LISTEN_PAUSE", "0.9"))   # pause that ends your turn
        self.max_secs = float(config.get("LISTEN_MAX", "30"))
        self.noise = None

    def _rms(self, block):
        return float(np.sqrt(np.mean(block ** 2)) + 1e-9)

    def calibrate(self, stream, q, secs=0.6):
        """Measure the room's background noise so the 'you're talking' threshold fits this room."""
        levels, end = [], time.time() + secs
        while time.time() < end:
            levels.append(self._rms(q.get()))
        self.noise = max(float(np.median(levels)), 0.0002)   # floor for very quiet rooms

    def record(self, on_start=None, timeout=None):
        """Return float32 audio of the next thing said, or None if nothing was said before `timeout`."""
        q = queue.Queue()

        def cb(indata, frames, t, status):
            q.put(indata[:, 0].copy())

        with sd.InputStream(samplerate=RATE, channels=1, dtype="float32", blocksize=BLOCK, callback=cb) as stream:
            if self.noise is None:
                self.calibrate(stream, q)
            start_level = self.noise * float(config.get("LISTEN_SENSITIVITY", "3.0"))
            pre = []            # keep ~0.6 s before speech starts so the first word isn't clipped
            spoken, quiet_for, began = [], 0.0, None
            waited_since = time.time()
            while True:
                block = q.get()
                loud = self._rms(block) > start_level
                if began is None:
                    pre = (pre + [block])[-20:]
                    if loud:
                        began = time.time()
                        spoken = pre[:]
                        if on_start:
                            on_start()
                    elif timeout and time.time() - waited_since > timeout:
                        return None
                    continue
                spoken.append(block)
                quiet_for = 0.0 if loud else quiet_for + BLOCK / RATE
                if quiet_for >= self.silence_secs or time.time() - began > self.max_secs:
                    break
        audio = np.concatenate(spoken)
        return audio if len(audio) > RATE * 0.3 else None

    def listen(self, on_start=None, timeout=None):
        """Record the next utterance and return its text ('' if it was just noise)."""
        audio = self.record(on_start=on_start, timeout=timeout)
        if audio is None:
            return ""
        return clean(self.engine.transcribe(audio))


def clean(text):
    """Drop the phrases Whisper sometimes 'hears' in silence or noise."""
    if text.lower().strip(" .!?") in ("", "you", "thanks for watching", "thank you for watching"):
        return ""
    return text.strip()
