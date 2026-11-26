# Watch AI Recorder: Shared Technical Contracts

This document is the single source of truth for all modules in `watch-ai-recorder` (`:wear`, `:mobile`, `backend/`, and `.github/workflows/`). Implementation workers (`wear-dev`, `mobile-dev`, `backend-dev`, `ci-dev`) must adhere strictly to every package name, path, JSON key, HTTP route, and interface defined here so all components interoperate on the first integration build.

---

## 1. Repository Layout & Ownership Boundaries

| Path | Owner | Responsibility |
| :--- | :--- | :--- |
| `.gitignore`, `README.md`, `docs/CONTRACTS.md`, `settings.gradle.kts`, `build.gradle.kts`, `gradle.properties`, `gradle/libs.versions.toml`, `gradle/wrapper/gradle-wrapper.properties` | `architect` | Root project config, dependency catalog, shared contracts. Workers should not modify root Gradle files unless coordinated. |
| `wear/` | `wear-dev` | Wear OS Gradle module (`:wear`), foreground audio recorder, haptics, DataLayer sender/receiver, optional standalone Wi-Fi uploader, minimal settings/status UI. |
| `mobile/` | `mobile-dev` | Android companion Gradle module (`:mobile`), `WearableListenerService`, `MicTriggerActivity`, sensor fusion, dual-track recorder, Room DB, WorkManager sync, 3 connection modes (Self-Hosted / BYOK / Webhook), Compose UI. |
| `backend/` | `backend-dev` | Python 3.12 FastAPI microservice, SQLite store, `AudioSourceAdapter` framework, acoustic sync/SNR merge pipeline, Whisper + LLM orchestration, Web Admin UI, optional Obsidian exporter, `Dockerfile`, `docker-compose.yml`, `.env.example`, pytest suite. |
| `.github/workflows/` | `ci-dev` | GitHub Actions CI/CD pipelines (`android-ci.yml`, `backend-ci.yml`) for building APKs with a shared signing key, running tests, uploading artifacts, and attaching APKs to GitHub Releases. |

### Open-Source & Zero-Hardcode Policy
- **Never commit** personal IP addresses (no `192.168.x.x`, `10.x.x.x`, or private Tailscale IPs), personal domain names, real API tokens/keys, or personal filesystem/Obsidian vault paths.
- Every server URL, Bearer token, LLM/STT API key, custom prompt, webhook URL, and Obsidian export path must come from runtime user Settings (DataStore on Android) or environment variables (`backend/.env`, documented in `backend/.env.example`).

---

## 2. Android Project, SDK & Signing Contract

### Identifiers & SDK Targets
- **Base Kotlin package:** `dev.watchairecorder`
- **Shared `applicationId` (CRITICAL):** Both `:wear` and `:mobile` **MUST** declare the exact same `applicationId = "dev.watchairecorder"`. Google Play Services Wearable DataLayer (`MessageClient`, `ChannelClient`, `CapabilityClient`) drops cross-device traffic if `applicationId` differs.
- **Distinct module namespaces & packages:**
  - `:wear`: `namespace = "dev.watchairecorder.wear"`, `applicationId = "dev.watchairecorder"`, `compileSdk = 35`, `minSdk = 30` (Wear OS 3.0+), `targetSdk = 34`.
  - `:mobile`: `namespace = "dev.watchairecorder.mobile"`, `applicationId = "dev.watchairecorder"`, `compileSdk = 35`, `minSdk = 29` (Android 10+), `targetSdk = 35`.
- **Toolchain:** Gradle `8.10.2`, AGP `8.8.0`, Kotlin `2.1.0`, KSP `2.1.0-1.0.29`, Java/JVM target `17`.
- **Compose Compiler:** Kotlin 2.1.0 uses `alias(libs.plugins.kotlin.compose)` in both `:wear/build.gradle.kts` and `:mobile/build.gradle.kts` (do **not** set deprecated `composeOptions.kotlinCompilerExtensionVersion`).
- **Signing Key Requirement (CRITICAL):** Wearable DataLayer also requires `:wear` and `:mobile` APKs to be signed with the **identical signing certificate**. Both debug APKs must be assembled in the same CI job (using the same `~/.android/debug.keystore`) or signed with the same keystore secrets for release builds.

### Standard Audio Recording Format
| Track | Container & Codec | Sample Rate | Channels | Bitrate | File Extension |
| :--- | :--- | :---: | :---: | :---: | :---: |
| Watch (`watch_audio`) | MPEG-4 / AAC-LC (`MediaRecorder.OutputFormat.MPEG_4`, `AudioEncoder.AAC`) | `16000` Hz | 1 (Mono) | `64000` bps | `.m4a` |
| Phone (`phone_audio`) | MPEG-4 / AAC-LC (`MediaRecorder.OutputFormat.MPEG_4`, `AudioEncoder.AAC`) | `48000` Hz | 1 (Mono) | `96000` bps | `.m4a` |

