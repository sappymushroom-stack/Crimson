// Crimson dashboard. The page owns the mic and the voice; the server (crimson/server.py) thinks and transcribes.
"use strict";
const $ = id => document.getElementById(id);
const store = {
  get: k => { try { return localStorage.getItem(k); } catch (e) { return null; } },
  set: (k, v) => { try { localStorage.setItem(k, v); } catch (e) {} },
};

// ------------------------------------------------------------------ state
let ws = null;
let serverStatus = "idle";   // idle | thinking | transcribing (from the server)
let recording = false;       // push-to-talk held down
let speaking = 0;            // sentences queued or playing
let style = "butler";
let greet = "Ready when you are.";
let currentReply = null;
let myId = null, speakerId = null;   // only the "speaker" window talks and listens hands-free
const isSpeaker = () => myId !== null && myId === speakerId;

const LABELS = { elsewhere: "SILENT \u00B7 ACTIVE IN ANOTHER WINDOW", idle: "STANDING BY", listening: "LISTENING", waiting: "SAY \u201CCRIMSON\u201D", recording: "RECORDING",
                 transcribing: "TRANSCRIBING", thinking: "THINKING", speaking: "SPEAKING" };

function view() {
  if (recording) return "recording";
  if (speaking > 0) return "speaking";
  if (serverStatus !== "idle") return serverStatus;
  return $("handsFree").checked ? ($("wakeWord").checked ? "waiting" : "listening") : "idle";
}
function render() {
  const s = myId !== null && !isSpeaker() && !recording ? "elsewhere" : view();
  document.body.dataset.status = s;
  $("stateLabel").textContent = LABELS[s];
  $("statusChip").textContent = LABELS[s];
  $("ptt").classList.toggle("on", recording);
}

// ------------------------------------------------------------------ transcript
function addMsg(who, text, cls) {
  const el = document.createElement("div");
  el.className = "msg " + cls;
  el.innerHTML = '<div class="who"></div><div class="body"></div>';
  el.querySelector(".who").textContent = who;
  el.querySelector(".body").textContent = text;
  $("msgs").appendChild(el);
  $("msgs").scrollTop = $("msgs").scrollHeight;
  return el.querySelector(".body");
}
function live(text) { $("liveLine").textContent = text; }
function chip(id, text, bad) {
  $(id).textContent = text;
  $(id).classList.toggle("bad", !!bad);
}

// ------------------------------------------------------------------ server connection
function connect() {
  ws = new WebSocket(`ws://${location.host}/ws`);
  ws.binaryType = "arraybuffer";
  ws.onmessage = e => handle(JSON.parse(e.data));
  ws.onclose = () => { chip("brainChip", "OFFLINE", true); setTimeout(connect, 1500); };
}
function send(obj) {
  if (ws && ws.readyState === 1) ws.send(obj instanceof ArrayBuffer ? obj : JSON.stringify(obj));
}

function handle(m) {
  switch (m.type) {
    case "hello":
      chip("brainChip", m.brain ? "BRAIN " + m.brain.toUpperCase() : "BRAIN ERROR", !m.brain);
      if (m.brain_error) addMsg("SYSTEM", m.brain_error, "err");
      earsChip(m.ears, m.ears_ready);
      $("msgs").innerHTML = "";
      for (const [role, text] of m.history) addMsg(role === "user" ? "YOU" : "CRIMSON", text, role === "user" ? "me" : "ai");
      break;
    case "settings":
      style = m.style; greet = m.greet;
      $("styleSel").innerHTML = Object.entries(m.styles)
        .map(([k, label]) => `<option value="${k}">${label}</option>`).join("");
      $("styleSel").value = style;
      $("wakeWord").checked = !!m.wake; render();
      buildVoiceMenu();
      break;
    case "ears": earsChip(m.ears, m.ready); break;
    case "status": serverStatus = m.status; render(); break;
    case "user": addMsg("YOU", m.text, "me"); live(""); break;
    case "reply_start": currentReply = addMsg("CRIMSON", "", "ai"); break;
    case "delta":
      if (currentReply) { currentReply.textContent += m.text; $("msgs").scrollTop = $("msgs").scrollHeight; }
      speech.feed(m.text);
      break;
    case "reply_end": speech.flush(); currentReply = null; break;
    case "error": addMsg("SYSTEM", m.message, "err"); if (m.spoken) speech.say(m.spoken); break;
    case "say": speech.say(m.text); break;
    case "you": myId = m.id; render(); break;
    case "speaker":
      speakerId = m.id;
      if (!isSpeaker()) { speech.stop(); vadReset(); }
      render();
      break;
    case "heard_nothing": live("Didn't catch that."); setTimeout(() => live(""), 2000); break;
  }
}
function earsChip(text, ready) {
  chip("earsChip", ready ? "EARS " + text.toUpperCase() : (text === "loading" ? "EARS LOADING…" : "EARS OFF"), !ready && text !== "loading");
}

