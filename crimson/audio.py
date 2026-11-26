"""Speaker output: plays raw 16-bit mono PCM as it arrives, so speech starts before the whole clip is downloaded."""
import queue
import threading

import sounddevice as sd


class PcmPlayer:
    def __init__(self, rate=44100):
        self.rate = rate
        self.q = queue.Queue()
        self.cancelled = threading.Event()
        self.playing = threading.Event()   # set while there's audio queued or playing
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        with sd.RawOutputStream(samplerate=self.rate, channels=1, dtype="int16") as out:
            while True:
                chunk = self.q.get()
                if not self.cancelled.is_set():
                    out.write(chunk)
                self.q.task_done()
                if self.q.unfinished_tasks == 0:
                    self.playing.clear()

    def write(self, pcm_bytes):
        if pcm_bytes:
            self.cancelled.clear()
            self.playing.set()
            self.q.put(pcm_bytes)

    def wait(self):
        """Block until everything queued has been played."""
        self.q.join()

    def stop(self):
        """Cut speech off now (for interruptions)."""
        self.cancelled.set()
        while True:
            try:
                self.q.get_nowait()
                self.q.task_done()
            except queue.Empty:
                break
        self.playing.clear()