---

## 3. Wearable DataLayer Contract (`:wear` <-> `:mobile`)

### 3.1 Capability Advertisement (`res/values/wear.xml`)
- `:mobile/src/main/res/values/wear.xml`:
  ```xml
  <resources>
      <string-array name="android_wear_capabilities" translatable="false">
          <item>watch_ai_recorder_phone</item>
      </string-array>
  </resources>
  ```
- `:wear/src/main/res/values/wear.xml`:
  ```xml
  <resources>
      <string-array name="android_wear_capabilities" translatable="false">
          <item>watch_ai_recorder_watch</item>
      </string-array>
  </resources>
  ```
Node lookup order on `:wear`: query `CapabilityClient.getCapability("watch_ai_recorder_phone", FILTER_REACHABLE)` first; fall back to `NodeClient.connectedNodes` if no capable node is returned.

### 3.2 `MessageClient` Paths & JSON Payloads
All `MessageClient` payloads are UTF-8 encoded JSON objects serialized with `kotlinx.serialization.json` (`ignoreUnknownKeys = true`, `encodeDefaults = true`).

| Path | Direction | Purpose |
| :--- | :--- | :--- |
| `/watch_ai/cmd/start` | Watch -> Phone | Instruct phone to evaluate sensors and start duet recording for `session_id`. |
| `/watch_ai/cmd/stop` | Watch -> Phone | Instruct phone to stop recording `session_id` and await watch audio transfer. |
| `/watch_ai/cmd/ack` | Phone -> Watch | Acknowledge `start`, `stop`, or completed `transfer` (so watch may clean up pending files). |

#### Payload: `/watch_ai/cmd/start`
```json
{
  "session_id": "550e8400-e29b-41d4-a716-446655440000",
  "started_at_ms": 1764192000000,
  "stopped_at_ms": null,
  "source": "watch",
  "watch_sample_rate": 16000
}
```

#### Payload: `/watch_ai/cmd/stop`
```json
{
  "session_id": "550e8400-e29b-41d4-a716-446655440000",
  "started_at_ms": 1764192000000,
  "stopped_at_ms": 1764192095000,
  "source": "watch",
  "watch_sample_rate": 16000
}
```

#### Payload: `/watch_ai/cmd/ack`
```json
{
  "session_id": "550e8400-e29b-41d4-a716-446655440000",
  "ack_for": "start",
  "status": "ok",
  "phone_recording": true,
  "in_pocket": false,
  "error_message": null
}
```
Allowed values:
- `source`: `"watch"` | `"phone"` | `"duet"` | `"external_pin"`
- `ack_for`: `"start"` | `"stop"` | `"transfer"`
- `status`: `"ok"` | `"skipped_in_pocket"` | `"skipped_watch_only_mode"` | `"error"`

### 3.3 `ChannelClient` Audio Transfer Protocol
- **Exact Channel Path:** `/watch_ai/audio/transfer`
- **Direction:** Watch -> Phone (opened by `:wear` after finalizing the `.m4a` file, or when flushing offline queued files upon reconnect).
- **Stream Framing (self-describing, supports out-of-order offline retries):**
  1. **4-byte big-endian signed 32-bit integer** (`DataOutputStream.writeInt(headerBytes.size)`): length `N` of the UTF-8 JSON header (`2 <= N <= 65536`).
  2. **`N` bytes of UTF-8 JSON (`AudioTransferHeader`):**
     ```json
     {
       "session_id": "550e8400-e29b-41d4-a716-446655440000",
       "started_at_ms": 1764192000000,
       "stopped_at_ms": 1764192095000,
       "source": "watch",
       "watch_sample_rate": 16000,
       "duration_ms": 95000,
       "codec": "aac_m4a",
       "file_size_bytes": 762140,
       "sha256": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
     }
     ```
  3. **Raw `.m4a` file bytes** until EOF.
- **Receiver Verification & Cleanup Guarantee:**
  1. `:mobile` reads header, streams remaining bytes to `<app_files>/recordings/<session_id>_watch.m4a`, verifies `actualSize == file_size_bytes` (and `sha256` if non-empty).
  2. `:mobile` saves/updates the Room session record and sends `/watch_ai/cmd/ack` with `ack_for = "transfer"`, `status = "ok"`.
  3. `:wear` deletes the local pending `.m4a` file **only after** receiving `ack_for = "transfer"` with `status = "ok"` (or after a successful standalone Wi-Fi upload).