// ------------------------------------------------------------------ voice (Chrome / macOS voices)
const synth = window.speechSynthesis;
const FEMALE = /female|samantha|victoria|karen|moira|tessa|fiona|kathy|allison|ava|susan|serena|kate|zoe|nicky|joelle|veena|tara|flo\b|sandy|shelley|grandma|google us english$/i;
const NOVELTY = /albert|bad news|bahh|bells|boing|bubbles|cellos|wobble|good news|jester|organ|superstar|trinoids|whisper|zarvox|junior/i;
// Best voice for each style, in order. "Google UK English Male" is the voice the old Crimson used.
const PREFER = {
  butler: [/^Google UK English Male/i, /^Daniel/i, /^Reed.*(UK|United Kingdom)/i, /^Eddy.*(UK|United Kingdom)/i],
  hype:   [/^Reed.*(US|United States)/i, /^Eddy.*(US|United States)/i, /^Rocko.*(US|United States)/i, /^Ralph/i, /^Fred/i],
};
const RATE_DEFAULT = { butler: 1.0, hype: 1.08 };

function maleVoices() {
  return synth.getVoices().filter(v => /^en/i.test(v.lang) && !FEMALE.test(v.name) && !NOVELTY.test(v.name));
}
function bestVoice(vs) {
  for (const re of PREFER[style] || []) { const v = vs.find(v => re.test(v.name)); if (v) return v; }
  return vs[0] || null;
}
function buildVoiceMenu() {
  const vs = maleVoices(), best = bestVoice(vs);
  const rec = vs.filter(v => (PREFER[style] || []).some(re => re.test(v.name)));
  const rest = vs.filter(v => !rec.includes(v));
  const opt = v => `<option value="${v.name.replace(/"/g, "&quot;")}">${v.name}</option>`;
  $("voiceSel").innerHTML =
    (rec.length ? `<optgroup label="Recommended for this style">${rec.map(opt).join("")}</optgroup>` : "") +
    (rest.length ? `<optgroup label="Other male voices">${rest.map(opt).join("")}</optgroup>` : "") +
    '<option value="off">Voice replies: off</option>';
  const saved = store.get("crimson.voice." + style);
  $("voiceSel").value = saved && [...$("voiceSel").options].some(o => o.value === saved) ? saved : (best ? best.name : "off");
  const rate = parseFloat(store.get("crimson.rate." + style)) || RATE_DEFAULT[style] || 1;
  $("rate").value = rate;
  $("rateVal").textContent = rate.toFixed(2) + "×";
}
if (synth) synth.onvoiceschanged = buildVoiceMenu;

