"""Crimson's web dashboard server: http://localhost:7777 (PORT in .env).

The browser page (web/) handles the mic and speaks replies with Chrome's voices.
This server does the thinking (brain.py) and the transcribing (stt.py), and streams
everything back over one WebSocket.

Messages from the page:
  {"type": "text", "text": "..."}        something typed
  <binary>                               16 kHz mono 16-bit PCM of something said
  {"type": "style", "style": "hype"}     change voice style (Butler / Hype)
  {"type": "stop"}                       stop the current reply
  {"type": "audio", "source": "handsfree"}  sent just before hands-free audio (wake word applies to it)
  {"type": "wake", "on": true}           wake word on/off
  {"type": "claim"}                      make this window the one that talks (any message does this)
Messages to the page:
  hello, status, user, reply_start, delta, reply_end, error, ears, settings, say, you, speaker

Only listens on this computer (127.0.0.1).
"""
import asyncio
import json
import threading

import numpy as np
import uvicorn
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from . import config, voices
from .brain import Brain, BrainError
from .wake import Wake

app = FastAPI()
S = {"brain": None, "brain_error": None, "stt": None, "ears": "loading", "loop": None, "cancel": False}
CLIENTS = []     # open dashboard windows, oldest first
# Only one window speaks and listens hands-free: the one you used last (or opened last).
# Others still show the transcript. Without this, two open windows = two voices at once.
TURN = threading.Lock()
WAKE = Wake()
ALLOWED_ORIGINS = {f"http://localhost:{config.PORT}", f"http://127.0.0.1:{config.PORT}"}


# ------------------------------------------------------------------ sending to the page
async def _send_all(msg):
    data = json.dumps(msg)
    for ws in list(CLIENTS):
        try:
            await ws.send_text(data)
        except Exception:
            if ws in CLIENTS:
                CLIENTS.remove(ws)


def emit(**msg):
    """Send to every open dashboard. Safe to call from any thread."""
    if S["loop"]:
        asyncio.run_coroutine_threadsafe(_send_all(msg), S["loop"])


async def set_speaker(ws):
    S["speaker"] = id(ws) if ws else None
    await _send_all({"type": "speaker", "id": S["speaker"]})


def settings_msg():
    return {"type": "settings", "style": voices.current_style(),
            "styles": {k: v["label"] for k, v in voices.STYLES.items()},
            "greet": voices.STYLES[voices.current_style()]["greet"],
            "wake": bool(voices.load().get("wake"))}


# ------------------------------------------------------------------ background work
def load_ears():
    try:
        from .stt import make_engine
        S["stt"] = make_engine()
        S["ears"] = f"{S['stt'].name} {S['stt'].model_name}"
    except Exception as e:  # the dashboard still works by typing
        S["ears"] = f"unavailable: {e}"
    emit(type="ears", ears=S["ears"], ready=S["stt"] is not None)


def run_turn(text):
    with TURN:
        brain = S["brain"]
        if brain is None:
            emit(type="error", message=S["brain_error"] or "Brain not ready.", spoken="My brain isn't connected.")
            emit(type="status", status="idle")
            return
        S["cancel"] = False
        emit(type="user", text=text)
        emit(type="status", status="thinking")
        emit(type="reply_start")
        try:
            for chunk in brain.stream(text):
                if not S["cancel"]:
                    emit(type="delta", text=chunk)
        except BrainError as e:
            emit(type="error", message=str(e), spoken=e.spoken)
        emit(type="reply_end")
        emit(type="status", status="idle")


def transcribe_then_reply(pcm_bytes, handsfree=False):
    if S["stt"] is None:
        emit(type="error", message="Speech recognition is still loading.", spoken="My ears are still warming up.")
        return
    emit(type="status", status="transcribing")
    audio = np.frombuffer(pcm_bytes, dtype=np.int16).astype(np.float32) / 32768.0
    from .stt import clean
    text = clean(S["stt"].transcribe(audio)) if len(audio) > 16000 * 0.3 else ""
    if not text:
        emit(type="status", status="idle")
        emit(type="heard_nothing")
        return
    if handsfree and voices.load().get("wake"):
        woken, text = WAKE.check(text)
        if not woken:                      # not for Crimson: ignore it, show nothing
            emit(type="status", status="idle")
            return
        if not text:                       # just the name: answer the next thing said
            emit(type="status", status="idle")
            emit(type="say", text="Yes?")
            return
    run_turn(text)


def start(fn, *args):
    threading.Thread(target=fn, args=args, daemon=True).start()


# ------------------------------------------------------------------ routes
@app.on_event("startup")
async def startup():
    S["loop"] = asyncio.get_running_loop()
    try:
        S["brain"] = Brain()
    except BrainError as e:
        S["brain_error"] = str(e)
    start(load_ears)


@app.get("/")
async def index():
    return FileResponse(config.WEB_DIR / "index.html")


@app.websocket("/ws")
async def ws_endpoint(ws: WebSocket):
    if ws.headers.get("origin") not in ALLOWED_ORIGINS:   # no other website may talk to Crimson
        await ws.close(code=1008)
        return
    await ws.accept()
    CLIENTS.append(ws)
    next_audio_handsfree = False
    brain = S["brain"]
    await ws.send_text(json.dumps({
        "type": "hello",
        "brain": brain.backend.name if brain else None,
        "brain_error": S["brain_error"],
        "ears": S["ears"], "ears_ready": S["stt"] is not None,
        "history": brain.history if brain else [],
    }))
    await ws.send_text(json.dumps(settings_msg()))
    await ws.send_text(json.dumps({"type": "you", "id": id(ws)}))
    await set_speaker(ws)            # the newest window takes over the voice
    try:
        while True:
            msg = await ws.receive()
            if msg.get("type") == "websocket.disconnect":
                break
            if S.get("speaker") != id(ws):
                await set_speaker(ws)        # using a window makes it the one that talks
            if msg.get("bytes"):
                start(transcribe_then_reply, msg["bytes"], next_audio_handsfree)
                next_audio_handsfree = False
                continue
            data = json.loads(msg.get("text") or "{}")
            kind = data.get("type")
            if kind == "text" and data.get("text", "").strip():
                start(run_turn, data["text"].strip())
            elif kind == "stop":
                S["cancel"] = True
            elif kind == "audio":
                next_audio_handsfree = data.get("source") == "handsfree"
            elif kind == "wake":
                voices.save(wake=bool(data.get("on")))
                await _send_all(settings_msg())
            elif kind == "style" and data.get("style") in voices.STYLES:
                voices.save(style=data["style"], voice=None, rate=None)
                if S["brain"]:
                    S["brain"].backend.reset()
                await _send_all(settings_msg())
    except WebSocketDisconnect:
        pass
    finally:
        if ws in CLIENTS:
            CLIENTS.remove(ws)
        if S.get("speaker") == id(ws):   # the talking window closed: hand the voice to the newest one left
            await set_speaker(CLIENTS[-1] if CLIENTS else None)


app.mount("/static", StaticFiles(directory=config.WEB_DIR), name="static")


def serve():
    print(f"Crimson dashboard: http://localhost:{config.PORT}")
    uvicorn.run(app, host="127.0.0.1", port=config.PORT, log_level="warning")