### 3.4 Standalone Watch Wi-Fi Fallback
If no phone node is reachable when a watch recording finishes:
1. `:wear` persists the `.m4a` and its header JSON in an internal `pending_uploads/` directory.
2. If the user has configured an optional standalone `server_url` (and optional `api_token`) in Watch settings and Wi-Fi is available, `:wear` may upload directly via `POST /api/v1/recordings/upload` (`watch_audio` + `metadata_json` with `source_type = "watch_only"`), deleting the local file on HTTP `200`/`202`.
3. Otherwise, `:wear` keeps the file queued and automatically flushes it via `/watch_ai/audio/transfer` as soon as the phone reconnects.

### 3.5 Smart Sensor Fusion ("Face-Down on Table vs. In Pocket")
When `:mobile` receives `/watch_ai/cmd/start`:
- If user Recording Mode is `WATCH_ONLY`: skip phone microphone, reply `/watch_ai/cmd/ack` (`status = "skipped_watch_only_mode"`, `phone_recording = false`).
- If user Recording Mode is `ALWAYS_DUET`: start phone microphone unconditionally, still record sensor snapshot for backend telemetry.
- If user Recording Mode is `AUTO` (default): sample `TYPE_LIGHT`, `TYPE_PROXIMITY`, and `TYPE_ACCELEROMETER` over a short window (up to `400 ms` with cached fallback):
  - `is_flat_face_down = (accel_z <= -8.5f) && (abs(accel_x) < 2.5f) && (abs(accel_y) < 2.5f)`
  - `is_dark = (lux != null) && (lux < 10.0f)`
  - `is_covered = (proximity_cm != null) && (proximity_cm < min(3.0f, sensorMaxRange))`
  - `in_pocket = is_dark && is_covered && !is_flat_face_down`
  - Behavior:
    - When `is_flat_face_down == true`: `in_pocket` is `false`; start phone recording normally (tabletop edge mics remain unobstructed).
    - When `in_pocket == true`: skip phone recording (or mark `in_pocket = true` if user enabled force-backup), reply `/watch_ai/cmd/ack` (`status = "skipped_in_pocket"`, `phone_recording = false`, `in_pocket = true`), and wait for `watch_audio` alone.

---

## 4. REST API Contract (`:mobile` / `:wear` <-> `backend/`)

Base prefix: `/api/v1`. All JSON fields use `snake_case`. Timestamps are UTC ISO-8601 strings (`created_at`, `updated_at`) or UTC epoch milliseconds (`started_at_ms`, `stopped_at_ms`).

### 4.1 Authentication
- Header: `Authorization: Bearer <API_TOKEN>`
- When `API_TOKEN` is set in `backend/.env` (recommended in production), all `/api/v1/*` routes except `GET /api/v1/health` require a valid Bearer token checked via constant-time comparison (`hmac.compare_digest`). Missing or invalid token returns `401 Unauthorized` with `{ "detail": "Invalid or missing bearer token" }`.
- When `API_TOKEN` is empty (local development only), auth is bypassed and the backend logs a startup warning.
- For browser `<audio>` streaming in the Web Admin UI, `GET /api/v1/sessions/{id}/audio/{track}` accepts either `Authorization: Bearer <API_TOKEN>` or query parameter `?token=<API_TOKEN>`.

### 4.2 `GET /api/v1/health`
Public liveness and capability probe (no auth required).

**Response `200 OK`:**
```json
{
  "status": "ok",
  "version": "0.1.0",
  "whisper_backend": "faster-whisper",
  "diarization_backend": "auto",
  "llm_backend": "openai-compatible",
  "obsidian_enabled": false,
  "auth_required": true
}
```

### 4.3 `POST /api/v1/recordings/upload`
Ingests a recording session from `:mobile`, `:wear` (standalone fallback), or any future `AudioSourceAdapter` client.

- **Content-Type:** `multipart/form-data`
- **Multipart Parts:**
  - `watch_audio` (file, optional only when `phone_audio` is supplied; required for watch and duet uploads; `.m4a`, `.ogg`, `.wav`, `.mp3`, max configurable via `MAX_UPLOAD_MB`, default `200`)
  - `phone_audio` (file, optional; `.m4a`, `.ogg`, `.wav`)
  - `metadata_json` (form text field, **required**): UTF-8 JSON object matching the schema below.

