const state = {
  sessionId: null,
  customerId: null,
  samples: [],
  sampleIndex: 0,
  loadedSample: "",
  scriptedReplies: [],
  health: null,
  audioContext: null,
  stream: null,
  worklet: null,
  sourceNode: null,
  socket: null,
  listening: false,
  mode: null,
  holdActive: false,
  committed: false,
  settled: false,
  lastSoundAt: 0,
  releaseAt: 0,
  feedCursor: 0,
};

const utterance = document.querySelector("#utterance");
const statusText = document.querySelector("#status-text");
const micStatus = document.querySelector("#mic-status");
const latency = document.querySelector("#latency");
const sessionNode = document.querySelector("#session-id");
const modeBanner = document.querySelector("#mode-banner");
const scriptedBanner = document.querySelector("#scripted-banner");
const heard = document.querySelector("#heard");
const reply = document.querySelector("#reply");
const payloadNode = document.querySelector("#payload");
const scriptedToggle = document.querySelector("#scripted-toggle");

function setStatus(text) {
  statusText.textContent = text;
}

function setMic(text) {
  micStatus.textContent = text;
}

function wsUrl() {
  const protocol = location.protocol === "https:" ? "wss:" : "ws:";
  return `${protocol}//${location.host}/turns/voice`;
}

function showPayload(body) {
  payloadNode.textContent = JSON.stringify(body, null, 2);
}

function showTurn(attendeeText, body, timingNote) {
  heard.textContent = attendeeText || "—";
  reply.textContent = body.reply;
  showPayload(body);
  latency.textContent = timingNote;
}

function harnessNote(label, milliseconds, backend) {
  const parts = [
    `${label}: ${Math.round(milliseconds)} ms.`,
    "This is JSON receipt, not audible latency.",
  ];
  if (backend) {
    parts.push(`Backend speech ${backend.speech ?? "—"} ms, generation ${backend.generation ?? "—"} ms, estimate ${backend.estimate ?? "—"} ms.`);
  }
  return parts.join(" ");
}

function currentSessionStill(sessionAtSend) {
  return sessionAtSend && sessionAtSend === state.sessionId;
}

function matchScripted(text) {
  const norm = text.toLowerCase();
  let fallback = null;
  for (const item of state.scriptedReplies) {
    if (item.fallback) fallback = item;
    const matched = (item.match || []).some((needle) => norm.includes(String(needle).toLowerCase()));
    if (matched) return item;
  }
  return fallback;
}

function scriptedPayload(text) {
  const item = matchScripted(text);
  if (!item) return null;
  return { reply: item.reply, timing: item.timing };
}

function useScripted(text, label) {
  const body = scriptedPayload(text);
  if (!body) {
    setStatus("Scripted replies are not loaded. Reload the page while the server is up.");
    return;
  }
  scriptedBanner.classList.remove("hidden");
  showTurn(text, body, `${label} Scripted fallback was local to the page and was not analyzed.`);
  setStatus("Scripted fallback");
}

async function ensureSession() {
  if (state.sessionId) return state.sessionId;
  const response = await fetch("/sessions", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: "{}",
  });
  if (!response.ok) throw new Error("session");
  const body = await response.json();
  state.sessionId = body.session_id;
  state.customerId = body.customer_id;
  sessionNode.textContent = body.session_id;
  return body.session_id;
}

async function sendText() {
  const text = utterance.value.trim();
  if (!text) {
    setStatus("Enter a question to continue.");
    return;
  }
  if (scriptedToggle.checked) {
    useScripted(text, "Scripted reply.");
    return;
  }
  let sessionAtSend;
  try {
    sessionAtSend = await ensureSession();
  } catch {
    offerScripted("The live service is unavailable.");
    return;
  }
  const source = text === state.loadedSample ? "sample" : "typed";
  const started = performance.now();
  setStatus("Processing");
  try {
    const response = await fetch("/turns/text", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ session_id: sessionAtSend, text, source }),
    });
    const body = await response.json();
    if (!currentSessionStill(sessionAtSend)) {
      setStatus("Dropped a late reply from the previous conversation.");
      return;
    }
    if (!response.ok) {
      setStatus(body.detail?.message || "The turn failed. Retry, or type a different question.");
      showPayload(body);
      return;
    }
    showTurn(
      text,
      body,
      harnessNote("Submit to JSON receipt", performance.now() - started, {
        generation: response.headers.get("X-Ne-Waza-Generation-Ms"),
        estimate: response.headers.get("X-Ne-Waza-Estimate-Ms"),
      }),
    );
    setStatus(source === "sample" ? "Sample reply received" : "Typed reply received");
    scriptedBanner.classList.add("hidden");
  } catch {
    offerScripted("The live service is unavailable.");
  }
}

