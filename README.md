# Ne Waza Labs

Conversational brand ambassador for a guided, one-attendee demo. Typed text, a prewritten sample, and live microphone audio all enter the same conversation service. A successful turn returns one JSON object: the reply text and estimated word timings. The page is a test harness for that handoff. Person recognition, dashboards, TTS, 3D animation, and playback are out of scope.

The default path needs no API key. Speech recognition is local (Vosk). Replies come from a deterministic fixture until you point the server at a local or free-tier model.

## Layout

```text
backend/
  app/                  FastAPI app, providers, and the browser harness
  demo/                 Seeded customer profile, samples, scripted replies
  tests/                API, voice, knowledge, and analytics tests
  models/               Vosk weights (downloaded, not part of the source tree)
  data/                 SQLite database (created on startup)
```

Persona instructions and published facts are separate. Uploaded text is stored as draft data and is not visible to attendee replies until it is published. Analytics stores sentiment, topic tags, counts, and timestamps. It does not store transcripts or audio.

## Install

Use Python 3.12. The Vosk wheel used here does not need to match newer interpreters.

```bash
cd backend
python3.12 -m venv .venv
.venv/bin/pip install -e '.[dev]'
cp .env.example .env
```

### Speech model

Download the small English Vosk model once. It is about 40 MB.

```bash
cd backend
curl -L -o /tmp/vosk-model-small-en-us-0.15.zip \
  https://alphacephei.com/vosk/models/vosk-model-small-en-us-0.15.zip
unzip /tmp/vosk-model-small-en-us-0.15.zip -d models
```

The default `STT_MODEL_PATH` is `models/vosk-model-small-en-us-0.15`, resolved from the `backend` directory. Text turns still work if the model is missing. Voice then returns `stt_unavailable`.

## Run

```bash
cd backend
.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Open http://127.0.0.1:8000/

`localhost` is a secure context, so Chrome and Firefox can prompt for the microphone. The page shows **Fixture mode** when `LLM_PROVIDER=fixture`. That is the deterministic server, not the scripted browser fallback.

### Modes

| Mode | What it is |
|---|---|
| Fixture | `LLM_PROVIDER=fixture`. The server maps questions onto the published profile. No key and no network. Analytics still run. |
| Live model | `LLM_PROVIDER=hosted`. OpenAI-compatible chat completions. Use local Ollama or a free-tier host. |
| Scripted fallback | A checkbox on the page, also offered when the server cannot be reached. Three preloaded replies. Nothing is sent to the server or to analytics. |

Load **sample** fills the box. **Send** posts it to the same text endpoint as typing, with `"source": "sample"` when the text is unchanged.

**New conversation** invalidates the current session and returns a new id. A reply that was already in flight is dropped and is not written into the new session.

### Microphone

Audio sent on the voice socket is mono PCM, signed 16-bit little-endian, 16 kHz. The page captures the microphone in an audio worklet and resamples to that format.

- **Hold to talk.** Audio is sent while the button is down. Releasing sends `{"type":"commit"}`. Silence alone does not submit a turn.
- **Listen automatically.** The backend commits after speech followed by 600 ms of silence in the audio (`PAUSE_THRESHOLD_MS`). The threshold is audio duration, not a wall-clock timer, so a live mic waits about 600 ms after the speaker stops. Stop and send commits early. A pause and a later commit cannot submit the same utterance twice.
- Permission denial, a missing model, silence, and a dropped socket leave a status on the page. Typing stays available.

A phone browser will not expose the microphone on plain HTTP except for `localhost`. Use HTTPS and open the laptop’s LAN address:

```bash
cd backend
openssl req -x509 -newkey rsa:2048 -keyout dev-key.pem -out dev-cert.pem -days 30 -nodes -subj "/CN=localhost"
.venv/bin/uvicorn app.main:app --host 0.0.0.0 --port 8443 \
  --ssl-keyfile dev-key.pem --ssl-certfile dev-cert.pem