#### `metadata_json` Schema
```json
{
  "session_id": "550e8400-e29b-41d4-a716-446655440000",
  "started_at_ms": 1764192000000,
  "stopped_at_ms": 1764192095000,
  "source_type": "duet",
  "watch_sample_rate": 16000,
  "phone_sample_rate": 48000,
  "in_pocket": false,
  "is_flat_face_down": true,
  "lux": 0.0,
  "proximity_cm": 0.0,
  "accel_z": -9.78,
  "recording_mode": "auto",
  "custom_prompt": null,
  "device_info": {
    "watch_model": "WearOS",
    "phone_model": "Android"
  }
}
```
Required fields inside `metadata_json`:
- `session_id` (string, UUID v4, **idempotency key**)
- `started_at_ms` (integer, UTC epoch ms)
- `source_type` (string: `"watch_only"` | `"duet"` | `"phone_only"` | `"plaud_notepin"` | `"soundcore_work"`)
- `in_pocket` (boolean, default `false`)
- `is_flat_face_down` (boolean, default `false`)
- `lux` (float or `null`)
- `proximity_cm` (float or `null`)
- `accel_z` (float or `null`)

Optional fields: `stopped_at_ms`, `watch_sample_rate` (default `16000`), `phone_sample_rate`, `recording_mode`, `custom_prompt`, `device_info`.

- **Validation:** If neither `watch_audio` nor `phone_audio` is attached, return `400 Bad Request`. If `metadata_json` fails JSON/Pydantic validation, return `422 Unprocessable Entity`.
- **Idempotency:** If `session_id` already exists in SQLite, do **not** create a duplicate row; return `200 OK` with `"duplicate": true` and current status so mobile `WorkManager` retries are safe.
- **Response `202 Accepted` (new session):**
  ```json
  {
    "session_id": "550e8400-e29b-41d4-a716-446655440000",
    "status": "queued",
    "duplicate": false,
    "created_at": "2026-11-26T20:00:00Z"
  }
  ```

### 4.4 `GET /api/v1/sessions`
Returns paginated recording sessions sorted by `started_at_ms DESC`.

- **Query Parameters:**
  - `q` (string, optional): case-insensitive substring search across `title`, `summary`, `transcript`, and `tags`.
  - `status` (string, optional): `queued` | `processing` | `completed` | `filtered_noise` | `failed`.
  - `source_type` (string, optional): filter by `source_type`.
  - `limit` (int, default `50`, min `1`, max `200`).
  - `offset` (int, default `0`, min `0`).

**Response `200 OK`:**
```json
{
  "items": [
    {
      "session_id": "550e8400-e29b-41d4-a716-446655440000",
      "status": "completed",
      "source_type": "duet",
      "started_at_ms": 1764192000000,
      "stopped_at_ms": 1764192095000,
      "duration_sec": 95.0,
      "title": "Architecture Sync Notes",
      "category": "meeting",
      "summary": "Agreed on dual-track recording contracts and CI APK pipeline.",
      "tags": ["architecture", "wear-os"],
      "selected_track": "mix",
      "speakers_count": 2,
      "action_items_count": 2,
      "obsidian_exported": false,
      "created_at": "2026-11-26T20:01:36Z",
      "updated_at": "2026-11-26T20:01:48Z"
    }
  ],
  "total": 1,
  "limit": 50,
  "offset": 0
}
```

### 4.5 `GET /api/v1/sessions/{id}`
Returns the full recording session details for `{id}` (`session_id`). Returns `404 Not Found` if unknown.

**Response `200 OK`:**
```json
{
  "session_id": "550e8400-e29b-41d4-a716-446655440000",
  "status": "completed",
  "source_type": "duet",
  "started_at_ms": 1764192000000,
  "stopped_at_ms": 1764192095000,
  "duration_sec": 95.0,
  "title": "Architecture Sync Notes",
  "category": "meeting",
  "summary": "Agreed on dual-track recording contracts and CI APK pipeline.",
  "key_decisions": [
    "Use shared applicationId dev.watchairecorder on watch and phone"
  ],
  "action_items": [
    { "text": "Configure GitHub Actions APK signing", "done": false },
    { "text": "Verify DataLayer transfer on real watch", "done": false }
  ],
  "tags": ["architecture", "wear-os"],
  "transcript": "[00:00] Alice: Let's finalize the shared applicationId today.\n[00:04] Speaker 2 (overlap): Agreed, both modules must use dev.watchairecorder.",
  "utterances": [
    {
      "speaker_id": "SPEAKER_00",
      "speaker_name": "Alice",
      "start_sec": 0.0,
      "end_sec": 4.6,
      "text": "Let's finalize the shared applicationId today.",
      "is_overlap": false
    },
    {
      "speaker_id": "SPEAKER_01",
      "speaker_name": "Speaker 2",
      "start_sec": 4.2,
      "end_sec": 8.1,
      "text": "Agreed, both modules must use dev.watchairecorder.",
      "is_overlap": true
    }
  ],
  "speakers": [
    {
      "speaker_id": "SPEAKER_00",
      "display_name": "Alice",
      "talk_time_sec": 4.6
    },
    {
      "speaker_id": "SPEAKER_01",
      "display_name": "Speaker 2",
      "talk_time_sec": 3.9
    }
  ],
  "language": "en",
  "telemetry": {
    "in_pocket": false,
    "is_flat_face_down": true,
    "lux": 0.0,
    "proximity_cm": 0.0,
    "accel_z": -9.78
  },
  "audio": {
    "selected_track": "mix",
    "sync_offset_ms": 142.5,
    "watch_snr_db": 18.4,
    "phone_snr_db": 22.1,
    "phone_discarded_reason": null,
    "mix_url": "/api/v1/sessions/550e8400-e29b-41d4-a716-446655440000/audio/mix",
    "watch_url": "/api/v1/sessions/550e8400-e29b-41d4-a716-446655440000/audio/watch",
    "phone_url": "/api/v1/sessions/550e8400-e29b-41d4-a716-446655440000/audio/phone"
  },
  "obsidian_exported": false,
  "error_message": null,
  "created_at": "2026-11-26T20:01:36Z",
  "updated_at": "2026-11-26T20:01:48Z"
}
```
Allowed values:
- `status`: `"queued"` | `"processing"` | `"completed"` | `"filtered_noise"` | `"failed"`
- `category`: `"note"` | `"idea"` | `"meeting"` | `"noise"` | `"other"`
- `selected_track`: `"mix"` | `"watch"` | `"phone"`