function offerScripted(prefix) {
  setStatus(`${prefix} Turn on scripted fallback, or retry when the connection returns.`);
  scriptedBanner.classList.remove("hidden");
}

function stopCapture() {
  if (state.worklet) {
    state.worklet.disconnect();
    state.worklet.port.onmessage = null;
    state.worklet = null;
  }
  if (state.sourceNode) {
    state.sourceNode.disconnect();
    state.sourceNode = null;
  }
  state.listening = false;
}

function rms(samples) {
  let total = 0;
  for (let index = 0; index < samples.length; index += 1) {
    total += samples[index] * samples[index];
  }
  return Math.sqrt(total / samples.length);
}

async function ensureMic() {
  if (!navigator.mediaDevices?.getUserMedia) {
    setMic("This browser cannot open a microphone. Type instead.");
    throw new Error("no-mic");
  }
  if (!window.isSecureContext) {
    setMic("Microphone needs localhost or HTTPS. Type instead.");
    throw new Error("insecure");
  }
  if (state.stream) return state.stream;
  try {
    state.stream = await navigator.mediaDevices.getUserMedia({
      audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true },
      video: false,
    });
    setMic("Permission granted");
    return state.stream;
  } catch {
    setMic("Permission denied. You can type instead.");
    setStatus("Microphone permission denied.");
    throw new Error("denied");
  }
}

async function beginVoice(mode) {
  if (scriptedToggle.checked) {
    setStatus("Scripted fallback uses the text box. Turn it off to use the microphone.");
    return;
  }
  if (state.socket) closeVoice();
  let sessionAtSend;
  try {
    sessionAtSend = await ensureSession();
    await ensureMic();
  } catch (error) {
    if (error && error.message === "session") {
      offerScripted("The live service is unavailable.");
    }
    return;
  }
  if (mode === "push_to_talk" && !state.holdActive) {
    setStatus("Microphone ready. Hold the button again to talk.");
    return;
  }

  state.mode = mode;
  state.committed = false;
  state.settled = false;
  state.lastSoundAt = 0;
  state.releaseAt = 0;
  const socket = new WebSocket(wsUrl());
  state.socket = socket;
  socket.binaryType = "arraybuffer";

  socket.onopen = () => {
    if (state.socket !== socket) return;
    socket.send(JSON.stringify({
      type: "start",
      session_id: sessionAtSend,
      mode,
      format: "pcm_s16le_16khz_mono",
    }));
  };
  socket.onmessage = (event) => {
    if (!currentSessionStill(sessionAtSend)) {
      setStatus("Dropped a late voice reply from the previous conversation.");
      closeVoice();
      return;
    }
    const message = JSON.parse(event.data);
    if (message.event === "ready") {
      setStatus(mode === "push_to_talk" ? "Listening. Release to send." : "Listening. A pause ends the turn.");
      setMic("Listening");
      startWorklet(socket).catch(() => {
        setStatus("Could not start microphone capture.");
        closeVoice();
      });
      if (mode === "push_to_talk" && !state.holdActive) commitVoice();
      return;
    }
    if (message.event === "transcript") {
      heard.textContent = message.text;
      setStatus("Processing");
      return;
    }
    if (message.event === "result") {
      state.settled = true;
      const anchor = mode === "push_to_talk" ? state.releaseAt : state.lastSoundAt;
      const elapsed = anchor ? performance.now() - anchor : 0;
      const label = mode === "push_to_talk"
        ? "Push-to-talk release to JSON receipt"
        : "Last detected sound to JSON receipt";
      showTurn(heard.textContent, message.payload, harnessNote(label, elapsed, message.backend_ms));
      setStatus("Voice reply received");
      setMic("Idle");
      scriptedBanner.classList.add("hidden");
      closeVoice();
      return;
    }
    if (message.event === "error") {
      state.settled = true;
      setStatus(message.message || "Voice failed. Retry, or type your question.");
      setMic("Idle");
      showPayload(message);
      closeVoice();
    }
  };
  socket.onerror = () => {
    if (state.settled) return;
    setStatus("Voice connection failed. Retry, or type your question.");
  };
  socket.onclose = () => {
    const wasListening = state.listening;
    if (state.socket === socket) state.socket = null;
    stopCapture();
    if (!state.settled && wasListening) {
      setStatus("Voice connection closed before a reply. Retry, or type your question.");
    }
  };
}

