"""Crimson's voice. Turns reply text into speech, sentence by sentence, as the reply streams in.

Engines (TTS_ENGINE in .env):
  say   (default) the Mac's built-in voice: SAY_VOICE (Daniel, British male) at SAY_RATE words per minute
  fish  optional: a Fish Audio voice (FISH_AUDIO_API_KEY + FISH_VOICE_ID)
The web dashboard speaks in the browser instead, with the old build's "Google UK English Male" voice.
"""
import queue
import re
import subprocess
import threading



from . import config

RATE = 44100


class TTSError(Exception):
    pass


class FishEngine:
    name = "fish"
    URL = "https://api.fish.audio/v1/tts"

    def __init__(self):
        if not (config.has("FISH_AUDIO_API_KEY") and config.has("FISH_VOICE_ID")):
            raise TTSError("Set FISH_AUDIO_API_KEY and FISH_VOICE_ID in ~/Crimson/.env")
        import httpx
        from .audio import PcmPlayer
        self.player = PcmPlayer(RATE)
        self.http = httpx.Client(timeout=httpx.Timeout(30.0, connect=10.0))
        self.headers = {"Authorization": f"Bearer {config.get('FISH_AUDIO_API_KEY')}",
                        "model": config.get("FISH_TTS_MODEL", "s1")}

    def speak(self, text):
        """Stream one sentence from Fish and hand the audio to the speaker as it arrives."""
        body = {"text": text, "reference_id": config.get("FISH_VOICE_ID"), "format": "pcm",
                "sample_rate": RATE, "latency": config.get("FISH_LATENCY", "balanced"), "normalize": True}
        leftover = b""
        with self.http.stream("POST", self.URL, headers=self.headers, json=body) as r:
            if r.status_code != 200:
                detail = r.read().decode("utf-8", "replace")[:200]
                hint = {401: "the API key was rejected", 402: "the Fish account is out of credits",
                        404: "the voice ID wasn't found"}.get(r.status_code, detail)
                raise TTSError(f"Fish Audio error {r.status_code}: {hint}")
            for chunk in r.iter_bytes():
                chunk = leftover + chunk
                cut = len(chunk) - (len(chunk) % 2)   # 16-bit samples: keep whole samples only
                leftover = chunk[cut:]
                self.player.write(chunk[:cut])

    def wait(self):
        self.player.wait()

    def stop(self):
        self.player.stop()


class SayEngine:
    name = "say"

    def __init__(self):
        self.proc = None

    def speak(self, text):
        from .voices import current_voice   # read every time, so a new pick applies straight away
        voice, rate = current_voice()
        cmd = ["say", "-v", voice, "-r", rate, text]
        self.proc = subprocess.Popen(cmd)
        self.proc.wait()

    def wait(self):
        pass

    def stop(self):
        if self.proc and self.proc.poll() is None:
            self.proc.kill()


ENGINES = {"fish": FishEngine, "say": SayEngine}

# A sentence ends at . ! ? or a line break, followed by whitespace.
SENTENCE_END = re.compile(r"(.+?[.!?…]+[\"')\]]*\s+|.+?\n+)", re.S)


class Voice:
    """Feed it reply text as it streams; it speaks each sentence as soon as the sentence is complete."""

    def __init__(self, engine=None):
        name = engine or config.get("TTS_ENGINE", "say")
        try:
            self.engine = ENGINES.get(name, SayEngine)()
        except TTSError as e:
            print(f"[voice] {e}. Using the Mac voice instead.")
            self.engine = SayEngine()
        self.buf = ""
        self.q = queue.Queue()
        self.errors = []
        threading.Thread(target=self._worker, daemon=True).start()

    def _worker(self):
        while True:
            sentence = self.q.get()
            try:
                if sentence:
                    self.engine.speak(sentence)
            except Exception as e:  # a voice failure should never crash the chat
                self.errors.append(str(e))
            finally:
                self.q.task_done()

    def feed(self, text):
        self.buf += text
        while True:
            m = SENTENCE_END.match(self.buf)
            if not m:
                break
            self.q.put(m.group(0).strip())
            self.buf = self.buf[m.end():]

    def flush(self):
        """End of reply: speak whatever is left and wait until it has all been said."""
        if self.buf.strip():
            self.q.put(self.buf.strip())
        self.buf = ""
        self.q.join()
        self.engine.wait()
        errors, self.errors = self.errors, []
        return errors

    def say(self, text):
        self.feed(text)
        return self.flush()

    def stop(self):
        self.buf = ""
        while not self.q.empty():
            try:
                self.q.get_nowait()
                self.q.task_done()
            except queue.Empty:
                break
        self.engine.stop()