#### `TranscriptUtterance` Schema
- `speaker_id` (string, required): canonical speaker cluster ID (`"SPEAKER_00"`, `"SPEAKER_01"`, ...).
- `speaker_name` (string or `null`): editable human-readable label (e.g. `"Speaker 1"`, `"Alice"`). Defaults to `"Speaker {index + 1}"` on creation.
- `start_sec` (float, required, `>= 0.0`): utterance start offset in seconds relative to `mix.m4a`.
- `end_sec` (float, required, `>= start_sec`): utterance end offset in seconds relative to `mix.m4a`.
- `text` (string, required): spoken words attributed to this speaker in `[start_sec, end_sec]`.
- `is_overlap` (boolean, default `false`): `true` when multiple speakers are simultaneously active (interruptions or cross-talk).

#### `SpeakerInfo` Schema
- `speaker_id` (string, required): canonical speaker ID (`"SPEAKER_00"`, ...).
- `display_name` (string, required): current display label shown in Mobile UI, Web Admin UI, and Obsidian exports.
- `talk_time_sec` (float, required, `>= 0.0`): total accumulated speaking time in seconds for this speaker in the session.

`transcript` (plain string) is retained alongside `utterances` for backwards compatibility, LLM summarization context, and SQLite full-text (`q=`) search. When utterances exist, `transcript` is formatted chronologically as `[MM:SS] <display_name>: <text>` (with `(overlap)` marker when `is_overlap == true`).

### 4.6 `GET /api/v1/sessions/{id}/audio/{track}`
Streams stored audio for `track` in `{"mix", "watch", "phone"}`. Returns `404 Not Found` if the session or requested track does not exist. Supports byte-range streaming (`FileResponse`) for smooth seeking in mobile and browser audio players.

### 4.7 `POST /api/v1/sessions/{id}/reprocess`
Re-runs the audio processing, transcription, and LLM summarization pipeline for an existing session using stored raw audio files.

- **Optional JSON Body:**
  ```json
  {
    "custom_prompt": "Optional override prompt for this reprocessing run"
  }
  ```
- **Response `202 Accepted`:**
  ```json
  {
    "session_id": "550e8400-e29b-41d4-a716-446655440000",
    "status": "queued"
  }
  ```

### 4.8 `PATCH /api/v1/sessions/{id}/tasks/{task_index}` (Optional Sync Helper)
Updates the `done` flag of an action item by zero-based index (`{ "done": true }`). Returns `200 OK` with the updated `action_items` array (or `404` if out of bounds).

### 4.9 `PATCH /api/v1/sessions/{session_id}/speakers`
Renames a diarized speaker across all utterances in a session and refreshes plain-text `transcript` and Obsidian export (when enabled).

- **Request JSON Body:**
  ```json
  {
    "speaker_id": "SPEAKER_00",
    "display_name": "Alice"
  }
  ```
  - `speaker_id`: required non-empty string (`1..64` chars). Returns `404 Not Found` if the session or `speaker_id` is not found in the session.
  - `display_name`: required non-empty trimmed string (`1..80` chars). Returns `422 Unprocessable Entity` if blank.
- **Side Effects:**
  1. Updates `display_name` on the matching `SpeakerInfo` entry in `speakers`.
  2. Updates `speaker_name` on every `TranscriptUtterance` in `utterances` with matching `speaker_id`.
  3. Regenerates plain-text `transcript` using updated display names so full-text search matches renamed speakers.
  4. If `OBSIDIAN_EXPORT_ENABLED=true` (and session status is not `filtered_noise`), re-exports the session Markdown note cleanly with updated speaker names.