async function startWorklet(socket) {
  if (!state.audioContext) {
    state.audioContext = new AudioContext();
  }
  if (state.audioContext.state === "suspended") await state.audioContext.resume();
  if (!state.workletLoaded) {
    await state.audioContext.audioWorklet.addModule("/microphone-worklet.js");
    state.workletLoaded = true;
  }
  const source = state.audioContext.createMediaStreamSource(state.stream);
  const worklet = new AudioWorkletNode(state.audioContext, "pcm-capture");
  worklet.port.onmessage = (event) => {
    if (!state.listening || socket.readyState !== WebSocket.OPEN) return;
    const samples = new Int16Array(event.data);
    if (rms(samples) >= 250) state.lastSoundAt = performance.now();
    socket.send(event.data);
  };
  source.connect(worklet);
  state.sourceNode = source;
  state.worklet = worklet;
  state.listening = true;
  if (state.mode === "push_to_talk" && !state.holdActive) commitVoice();
}

function commitVoice() {
  const socket = state.socket;
  if (!socket || socket.readyState !== WebSocket.OPEN || state.committed) {
    if (!state.committed) stopCapture();
    return;
  }
  state.committed = true;
  state.releaseAt = performance.now();
  stopCapture();
  socket.send(JSON.stringify({ type: "commit" }));
  setStatus("Processing");
  setMic("Processing");
}

function closeVoice() {
  document.querySelector("#automatic").textContent = "Listen automatically";
  stopCapture();
  const socket = state.socket;
  state.socket = null;
  if (socket && socket.readyState <= WebSocket.OPEN) {
    socket.close();
  }
}

function toggleAutomatic() {
  const button = document.querySelector("#automatic");
  if (state.listening && state.mode === "automatic") {
    button.textContent = "Listen automatically";
    commitVoice();
    return;
  }
  button.textContent = "Stop and send";
  beginVoice("automatic");
}

async function loadSamples() {
  const response = await fetch("/demo-data/sample_inputs.json");
  state.samples = await response.json();
}

function loadSample() {
  if (!state.samples.length) return;
  const sample = state.samples[state.sampleIndex % state.samples.length];
  state.sampleIndex += 1;
  utterance.value = sample.text;
  state.loadedSample = sample.text;
  document.querySelector("#sample-label").textContent = `Loaded sample: ${sample.label}. Send uses the text endpoint with source “sample”.`;
}

async function loadScripted() {
  try {
    const response = await fetch("/demo-data/scripted_replies.json");
    if (!response.ok) throw new Error("scripted");
    state.scriptedReplies = await response.json();
    sessionStorage.setItem("ne-waza-scripted", JSON.stringify(state.scriptedReplies));
  } catch {
    const cached = sessionStorage.getItem("ne-waza-scripted");
    state.scriptedReplies = cached ? JSON.parse(cached) : [];
  }
}

async function loadHealth() {
  try {
    const response = await fetch("/health");
    state.health = await response.json();
    modeBanner.textContent = state.health.llm_label || "Server ready";
    modeBanner.classList.toggle("fixture", state.health.llm_provider === "fixture");
    if (!state.health.stt_ready) {
      setMic(state.health.stt_detail || "Speech model is not loaded. Typing still works.");
    }
    setStatus("Ready");
  } catch {
    modeBanner.textContent = "Live service unavailable";
    offerScripted("The page could not reach the server.");
  }
}

async function resetConversation() {
  const previous = state.sessionId;
  state.sessionId = null;
  closeVoice();
  heard.textContent = "Nothing yet.";
  reply.textContent = "The reply shows up here.";
  showPayload({});
  if (!previous) {
    try {
      await ensureSession();
      setStatus("New conversation");
    } catch {
      offerScripted("The live service is unavailable.");
    }
    return;
  }
  try {
    const response = await fetch(`/sessions/${previous}/reset`, { method: "POST" });
    const body = await response.json();
    if (!response.ok) throw new Error("reset");
    state.sessionId = body.session_id;
    state.customerId = body.customer_id;
    sessionNode.textContent = body.session_id;
    setStatus("New conversation");
  } catch {
    sessionNode.textContent = "unavailable";
    offerScripted("Could not reset on the server.");
  }
}

async function pollFeed() {
  const token = document.querySelector("#organizer-token").value.trim();
  const customerId = state.customerId || "harbor-and-hearth";
  const response = await fetch(
    `/analytics/feed?customer_id=${encodeURIComponent(customerId)}&cursor=${state.feedCursor}`,
    { headers: { Authorization: `Bearer ${token}` } },
  );
  const body = await response.json();
  if (!response.ok) {
    document.querySelector("#feed").textContent = JSON.stringify(body, null, 2);
    return;
  }
  state.feedCursor = body.cursor;
  const existing = JSON.parse(document.querySelector("#feed").textContent || "[]");
  const combined = Array.isArray(existing) ? existing.concat(body.updates) : body.updates;
  document.querySelector("#feed").textContent = JSON.stringify(combined, null, 2);
}

