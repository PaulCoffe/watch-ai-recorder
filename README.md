# Watch AI Recorder

Open-source dual-microphone AI voice recorder powered by **Wear OS** (Samsung Galaxy Watch 4/5/6/7 and other Wear OS 3+ watches) paired with an **Android companion smartphone** (e.g. Samsung Galaxy S25) and a modular **FastAPI + Docker** backend.

Press the physical watch button twice to silently start or stop recording (with haptic feedback only, no lingering UI). Your watch captures close-range voice while your phone automatically evaluates its sensors (table face-down vs. inside a pocket) to record a second high-clarity track in duet mode. Audio is acoustically aligned, SNR-gated, transcribed, summarized into notes and action items, and synced to your chosen destination.

> **Open-Source & Privacy First:** Zero hardcoded servers, IPs, tokens, API keys, or personal paths. Every endpoint, credential, prompt, and export directory is configured in the mobile app Settings or in `backend/.env`.

---

## Architecture

The repository is organized into three decoupled components plus shared protocol documentation:

```text
+-----------------------+    Wearable DataLayer     +------------------------+
|  wear/ (Wear OS App)  | <-----------------------> | mobile/ (Android App)  |
|  - Double-press start |  MessageClient: cmd/*     | - MicTriggerActivity   |
|  - Instant finish()   |  ChannelClient: audio/*   | - Pocket/Table sensors |
|  - Haptic 1x / 2x     |                           | - Room + WorkManager   |
|  - AAC .m4a + Wi-Fi   |                           | - 3 Connection Modes   |
+-----------+-----------+                           +-----------+------------+
            | (optional direct Wi-Fi fallback)                  |
            +-------------------------+-------------------------+
                                      | HTTPS (REST / BYOK / Webhook)
                                      v
            +---------------------------------------------------+
            |        backend/ (FastAPI + Docker Service)        |
            | - AudioSourceAdapter (Watch/Duet, Stage 4 Pins)   |
            | - Cross-correlation sync + SNR gating + loudnorm  |
            | - faster-whisper (local) or external STT API      |
            | - LLM noise filter, summary & action-item extract |
            | - SQLite store, Web Admin UI & Obsidian exporter  |
            +---------------------------------------------------+
```

### 1. `wear/` (Wear OS App, Kotlin + Wear Compose)
- **Headless Toggle Launch:** Bind the app to double-press of the physical Home button in Wear OS settings. Launching checks service state, starts or stops the `microphone` `ForegroundService`, triggers haptics (**1 short pulse** on start, **2 distinct pulses** on stop), and immediately calls `finish()`.
- **Dual-Sync & Offline Queue:** Records 16 kHz mono AAC (`.m4a`) locally while sending `START`/`STOP` commands over Wearable `MessageClient`. Transfers completed audio via `ChannelClient` on completion (or retries when back in Bluetooth range), with an optional standalone Wi-Fi upload fallback to your self-hosted backend.

### 2. `mobile/` (Android Companion App, Kotlin + Jetpack Compose)
- **Reliable Background Capture (Android 15+):** Receives watch commands via `WearableListenerService` and triggers a transparent `MicTriggerActivity` (using `SYSTEM_ALERT_WINDOW`) to start the microphone `ForegroundService` reliably even with the screen off.
- **Smart Pocket vs. Face-Down Table Filter:** Checks proximity, ambient light (lux), and accelerometer (`accel_z`) on recording start. A phone resting flat face-down on a desk (`accel_z ~ -9.8 m/s^2`) records cleanly because edge microphones stay unobstructed; `in_pocket = true` triggers only when dark, covered, and tilted/moving.
- **AI Recorder UI:** Chronological feed grouped by day, built-in track switcher player (Final Mix / Watch / Phone), AI summary, key decisions, interactive action-item checkboxes, full transcript, full-text search, recording mode selector (**Auto** / **Watch Only** / **Always Duet**), and a full Settings screen.

