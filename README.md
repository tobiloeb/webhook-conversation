# Webhook Conversation for MyJarvis

[![My Home Assistant](https://img.shields.io/badge/Home%20Assistant-%2341BDF5.svg?style=flat&logo=home-assistant&label=My)](https://my.home-assistant.io/redirect/hacs_repository/?owner=tobiloeb&repository=webhook-conversation&category=integration)

![GitHub License](https://img.shields.io/github/license/tobiloeb/webhook-conversation)

> [!NOTE]
> This integration requires Home Assistant `>=2026.4`.

_Integration, um Home Assistant an das [my-jarvis Backend](https://github.com/tobiloeb/my-jarvis) anzubinden._

**Diese Integration erweitert die Home-Assistant-Pipeline um my-jarvis: Conversation-Agent, AI Tasks, Speech-to-Text und Text-to-Speech werden vom my-jarvis-Server bereitgestellt. Home Assistant spricht dabei die HTTP-/WebSocket-Endpoints des Backends direkt an — die Integration ist fest an dieses Backend gebunden (siehe [my-jarvis](https://github.com/tobiloeb/my-jarvis)).**

## Features

- 🤖 Conversation-Agent: LLM-Interaktionen via `POST /api/agent/prompt` (Streaming)
- 🧩 AI Tasks via denselben Endpoint (Freitext-Ausgabe)
- 💬 Text-to-Speech (TTS) via `POST /api/tts` mit Stimmen-Katalog des Backends (`GET /api/tts/voices`)
- 🎤 Speech-to-Text (STT) via WebSocket `ws(s)://…/ws/audio` (Audio-Streaming) oder HTTP-POST
- 📡 Sendet Gesprächskontext und die exponierten Entities (Hausstruktur: Etagen, Räume, Geräte) an das Backend
- 🏠 Nahtlose Integration in die Voice-Assistant-Pipelines von Home Assistant
- 🔧 Konfigurierbare Webhook-URLs und Ausgabefelder pro Subentry
- ⏱️ Konfigurierbarer Timeout für langlaufende Anfragen (1–300 Sekunden)
- 🚀 Response-Streaming für Echtzeit-Antworten

## Architektur

```
Home Assistant (diese Integration)          my-jarvis Backend
───────────────────────────────────          ─────────────────────────
Conversation / AI Task  ──── POST ─────────► /api/agent/prompt (NDJSON-Stream)
Profile-Auswahl         ◄──── GET ────────── /api/profiles
STT (Streaming)         ──── WS ───────────► /ws/audio
STT (HTTP-Fallback)     ──── POST ─────────► <konfigurierte URL>
TTS                     ──── POST ─────────► /api/tts
TTS-Stimmen-Auswahl     ◄──── GET ────────── /api/tts/voices
```

## Installation

### HACS (Recommended)

> [!NOTE]
> **Quick Install**: Click the "My Home Assistant" badge at the top of this README for one-click installation via HACS.

1. Make sure [HACS](https://hacs.xyz/) is installed
2. Add this repository as a custom repository in HACS:
   - Go to HACS → ⋮ → Custom repositories
   - Add `https://github.com/tobiloeb/webhook-conversation` with type `Integration`
3. Search for "Webhook Conversation for MyJarvis" in HACS and install it
4. Restart Home Assistant

> [!NOTE]
> Dieses Repository installiert direkt aus dem `master`-Branch, sodass jeder Push auf `master` von HACS als Update erkannt wird.

### Manual Installation

1. Clone or download this repository
2. Copy the `custom_components/myjarvis_webhook_conversation` folder to your `custom_components` directory
3. Restart Home Assistant

## Configuration

### Home Assistant Setup

The setup process consists of two steps:

#### Step 1: Create the Integration Entry

1. Go to **Settings** → **Devices & Services**
2. Click **Add Integration** and search for "Webhook Conversation for MyJarvis"
3. Add the integration (no configuration options are required at this stage)

#### Step 2: Add Conversation Agents and AI Tasks

After the integration is added, you'll see the "Webhook Conversation for MyJarvis" integration on your integrations page. From there:

1. **Add Conversation Agent**: Click the **"Add Entry"** button on the integration page and select **"Conversation Agent"** to create a new conversation agent. Configure it with:
   - **Webhook URL**: The URL of the my-jarvis endpoint, e.g. `http://<myjarvis-host>:8001/api/agent/prompt`
   - **Output Field**: The field name in the response containing the reply (default: "output")
   - **Timeout**: The timeout in seconds for waiting for a response (default: 30 seconds, range: 1-300 seconds)
   - **Enable Response Streaming**: Enable real-time streaming of responses as they are generated (default: enabled)
   - **Profile**: The agent profile provided by the backend (`GET /api/profiles`). The profile determines the system prompt and which tools and skills are available — the prompt is maintained exclusively in the backend.
   - **LLM model**: The model provided by the backend from OpenRouter (`GET /api/agent/models`). Required — the backend rejects prompt requests without a `model`.

2. **Add AI Task**: Click the **"Add Entry"** button on the integration page and select **"AI Task"** to create a new AI task handler. Configure it with:
   - **Webhook URL**: The URL of the my-jarvis endpoint, e.g. `http://<myjarvis-host>:8001/api/agent/prompt`
   - **Output Field**: The field name in the response containing the reply (default: "output")
   - **Timeout**: The timeout in seconds for waiting for a response (default: 30 seconds, range: 1-300 seconds)
   - **Enable Response Streaming**: Enable real-time streaming of responses as they are generated (default: enabled)
   - **Profile**: The agent profile provided by the backend
   - **LLM model**: The model provided by the backend from OpenRouter (`GET /api/agent/models`). Required.

3. **Add TTS (Text-to-Speech)**: Click the **"Add Entry"** button on the integration page and select **"TTS"** to create a new text-to-speech service. Configure it with:
   - **Webhook URL**: The URL of the my-jarvis TTS endpoint, e.g. `http://<myjarvis-host>:8001/api/tts`
   - **Voice**: Dropdown with all voices offered by the backend (`GET /api/tts/voices`), labeled with provider and voice name (e.g. "Gemini – Charon"). Required — the backend rejects TTS requests without a `voice_id`. The backend maps the selected voice to the correct provider, model and voice.
   - **Timeout**: The timeout in seconds for waiting for audio response (default: 30 seconds, range: 1-300 seconds)
   - **Authentication**: Optional HTTP basic authentication for securing the endpoint

4. **Add STT (Speech-to-Text)**: Click the **"Add Entry"** button on the integration page and select **"STT"** to create a new speech-to-text service. Configure it with:
   - **Webhook URL**: The URL of the my-jarvis audio endpoint, e.g. `ws://<myjarvis-host>:8001/ws/audio` (WebSocket streaming) or an HTTP endpoint for the non-streaming fallback
   - **Timeout**: The timeout in seconds for waiting for transcription response (default: 30 seconds, range: 1-300 seconds)
   - **Output Field**: The field name in the response containing the transcribed text (default: "output")
   - **Authentication**: Optional HTTP basic authentication for securing the endpoint

> [!NOTE]
> You can add multiple conversation agents, AI task handlers, TTS services, and STT services by repeating steps 2-4. Each can be configured with different webhook URLs and settings to support various use cases.

### my-jarvis Backend Setup

Die Integration ist fest an das [my-jarvis Backend](https://github.com/tobiloeb/my-jarvis) gebunden. Starte den Server (Details in der [my-jarvis README](https://github.com/tobiloeb/my-jarvis)) und trage die folgenden URLs in den Subentries ein:

| Subentry | Webhook URL |
| --- | --- |
| Conversation Agent | `http://<myjarvis-host>:8001/api/agent/prompt` |
| AI Task | `http://<myjarvis-host>:8001/api/agent/prompt` |
| TTS | `http://<myjarvis-host>:8001/api/tts` |
| STT | `ws://<myjarvis-host>:8001/ws/audio` |

Die Profile-Auswahl (`GET /api/profiles`), der OpenRouter-Modell-Katalog (`GET /api/agent/models`) und der TTS-Stimmen-Katalog (`GET /api/tts/voices`) werden vom Backend bereitgestellt und im Konfigurationsdialog geladen. Der System-Prompt wird ausschließlich im Backend-Profil gepflegt — es gibt kein Prompt-Feld in der Konfiguration. Das LLM-Modell wird pro Conversation/AI-Task in der Konfiguration gewählt und mit jedem Prompt-Request gesendet (Pflichtfeld `model`).

#### Input schema

##### For **conversations** and **AI tasks** (POST `/api/agent/prompt`)

```json
{
  "conversation_id": "abc123",
  "user_id": "user id from ha",
  "user_name": "John Doe",
  "language": "de-DE",
  "agent_id": "conversation.webhook_agent",
  "device_id": "satellite_device_id",
  "device_info": {
    "name": "Kitchen Voice Satellite",
    "manufacturer": "Raspberry Pi",
    "model": "Pi 4B"
  },
  "area": "Living Room",
  "messages": [
    {
      "role": "assistant|system|tool_result|user",
      "content": "message content"
    },
    {
      "role": "assistant",
      "content": "",
      "tool_calls": [
        {
          "id": "toolu_123",
          "name": "get_weather",
          "arguments": {"city": "Berlin"}
        }
      ]
    },
    {
      "role": "tool_result",
      "content": "{\"temp\": 20}",
      "tool_call_id": "toolu_123",
      "tool_name": "get_weather"
    }
  ],
  "query": "latest user message",
  "exposed_entities": "{\"floors\": [{\"id\": \"ground\", \"name\": \"Ground Floor\", \"aliases\": [], \"level\": 0, \"rooms\": [{\"id\": \"living_room\", \"name\": \"Living Room\", \"aliases\": [\"wohnzimmer\"], \"devices\": [{\"entity_id\": \"light.living_room\", \"names\": \"Living Room Light\", \"domain\": \"light\"}]}]}]}",
  "profile": "default",
  "model": "openrouter/google/gemini-3.1-flash-lite-preview",
  "stream": true
}
```

> `exposed_entities` enthält die statische Hausstruktur der exponierten Entities (Etagen → Räume → Geräte, inkl. Aliases) als serialisierte JSON-Struktur — **ohne Zustände oder Attribute** (diese kommen on-demand über die MCP-Tools, damit der LLM-Cache nicht invalidiert wird). Exponierte Entities **ohne Etagen-/Raum-Zuordnung** stehen in der Top-Level-Liste `unassigned` (bei Bedarf inkl. `area`, wenn ein Raum ohne Etagen-Zuordnung existiert) — sie fehlen sonst still im Kontext.
>
> **tool_calls / tool_result:** Die HA-ChatLog-Historie liefert Tool-Aufrufe und ihre Ergebnisse mit. `tool_calls` steht auf `assistant`-Nachrichten (`id`, `name`, `arguments`), `tool_call_id`/`tool_name` auf `tool_result`-Nachrichten (`content` = serialisiertes Ergebnis als JSON-String). Das Backend mappt beides auf das strands-Format und gibt die Tool-Details in Folge-Turns wieder an den Agenten weiter. Zurückgeschriebene Tool-Calls werden in HA mit `external=True` historisiert — HA führt sie niemals aus, die Ausführung läuft ausschließlich über die MCP-Tools des Backends.

##### Zusätzliche Felder für **AI tasks**

Für AI Tasks sendet die Integration dieselben Felder wie für Conversations —
die `instructions` des Tasks landen im `query`-Feld.

> [!WARNING]
> **Strukturierte AI-Task-Ausgaben (`structure`) werden nicht unterstützt.**
> Die Integration sendet das JSON-Schema aus einem Action-Aufruf (Feld `structure`)
> **nicht** an das Backend. Die Antwort ist immer Freitext und entspricht damit
> **nicht** dem angeforderten Schema. Automatisierungen, die `ai_task.generate_data`
> mit `structure` nutzen und die Ausgabe weiterverarbeiten wollen, funktionieren
> daher nicht — bitte ohne `structure` (Freitext) verwenden.

> [!WARNING]
> **Dateianhänge (`binary_objects`) werden nicht unterstützt.**
> Anhänge aus einem Action-Aufruf (Bilder, Dokumente etc.) werden **nicht** an das
> Backend übertragen und dort auch nicht ausgewertet.

```json
{
  "audio": {
    "name": "audio.wav",
    "path": "/path/to/audio.wav",
    "mime_type": "audio/wav",
    "data": "base64_encoded_audio_content"
  },
  "language": "de-DE"
}
```

> [!NOTE]
> For **conversations**: The `device_id` and `device_info` fields are only set when the conversation was initiated via a voice satellite. The `language` field contains the language code — always `"de-DE"`, the integration is fixed to German. The `agent_id` field contains the entity ID of the conversation agent. The `area` field contains the name of the room the request originated from (voice satellite), if known. the `profile` field contains the conversation profile ID selected in the configuration (e.g. "default"); the system prompt is loaded from the backend profile — there is no `system_prompt` field in the payload. The `model` field contains the LLM model ID selected in the configuration (`GET /api/agent/models`); it is required by the backend.
>
> For **AI tasks**: The `instructions` of the task are sent in the `query` field. **Structured output (`structure`) and attachments (`binary_objects`) are not supported** — the response is always free text, and attachments are not forwarded to the backend. The `profile` field is sent here as well and determines the system prompt used for the task. The `model` field is sent here as well and selects the LLM model used for the task.
>
> **For TTS**: The `voice_id` field contains the selected voice identifier from the backend catalog (see `GET /api/tts/voices`) and is **required** — the backend rejects requests without it. The `whisper` field (boolean) is `true` when the user whispered at a voice satellite (hassmic sensor) or `tts.speak` was called with `options: {"whisper": true}`. The webhook should return audio data with an appropriate Content-Type header (e.g., "audio/wav" or "audio/mp3").
>
> For **STT** via http/https: The audio data is automatically converted to the appropriate format and encoded as base64. The `conversation_id` field is included when the STT request is part of a voice pipeline run, allowing you to correlate STT requests with their corresponding conversation calls. The endpoint should return a JSON response with the transcribed text in the configured output field (default: "output").
>
> For **STT** via ws/wss (e.g. `/ws/audio`): The websocket message sequence is:
> 1. a first **text** frame containing the JSON metadata shown above,
> 2. one or more **binary** frames containing the audio bytes,
> 3. a final **text** frame with `{"type": "eof"}` to mark the end of the audio stream,
> 4. a final **text** frame from the webhook containing the JSON response with the transcribed text in the configured output field (default: `output`).
> 
> The binary frames contain the audio payload only. For WAV/PCM-style input, the streamed bytes are **raw PCM samples** matching the provided `sample_rate`, `bit_rate`, and `channels` metadata, **not** a complete WAV file with container/header bytes. For other encoded formats, treat the binary frames as the actual encoded file bytes for that format. WebSocket webhook implementations should therefore decode the stream based on the metadata JSON and wait for the `eof` marker before finalizing transcription.

## Authentication

The integration supports **basic HTTP authentication** for secure communication with the my-jarvis backend (or any other compatible endpoint). This ensures that only authorized requests can access your endpoints.

### Configuration

To enable basic HTTP authentication:

1. In the integration configuration, provide:
   - **Username**: Your HTTP authentication username
   - **Password**: Your HTTP authentication password
2. The integration will automatically include the proper authentication headers in all requests

### Backend Authentication Setup

The my-jarvis backend can optionally require basic authentication for its endpoints. Configure the same username and password on both sides — the integration will then authenticate automatically with every request (including the WebSocket connection for STT).

> [!IMPORTANT]
> Basic HTTP authentication credentials are transmitted with every request. Always use HTTPS/WSS to ensure credentials are encrypted in transit.

## Usage

### Voice Assistant Pipeline Setup

To use my-jarvis with voice assistants, you need to create a voice assistant pipeline:

1. Go to **Settings** → **Voice assistants**
2. Click **Add Assistant**
3. Configure your pipeline:
   - **Name**: Give your pipeline a descriptive name (e.g., "Webhook Assistant")
   - **Language**: Select your preferred language
   - **Speech-to-text**: Choose your preferred STT engine (e.g., the my-jarvis STT service via `/ws/audio`)
   - **Conversation agent**: Select your my-jarvis conversation agent from the dropdown
   - **Text-to-speech**: Choose your preferred TTS engine (e.g., the my-jarvis TTS service)
   - **Wake word**: Optionally configure a wake word engine
4. Click **Create** to save your pipeline
5. Set this pipeline as the default for voice assistants or assign it to specific devices

## Response Streaming

The webhook conversation integration supports **response streaming** for real-time conversation responses. When enabled, responses are streamed as they are generated, providing a more natural and responsive conversation experience.

### How Response Streaming Works

When response streaming is enabled:

1. **Real-time Updates**: Responses appear in real-time as they are generated by the backend
2. **Improved User Experience**: Users see responses being typed out naturally, similar to ChatGPT-style interfaces
3. **Better Performance**: No need to wait for the complete response before displaying it to the user

### Response Format for Streaming

When streaming is enabled, the endpoint should return responses as **NDJSON** (one JSON object per line) instead of a single JSON response. The expected format is:

```json
{"type": "item", "content": "First part of the response"}
{"type": "item", "content": " continues here"}
{"type": "item", "content": " and more content"}
{"type": "end"}
```

The my-jarvis backend (`/api/agent/prompt`) streams exactly in this format (with `{"type": "done"}` / `{"type": "error", "message": "…"}` as terminator events). The integration keeps reading until the stream closes, since the backend can emit multiple begin/end blocks when tools are used.

> [!TIP]
> Streaming is enabled by default. Disable it in the subentry options if your endpoint only returns a single JSON response (with the configured output field).

## Nicht unterstützte AI-Task-Features

Zwei von Home Assistant angebotene AI-Task-Features werden von dieser Integration
bewusst **nicht** unterstützt, weil das my-jarvis-Backend sie nicht verarbeitet:

- **Strukturierte Ausgaben (`structure`):** Ein JSON-Schema aus dem Action-Aufruf
  wird nicht an das Backend weitergereicht und auch nicht bei der Antwort
  berücksichtigt. Die Ausgabe ist immer Freitext.
- **Dateianhänge (`attachments` / `binary_objects`):** Anhänge (Bilder,
  Dokumente etc.) werden nicht an das Backend übertragen. Das Entity meldet daher
  auch kein Attachment-Support an Home Assistant — ein Action-Aufruf mit Anhängen
  wird von HA mit einer Fehlermeldung abgelehnt, statt stillschweigend ins Leere
  zu laufen.

Falls du ein anderes Backend anbindest, das beides kann, kannst du die
entsprechenden Felder (`structure`, `binary_objects`) dort selbst auslesen —
diese Integration überträgt sie jedoch nicht.

> [!TIP]
> Tool-Calls in der Webhook-Antwort werden ignoriert — Home-Assistant-Aktionen laufen ausschließlich über die MCP-Tools des my-jarvis-Backends.

## Speech-to-Text (STT) Support

The integration forwards voice input to my-jarvis for speech-to-text transcription. The backend streams the audio via WebSocket (`/ws/audio`, with Google STT and speaker recognition) and returns the transcript, which is then passed to the conversation agent.

### How STT Works

When configured, the STT service:

1. **Receives audio data**: Home Assistant captures voice input from microphones or voice satellites
2. **Processes via backend**: The audio is streamed to my-jarvis (`ws://…/ws/audio`) or sent as a base64 POST request (HTTP fallback)
3. **Returns transcribed text**: The transcript is returned as a JSON response
4. **Integrates with conversation**: The transcribed text is passed to the conversation agent for processing

### STT Configuration

When adding an STT subentry, you can configure:

- **Webhook URL**: The endpoint handling transcription requests — `ws://<myjarvis-host>:8001/ws/audio` for streaming, or an HTTP URL for the non-streaming fallback
- **Output Field**: The field name in the response containing the transcribed text (default: "output")
- **Timeout**: How long to wait for transcription (default: 30 seconds)
- **Authentication**: HTTP basic authentication for securing the endpoint

The STT service is fixed to German (`de-DE`) — the backend does not support other languages.

### STT Request Format (HTTP fallback)

The endpoint will receive POST requests with this JSON payload:

```json
{
  "audio": {
    "name": "audio.wav",
    "path": "/path/to/audio.wav",
    "mime_type": "audio/wav",
    "data": "base64_encoded_audio_content"
  },
  "language": "de-DE"
}
```

### STT Response Format

The endpoint should return a JSON response with the transcribed text:

```json
{
  "output": "Hello, this is the transcribed text from the audio"
}
```

### Usage in Voice Assistants

Once configured, your STT service will appear in Home Assistant's STT service list and can be used:

1. **Voice Assistant Pipelines**: Select your my-jarvis STT service in voice assistant pipeline configuration
2. **Voice Satellites**: Use with Wyoming satellite devices or other voice input devices
3. **Mobile Apps**: Compatible with Home Assistant mobile app voice input

> [!TIP]
> For the HTTP fallback, the integration automatically converts raw audio streams to properly formatted WAV files with headers before encoding to base64. In WebSocket mode the binary frames contain raw PCM samples matching the metadata (see the note on the STT websocket protocol above) — my-jarvis decodes the stream accordingly.

## Text-to-Speech (TTS) Support

The integration synthesizes speech via my-jarvis. The backend maps the selected `voice_id` to the configured provider (Gemini, ElevenLabs, or Microsoft) and returns the audio.

### How TTS Works

When configured, the TTS service:

1. **Receives TTS requests**: Home Assistant sends text that needs to be synthesized to speech
2. **Processes via backend**: my-jarvis generates the audio with the configured provider
3. **Returns audio data**: The endpoint returns audio data in WAV or MP3 format
4. **Plays in Home Assistant**: The audio is played through Home Assistant's audio system

### TTS Configuration

When adding a TTS subentry, you can configure:

- **Webhook URL**: The endpoint handling TTS synthesis requests (`http://<myjarvis-host>:8001/api/tts`)
- **Voice**: Required. The voice to use, selected from a dropdown fetched from the backend's `GET /api/tts/voices` endpoint. Each TTS subentry can use a different voice — add multiple TTS subentries to use different voices in different voice pipelines.
- **Timeout**: How long to wait for audio generation (default: 30 seconds)
- **Authentication**: HTTP basic authentication for securing the endpoint

The TTS service is fixed to German (`de-DE`) — the backend only offers German voices.

### TTS Request Format

The endpoint will receive POST requests with this JSON payload:

```json
{
  "text": "Hello, this is the text to be synthesized",
  "language": "de-DE",
  "voice_id": "voice_id_from_catalog",
  "whisper": false
}
```

`voice_id` is required: it is selected from the backend's voice catalog
(`GET /api/tts/voices`) in the TTS subentry configuration and always sent.
The backend rejects requests without a `voice_id` (no default voice).

### Whisper Mode

If the user whispers at a voice satellite (echo-dot-assist/hassmic), the
integration detects the satellite's `binary_sensor.*_last_request_whispered`
sensor and sends `"whisper": true` so the backend can synthesize real whispered
speech. The flag is stored per `conversation_id` in `whisper_state.py` and read
back by the TTS entity via the current chat session. It is also exposed as a TTS
option: `tts.speak` with `options: {"whisper": true}` whispers explicitly (an
explicit option always wins over the sensor). Whisper is strictly fail-closed:
it is only `true` when the sensor state is `on` **and** that state is at most
`WHISPER_TTL_SECONDS` (30 s) old; if the device cannot be resolved, the sensor
is missing, the state is unknown/stale, or the session context is absent, the
flag is `false` (normal speech). Store entries expire after the same 30 s TTL,
so answers slower than that are spoken normally. If the HA TTS cache collides
for identical reply text in both modes (the sensor-derived flag is not part of
the cache key; only explicit `tts.speak` options are), the wrong variant may be
played back — a known residual risk until per-run `tts_options` are implemented.
Requirement: hassmic ≥ PR #180 (ESPHome mode with the
`whisper-static` model loaded).

### TTS Response Format

The endpoint should return audio data with the appropriate Content-Type header:

- **Content-Type**: Must be `audio/wav` or `audio/mp3`
- **Body**: Raw audio data in the specified format

### Usage in Voice Assistants

Once configured, your TTS webhook service will appear in Home Assistant's TTS service list and can be used:

1. **Voice Assistant Pipelines**: Select your my-jarvis TTS service in voice assistant pipeline configuration
2. **TTS Service Calls**: Use the `tts.speak` service with your my-jarvis TTS entity
3. **Media Players**: The generated audio can be played on any media player device

### Supported Audio Formats

The TTS webhook integration supports:

- **WAV**: Uncompressed audio format (`audio/wav`)
- **MP3**: Compressed audio format (`audio/mp3`)

> [!TIP]
> For best performance, consider using MP3 format to reduce bandwidth usage, especially for longer text synthesis. Make sure the endpoint sets the correct Content-Type header to match the audio format being returned.

## Contributing

Contributions are welcome! Please feel free to submit a Pull Request.

## Support

- 🐛 [Report issues](https://github.com/tobiloeb/webhook-conversation/issues)

## License

This project is licensed under the MIT License - see the [LICENSE.md](LICENSE.md) file for details.