const SENTENCE_END = /^(.+?[.!?…]+["')\]]*\s+|.+?\n+)/s;
const speech = {
  buf: "",
  feed(text) {
    this.buf += text;
    let m;
    while ((m = this.buf.match(SENTENCE_END))) {
      this.speak(m[0].trim());
      this.buf = this.buf.slice(m[0].length);
    }
  },
  flush() { if (this.buf.trim()) this.speak(this.buf.trim()); this.buf = ""; },
  say(text) { this.feed(text + " "); this.flush(); },
  speak(text) {
    const name = $("voiceSel").value;
    if (!synth || !text || name === "off" || !isSpeaker()) return;
    const v = synth.getVoices().find(v => v.name === name);
    const u = new SpeechSynthesisUtterance(text);
    if (v) { u.voice = v; u.lang = v.lang; }
    u.rate = parseFloat($("rate").value) || 1;
    speaking++; render();
    const done = () => { speaking = Math.max(0, speaking - 1); if (!speaking) quietUntil = performance.now() + 400; render(); };
    u.onend = done; u.onerror = done;
    synth.speak(u);
  },
  stop() { this.buf = ""; if (synth) synth.cancel(); speaking = 0; render(); },
};

// ------------------------------------------------------------------ microphone
const RATE = 16000;
let ctx = null, frames = [];
let quietUntil = 0;

async function initMic() {
  if (ctx) return true;
  try {
    const stream = await navigator.mediaDevices.getUserMedia({
      audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true } });
    ctx = new AudioContext({ sampleRate: RATE });
    const code = `class Grab extends AudioWorkletProcessor { process(i) { const c = i[0] && i[0][0];
      if (c) this.port.postMessage(c.slice(0)); return true; } } registerProcessor('grab', Grab);`;
    await ctx.audioWorklet.addModule(URL.createObjectURL(new Blob([code], { type: "application/javascript" })));
    const node = new AudioWorkletNode(ctx, "grab");
    node.port.onmessage = e => onFrame(resample(e.data));
    const mute = ctx.createGain(); mute.gain.value = 0;
    ctx.createMediaStreamSource(stream).connect(node);
    node.connect(mute).connect(ctx.destination);   // keeps the worklet running
    return true;
  } catch (e) {
    addMsg("SYSTEM", "Microphone blocked. Click the camera/mic icon in the address bar and allow it, then try again.", "err");
    ctx = null;
    return false;
  }
}
function resample(f) {            // only needed if the browser ignored the 16 kHz request
  if (!ctx || ctx.sampleRate === RATE) return f;
  const ratio = ctx.sampleRate / RATE, out = new Float32Array(Math.floor(f.length / ratio));
  for (let i = 0; i < out.length; i++) out[i] = f[Math.floor(i * ratio)];
  return out;
}
function sendAudio(chunks) {
  const n = chunks.reduce((a, c) => a + c.length, 0);
  if (n < RATE * 0.3) return;                       // too short to be speech
  const pcm = new Int16Array(n);
  let o = 0;
  for (const c of chunks) for (let i = 0; i < c.length; i++) pcm[o++] = Math.max(-1, Math.min(1, c[i])) * 32767;
  send(pcm.buffer);
}

// Hands-free: start when you're louder than the room, stop after a short pause.
const vad = { noise: null, calib: [], pre: [], began: false, quiet: 0, chunks: [] };
function vadReset() { vad.began = false; vad.quiet = 0; vad.chunks = []; vad.pre = []; }
function onFrame(f) {
  if (recording) { frames.push(f); return; }
  if (!$("handsFree").checked || !isSpeaker() || speaking > 0 || serverStatus !== "idle" || performance.now() < quietUntil) {
    vadReset(); return;
  }
  let sum = 0; for (let i = 0; i < f.length; i++) sum += f[i] * f[i];
  const rms = Math.sqrt(sum / f.length);
  const secs = f.length / RATE;
  if (vad.noise === null) {                        // first ~0.6 s: learn the room's noise
    vad.calib.push(rms);
    if (vad.calib.length * secs >= 0.6) {
      const s = vad.calib.slice().sort((a, b) => a - b);
      vad.noise = Math.max(s[Math.floor(s.length / 2)], 0.002);
    }
    return;
  }
  const loud = rms > vad.noise * 3;
  if (!vad.began) {
    vad.pre.push(f); if (vad.pre.length > 75) vad.pre.shift();   // ~0.6 s before speech
    if (loud) { vad.began = true; vad.chunks = vad.pre.slice(); live("Hearing you…"); }
    else vad.noise = vad.noise * 0.995 + rms * 0.005;            // slowly track the room
    return;
  }
  vad.chunks.push(f);
  vad.quiet = loud ? 0 : vad.quiet + secs;
  const length = vad.chunks.length * secs;
  if (vad.quiet >= 0.9 || length > 30) {
    const chunks = vad.chunks; vadReset(); live("");
    if (length - vad.quiet > 0.25) { send({ type: "audio", source: "handsfree" }); sendAudio(chunks); }
  }
}

// Push-to-talk: hold the button or the Space bar.
async function startTalk() {
  if (recording) return;
  claim();
  speech.stop(); send({ type: "stop" });   // talking over Crimson interrupts it
  if (!(await initMic())) return;
  if (ctx.state === "suspended") await ctx.resume();
  frames = []; recording = true; vadReset(); render(); live("Recording… release to send.");
}
function endTalk() {
  if (!recording) return;
  recording = false; render(); live("");
  sendAudio(frames); frames = [];
}

// ------------------------------------------------------------------ controls
const ptt = $("ptt");
ptt.addEventListener("pointerdown", e => { e.preventDefault(); ptt.setPointerCapture(e.pointerId); startTalk(); });
ptt.addEventListener("pointerup", endTalk);
ptt.addEventListener("pointercancel", endTalk);
const typing = () => document.activeElement && /INPUT|SELECT|TEXTAREA/.test(document.activeElement.tagName)
                     && document.activeElement.type !== "checkbox" && document.activeElement.type !== "range";
document.addEventListener("keydown", e => {
  if (e.code === "Space" && !e.repeat && !typing()) { e.preventDefault(); startTalk(); }
  if (e.key === "Escape") { speech.stop(); send({ type: "stop" }); }
});
document.addEventListener("keyup", e => { if (e.code === "Space" && !typing()) { e.preventDefault(); endTalk(); } });

$("textForm").addEventListener("submit", e => {
  e.preventDefault();
  const text = $("textIn").value.trim();
  if (!text) return;
  speech.stop();
  send({ type: "text", text });
  $("textIn").value = "";
});
$("stopBtn").addEventListener("click", () => { speech.stop(); send({ type: "stop" }); });
$("handsFree").addEventListener("change", async e => {
  store.set("crimson.handsFree", e.target.checked ? "1" : "0");
  if (e.target.checked) claim();
  if (e.target.checked && !(await initMic())) e.target.checked = false;
  if (ctx && ctx.state === "suspended") await ctx.resume();
  vadReset(); render();
});

$("wakeWord").addEventListener("change", e => { send({ type: "wake", on: e.target.checked }); render(); });
$("settingsBtn").addEventListener("click", () => { $("panel").hidden = !$("panel").hidden; });
$("closePanel").addEventListener("click", () => { $("panel").hidden = true; });
$("styleSel").addEventListener("change", e => { speech.stop(); send({ type: "style", style: e.target.value }); });
$("voiceSel").addEventListener("change", e => { store.set("crimson.voice." + style, e.target.value); speech.stop(); speech.say(greet); });
$("rate").addEventListener("input", e => { store.set("crimson.rate." + style, e.target.value); $("rateVal").textContent = parseFloat(e.target.value).toFixed(2) + "×"; });
const claim = () => { if (!isSpeaker()) { send({ type: "claim" }); speakerId = myId; render(); } };
$("testVoice").addEventListener("click", () => { claim(); speech.stop(); speech.say(greet); });

// reactor tick marks
(function ticks() {
  const g = document.querySelector(".ticks");
  for (let i = 0; i < 60; i++) {
    const a = i * 6 * Math.PI / 180, r1 = 70, r2 = i % 5 ? 74 : 77;
    const l = document.createElementNS("http://www.w3.org/2000/svg", "line");
    l.setAttribute("x1", 100 + r1 * Math.cos(a)); l.setAttribute("y1", 100 + r1 * Math.sin(a));
    l.setAttribute("x2", 100 + r2 * Math.cos(a)); l.setAttribute("y2", 100 + r2 * Math.sin(a));
    g.appendChild(l);
  }
})();

$("handsFree").checked = store.get("crimson.handsFree") === "1";
if ($("handsFree").checked) initMic().then(ok => { if (!ok) $("handsFree").checked = false; render(); });
render();
connect();