### 3. `backend/` (Self-Hosted Microservice, Python 3.12 + FastAPI + Docker)
- **Acoustic Sync & Smart Merge:** Uses `ffmpeg` + `numpy`/`scipy` cross-correlation on the opening seconds of `watch_audio` and `phone_audio` to compensate for Bluetooth latency, evaluates speech-band SNR to discard muffled pocket/fabric tracks (keeping them archived as backup), and loudnorm-merges clean duet tracks.
- **Transcription & AI Pipeline:** Runs local `faster-whisper` (or an OpenAI-compatible STT endpoint) followed by an LLM step (OpenAI, DeepSeek, Gemini, or any OpenAI-compatible API) to filter empty/ambient noise, classify the recording, and generate a title, summary, key decisions, tags, and `- [ ]` action items.
- **Web Admin & Optional Obsidian Export:** Built-in web UI for browsing sessions, playing audio tracks, reading transcripts, and triggering reprocessing, plus an optional Markdown exporter writing frontmatter-formatted notes into any mounted vault directory.
- **Extensible Hardware Adapters (`AudioSourceAdapter`):** Clean backend ingestion interface ready for Stage 4 external wearable pins (such as Plaud NotePin S and Anker Soundcore Work).

---

## Connection Modes

Configure how the Android app processes recordings directly in **Settings -> Connection Mode**:

| Mode | Requires Self-Hosted Server? | Best For | How It Works |
| :--- | :---: | :--- | :--- |
| **1. Self-Hosted Server** | Yes (`backend/`) | Full duet acoustic merging, local Whisper, Web Admin, Obsidian export | Uploads `watch_audio`, optional `phone_audio`, and sensor telemetry to your FastAPI URL with a Bearer token. |
| **2. BYOK (Own API Key)** | No | Zero-server setup using your own OpenAI, Groq, or Gemini API key | Transcribes and summarizes directly from the phone with your custom prompt and stores results locally in Room DB. |
| **3. Universal Webhook** | No | Automation pipelines (n8n, Make, custom scripts) | Sends multipart audio + JSON metadata (and optional transcript) to any HTTPS webhook URL with custom headers. |

---

## Building APKs via GitHub Actions

You do **not** need Android Studio or a local Android SDK to build installable APKs.

1. Every push to `main` and every Pull Request triggers `.github/workflows/android-ci.yml` on `ubuntu-latest` (Gradle `8.10.2`, JDK 17).
2. Both `:wear:assembleDebug` and `:mobile:assembleDebug` are compiled in the **same CI job using a single shared signing key**, which is required by Google Play Services Wearable DataLayer for watch-to-phone communication.
3. Download `watch-ai-recorder-wear-debug.apk` and `watch-ai-recorder-mobile-debug.apk` from the GitHub Actions run **Artifacts** (or from **Releases** when a `v*` git tag is pushed).
4. Backend linting and unit tests run automatically in `.github/workflows/backend-ci.yml`.

---

## Quick Start

### 1. Run the Self-Hosted Backend (Optional, for Mode 1)

```bash
cd backend
cp .env.example .env
# Edit .env with your API_TOKEN, Whisper model, LLM provider/key, and optional OBSIDIAN_EXPORT_DIR
docker compose up -d --build
curl http://localhost:8000/api/v1/health
```

Expose the backend over HTTPS via your preferred reverse proxy or VPN tunnel (Tailscale, WireGuard, Caddy, or Nginx).

### 2. Install APKs on Phone & Watch

```bash
# Install companion app on Android smartphone (USB or wireless ADB)
adb install -r watch-ai-recorder-mobile-debug.apk

# Connect to Wear OS watch via Wireless Debugging and install
adb connect <WATCH_IP>:<PORT>
adb -s <WATCH_IP>:<PORT> install -r watch-ai-recorder-wear-debug.apk
```

### 3. Device Setup

- **Wear OS Watch:** Go to *Settings -> Advanced features -> Customize buttons -> Home key -> Double press* and select **Watch AI Recorder**. Grant Microphone permission on first launch.
- **Android Smartphone:** Open **Watch AI Recorder**, grant Microphone, Notifications, and *Display over other apps* (`SYSTEM_ALERT_WINDOW`), exclude the app from battery optimization, and configure your Connection Mode in **Settings**.

---

## Specifications & Contributing

All module boundaries, Wearable DataLayer paths, JSON payloads, REST API schemas, sensor thresholds, and `AudioSourceAdapter` contracts are defined in [docs/CONTRACTS.md](docs/CONTRACTS.md).

## License

Released under the [MIT License](LICENSE).