- **Response `200 OK`:** Returns the updated full `SessionDetailResponse` (Section 4.5).

---

## 5. Mobile Connection Modes (`:mobile`)

User settings are persisted in Jetpack DataStore Preferences (`ConnectionSettings`). All secrets (API tokens, provider keys) live strictly in local app storage and are never logged.

| Mode Enum | Required User Settings | Processing Behavior |
| :--- | :--- | :--- |
| `SELF_HOSTED` | `serverUrl` (e.g. `https://recorder.example.com`), optional `apiToken` | `WorkManager` uploads `watch_audio`, optional `phone_audio`, and `metadata_json` to `POST {serverUrl}/api/v1/recordings/upload`, polls/refreshes `GET /api/v1/sessions/{id}`, and removes local upload caches once confirmed (or caches audio per retention policy). |
| `BYOK` | `byokProvider` (`OPENAI` \| `GROQ` \| `GEMINI` \| `OPENAI_COMPATIBLE`), `byokApiKey`, optional `byokBaseUrl`, `byokSttModel`, `byokLlmModel`, `customPrompt` | `WorkManager` selects best local track (phone if clean and `!in_pocket`, otherwise watch), runs STT + LLM analysis returning `ByokAnalysisResult` (`title`, `category`, `summary`, `key_decisions`, `action_items`, `tags`, `transcript`, `utterances`, `speakers`), and persists the full result in local Room DB. |
| `WEBHOOK` | `webhookUrl`, optional `webhookHeaderName`, optional `webhookHeaderValue`, `webhookIncludeTranscript` | `WorkManager` sends `multipart/form-data` with `watch_audio`, optional `phone_audio`, and `metadata_json` (plus optional `transcript`) to `webhookUrl` via `POST`. Marks session synced on any `2xx` response. |

### 5.1 `ByokAnalysisResult` & Mobile Diarization UI Contract
- `ByokAnalysisResult` extends structured BYOK output with:
  - `utterances: List<TranscriptUtterance>` (optional, default empty list; native Gemini transcribes audio directly with speaker IDs, approximate `start_sec`/`end_sec`, and `is_overlap`; OpenAI-compatible/Groq requests `response_format=verbose_json` segments and asks the LLM to attribute speakers and timestamps).
  - `speakers: List<SpeakerInfo>` (optional, derived from `utterances` talk time if omitted by the model).
  - `transcript: String` (formatted plain fallback text).
- Local Room `SessionEntity` stores `utterancesJson` and `speakersJson` (alongside `transcript`), enabling offline display and local speaker renaming in both Self-Hosted and BYOK modes.
- Mobile `SessionDetailScreen` and Backend Web Admin UI render full speaker-attributed utterances with color-coded speaker badges, clickable `MM:SS` timestamps that seek the audio player to `start_sec`, an overlap/interruption badge whenever `is_overlap == true`, and an inline speaker rename dialog calling `PATCH /api/v1/sessions/{session_id}/speakers` (in Self-Hosted mode) while immediately updating local state.

---

## 6. Backend Audio Pipeline & `AudioSourceAdapter` Interface

### 6.1 Acoustic Sync & Smart Merge
When both `watch_audio` and `phone_audio` exist:
1. Decode both tracks via `ffmpeg` to temporary 16 kHz mono float32 PCM arrays.
2. Compute speech-band (300 Hz to 3400 Hz) SNR and low-frequency/rustle energy ratio on both tracks.
3. Discard `phone_audio` from the final mix (keeping the original file archived as backup and recording `phone_discarded_reason`) if:
   - `metadata.in_pocket == true`, OR
   - `phone_snr_db` falls below `MIN_PHONE_SNR_DB` (default `6.0` dB) or is significantly worse than `watch_snr_db` (`phone_snr_db < watch_snr_db - 6.0`), OR
   - excessive fabric-rustle / clipping ratio is detected.
4. Otherwise, estimate Bluetooth start-offset lag using FFT cross-correlation (`scipy.signal.correlate`) over the first `30` seconds (clamped to +/-`5.0` seconds), align tracks by `sync_offset_ms`, apply `ffmpeg` EBU R128 loudness normalization (`loudnorm`), and mix (`amix`) into `mix.m4a`.
5. When only one track is present (or phone is discarded), normalize the surviving track into `mix.m4a` and set `selected_track = "watch"` (or `"phone"`).

### 6.2 Multi-Speaker Diarization & Word-Timestamp Alignment
Accurate multi-speaker diarization (supporting many speakers and overlapping speech / interruptions) runs after acoustic mixing (`mix.m4a`) and before LLM summarization:

1. **Configurable Diarization Backends (`DIARIZATION_BACKEND`):**
   - `pyannote`: Uses `pyannote/speaker-diarization-3.1` (`PYANNOTE_MODEL` + `HF_TOKEN`) via `pyannote.audio`. Natively supports variable numbers of speakers and overlapping speech regions (`annotation.itertracks(yield_label=True)`). Optional `DIARIZATION_MIN_SPEAKERS` / `DIARIZATION_MAX_SPEAKERS` bounds are forwarded to the pipeline when configured.
   - `acoustic`: Zero-`torch`, zero-`HF_TOKEN` fallback implemented with pure `numpy` + `scipy` so diarization works out of the box in minimal Docker images and CI. Runs speech-band energy VAD segmentation, extracts spectral/log-mel/MFCC embeddings per voiced segment, clusters speakers with agglomerative hierarchical clustering (`scipy.cluster.hierarchy`), and flags simultaneous/rapid cross-talk overlap regions.
   - `auto` (default): Selects `pyannote` automatically when `pyannote.audio` is installed and `HF_TOKEN` is non-empty; otherwise falls back seamlessly to `acoustic`.
   - `mock`: Deterministic multi-speaker turn generator (including overlapping interruption turns) for fast automated tests.
2. **Word-Level Alignment with Whisper (`word_timestamps=True`):**
   - `faster-whisper` runs with `word_timestamps=True` to produce timed words `(word, start_sec, end_sec)` (and `openai-api` requests `response_format=verbose_json` with word/segment timestamps).
   - Each timed word is matched against diarization `SpeakerTurn(speaker_id, start_sec, end_sec)` intervals and assigned to the speaker with **maximum temporal overlap** (falling back to nearest turn within `0.5s`, then previous speaker or `"SPEAKER_00"`).
   - Whenever 2 or more distinct speakers are active simultaneously over a word/utterance span (overlap duration `>= DIARIZATION_OVERLAP_MIN_SEC`, default `0.15s`), the utterance is marked `is_overlap = true`.
   - Consecutive words from the same speaker (without large pause gaps or overlap state boundaries) are merged into ordered `TranscriptUtterance` objects, and per-speaker `talk_time_sec` totals are aggregated into `speakers: list[SpeakerInfo]`.
   - The formatted speaker-attributed transcript (`[MM:SS] Speaker 1: ...`) is stored in `transcript`, passed into `LLMAnalyzer` for speaker-aware summaries/tasks, and written into Obsidian Markdown exports.
3. **Optional Heavy Packaging (Fast CI):**
   - Keep `backend/requirements.txt` lightweight (no `torch` or `pyannote.audio`).
   - Declare `torch`, `torchaudio`, and `pyannote.audio` in `backend/requirements-diarization.txt`.
   - `backend/Dockerfile` exposes `ARG INSTALL_DIARIZATION=false` and installs `requirements-diarization.txt` only when built with `--build-arg INSTALL_DIARIZATION=true` (so default Docker builds and `backend-ci.yml` stay fast).

### 6.3 Modular `AudioSourceAdapter` Interface (Stage 4 Extensibility)
To make the backend device-agnostic for future wearable hardware (Plaud NotePin S, Anker Soundcore Work D3200), all ingestion MUST flow through `backend/app/adapters/base.py`:

```python
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass(slots=True)
class SensorTelemetry:
    in_pocket: bool = False
    is_flat_face_down: bool = False
    lux: float | None = None
    proximity_cm: float | None = None
    accel_z: float | None = None


@dataclass(slots=True)
class RawIngestPayload:
    session_id: str
    source_type: str
    started_at_ms: int
    stopped_at_ms: int | None
    primary_filename: str | None
    primary_bytes: bytes | None
    secondary_filename: str | None
    secondary_bytes: bytes | None
    telemetry: SensorTelemetry
    raw_metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class NormalizedAudioBundle:
    session_id: str
    source_type: str
    started_at_ms: int
    stopped_at_ms: int | None
    primary_audio_path: Path | None
    secondary_audio_path: Path | None
    telemetry: SensorTelemetry
    raw_metadata: dict[str, Any] = field(default_factory=dict)


class AudioSourceAdapter(ABC):
    """Extensible ingestion adapter for Wear OS, Android, and Stage 4 BLE/Wi-Fi pins."""

    source_types: tuple[str, ...]

    def can_handle(self, source_type: str, metadata: dict[str, Any]) -> bool:
        return source_type in self.source_types

    @abstractmethod
    async def ingest(self, payload: RawIngestPayload, session_dir: Path) -> NormalizedAudioBundle:
        """Persist, decrypt (if required by hardware), and normalize raw source files."""

    @abstractmethod
    async def validate(self, bundle: NormalizedAudioBundle) -> None:
        """Validate normalized audio files; raise ValueError on invalid or empty input."""
```