async function loadDraft() {
  const token = document.querySelector("#operator-token").value.trim();
  const response = await fetch("/knowledge/draft", {
    headers: { Authorization: `Bearer ${token}` },
  });
  const body = await response.json();
  if (!response.ok) {
    document.querySelector("#knowledge-status").textContent = body.detail?.message || "Could not load the draft.";
    return;
  }
  document.querySelector("#draft-json").value = JSON.stringify(body.facts, null, 2);
  document.querySelector("#knowledge-status").textContent = "Draft loaded. It is not visible to attendees until you publish.";
}

async function saveDraft() {
  const token = document.querySelector("#operator-token").value.trim();
  let facts;
  try {
    facts = JSON.parse(document.querySelector("#draft-json").value);
  } catch {
    document.querySelector("#knowledge-status").textContent = "Draft facts must be JSON.";
    return;
  }
  const response = await fetch("/knowledge/draft", {
    method: "PUT",
    headers: {
      Authorization: `Bearer ${token}`,
      "Content-Type": "application/json",
    },
    body: JSON.stringify({ facts }),
  });
  const body = await response.json();
  document.querySelector("#knowledge-status").textContent = response.ok
    ? "Draft saved. Attendee replies still use the published profile."
    : (body.detail?.message || "Save failed.");
}

async function uploadDraft() {
  const token = document.querySelector("#operator-token").value.trim();
  const text = document.querySelector("#upload-text").value;
  const response = await fetch("/knowledge/upload", {
    method: "POST",
    headers: {
      Authorization: `Bearer ${token}`,
      "Content-Type": "text/plain",
    },
    body: text,
  });
  const body = await response.json();
  if (response.ok) {
    document.querySelector("#draft-json").value = JSON.stringify(body.facts, null, 2);
    document.querySelector("#upload-text").value = "";
    document.querySelector("#knowledge-status").textContent = "Uploaded into the draft only.";
    return;
  }
  document.querySelector("#knowledge-status").textContent = body.detail?.message || "Upload failed.";
}

async function publishDraft() {
  const token = document.querySelector("#operator-token").value.trim();
  const response = await fetch("/knowledge/publish", {
    method: "POST",
    headers: { Authorization: `Bearer ${token}` },
  });
  const body = await response.json();
  document.querySelector("#knowledge-status").textContent = response.ok
    ? "Published. New attendee turns for this customer use these facts."
    : (body.detail?.message || "Publish failed.");
}

document.querySelector("#send").addEventListener("click", sendText);
document.querySelector("#load-sample").addEventListener("click", loadSample);
document.querySelector("#new-conversation").addEventListener("click", resetConversation);
document.querySelector("#poll-feed").addEventListener("click", pollFeed);
document.querySelector("#load-draft").addEventListener("click", loadDraft);
document.querySelector("#save-draft").addEventListener("click", saveDraft);
document.querySelector("#upload-draft").addEventListener("click", uploadDraft);
document.querySelector("#publish").addEventListener("click", publishDraft);
document.querySelector("#copy-json").addEventListener("click", async () => {
  try {
    await navigator.clipboard.writeText(payloadNode.textContent);
    setStatus("JSON copied.");
  } catch {
    setStatus("Could not copy. Select the JSON instead.");
  }
});

const pushToTalk = document.querySelector("#push-to-talk");
pushToTalk.addEventListener("pointerdown", (event) => {
  event.preventDefault();
  state.holdActive = true;
  pushToTalk.classList.add("live");
  beginVoice("push_to_talk");
});
function releaseTalk() {
  state.holdActive = false;
  pushToTalk.classList.remove("live");
  if (state.mode === "push_to_talk") commitVoice();
}
pushToTalk.addEventListener("pointerup", releaseTalk);
pushToTalk.addEventListener("pointercancel", releaseTalk);
pushToTalk.addEventListener("contextmenu", (event) => event.preventDefault());
document.querySelector("#automatic").addEventListener("click", toggleAutomatic);
scriptedToggle.addEventListener("change", () => {
  const voiceButtons = [pushToTalk, document.querySelector("#automatic")];
  for (const button of voiceButtons) button.disabled = scriptedToggle.checked;
  if (scriptedToggle.checked) {
    closeVoice();
    scriptedBanner.classList.remove("hidden");
    setStatus("Scripted fallback is on. Sends stay in the browser.");
  } else {
    scriptedBanner.classList.add("hidden");
    setStatus("Scripted fallback is off.");
  }
});

loadHealth();
loadScripted();
loadSamples().catch(() => {
  document.querySelector("#sample-label").textContent = "Samples did not load.";
});
ensureSession().catch(() => {
  sessionNode.textContent = "unavailable";
});