```

On the phone, open `https://<laptop-lan-ip>:8443/`, accept the certificate warning, and allow the microphone. The page uses `wss:` when the page itself is `https:`. This path was not exercised from a phone in this environment.

### Live model

Ollama’s OpenAI-compatible endpoint needs no key:

```bash
ollama serve
ollama pull llama3.2
```

In `backend/.env`:

```text
LLM_PROVIDER=hosted
LLM_BASE_URL=http://127.0.0.1:11434/v1
LLM_MODEL=llama3.2
LLM_API_KEY=
```

A free-tier OpenAI-compatible host works the same way. Set `LLM_BASE_URL`, `LLM_MODEL`, and `LLM_API_KEY`. The key stays on the server. Restart uvicorn after changing `.env`.

The live adapter was not called against a running model here. Ollama was installed but not running, and no local model was present. HTTP 429 from a hosted provider is mapped to `provider_quota` and covered by a test with a fake response.

## Server

[docs/deploy.md](docs/deploy.md) has the steps for a shared demo server with Docker and HTTPS.

## Tests

```bash
cd backend
.venv/bin/pytest
```

The voice integration test uses `tests/fixtures/when_was_the_company_founded.wav`, synthesized with espeak-ng and converted to 16 kHz mono PCM. It is sent through the WebSocket to the real Vosk adapter. Regenerate it with:

```bash
espeak-ng -v en-us -s 118 -w /tmp/founded.wav "When was the company founded?"
ffmpeg -y -i /tmp/founded.wav -ac 1 -ar 16000 -c:a pcm_s16le \
  tests/fixtures/when_was_the_company_founded.wav
```

## API

### Sessions

`POST /sessions`

```json
{"customer_id": "harbor-and-hearth"}
```

`customer_id` is optional and defaults to the seeded customer. Response:

```json
{"session_id": "...", "customer_id": "harbor-and-hearth", "idle_timeout_seconds": 120}
```

`POST /sessions/{session_id}/reset` invalidates that id and returns a new session for the same customer.

Unknown sessions are HTTP 404 `session_not_found`. Expired and reset sessions are HTTP 409, with `session_expired` or `session_invalid`. The same codes are used on the voice socket. A session expires after 120 idle seconds (`SESSION_TIMEOUT_SECONDS`).

### Text

`POST /turns/text`

```json
{"session_id": "...", "text": "When was Harbor & Hearth founded?", "source": "typed"}
```

`source` is `typed` or `sample`. The response body is only the success payload below. Timing measurements are response headers: `X-Ne-Waza-Generation-Ms`, `X-Ne-Waza-Estimate-Ms`, `X-Ne-Waza-Turn-Ms`, plus `X-Ne-Waza-Session-Id` and `X-Ne-Waza-Turn-Id`.

### Success payload

Text and completed voice turns use this object. Transcripts, connection state, errors, and timing measurements stay outside it.

```json
{
  "reply": "Harbor & Hearth opened in 2014.",
  "timing": [
    {"word": "Harbor", "start_ms": 0, "end_ms": 320},
    {"word": "Hearth", "start_ms": 370, "end_ms": 530},
    {"word": "opened", "start_ms": 580, "end_ms": 1060},
    {"word": "in", "start_ms": 1110, "end_ms": 1270},
    {"word": "2014", "start_ms": 1320, "end_ms": 1480}
  ]
}
```

Timings are estimated from the reply text: syllable counts, a short gap between words, and a longer pause after punctuation. Offsets are milliseconds from estimated speech onset. Repeated words are separate entries. There is no TTS call. Carl can later replace these estimates with timings from his own TTS.

### Voice WebSocket

`WS /turns/voice`

First frame, text JSON:

```json
{
  "type": "start",
  "session_id": "...",
  "mode": "push_to_talk",
  "format": "pcm_s16le_16khz_mono"
}
```