Required adapters in `backend/app/adapters/`:
- `watch_duet.py`: `WatchDuetAdapter` handling `("watch_only", "duet", "phone_only")`.
- `plaud_notepin.py`: `PlaudNotePinAdapter` handling `("plaud_notepin",)` (Stage 4 ready: accepts decrypted `.ogg`/`.m4a` payloads from local BLE archiver workflows, with hook point for local decryption keys).
- `soundcore_work.py`: `SoundcoreWorkAdapter` handling `("soundcore_work",)` (Stage 4 ready: accepts `.ogg`/`.m4a` payloads from BLE/SoftAP extraction tools).
- `registry.py`: `AdapterRegistry` resolving the adapter for any incoming `source_type`.

---

## 7. Backend Environment Variables & CI/CD Contract

### 7.1 `backend/.env.example` Standard Variables
Every variable in `backend/.env.example` must have safe generic defaults or empty placeholders:
- `APP_HOST=0.0.0.0`, `APP_PORT=8000`, `DATA_DIR=/data`
- `API_TOKEN=` (set a strong random token in production)
- `MAX_UPLOAD_MB=200`
- `WHISPER_BACKEND=faster-whisper` (`faster-whisper` | `openai-api` | `mock`)
- `WHISPER_MODEL=small`, `WHISPER_DEVICE=cpu`, `WHISPER_COMPUTE_TYPE=int8`, `WHISPER_LANGUAGE=` (empty = auto-detect)
- `STT_API_BASE_URL=`, `STT_API_KEY=`, `STT_API_MODEL=whisper-1`
- `DIARIZATION_BACKEND=auto` (`pyannote` | `acoustic` | `auto` | `mock`)
- `PYANNOTE_MODEL=pyannote/speaker-diarization-3.1`, `HF_TOKEN=` (required only for `pyannote`)
- `DIARIZATION_MIN_SPEAKERS=`, `DIARIZATION_MAX_SPEAKERS=`, `DIARIZATION_OVERLAP_MIN_SEC=0.15`
- `LLM_BACKEND=openai-compatible` (`openai-compatible` | `gemini` | `disabled`)
- `LLM_API_BASE_URL=https://api.openai.com/v1`, `LLM_API_KEY=`, `LLM_MODEL=gpt-4o-mini`
- `LLM_SYSTEM_PROMPT=` (optional custom default system prompt)
- `MIN_PHONE_SNR_DB=6.0`, `SYNC_MAX_LAG_SEC=5.0`
- `OBSIDIAN_EXPORT_ENABLED=false`, `OBSIDIAN_EXPORT_DIR=` (e.g. `/vault/Recordings` when mounted as a Docker volume)

### 7.2 GitHub Actions Contract (`ci-dev`)
1. **`.github/workflows/android-ci.yml`**:
   - Trigger: `push` to `main`, `pull_request`, `workflow_dispatch`, and tags `v*`.
   - Runner: `ubuntu-latest`, JDK `17` (`actions/setup-java@v4`, `distribution: temurin`).
   - Gradle provisioning: `gradle/actions/setup-gradle@v4` with `gradle-version: '8.10.2'` (do **not** require a committed `gradlew` binary or `gradle-wrapper.jar`; invoke `gradle` directly).
   - **Single-job build for shared signing key:** Build `:wear:assembleDebug` and `:mobile:assembleDebug` in the **same job** (optionally creating a deterministic debug keystore with `keytool` if `~/.android/debug.keystore` does not yet exist) so both APKs share the identical signing certificate required for Wearable DataLayer.
   - Run unit tests: `gradle :wear:testDebugUnitTest :mobile:testDebugUnitTest`.
   - Upload renamed APKs (`watch-ai-recorder-wear-debug.apk`, `watch-ai-recorder-mobile-debug.apk`) via `actions/upload-artifact@v4`.
   - On `v*` tag push: create/attach APKs to a GitHub Release (`softprops/action-gh-release@v2`).
2. **`.github/workflows/backend-ci.yml`**:
   - Trigger: `push` to `main`, `pull_request`, `workflow_dispatch` (filtered or full).
   - Runner: `ubuntu-latest`, Python `3.12` (`actions/setup-python@v5`).
   - Install `ffmpeg` (via `apt-get`), install Python deps (`backend/requirements.txt` + `pytest` / `ruff`), run `ruff check` and `pytest` (using `WHISPER_BACKEND=mock`, `DIARIZATION_BACKEND=mock`, plus direct unit tests for `acoustic` diarization and word-timestamp alignment).
   - Validate default slim Docker build (`docker build backend/`, `INSTALL_DIARIZATION=false` by default) without pushing.