`mode` is `push_to_talk` or `automatic`. Any other `format` is rejected.

Following frames are either binary PCM chunks (even byte length) or text control frames:

```json
{"type": "commit"}
{"type": "cancel"}
```

Server events:

```json
{"event": "ready", "session_id": "...", "mode": "push_to_talk", "format": "pcm_s16le_16khz_mono"}
```

```json
{"event": "transcript", "session_id": "...", "turn_id": "...", "text": "when was the company founded"}
```

```json
{
  "event": "result",
  "session_id": "...",
  "turn_id": "...",
  "backend_ms": {"speech": 80.2, "generation": 0.1, "estimate": 0.2},
  "payload": {"reply": "Harbor & Hearth opened in 2014.", "timing": []}
}
```

`payload` is the success object. The harness displays that object, not the envelope. If `session_id` does not match the page’s current session, the page drops the result.

```json
{"event": "error", "session_id": "...", "turn_id": null, "code": "no_speech", "message": "No speech detected. Hold to talk, or type your question."}
```

Error codes include `no_speech`, `audio_format`, `stt_unavailable`, `session_expired`, `session_invalid`, `provider_timeout`, `provider_quota`, and `provider_error`.

The backend owns automatic end-of-turn. One utterance is finalized once. Empty and silence-only audio does not call the conversation service.

### Knowledge and analytics

Both require `Authorization: Bearer <token>`. The local defaults in `.env.example` are `dev-operator` and `dev-organizer`, each scoped to `harbor-and-hearth`. Replace them before any shared deployment.

- `GET /knowledge/draft` and `PUT /knowledge/draft` with `{"facts":[{"id","keywords","text"}]}`
- `POST /knowledge/upload` with a UTF-8 plain-text body. Paragraphs are appended to the draft.
- `POST /knowledge/publish` copies the draft onto the published profile for that customer only.
- `GET /analytics/feed?customer_id=harbor-and-hearth&cursor=0` returns derived updates. Pass the returned `cursor` to read only newer rows.

`GET /health` reports the active LLM label, whether the speech model loaded, and the audio format.

## Customer

The seeded customer is fictional: Harbor & Hearth, a coffee roaster in Astoria. The host persona is Maren Cole. Missing company facts hand off to `host@harborandhearth.example`. The last four completed exchanges stay in memory for that session and are shared by text and voice.

## What was verified

- `pytest`: 28 passed, including text and voice payload shape, ordered timings, knowledge publish scope, reset during an in-flight turn, idempotent analytics with no stored transcript, and both microphone modes.
- Browser at http://127.0.0.1:8000/ : a sample question and a different typed question returned distinct replies and the raw JSON. An unknown wholesale price returned the handoff email. New conversation changed the session id. A draft hours edit did not change the attendee reply until publish, and the original hours were published again afterward. The organizer feed showed sentiment and topics and did not contain the question text.
- Scripted fallback, after the page had loaded, still returned the preloaded founding reply when the browser was then set offline. The text endpoint was not called. The status said the reply was not analyzed.
- Real Vosk, push-to-talk, on the espeak fixture: transcript `when was the company founded`, reply `Harbor & Hearth opened in 2014.`, speech finalize 80.2 ms, generation 0.1 ms, estimate 0.2 ms. Automatic mode produced the same transcript once. A following typed “Can you repeat that?” on that session repeated the reply.
- Typed fixture timings on localhost, 8 calls: browser-side receipt about 4–91 ms, backend generation 0.1–0.3 ms, estimate about 0.1 ms. Two harness observations in the page were 10 ms and 21 ms from submit to JSON. These are receipt times, not time-to-first-audible-word. There are not enough samples to report a percentile. Carl’s playback is not in this harness.

Not verified: a human microphone (the automated browser denied permission; use Hold to talk on a laptop that allows the mic), a phone on HTTPS, and a live hosted model. Fixture mode was the model under test.
